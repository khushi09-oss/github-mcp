"""One-shot bounded TOML worker; repository content is data, never executed."""

import contextlib
import json
import os
import sys
from pathlib import Path

from github_mcp import dependencies, snapshots, version_context
from github_mcp.graph import MAX_OUTPUT
from github_mcp.graph_worker import offline
from github_mcp.models import Result
from github_mcp.worker_limits import limit_memory


def execute(directory: Path) -> Result[version_context.VersionContext]:
    try:
        limit_memory()
        request = json.loads((directory / "input.json").read_text(encoding="utf-8"))
        declarations = dependencies.inspect_dependencies(
            request["owner"],
            request["repo"],
            request["ref"],
            request["manifest_path"],
            max_items=100,
        )
        if declarations.error:
            return Result(error=declarations.error)
        assert declarations.data is not None
        lock = snapshots.read_file_text(
            request["owner"],
            request["repo"],
            request["lock_path"],
            declarations.data.commit_sha,
        )
        if lock.error and lock.error.code != "NOT_FOUND":
            return Result(error=lock.error)
        os.environ.pop("GITHUB_TOKEN", None)
        sys.addaudithook(offline)
        return Result(
            data=version_context.build_context(request, declarations.data, lock.data)
        )
    except version_context.UnsupportedLockfile:
        return version_context.error(
            "UNSUPPORTED_LOCKFILE", "Only uv lock format version 1 is supported."
        )
    except version_context.LockLimit:
        return version_context.error(
            "VERSION_RECORD_LIMIT", "Lockfile exceeds 20000 package records."
        )
    except (ValueError, RecursionError):
        return version_context.error(
            "INVALID_LOCKFILE",
            "Invalid TOML or lockfile structure; source details are omitted.",
        )
    except (MemoryError, OSError):
        return version_context.error(
            "VERSION_RESOURCE_LIMIT",
            "Version analysis exceeded process/storage limits.",
        )
    except Exception:
        return version_context.error(
            "VERSION_FAILED", "Version analysis could not verify its source data."
        )


def main():
    directory = Path(sys.argv[1]).resolve()
    with (
        open(os.devnull, "w") as silent,
        contextlib.redirect_stdout(silent),
        contextlib.redirect_stderr(silent),
    ):
        result = execute(directory)
        payload = result.model_dump_json().encode("utf-8")
        if len(payload) > MAX_OUTPUT:
            payload = (
                version_context.error(
                    "VERSION_OUTPUT_LIMIT", "Version context exceeds its output budget."
                )
                .model_dump_json()
                .encode()
            )
        with (directory / "result.json").open("xb") as stream:
            stream.write(payload)


if __name__ == "__main__":
    main()
