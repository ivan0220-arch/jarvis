import asyncio

from fastapi import HTTPException


class APIOperationTimeout(HTTPException):
    def __init__(self):
        super().__init__(
            status_code=504,
            detail="Operation timed out",
        )


async def await_api_operation(awaitable, timeout: float):
    timer = asyncio.timeout(timeout)

    try:
        async with timer:
            result = await awaitable

    except Exception:
        if timer.expired():
            raise APIOperationTimeout() from None
        raise

    if timer.expired():
        raise APIOperationTimeout()

    return result
