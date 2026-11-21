"""Read-only declared/locked version evidence, without environment resolution."""

import json
import re
import tempfile
import tomllib
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, Field

from github_mcp import graph, snapshots
from github_mcp.acquisition import _safe_path
from github_mcp.dependencies import DependencyInventory
from github_mcp.models import Evidence, FileChunk, Result, ToolError

NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?", re.ASCII)
SourceKind = Literal[
    "registry", "git", "url", "path", "directory", "editable", "unknown"
]
SOURCE_KINDS: tuple[SourceKind, ...] = (
    "registry",
    "git",
    "url",
    "path",
    "directory",
    "editable",
)


class LockLimit(Exception):
    pass


class UnsupportedLockfile(ValueError):
    pass


def normalize_name(name: str) -> str:
    if len(name) > 200 or not NAME.fullmatch(name):
        raise ValueError("Invalid distribution name")
    return re.sub(r"[-_.]+", "-", name).lower()


def _strings(value) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(s, str) for s in value):
        raise ValueError("Invalid marker list")
    return value


class LockedPackage(BaseModel):
    name: str
    version: str | None
    resolution_markers: list[str]
    source_kind: SourceKind


class LockInventory(BaseModel):
    format_version: Literal[1] = 1
    revision: int | None
    requires_python: str | None
    resolution_markers: list[str]
    packages: list[LockedPackage] = Field(max_length=30)
    total_matches: int
    omitted_items: int


class VersionContinuation(BaseModel):
    owner: str
    repo: str
    ref: str
    manifest_path: str
    lock_path: str
    package_name: str
    target_version: str | None
    max_items: int
    start_index: int


class VersionContext(BaseModel):
    schema_version: Literal["1"] = "1"
    repository: str
    commit_sha: str
    package_name: str
    target_version: str | None
    installed_version: None = None
    declarations: DependencyInventory
    lockfile: Evidence | None
    lock_blob_sha: str | None
    lock_status: Literal["found", "ambiguous", "no_matching_entry", "lock_missing"]
    locked: LockInventory | None
    complete: Literal[False] = False
    limitations: list[str]
    continuation: VersionContinuation | None = None


def error(code: str, message: str) -> Result[VersionContext]:
    return Result(error=ToolError(code=code, message=message))


def parse_lock(
    text: str, package_name: str, max_items: int, start_index: int
) -> LockInventory:
    raw = tomllib.loads(text)
    if type(raw.get("version")) is not int or raw["version"] != 1:
        raise UnsupportedLockfile
    packages = raw.get("package", [])
    revision, python = raw.get("revision"), raw.get("requires-python")
    if (
        not isinstance(packages, list)
        or (revision is not None and (type(revision) is not int or revision < 0))
        or (python is not None and not isinstance(python, str))
    ):
        raise ValueError("Invalid lock structure")
    if len(packages) > 20_000:
        raise LockLimit
    markers = _strings(raw.get("resolution-markers", []))
    matched = []
    for package in packages:
        if not isinstance(package, dict) or not isinstance(package.get("name"), str):
            raise ValueError("Invalid package record")
        name = normalize_name(package["name"])
        version, source = package.get("version"), package.get("source", {})
        if (
            version is not None
            and (not isinstance(version, str) or not version.strip())
        ) or not isinstance(source, dict):
            raise ValueError("Invalid package metadata")
        conditions = _strings(package.get("resolution-markers", []))
        kinds = [k for k in SOURCE_KINDS if k in source]
        if len(kinds) > 1 or any(not isinstance(source[k], str) for k in kinds):
            raise ValueError("Invalid package source")
        if name == package_name:
            matched.append(
                LockedPackage(
                    name=package["name"],
                    version=version,
                    resolution_markers=conditions,
                    source_kind=kinds[0] if kinds else "unknown",
                )
            )
    selected = matched[start_index : start_index + max_items]
    return LockInventory(
        revision=revision,
        requires_python=python,
        resolution_markers=markers,
        packages=selected,
        total_matches=len(matched),
        omitted_items=len(matched) - len(selected),
    )


