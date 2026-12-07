import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from bridge import services
from bridge.db import get_session
from bridge.main import app
from bridge.tutor import Tutor, get_tutor


@pytest.fixture
def client():
    services._notes.clear()
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)

    def session_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_tutor] = offline_tutor  # tests never reach a real model
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def db(client):
    yield from app.dependency_overrides[get_session]()


def refuse(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("no model in tests", request=request)


def offline_tutor() -> Tutor:
    return Tutor(httpx.Client(base_url="http://model.test", transport=httpx.MockTransport(refuse)))
