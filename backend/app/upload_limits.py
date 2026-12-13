"""Bound request bodies for multipart upload endpoints.

The reverse proxy must also enforce body limits and concurrency limits. This
middleware is an application-level backstop, including when Content-Length is
missing or untrusted.
"""
from __future__ import annotations

import json
from typing import Any, Awaitable, Callable

ASGIReceive = Callable[[], Awaitable[dict[str, Any]]]
ASGISend = Callable[[dict[str, Any]], Awaitable[None]]

UPLOAD_LIMITS = {
    "/api/v1/students/import": 6 * 1024 * 1024,
}
ANSWER_SHEET_SUFFIX = "/answer-sheets/intake"
ANSWER_SHEET_REQUEST_LIMIT = 11 * 1024 * 1024


class UploadBodyLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive: ASGIReceive, send: ASGISend):
        if scope["type"] != "http" or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        limit = UPLOAD_LIMITS.get(path)
        if path.endswith(ANSWER_SHEET_SUFFIX):
            limit = ANSWER_SHEET_REQUEST_LIMIT
        if limit is None:
            await self.app(scope, receive, send)
            return

        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        raw_length = headers.get(b"content-length")
        if raw_length:
            try:
                declared_length = int(raw_length)
            except ValueError:
                await self._reject(send, 400, "Invalid Content-Length")
                return
            if declared_length < 0 or declared_length > limit:
                await self._reject(send, 413, "Upload request exceeds the configured size limit")
                return

        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                continue
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > limit:
                await self._reject(send, 413, "Upload request exceeds the configured size limit")
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break

        body = b"".join(chunks)
        delivered = False

        async def replay_receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)

    @staticmethod
    async def _reject(send: ASGISend, status: int, detail: str):
        body = json.dumps({"detail": detail}).encode("utf-8")
        await send({
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        })
        await send({"type": "http.response.body", "body": body})
