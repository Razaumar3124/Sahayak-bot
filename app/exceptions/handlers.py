"""Turns errors into `{"error": {"code", "message"}}` responses."""

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from app.exceptions.errors import AppError, DatabaseUnavailableError
from app.logger import log_exception


def _response(status: int, code: str, message: str, headers=None) -> JSONResponse:
    return JSONResponse({'error': {'code': code, 'message': message}}, status, headers)


async def _app_error(_: Request, exc: AppError):
    return _response(exc.status, exc.code, exc.message)


async def _database_error(request: Request, exc: Exception):
    log_exception('Database error', exc)
    return await _app_error(request, DatabaseUnavailableError())


async def _invalid_request(_: Request, exc: RequestValidationError):
    # Names the field and problem only; the rejected value is not repeated.
    problems = '; '.join(f'{".".join(map(str, error["loc"][1:]))}: {error["msg"]}' for error in exc.errors())
    return _response(422, 'invalid_request', problems)


async def _http_error(_: Request, exc: HTTPException):
    return _response(exc.status_code, 'http_error', str(exc.detail), exc.headers)


def register_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error)
    for error in (SQLAlchemyError, psycopg.Error, PoolTimeout):
        app.add_exception_handler(error, _database_error)
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(HTTPException, _http_error)
