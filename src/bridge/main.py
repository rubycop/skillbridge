"""FastAPI app: wires the routers, creates tables on startup, maps input errors to 422."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from bridge import api
from bridge.db import create_tables
from bridge.planner import InvalidInputError


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    create_tables()
    yield


app = FastAPI(title="Bridge", summary="Transfer-aware learning paths", lifespan=lifespan)
app.include_router(api.router)


@app.exception_handler(InvalidInputError)
async def invalid_input(_: Request, exc: InvalidInputError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)
