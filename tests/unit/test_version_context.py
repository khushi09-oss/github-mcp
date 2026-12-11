import asyncio
import base64
import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from github_mcp import graph, snapshots, version_context, version_worker

SHA = "a" * 40
MANIFEST = '[project]\ndependencies=["pydantic>=1", "other>=2"]\n'
LOCK = """version=1
revision=3
requires-python=">=3.12"
resolution-markers=["sys_platform == 'win32'"]
[[package]]
name="pydantic"
version="1.10.0"
source={registry="https://private.invalid/secret"}
resolution-markers=["python_version < '3.13'"]
[[package]]
name="pydantic"
version="2.0.0"
source={git="https://private.invalid/secret"}
[[package]]
name="other"
source={editable="."}
"""


def file_data(path, text):
    raw = text.encode()
    return dict(
        type="file",
        path=path,
        encoding="base64",
        size=len(raw),
        sha=hashlib.sha1(b"blob %d\0" % len(raw) + raw).hexdigest(),
        content=base64.b64encode(raw).decode(),
    )


@pytest.fixture
def worker(monkeypatch):
    monkeypatch.setattr(version_worker, "limit_memory", lambda: None)
    monkeypatch.setattr(version_worker.sys, "addaudithook", Mock())

    async def run(directory, **kwargs):
        assert kwargs["worker"] == "github_mcp.version_worker"
        (directory / "result.json").write_text(
            version_worker.execute(directory).model_dump_json(), encoding="utf-8"
        )
        return 0

    monkeypatch.setattr(graph, "_run_job", run)


def test_versions_keep_markers_sources_and_pinned_continuations(worker, monkeypatch):
    api = Mock(
        side_effect=[
            dict(sha=SHA),
            file_data("pyproject.toml", MANIFEST),
            file_data("uv.lock", LOCK),
            file_data("pyproject.toml", MANIFEST),
            file_data("uv.lock", LOCK),
        ]
    )
    monkeypatch.setattr(snapshots, "gh", api)
    first = asyncio.run(
        version_context.inspect_versions(
            "a", "b", package_name="Pydantic", target_version="2.9.0", max_items=1
        )
    ).data
    assert first.package_name == "pydantic" and first.target_version == "2.9.0"
    assert first.installed_version is None and first.lock_status == "ambiguous"
    assert first.locked.total_matches == 2 and first.locked.omitted_items == 1
    assert first.locked.packages[0].version == "1.10.0"
    assert first.locked.packages[0].source_kind == "registry"
    assert first.locked.packages[0].resolution_markers == ["python_version < '3.13'"]
    assert first.locked.requires_python == ">=3.12" and first.locked.revision == 3
    assert first.declarations.dependencies[0].requirement == "pydantic>=1"
    assert first.declarations.commit_sha == first.commit_sha == SHA
    assert first.lockfile.source_url.endswith(f"/{SHA}/uv.lock#L1-L16")
    assert "private.invalid" not in first.model_dump_json()
    second = asyncio.run(
        version_context.inspect_versions(**first.continuation.model_dump())
    ).data
    assert second.locked.packages[0].version == "2.0.0"
    assert second.locked.packages[0].source_kind == "git"
    assert second.continuation is None
    assert api.call_count == 5
    assert all(c.kwargs["params"] == {"ref": SHA} for c in api.call_args_list[1:])


@pytest.mark.parametrize(
    "code,status", [("NOT_FOUND", "lock_missing"), ("AUTH_ERROR", None)]
)
def test_only_missing_lock_becomes_unknown_data(worker, monkeypatch, code, status):
    monkeypatch.setattr(
        snapshots,
        "gh",
        Mock(
            side_effect=[
                file_data("pyproject.toml", MANIFEST),
                dict(error="Redacted", error_code=code),
            ]
        ),
    )
    result = asyncio.run(version_context.inspect_versions("a", "b", ref=SHA))
    if status:
        assert result.data.lock_status == status and result.data.locked is None
        assert result.data.lockfile is None and result.data.installed_version is None
    else:
        assert result.error.code == code


def test_large_complete_lockfile_and_actual_checkout_are_parsed_as_data(
    worker, monkeypatch
):
    text = (
        "version=1\n"
        + "# context\n" * 300
        + "# "
        + "x" * 13000
        + '\n[[package]]\nname="pydantic"\nversion="2.0"\n'
    )
    api = Mock(
        side_effect=[file_data("pyproject.toml", MANIFEST), file_data("uv.lock", text)]
    )
    monkeypatch.setattr(snapshots, "gh", api)
    result = asyncio.run(version_context.inspect_versions("a", "b", ref=SHA)).data
    assert result.lock_status == "found" and result.locked.packages[0].version == "2.0"
    assert result.lockfile.end_line > 300 and api.call_count == 2
    actual = Path(__file__).resolve().parents[2] / "uv.lock"
    parsed = version_context.parse_lock(
        actual.read_text(encoding="utf-8"), "pydantic", 30, 0
    )
    assert parsed.total_matches >= 1 and parsed.packages[0].version


@pytest.mark.parametrize(
    "text",
    [
        "not toml",
        'version=1\npackage="bad"',
        'version=1\n[[package]]\nversion="1"',
        'version=1\n[[package]]\nname="pydantic"\nversion=2',
        'version=1\n[[package]]\nname="pydantic"\nsource=[]',
        'version=1\nresolution-markers="bad"',
        "version=1\nrevision=true",
    ],
)
def test_invalid_lockfiles_return_redacted_errors(worker, monkeypatch, text):
    monkeypatch.setattr(
        snapshots,
        "gh",
        Mock(
            side_effect=[
                file_data("pyproject.toml", MANIFEST),
                file_data("uv.lock", text),
            ]
        ),
    )
    result = asyncio.run(version_context.inspect_versions("a", "b", ref=SHA))
    assert (
        result.error.code == "INVALID_LOCKFILE" and text not in result.model_dump_json()
    )


