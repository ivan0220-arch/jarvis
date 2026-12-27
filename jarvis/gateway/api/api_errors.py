import logging

from starlette.responses import JSONResponse


class APIErrorMiddleware:
    def __init__(self, app):
        self.app = app
        self.logger = logging.getLogger("jarvis.api.errors")

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or not scope.get("path", "").startswith("/api/")
        ):
            await self.app(scope, receive, send)
            return

        response_started = False

        async def tracked_send(message):
            nonlocal response_started

            if message["type"] == "http.response.start":
                response_started = True

            await send(message)

        try:
            await self.app(scope, receive, tracked_send)

        except Exception as exc:
            self.logger.error(
                "Unhandled API exception: %s",
                type(exc).__name__,
            )

            if response_started:
                raise

            response = JSONResponse(
                {"detail": "Internal server error"},
                status_code=500,
            )

            await response(scope, receive, send)
