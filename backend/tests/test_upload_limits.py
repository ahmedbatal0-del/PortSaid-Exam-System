import asyncio

import pytest

from backend.app.upload_limits import UploadBodyLimitMiddleware


async def invoke_middleware(path, chunks, headers=None):
    received = iter(chunks)
    sent = []

    async def receive():
        return next(received)

    async def send(message):
        sent.append(message)

    async def app(scope, receive, send):
        body = await receive()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": body.get("body", b"")})

    middleware = UploadBodyLimitMiddleware(app)
    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": headers or [],
    }
    await middleware(scope, receive, send)
    return sent


@pytest.mark.parametrize(
    "path,limit",
    [
        ("/api/v1/exams/00000000-0000-0000-0000-000000000001/answer-sheets/intake", 11 * 1024 * 1024),
        ("/api/v1/students/import", 6 * 1024 * 1024),
    ],
)
def test_upload_middleware_accepts_body_at_limit(path, limit):
    async def run():
        body = b"x" * limit
        messages = [{"type": "http.request", "body": body, "more_body": False}]
        sent = await invoke_middleware(path, messages)
        assert sent[0]["status"] == 200
        assert len(sent[1]["body"]) == limit

    asyncio.run(run())


def test_upload_middleware_rejects_chunked_body_over_limit():
    async def run():
        path = "/api/v1/exams/00000000-0000-0000-0000-000000000001/answer-sheets/intake"
        messages = [
            {"type": "http.request", "body": b"x" * (6 * 1024 * 1024), "more_body": True},
            {"type": "http.request", "body": b"x" * (5 * 1024 * 1024 + 1), "more_body": False},
        ]
        sent = await invoke_middleware(path, messages)
        assert sent[0]["status"] == 413

    asyncio.run(run())


def test_upload_middleware_rejects_oversized_content_length_without_reading_body():
    async def run():
        path = "/api/v1/students/import"
        sent = await invoke_middleware(
            path,
            [],
            headers=[(b"content-length", str(7 * 1024 * 1024).encode())],
        )
        assert sent[0]["status"] == 413

    asyncio.run(run())
