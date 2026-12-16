from collections.abc import Mapping

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.responses import Response


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retry_after_sec: int | None = None,
        message_id: str | None = None,
        fields: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(message or code)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retry_after_sec = retry_after_sec
        self.message_id = message_id
        self.fields = dict(fields or {})


def error_body(error: ApiError) -> dict[str, object]:
    body: dict[str, object] = {"code": error.code}
    if error.message:
        body["message"] = error.message
    if error.retry_after_sec is not None:
        body["retry_after_sec"] = error.retry_after_sec
    if error.message_id is not None:
        body["message_id"] = error.message_id
    if error.fields:
        body["fields"] = error.fields
    return body


def validation_fields(exc: RequestValidationError) -> dict[str, str]:
    fields: dict[str, str] = {}
    for error in exc.errors():
        location = [
            str(part)
            for part in error.get("loc", ())
            if part not in {"body", "query", "path"}
        ]
        key = ".".join(location) or "body"
        message = error.get("msg")
        fields[key] = message if isinstance(message, str) else "validation_error"
    return fields


async def api_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, ApiError):
        raise exc
    return JSONResponse(status_code=exc.status_code, content=error_body(exc))


async def validation_error_handler(request: Request, exc: Exception) -> Response:
    if isinstance(exc, RequestValidationError) and request.url.path.startswith(
        "/api/v1"
    ):
        return JSONResponse(
            status_code=422,
            content={
                "code": "validation_error",
                "message": "Проверьте поля запроса",
                "fields": validation_fields(exc),
            },
        )
    if not isinstance(exc, RequestValidationError):
        raise exc
    return await request_validation_exception_handler(request, exc)


def install_mobile_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
