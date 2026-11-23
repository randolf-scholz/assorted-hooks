r"""Test GitHub issue checks without network requests."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from assorted_hooks.check_github_issues import check_file


@pytest.mark.parametrize("state", ["open", "closed"])
def test_repeated_issues_are_fetched_once_per_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], state: str
) -> None:
    path = tmp_path / "issues.txt"
    url = "https://github.com/owner/repo/issues/123"
    path.write_text(
        f"FIXME: {url}\nFIXME: {url}\nFIXME: {url}#issuecomment-7\n", encoding="utf8"
    )
    git = MagicMock()
    repo = git.get_repo.return_value
    repo.get_issue.return_value.state = state

    expected = 3 if state == "closed" else 0
    assert check_file(path, git=git, ignore_comments=False) == expected
    assert git.get_repo.call_count == 1
    repo.get_issue.assert_called_once_with(number=123)
    assert len(capsys.readouterr().out.splitlines()) == expected

    # A subsequent check must observe a fresh state rather than a persistent cache.
    repo.get_issue.return_value.state = "closed" if state == "open" else "open"
    assert check_file(path, git=git, ignore_comments=False) == 3 - expected
    assert git.get_repo.call_count == 2
    assert repo.get_issue.call_count == 2
