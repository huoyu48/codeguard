import httpx
import pytest

from app.services.github import GitHubService


@pytest.mark.asyncio
async def test_upsert_updates_existing_managed_comment():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == "/user":
            return httpx.Response(200, json={"login": "codeguard-bot"})
        if request.method == "GET":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 42,
                        "body": GitHubService.MANAGED_COMMENT_MARKER + "\nold",
                        "user": {"login": "codeguard-bot"},
                    }
                ],
            )
        if request.method == "PATCH":
            assert request.url.path.endswith("/issues/comments/42")
            assert GitHubService.MANAGED_COMMENT_MARKER in request.content.decode()
            return httpx.Response(200, json={"id": 42, "body": request.content.decode()})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    service = GitHubService("token")
    service.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = await service.upsert_review_comment("octo", "repo", 7, "new review")
    await service.client.aclose()

    assert result["id"] == 42
    assert [request.method for request in requests] == ["GET", "GET", "PATCH"]


@pytest.mark.asyncio
async def test_upsert_creates_comment_when_marker_does_not_exist():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == "/user":
            return httpx.Response(200, json={"login": "codeguard-bot"})
        if request.method == "GET":
            return httpx.Response(200, json=[])
        if request.method == "POST":
            assert request.url.path.endswith("/issues/7/comments")
            assert GitHubService.MANAGED_COMMENT_MARKER in request.content.decode()
            return httpx.Response(201, json={"id": 99})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    service = GitHubService("token")
    service.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = await service.upsert_review_comment("octo", "repo", 7, "first review")
    await service.client.aclose()

    assert result["id"] == 99
    assert [request.method for request in requests] == ["GET", "GET", "POST"]


@pytest.mark.asyncio
async def test_upsert_does_not_update_user_comment_with_managed_marker():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == "/user":
            return httpx.Response(200, json={"login": "codeguard-bot"})
        if request.method == "GET":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 42,
                        "body": GitHubService.MANAGED_COMMENT_MARKER + "\nuser copy",
                        "user": {"login": "another-user"},
                    }
                ],
            )
        if request.method == "POST":
            return httpx.Response(201, json={"id": 99})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    service = GitHubService("token")
    service.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = await service.upsert_review_comment("octo", "repo", 7, "new review")
    await service.client.aclose()

    assert result["id"] == 99
    assert [request.method for request in requests] == ["GET", "GET", "POST"]
