"""FastAPI app: API and page routers, tables created on startup, input errors as 422."""

import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from bridge import api, web
from bridge.db import create_tables
from bridge.planner import InvalidInputError
from bridge.tutor import get_tutor


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    create_tables()
    # Load the model in the background: a cold start takes ~50 s, longer than a request timeout.
    # A daemon thread, so a slow load never holds up shutdown.
    threading.Thread(target=get_tutor().warm_up, daemon=True).start()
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
    return web.error_fragment("Invalid input: " + "; ".join(e["msg"] for e in exc.errors()))
