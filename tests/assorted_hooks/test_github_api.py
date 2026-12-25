r"""Test the GitHub API helpers without network requests."""

import httpx2
import pytest

from assorted_hooks.utils import (
    get_github_client,
    get_github_json,
    get_repository_name,
)


@pytest.mark.parametrize(
    ("url", "name"),
    [
        ("https://github.com/owner/repo", "owner/repo"),
        ("https://github.com/owner/repo/", "owner/repo"),
        ("https://github.com/owner/repo.git", "owner/repo"),
        ("https://github.com/owner/foo.nvim", "owner/foo.nvim"),
        ("https://github.com/owner/foo.nvim.git", "owner/foo.nvim"),
        ("https://github.com/owner/foo.github.io", "owner/foo.github.io"),
    ],
)
def test_get_repository_name(url: str, name: str) -> None:
    assert get_repository_name(url) == name


@pytest.mark.parametrize(
    ("token", "env", "expected"),
    [
        (None, None, None),
        (None, "", None),
        (None, "env", "Bearer env"),
        ("arg", "env", "Bearer arg"),
    ],
)
def test_client_authentication(
    monkeypatch: pytest.MonkeyPatch,
    token: str | None,
    env: str | None,
    expected: str | None,
) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    if env is not None:
        monkeypatch.setenv("GITHUB_TOKEN", env)
    with get_github_client(token) as client:
        assert client.headers.get("Authorization") == expected


def get_json(response: httpx2.Response, /) -> dict:
    transport = httpx2.MockTransport(lambda _: response)
    with httpx2.Client(
        base_url="https://api.github.com", transport=transport
    ) as client:
        return get_github_json(client, "/repos/owner/repo")


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(429),
        httpx2.Response(403, headers={"x-ratelimit-remaining": "0"}),
        httpx2.Response(403, json={"message": "You exceeded a secondary rate limit."}),
    ],
)
def test_rate_limit(
    capsys: pytest.CaptureFixture[str], response: httpx2.Response
) -> None:
    with pytest.raises(SystemExit):
        get_json(response)
    assert "rate limit exceeded" in capsys.readouterr().out


def test_errors() -> None:
    with pytest.raises(RuntimeError, match="Invalid GitHub authentication token"):
        get_json(httpx2.Response(401))
    for status in (403, 404):
        with pytest.raises(httpx2.HTTPStatusError):
            get_json(httpx2.Response(status, json={"message": "Error"}))
