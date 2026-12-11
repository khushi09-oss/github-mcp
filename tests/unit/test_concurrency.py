"""A slow GitHub request must not stop the server from handling anything else."""

import asyncio
import threading
from unittest.mock import patch

from github_mcp import server


def test_slow_github_call_does_not_freeze_the_server():
    released = threading.Event()

    def slow_gh(*args, **kwargs):
        # Only the event loop sets this, so it times out if the call blocks the loop.
        return {"error": "released" if released.wait(timeout=2) else "frozen"}

    async def run():
        arguments = {"owner": "a", "repo": "b"}
        call = asyncio.create_task(server.mcp.call_tool("get_repo", arguments))
        await asyncio.sleep(0.05)
        released.set()
        return await call

    with patch.object(server, "gh", slow_gh):
        assert "released" in str(asyncio.run(run()))


def test_no_registered_tool_runs_on_the_event_loop_synchronously():
    blocking = [t.name for t in server.mcp._tool_manager.list_tools() if not t.is_async]
    assert blocking == []
