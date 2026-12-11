"""Exercise the actual version worker with synthetic, mocked GitHub transport."""

import json
import os
import subprocess
import sys

from github_mcp.models import Result
from github_mcp.version_context import VersionContext


def test_real_version_worker_limits_network_and_never_runs_source(tmp_path):
    request = dict(
        owner="a",
        repo="b",
        ref="a" * 40,
        manifest_path="pyproject.toml",
        lock_path="uv.lock",
        package_name="pydantic",
        target_version="2",
        max_items=30,
        start_index=0,
    )
    (tmp_path / "input.json").write_text(json.dumps(request), encoding="utf-8")
    # This bootstrap is our test code; fixture text is only parsed by tomllib.
    bootstrap = """
import base64, hashlib, os, socket, subprocess, sys
from github_mcp import version_worker, version_context
def gh(path, **kwargs):
    name = path.rsplit('/', 1)[-1]
    assert kwargs['params']['ref'] == 'a' * 40
    if name == 'pyproject.toml':
        text = '[project]\\ndependencies=["pydantic<2"]\\n'
    else:
        assert name == 'uv.lock'
        text = 'version=1\\n' + '# data\\n' * 300 + '# ' + 'x' * 13000 + '\\n[[package]]\\nname="pydantic"\\nversion="1.10"\\nsource={registry="https://never-fetch.invalid/secret"}\\n# import os; raise RuntimeError("never execute")\\n'
    raw = text.encode()
    return dict(type='file', path=name, encoding='base64', size=len(raw), sha=hashlib.sha1(b'blob %d\\0' % len(raw) + raw).hexdigest(), content=base64.b64encode(raw).decode())
version_worker.snapshots.gh = gh
original = version_context.parse_lock
def parse(*args):
    assert 'GITHUB_TOKEN' not in os.environ
    for action in (socket.socket, lambda: subprocess.Popen([sys.executable, '-c', 'raise RuntimeError("never launch")'])):
        try:
            action()
        except PermissionError:
            pass
        else:
            raise AssertionError('Offline guard did not enforce')
    return original(*args)
version_context.parse_lock = parse
version_worker.main()
"""
    env = {
        k: v
        for k, v in os.environ.items()
        if k in {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP"}
    }
    env["GITHUB_TOKEN"] = "synthetic-token"
    process = subprocess.run(
        [sys.executable, "-I", "-c", bootstrap, str(tmp_path)],
        env=env,
        capture_output=True,
        timeout=45,
        check=False,
    )
    assert process.returncode == 0 and process.stdout == b"" and process.stderr == b""
    result = Result[VersionContext].model_validate_json(
        (tmp_path / "result.json").read_bytes()
    )
    assert result.error is None
    assert result.data.locked.packages[0].version == "1.10"
    assert result.data.lockfile.end_line > 300 and result.data.installed_version is None
    assert "never-fetch.invalid" not in result.model_dump_json()
