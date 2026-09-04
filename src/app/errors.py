"""OpenAI-format error rendering shared by proxy and admin paths."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class RouterError(Exception):
    """Raised internally; rendered as OpenAI error JSON by the app handler.

    `code` is the machine code (e.g. "model_not_found"); `err_type` defaults to
    "invalid_request_error" below 500, "upstream_error" at/above.
    """

    def __init__(
        self,
        status_code: int,
        message: str,
        code: str | None = None,
        err_type: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.message = message
        self.code = code
        self.err_type = err_type or (
            "invalid_request_error" if status_code < 500 else "upstream_error"
        )
        super().__init__(message)


def openai_error(status_code: int, message: str, err_type: str, code: str | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"message": message, "type": err_type, "code": code}},
    )


async def router_error_handler(request: Request, exc: RouterError) -> JSONResponse:
    return openai_error(exc.status_code, exc.message, exc.err_type, exc.code)


def install_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RouterError, router_error_handler)
