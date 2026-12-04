from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from bridge.db import get_session
from bridge.main import app
from bridge.planner import missed_days

PROFILE = {
    "name": "Demo",
    "skills": [{"skill_id": 10, "level": 4, "years": 3}, {"skill_id": 7, "level": 4}],  # Vue, JS
    "goal_kind": "stack",
    "goal_value": "Next.js",
}


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)

    def session_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def profile_id(client) -> int:
    response = client.post("/api/profiles", json=PROFILE)
    assert response.status_code == 201
    return response.json()["id"]


def test_profile_round_trip(client, profile_id):
    body = client.get(f"/api/profiles/{profile_id}").json()
    assert body["goal_value"] == "Next.js"
    assert {s["skill_id"] for s in body["skills"]} == {7, 10}


def test_invalid_input_is_422(client):
    assert client.post("/api/profiles", json={**PROFILE, "goal_value": "COBOL"}).status_code == 422
    bad_level = {**PROFILE, "skills": [{"skill_id": 7, "level": 9}]}
    assert client.post("/api/profiles", json=bad_level).status_code == 422
    unknown_skill = {**PROFILE, "skills": [{"skill_id": 999999, "level": 3}]}
    assert client.post("/api/profiles", json=unknown_skill).status_code == 422
    assert client.get("/api/profiles/12345").status_code == 404


def test_plan_gap_and_next_lesson(client, profile_id):
    plan = client.get(f"/api/profiles/{profile_id}/plan").json()
    transfers = {item["name"]: item["transfer"] for item in plan["gap"]}
    assert transfers == {"JavaScript": "skip", "Node.js": "full", "Next.js": "full"}
    assert plan["progress"]["next"]["skill_name"] == "Node.js"
    assert plan["progress"]["percent"] == 0


def test_complete_lesson_moves_to_next_and_survives_path_change(client, profile_id):
    url = f"/api/profiles/{profile_id}"
    first = client.get(f"{url}/plan").json()["progress"]["next"]["key"]

    done = client.post(f"{url}/lessons/{first}/done").json()
    assert done["completed"]["key"] == first
    assert done["plan"]["progress"]["next"]["key"] != first
    assert client.post(f"{url}/lessons/nope:1/done").status_code == 422

    # Add Docker to the gap: progress is kept and the diff says what changed.
    change = client.post(f"{url}/gap", json={"skill_id": 13, "action": "add"}).json()
    assert change["diff"]["added"] == ["Docker"]
    assert first in change["plan"]["done"]

    # Two weeks later the schedule restarts from that day and reports the miss.
    later_day = date.today() + timedelta(days=14)
    later = client.get(f"{url}/plan", params={"today": later_day.isoformat()}).json()
    assert later["missed_days"] == missed_days(date.today(), later_day) >= 9
    assert later["schedule"][0][0] >= later_day.isoformat()


def test_writes_ignore_client_supplied_dates(client, profile_id):
    url = f"/api/profiles/{profile_id}"
    first = client.get(f"{url}/plan").json()["progress"]["next"]["key"]
    client.post(f"{url}/lessons/{first}/done", params={"today": "2020-01-01"})
    assert client.get(f"{url}/plan").json()["missed_days"] == 0


def test_update_profile_reports_diff(client, profile_id):
    change = client.put(
        f"/api/profiles/{profile_id}", json={**PROFILE, "goal_value": "React.js"}
    ).json()
    assert change["diff"]["added"] == ["React.js"]
    assert change["diff"]["removed"] == ["Node.js", "Next.js"]
    assert {g["name"]: g["transfer"] for g in change["plan"]["gap"]}["React.js"] == "short"