@pytest.mark.parametrize("version", ["2", "true", '"1"'])
def test_unsupported_lock_formats_are_explicit(worker, monkeypatch, version):
    monkeypatch.setattr(
        snapshots,
        "gh",
        Mock(
            side_effect=[
                file_data("pyproject.toml", MANIFEST),
                file_data("uv.lock", "version=" + version),
            ]
        ),
    )
    assert (
        asyncio.run(version_context.inspect_versions("a", "b", ref=SHA)).error.code
        == "UNSUPPORTED_LOCKFILE"
    )


def test_empty_unversioned_duplicate_and_normalized_records():
    assert version_context.parse_lock("version=1", "pydantic", 30, 0).total_matches == 0
    text = 'version=1\n[[package]]\nname="My_Package"\nsource={virtual="."}\n'
    record = version_context.parse_lock(text, "my-package", 30, 0).packages[0]
    assert record.version is None and record.source_kind == "unknown"
    assert (
        version_context.parse_lock(
            LOCK + '\n[[package]]\nname="pydantic"\n', "pydantic", 30, 0
        ).total_matches
        == 3
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(lock_path="../uv.lock"),
        dict(lock_path="poetry.lock"),
        dict(manifest_path="setup.py"),
        dict(package_name="a/b"),
        dict(package_name="x\n"),
        dict(target_version=""),
        dict(target_version="a\n"),
        dict(max_items=True),
        dict(max_items=31),
        dict(start_index=-1),
        dict(start_index=20001),
    ],
)
def test_invalid_inputs_never_acquire(kwargs, monkeypatch):
    spawn = Mock()
    monkeypatch.setattr(graph, "_run_job", spawn)
    assert asyncio.run(version_context.inspect_versions("a", "b", **kwargs)).error
    spawn.assert_not_called()


@pytest.mark.parametrize("failure", ["timeout", "exit", "json", "size", "cancel"])
def test_job_failures_cleanup_and_release_shared_gate(monkeypatch, failure):
    jobs = []

    async def run(directory, **kwargs):
        jobs.append(directory)
        if failure == "timeout":
            raise TimeoutError
        if failure == "cancel":
            raise asyncio.CancelledError
        (directory / "result.json").write_bytes(
            b"x" * (graph.MAX_OUTPUT + 1) if failure == "size" else b"invalid"
        )
        return 1 if failure == "exit" else 0

    monkeypatch.setattr(graph, "_run_job", run)
    if failure == "cancel":
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(version_context.inspect_versions("a", "b"))
    else:
        assert asyncio.run(version_context.inspect_versions("a", "b")).error
    assert all(not p.exists() for p in jobs)
    assert graph._SLOT.acquire(blocking=False)
    graph._SLOT.release()


def test_busy_gate_and_memory_failure_are_closed(monkeypatch, tmp_path):
    graph._SLOT.acquire()
    try:
        assert (
            asyncio.run(version_context.inspect_versions("a", "b")).error.code
            == "VERSION_BUSY"
        )
    finally:
        graph._SLOT.release()
    monkeypatch.setattr(
        version_worker, "limit_memory", Mock(side_effect=OSError("private/path"))
    )
    assert version_worker.execute(tmp_path).error.code == "VERSION_RESOURCE_LIMIT"


def test_worker_removes_token_before_parse_and_enforces_record_budget(
    worker, monkeypatch, tmp_path
):
    request = dict(
        owner="a",
        repo="b",
        ref=SHA,
        manifest_path="pyproject.toml",
        lock_path="uv.lock",
        package_name="pydantic",
        target_version=None,
        max_items=30,
        start_index=0,
    )
    (tmp_path / "input.json").write_text(json.dumps(request))
    monkeypatch.setattr(
        snapshots,
        "gh",
        Mock(
            side_effect=[
                file_data("pyproject.toml", MANIFEST),
                file_data("uv.lock", LOCK),
            ]
        ),
    )
    monkeypatch.setenv("GITHUB_TOKEN", "synthetic-token")
    original = version_context.parse_lock

    def parse(*args):
        import os

        assert "GITHUB_TOKEN" not in os.environ
        return original(*args)

    monkeypatch.setattr(version_context, "parse_lock", parse)
    assert version_worker.execute(tmp_path).data
    version_worker.sys.addaudithook.assert_called_once_with(version_worker.offline)
    with pytest.raises(version_context.LockLimit):
        original("version=1\n" + '[[package]]\nname="a"\n' * 20001, "pydantic", 30, 0)


def test_worker_serialization_enforces_output_limit(worker, monkeypatch, tmp_path):
    request = dict(
        owner="a",
        repo="b",
        ref=SHA,
        manifest_path="pyproject.toml",
        lock_path="uv.lock",
        package_name="pydantic",
        target_version=None,
        max_items=30,
        start_index=0,
    )
    (tmp_path / "input.json").write_text(json.dumps(request))
    monkeypatch.setattr(
        snapshots,
        "gh",
        Mock(
            side_effect=[
                file_data("pyproject.toml", MANIFEST),
                file_data("uv.lock", LOCK),
            ]
        ),
    )
    result = version_worker.execute(tmp_path)
    result.data.limitations = ["x" * graph.MAX_OUTPUT]
    monkeypatch.setattr(version_worker, "execute", lambda directory: result)
    monkeypatch.setattr(version_worker.sys, "argv", ["worker", str(tmp_path)])
    version_worker.main()
    assert (
        json.loads((tmp_path / "result.json").read_bytes())["error"]["code"]
        == "VERSION_OUTPUT_LIMIT"
    )
