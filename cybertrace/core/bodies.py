from starlette.requests import Request


class BodyTooLargeError(Exception):
    """More bytes arrived than are allowed."""


async def read_body(request: Request, limit: int) -> bytes:
    """Read a request body, but stop at the limit. The Content-Length header is not trusted."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise BodyTooLargeError
    return bytes(body)