def build_context(
    request: dict, declarations: DependencyInventory, source: FileChunk | None
) -> VersionContext:
    locked = (
        parse_lock(
            source.text,
            request["package_name"],
            request["max_items"],
            request["start_index"],
        )
        if source
        else None
    )
    status: Literal["found", "ambiguous", "no_matching_entry", "lock_missing"] = (
        "lock_missing"
    )
    continuation = None
    if locked is not None:
        status = (
            "ambiguous"
            if locked.total_matches > 1
            else "found"
            if locked.total_matches
            else "no_matching_entry"
        )
        next_index = request["start_index"] + len(locked.packages)
        if next_index < locked.total_matches:
            continuation = VersionContinuation(
                **{**request, "ref": declarations.commit_sha, "start_index": next_index}
            )
    return VersionContext(
        repository=declarations.repository,
        commit_sha=declarations.commit_sha,
        package_name=request["package_name"],
        target_version=request["target_version"],
        declarations=declarations,
        lockfile=Evidence(
            path=source.path,
            start_line=1,
            end_line=source.total_lines,
            source_url=source.source_url,
        )
        if source
        else None,
        lock_blob_sha=source.blob_sha if source else None,
        lock_status=status,
        locked=locked,
        continuation=continuation,
        limitations=[
            "Locked records are not installed versions. Markers, source ownership and manifest/lock consistency are not resolved; missing results never prove absence or upgrade safety.",
            "lock_missing means GitHub returned NOT_FOUND/404 for the lockfile request. GitHub can conceal access restrictions with 404; this does not establish that the file is physically absent.",
            "Declarations are the existing first 100 raw entries, not filtered by package_name or interpreted as PEP 508. Preserve their omissions/dynamic fields; nested declarations.continuation belongs to inspect_python_dependencies.",
            "target_version is an unverified user-provided label, not an available or compatible version. No package lookup, installation, repository execution or migration analysis occurs.",
            "Lock records retain order and duplicates; counts describe matching records, not distinct versions. Citation covers the complete lockfile; lock source location URLs are not included or followed. Follow outer continuation to this tool.",
        ],
    )


async def inspect_versions(
    owner: str,
    repo: str,
    ref: str = "HEAD",
    manifest_path: str = "pyproject.toml",
    lock_path: str = "uv.lock",
    package_name: str = "pydantic",
    target_version: str | None = None,
    max_items: int = 30,
    start_index: int = 0,
) -> Result[VersionContext]:
    if invalid := snapshots._validate(owner, repo, ref):
        return Result(error=invalid.error)
    if any(
        not _safe_path(path) or PurePosixPath(path).name != filename
        for path, filename in (
            (manifest_path, "pyproject.toml"),
            (lock_path, "uv.lock"),
        )
    ):
        return error(
            "INVALID_PATH", "Choose portable pyproject.toml and uv.lock paths."
        )
    try:
        package_name = normalize_name(package_name)
    except ValueError:
        return error("INVALID_PACKAGE", "Use a distribution name up to 200 characters.")
    if target_version is not None and (
        not isinstance(target_version, str)
        or not target_version.strip()
        or len(target_version) > 100
        or any(ord(c) < 32 or ord(c) == 127 for c in target_version)
    ):
        return error(
            "INVALID_TARGET",
            "Provide an unverified target label of 1..100 characters without controls.",
        )
    if (
        type(max_items) is not int
        or not 1 <= max_items <= 30
        or type(start_index) is not int
        or not 0 <= start_index <= 20_000
    ):
        return error(
            "INVALID_LIMIT", "max_items must be 1..30; start_index must be 0..20000."
        )
    if not graph._SLOT.acquire(blocking=False):
        return error(
            "VERSION_BUSY", "Another analysis is running; retry after it finishes."
        )
    try:
        with tempfile.TemporaryDirectory(prefix="github-mcp-versions-") as name:
            directory = Path(name).resolve()
            request = dict(
                owner=owner,
                repo=repo,
                ref=ref,
                manifest_path=manifest_path,
                lock_path=lock_path,
                package_name=package_name,
                target_version=target_version,
                max_items=max_items,
                start_index=start_index,
            )
            (directory / "input.json").write_text(json.dumps(request), encoding="utf-8")
            if await graph._run_job(directory, worker="github_mcp.version_worker") != 0:
                return error(
                    "VERSION_WORKER_FAILED",
                    "Version worker failed or exceeded its memory budget.",
                )
            with (directory / "result.json").open("rb") as stream:
                payload = stream.read(graph.MAX_OUTPUT + 1)
            if len(payload) > graph.MAX_OUTPUT:
                return error(
                    "VERSION_OUTPUT_LIMIT", "Version context exceeds its output budget."
                )
            return Result[VersionContext].model_validate_json(payload)
    except TimeoutError:
        return error(
            "VERSION_TIMEOUT", "Version analysis exceeded its 45-second deadline."
        )
    except (OSError, ValueError):
        return error(
            "VERSION_WORKER_FAILED",
            "Version analysis could not produce a valid result.",
        )
    finally:
        graph._SLOT.release()
