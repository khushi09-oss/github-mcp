"""Check that packaging preserves useful tool behavior without live GitHub calls."""

import base64
import unittest
from unittest.mock import patch

from github_mcp import server


class ToolTests(unittest.TestCase):
    def test_object_tools_reject_list_responses(self):
        cases = (
            (server.get_repo, ("owner", "repo")),
            (server.read_file, ("owner", "repo", "README.md")),
            (server.search_code, ("example",)),
        )
        with patch.object(server, "gh", return_value=[]):
            for function, args in cases:
                with self.subTest(tool=function.__name__):
                    self.assertEqual(function(*args), "Unexpected response from GitHub")

    def test_user_repositories_reject_object_response(self):
        with patch.object(server, "gh", return_value={"unexpected": True}):
            self.assertEqual(
                server.list_user_repos("owner"), "Unexpected response from GitHub"
            )

    def test_all_tools_return_existing_api_errors(self):
        cases = (
            (server.get_repo, ("owner", "repo")),
            (server.list_user_repos, ("owner",)),
            (server.list_repo_contents, ("owner", "repo")),
            (server.read_file, ("owner", "repo", "README.md")),
            (server.search_code, ("example",)),
        )
        with patch.object(server, "gh", return_value={"error": "Not found"}):
            for function, args in cases:
                with self.subTest(tool=function.__name__):
                    self.assertEqual(function(*args), "Not found")

    def test_inputs_that_escape_the_endpoint_never_reach_github(self):
        cases = (
            (server.get_repo, ("..", "user")),
            (server.get_repo, ("owner", "../../user")),
            (server.list_user_repos, ("../user",)),
            (server.list_repo_contents, ("..", "repo")),
            (server.list_repo_contents, ("owner", "repo", "../../../../user/repos")),
            (server.read_file, ("owner/extra", "repo", "README.md")),
            (server.read_file, ("owner", "repo", "../../../../gists")),
        )
        for function, args in cases:
            with self.subTest(tool=function.__name__, args=args):
                with patch.object(server, "gh") as gh:
                    function(*args)
                gh.assert_not_called()

    def test_scoped_search_cannot_be_widened(self):
        cases = (
            dict(query="x", owner="me", repo="public repo:me/private"),
            dict(query="x", owner="me user:other"),
            dict(query="x repo:me/private", owner="me", repo="public"),
            dict(query="x -ORG:other", owner="me"),
            dict(query='x (user:"other")', owner="me"),
        )
        for case in cases:
            with self.subTest(**case):
                with patch.object(server, "gh") as gh:
                    server.search_code(**case)
                gh.assert_not_called()

    def test_search_keeps_ordinary_queries(self):
        cases = (
            (dict(query="user: str", owner="me", repo="r"), "user: str repo:me/r"),
            (dict(query="superuser:x", owner="me"), "superuser:x user:me"),
            (dict(query="x repo:a/b"), "x repo:a/b"),
        )
        for case, sent in cases:
            with self.subTest(**case):
                with patch.object(server, "gh", return_value={"items": []}) as gh:
                    server.search_code(**case)
                self.assertEqual(gh.call_args.kwargs["params"]["q"], sent)

    def test_file_paths_are_percent_encoded(self):
        for function in (server.read_file, server.list_repo_contents):
            with self.subTest(tool=function.__name__):
                with patch.object(server, "gh", return_value={"error": "x"}) as gh:
                    function("owner", "repo", "%2e%2e/a?ref=b#c")
                self.assertEqual(
                    gh.call_args.args[0],
                    "/repos/owner/repo/contents/%252e%252e/a%3Fref%3Db%23c",
                )

    def test_directory_listing_tolerates_surrounding_slashes(self):
        for path, expected in (("", ""), ("/", ""), ("src/", "src")):
            with self.subTest(path=path):
                with patch.object(server, "gh", return_value=[]) as gh:
                    server.list_repo_contents("owner", "repo", path)
                self.assertEqual(
                    gh.call_args.args[0], f"/repos/owner/repo/contents/{expected}"
                )

    def test_read_file_decodes_unicode_and_reports_truncation(self):
        content = "Study buddy: \u2605\n" * 300
        data = {
            "type": "file",
            "content": base64.b64encode(content.encode()).decode(),
            "size": len(content.encode()),
        }
        with patch.object(server, "gh", return_value=data):
            result = server.read_file("owner", "repo", "README.md")
        self.assertEqual(
            result,
            f"File: README.md\n\n{content[:3000]}"
            f"\n\n... (truncated, full file is {data['size']} bytes)",
        )
