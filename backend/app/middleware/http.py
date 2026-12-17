from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from app.core.logging import event

MAX_REQUEST_BYTES = 4096


class SafeHTTPMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def safe_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["X-Content-Type-Options"] = "nosniff"
            await send(message)

        try:
            if scope["method"] in {"POST", "PUT", "PATCH"}:
                headers = Headers(scope=scope)
                length = headers.get("content-length")
                if length is not None and (not length.isascii() or not length.isdecimal() or len(length) > 10):
                    await JSONResponse({"detail": "Invalid request."}, 400)(scope, receive, safe_send)
                    return
                if length is not None and int(length) > MAX_REQUEST_BYTES:
                    await JSONResponse({"detail": "Request is too large."}, 413)(scope, receive, safe_send)
                    return
                body = bytearray()
                while True:
                    frame = await receive()
                    if frame["type"] == "http.disconnect":
                        return
                    if len(body) + len(frame["body"]) > MAX_REQUEST_BYTES:
                        await JSONResponse({"detail": "Request is too large."}, 413)(scope, receive, safe_send)
                        return
                    body.extend(frame["body"])
                    if not frame.get("more_body"):
                        break
                original_receive = receive
                replayed = False

                async def replay():
                    nonlocal replayed
                    if replayed:
                        return await original_receive()
                    replayed = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}

                receive = replay
            await self.app(scope, receive, safe_send)
        except Exception:
            import logging
            logging.exception("REQUEST FAILED")
            event("request_failed", warning=True)

            if not started:
                await JSONResponse({"detail": "The request could not be completed."}, 500)(
                    scope, receive, safe_send
                )
            else:
                raise RuntimeError("Response interrupted.") from None
