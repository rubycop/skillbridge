import json
from datetime import date, timedelta

import httpx
import pytest
from sqlmodel import select

from bridge import services
from bridge.data import load_graph
from bridge.main import app
from bridge.models import Completion, Profile, ProfileSkill, TutorMessage
from bridge.planner import missed_days
from bridge.tutor import Tutor, get_tutor

PROFILE = {
    "name": "Demo",
    "skills": [{"skill_id": 10, "level": 4}, {"skill_id": 7, "level": 4}],  # Vue, JS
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
    assert all(set(skill) == {"skill_id", "level"} for skill in body["skills"])


def test_complete_skill_api_returns_only_new_lessons_and_updates_plan(client, profile_id):
    url = f"/api/profiles/{profile_id}"
    plan = client.get(f"{url}/plan").json()
    first = plan["progress"]["next"]
    skill_id = first["skill_id"]
    client.post(f"{url}/lessons/{first['key']}/done")
    response = client.post(f"{url}/skills/{skill_id}/done", params={"today": "2020-01-01"})
    assert response.status_code == 200
    done = response.json()
    expected = [
        lesson
        for lesson in plan["lessons"]
        if lesson["skill_id"] == skill_id and lesson["key"] != first["key"]
    ]
    assert done["completed"] == expected
    assert set(done["plan"]["done"]) == {first["key"], *(lesson["key"] for lesson in expected)}
    assert skill_id in done["plan"]["progress"]["finished_skills"]
    assert done["plan"]["progress"]["next"]["skill_id"] != skill_id
    assert client.post(f"{url}/skills/{skill_id}/done").status_code == 422
    assert client.post(f"{url}/skills/-1/done").status_code == 422
    assert client.post("/api/profiles/999999/skills/1/done").status_code == 404
    assert client.get(f"{url}/plan").json() == done["plan"]


def test_replace_gap_validates_before_writing_and_returns_one_combined_diff(client, profile_id):
    graph = load_graph()
    node, docker = graph.find("Node.js").id, graph.find("Docker").id
    url = f"/api/profiles/{profile_id}"
    before = client.get(f"{url}/plan").json()
    for source, target in [
        (node, None),
        (node, -1),
        (node, graph.find("Vue.js").id),
        (node, graph.find("Next.js").id),
        (docker, graph.find("SQL").id),
    ]:
        result = client.post(
            f"{url}/gap", json={"skill_id": source, "action": "replace", "replacement_id": target}
        )
        assert result.status_code == 422
        assert client.get(f"{url}/plan").json() == before
    applied = client.post(
        f"{url}/gap", json={"skill_id": node, "action": "replace", "replacement_id": docker}
    )
    assert applied.status_code == 200
    assert applied.json()["diff"]["added"] == ["Docker"]
    assert applied.json()["diff"]["removed"] == ["Node.js"]
    assert client.get(url).json()["added"] == [docker]
    assert client.get(url).json()["removed"] == [node]


def test_legacy_years_are_ignored_on_create_and_update(client):
    response = client.post(
        "/api/profiles",
        json={**PROFILE, "skills": [{"skill_id": 10, "level": 4, "years": 3}]},
    )
    assert response.status_code == 201
    assert response.json()["skills"] == [{"skill_id": 10, "level": 4}]
    url = f"/api/profiles/{response.json()['id']}"
    response = client.put(
        url, json={**PROFILE, "skills": [{"skill_id": 10, "level": 5, "years": 12}]}
    )
    assert response.status_code == 200
    assert client.get(url).json()["skills"] == [{"skill_id": 10, "level": 5}]


def test_api_skill_schemas_have_no_years(client):
    schemas = client.get("/openapi.json").json()["components"]["schemas"]
    for name in ("SkillLevel", "SkillLevelOut"):
        assert set(schemas[name]["properties"]) == {"skill_id", "level"}


def test_delete_profile_returns_204_and_deletes_only_its_rows(client, db, profile_id):
    url = f"/api/profiles/{profile_id}"
    other_id = client.post("/api/profiles", json=PROFILE).json()["id"]
    for current in (url, f"/api/profiles/{other_id}"):
        key = client.get(f"{current}/plan").json()["progress"]["next"]["key"]
        assert client.post(f"{current}/lessons/{key}/done").status_code == 200
        assert (
            client.post(f"{current}/tutor/argue", json={"message": "Docker first"}).status_code
            == 200
        )
    response = client.delete(url)
    assert response.status_code == 204
    assert response.content == b""
    assert db.get(Profile, profile_id) is None
    assert {s.profile_id for s in db.exec(select(ProfileSkill)).all()} == {other_id}
    assert {c.profile_id for c in db.exec(select(Completion)).all()} == {other_id}
    assert {m.profile_id for m in db.exec(select(TutorMessage)).all()} == {other_id}
    assert client.get(url).status_code == 404
    assert client.get(f"{url}/plan").status_code == 404
    assert client.delete(url).status_code == 404
    assert client.get(f"/api/profiles/{other_id}").status_code == 200


@pytest.mark.parametrize("web", [False, True])
def test_delete_clears_all_notes_before_sqlite_reuses_profile_id(client, web):
    data = {**PROFILE, "goal_value": "React.js"}
    other_id = client.post("/api/profiles", json=data).json()["id"]
    profile_id = client.post("/api/profiles", json=data).json()["id"]
    url = f"/api/profiles/{profile_id}"
    calls = 0

    def model(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        answer = {"note": f"Explanation {calls}", "task": "Build a component."}
        return httpx.Response(200, json={"message": {"content": json.dumps(answer)}})

    app.dependency_overrides[get_tutor] = lambda: Tutor(
        httpx.Client(base_url="http://model.test", transport=httpx.MockTransport(model))
    )
    assert client.post(f"/api/profiles/{other_id}/tutor/notes/9").status_code == 200
    assert client.post(f"{url}/gap", json={"skill_id": 13, "action": "add"}).status_code == 200
    old_note = client.post(f"{url}/tutor/notes/9").json()
    assert client.post(f"{url}/tutor/notes/13").status_code == 200
    assert calls == 3
    if web:
        assert (
            client.post(f"/profiles/{profile_id}/delete", follow_redirects=False).status_code == 303
        )
    else:
        assert client.delete(url).status_code == 204
    assert not any(key[0] == profile_id for key in services._notes)
    assert (other_id, 9) in services._notes

    assert client.post("/api/profiles", json=data).json()["id"] == profile_id
    new_note = client.post(f"{url}/tutor/notes/9").json()
    assert new_note["text"] != old_note["text"]
    assert calls == 4
    assert client.post(f"/api/profiles/{other_id}/tutor/notes/9").status_code == 200
    assert calls == 4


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
