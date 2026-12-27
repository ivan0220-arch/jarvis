import asyncio

from starlette.responses import JSONResponse


class BodyLimitMiddleware:
    def __init__(
        self,
        app,
        max_body_size: int = 1024 * 1024,
        body_timeout_seconds: float = 30.0,
    ):
        self.app = app
        self.max_body_size = max_body_size
        self.body_timeout_seconds = body_timeout_seconds

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or not scope.get("path", "").startswith("/api/")
        ):
            await self.app(scope, receive, send)
            return

        async def reject(status_code, detail):
            response = JSONResponse(
                {"detail": detail},
                status_code=status_code,
            )
            await response(scope, receive, send)

        for name, value in scope.get("headers", []):
            if name.lower() != b"content-length":
                continue

            if not value.isdigit():
                await reject(400, "Invalid Content-Length")
                return

            try:
                declared_size = int(value)
            except ValueError:
                await reject(400, "Invalid Content-Length")
                return

            if declared_size > self.max_body_size:
                await reject(413, "Request body too large")
                return

        buffer = bytearray()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.body_timeout_seconds

        while True:
            if loop.time() >= deadline:
                await reject(408, "Request body timed out")
                return

            timer = asyncio.timeout_at(deadline)

            try:
                async with timer:
                    message = await receive()
            except TimeoutError:
                if not timer.expired():
                    raise
                await reject(408, "Request body timed out")
                return

            if timer.expired() or loop.time() >= deadline:
                await reject(408, "Request body timed out")
                return

            if message["type"] == "http.disconnect":
                return

            chunk = message.get("body", b"")

            if len(buffer) + len(chunk) > self.max_body_size:
                await reject(413, "Request body too large")
                return

            buffer.extend(chunk)

            if not message.get("more_body", False):
                break

        payload = bytes(buffer)
        buffer.clear()
        delivered = False

        async def replay():
            nonlocal delivered

            if not delivered:
                delivered = True

                return {
                    "type": "http.request",
                    "body": payload,
                    "more_body": False,
                }

            return await receive()

        await self.app(scope, replay, send)
