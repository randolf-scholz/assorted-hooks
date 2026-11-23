r"""Test PyPI requests without network access."""

import asyncio
from functools import partial
from typing import Any

import httpx2
import pytest

from assorted_hooks.check_requirements_maintained import (
    TIMEOUT,
    get_all_pypi_json,
    get_pypi_json,
)


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (404, "Package 'example' not found."),
        (503, "Failed to get package 'example': status=503"),
    ],
)
def test_get_pypi_json_errors(status: int, message: str) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == "https://pypi.org/pypi/example/json"
        return httpx2.Response(status)

    async def run() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(handler)
        ) as session:
            with pytest.raises(ValueError, match=message):
                await get_pypi_json("example", session=session)

    asyncio.run(run())


@pytest.mark.parametrize(
    "packages", [[], ["example", "other"], ["example", "example", "other"]]
)
@pytest.mark.parametrize("as_iterator", [True, False])
def test_get_all_pypi_json(
    packages: list[str], monkeypatch: pytest.MonkeyPatch, *, as_iterator: bool
) -> None:
    clients: list[httpx2.AsyncClient] = []
    requested: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.extensions["timeout"] == {
            "connect": TIMEOUT,
            "pool": TIMEOUT,
            "read": None,
            "write": None,
        }
        if request.url.path.endswith("/json"):
            return httpx2.Response(302, headers={"Location": "metadata"})
        pkg = request.url.path.split("/")[2]
        requested.append(pkg)
        return httpx2.Response(200, json={"info": {"name": pkg}})

    client_factory = partial(
        httpx2.AsyncClient, transport=httpx2.MockTransport(handler)
    )

    def create_client(**kwargs: Any) -> httpx2.AsyncClient:
        client = client_factory(**kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr(httpx2, "AsyncClient", create_client)
    result = asyncio.run(get_all_pypi_json(iter(packages) if as_iterator else packages))

    assert result == {pkg: {"info": {"name": pkg}} for pkg in packages}
    assert len(clients) == 1
    assert clients[0].is_closed
    assert sorted(requested) == sorted(set(packages))
