"""When a repository exceeds the file cap, the right files must survive it."""

import base64
import hashlib
import json
import sys
from unittest.mock import Mock

import pytest

from github_mcp import acquisition, graph_worker, import_worker, snapshots
from github_mcp.models import Result, ToolError

COMMIT = "a" * 40
TREE = "b" * 40
RAW = b"import os\n"
BLOB = hashlib.sha1(b"blob %d\0" % len(RAW) + RAW).hexdigest()


def repository(monkeypatch, paths, max_files):
    tree = [
        dict(path=p, type="blob", mode="100644", size=len(RAW), sha=BLOB) for p in paths
    ]

    def gh(path, **kwargs):
        if "/git/blobs/" in path:
            content = base64.b64encode(RAW).decode()
            return dict(sha=BLOB, size=len(RAW), encoding="base64", content=content)
        if "/git/trees/" in path:
            return {"sha": TREE, "tree": tree, "truncated": False}
        return {"sha": COMMIT, "tree": {"sha": TREE}}

    monkeypatch.setattr(snapshots, "gh", gh)
    monkeypatch.setattr(acquisition, "gh", gh)
    monkeypatch.setattr(acquisition, "MAX_FILES", max_files)


def test_requested_file_is_acquired_even_past_the_file_cap(monkeypatch):
    repository(monkeypatch, ["a.py", "b.py", "z/target.py"], max_files=1)
    with acquisition.acquire_snapshot("a", "b", focus_path="z/target.py") as snapshot:
        assert snapshot.files == ("z/target.py",)
        assert snapshot.omitted == {"file_count_limit": 2}


def test_main_code_is_acquired_before_docs_examples_and_tests(monkeypatch):
    paths = ["Docs/a.py", "examples/b.py", "src/app.py", "tests/c.py", "z.py"]
    repository(monkeypatch, paths, max_files=2)
    with acquisition.acquire_snapshot("a", "b") as snapshot:
        assert snapshot.files == ("src/app.py", "z.py")


def test_acquired_files_are_still_listed_in_path_order(monkeypatch):
    repository(monkeypatch, ["docs/a.py", "src/b.py"], max_files=2)
    with acquisition.acquire_snapshot("a", "b") as snapshot:
        assert snapshot.files == ("docs/a.py", "src/b.py")


@pytest.mark.parametrize("worker", [import_worker, graph_worker])
def test_workers_ask_for_the_focus_file(monkeypatch, tmp_path, worker):
    repository(monkeypatch, ["a.py", "z/target.py"], max_files=1)
    monkeypatch.setattr(worker, "limit_memory", lambda: None)
    monkeypatch.setattr(sys, "addaudithook", Mock())
    monkeypatch.setenv("GRAPHIFY_OUT", "graphify-out")
    monkeypatch.setattr(
        graph_worker.importlib.metadata, "version", lambda name: "0.9.100"
    )
    reached = Result(
        error=ToolError(code="REACHED", message="Got past the focus check")
    )
    monkeypatch.setattr(graph_worker, "extract_snapshot", lambda *args: reached)
    request = dict(
        owner="a",
        repo="b",
        ref="HEAD",
        focus_path="z/target.py",
        module_prefix="",
        max_items=50,
        start_index=0,
        max_nodes=30,
        max_edges=60,
    )
    (tmp_path / "input.json").write_text(json.dumps(request), encoding="utf-8")
    result = worker.execute(tmp_path)
    assert result.error is None or result.error.code == "REACHED"
