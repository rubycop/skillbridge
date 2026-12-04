import json
from datetime import date, timedelta

import httpx
import pytest

from bridge.graph import load_graph
from bridge.main import app
from bridge.planner import missed_days
from bridge.tutor import Tutor, get_tutor

PROFILE = {
    "name": "Demo",
    "skills": [{"skill_id": 10, "level": 4, "years": 3}, {"skill_id": 7, "level": 4}],  # Vue, JS
    "goal_kind": "stack",
    "goal_value": "Next.js",
}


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


def test_model_proposal_that_breaks_the_graph_is_refused_by_the_api(client, profile_id):
    broken = {"reply": "Sure, Next.js first.", "order": ["Next.js", "Node.js"]}

    def model(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": json.dumps(broken)}})

    transport = httpx.MockTransport(model)
    app.dependency_overrides[get_tutor] = lambda: Tutor(
        httpx.Client(base_url="http://model.test", transport=transport)
    )
    url = f"/api/profiles/{profile_id}"
    body = client.post(f"{url}/tutor/argue", json={"message": "Next.js first"}).json()
    assert (body["source"], body["proposal"]) == ("model", None)
    assert "Next.js builds on Node.js, so Node.js comes first" in body["rejected"]

    graph = load_graph()
    child_first = [graph.find("Next.js").id, graph.find("Node.js").id]
    assert client.put(f"{url}/order", json={"order": child_first}).status_code == 422


def test_project_read_suggests_and_only_for_project_goals(client, profile_id):
    url = f"/api/profiles/{profile_id}/tutor/project"
    assert client.post(url).status_code == 422  # a stack goal has no description to read

    project = {**PROFILE, "goal_kind": "project", "goal_value": "A Next.js shop with Docker"}
    pid = client.post("/api/profiles", json=project).json()["id"]
    body = client.post(f"/api/profiles/{pid}/tutor/project").json()
    assert (body["source"], body["skills"]) == ("offline", [])  # both named skills are planned
