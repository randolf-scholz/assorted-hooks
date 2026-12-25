r"""Test GitHub issue checks without network requests."""

from pathlib import Path

import httpx2
import pytest

from assorted_hooks.check_github_issues import check_file


@pytest.mark.parametrize("repo", ["repo", "repo.nvim"])
@pytest.mark.parametrize("state", ["open", "closed"])
def test_repeated_issues_are_fetched_once_per_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], state: str, repo: str
) -> None:
    path = tmp_path / "issues.txt"
    url = f"https://github.com/owner/{repo}/issues/123"
    path.write_text(
        f"FIXME: {url}\nFIXME: {url}\nFIXME: {url}#issuecomment-7\n", encoding="utf8"
    )
    current = state
    requests: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request.url.path)
        return httpx2.Response(200, json={"state": current})

    expected = 3 if state == "closed" else 0
    with httpx2.Client(
        base_url="https://api.github.com", transport=httpx2.MockTransport(handler)
    ) as client:
        assert check_file(path, client=client, ignore_comments=False) == expected
        assert requests == [f"/repos/owner/{repo}/issues/123"]
        assert len(capsys.readouterr().out.splitlines()) == expected

        # A subsequent check must observe a fresh state rather than a persistent cache.
        current = "closed" if state == "open" else "open"
        assert check_file(path, client=client, ignore_comments=False) == 3 - expected
        assert len(requests) == 2
