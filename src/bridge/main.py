"""FastAPI app: API and page routers, tables created on startup, input errors as 422."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from html import escape
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from bridge import api, web
from bridge.db import create_tables
from bridge.planner import InvalidInputError


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    create_tables()
    yield


app = FastAPI(title="Bridge", summary="Transfer-aware learning paths", lifespan=lifespan)
app.include_router(api.router)
app.include_router(web.router)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


@app.exception_handler(InvalidInputError)
async def invalid_input(_: Request, exc: InvalidInputError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError) -> Response:
    """JSON for the API; pages get an HTML fragment that htmx can swap in place of raw JSON."""
    if request.url.path.startswith(api.router.prefix):
        return await request_validation_exception_handler(request, exc)
    message = escape("; ".join(error["msg"] for error in exc.errors()))
    return HTMLResponse(
        f'<p class="notice error" role="alert">Invalid input: {message}</p>',
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )
