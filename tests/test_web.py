import json
import re

import httpx
import pytest

from bridge.main import app
from bridge.tutor import Tutor, get_tutor

FORM = {
    "name": "Demo",
    "skill": ["Vue.js", "JavaScript", ""],  # the blank row is ignored
    "level": ["4", "4", "3"],
    "years": ["0", "0", "0"],
    "goal_kind": "stack",
    "goal_value": "React.js",
}


@pytest.fixture
def page_url(client) -> str:
    response = client.post("/profiles", data=FORM, follow_redirects=False)
    assert response.status_code == 303
    return response.headers["location"]


def test_home_shows_the_profile_form(client):
    html = client.get("/").text
    assert 'action="/profiles"' in html
    assert '<option value="Vue.js">' in html  # skill names offered from the graph


def test_profile_page_shows_gap_path_and_today(client, page_url):
    html = client.get(page_url).text
    assert "Bridge" in html  # React.js bridged from Vue.js
    assert "Map what you know from Vue.js onto React.js" in html
    assert "Mark as done" in html


def test_unknown_skill_or_goal_rerenders_the_form_with_422(client):
    response = client.post(
        "/profiles", data={**FORM, "skill": ["Vue.jss"], "level": ["4"], "years": ["0"]}
    )
    assert response.status_code == 422
    assert "Unknown skills: Vue.jss" in response.text
    assert 'value="Vue.jss"' in response.text  # what the user typed is kept
    response = client.post("/profiles", data={**FORM, "goal_value": "COBOL"})
    assert response.status_code == 422
    assert "unknown skill: &#39;COBOL&#39;" in response.text


def test_done_gap_and_edit_swap_the_plan_region(client, page_url):
    key = re.search(r'/lessons/([^/"]+)/done', client.get(page_url).text)[1]

    done = client.post(f"{page_url}/lessons/{key}/done").text
    assert "Done: React.js, session 1 of 2." in done
    assert "<html" not in done  # a fragment, not a page

    added = client.post(f"{page_url}/gap", data={"skill": "Docker", "action": "add"}).text
    assert "Added: Docker." in added
    assert "All finished sessions still count." in added

    edited = client.post(f"{page_url}/edit", data={**FORM, "goal_value": "Angular"}).text
    assert "Removed: React.js." in edited

    bad = client.post(f"{page_url}/edit", data={**FORM, "goal_kind": "role", "goal_value": "x"})
    assert bad.status_code == 422
    assert "unknown role" in bad.text


def test_preview_date_shows_missed_days(client, page_url):
    key = re.search(r'/lessons/([^/"]+)/done', client.get(page_url).text)[1]
    client.post(f"{page_url}/lessons/{key}/done")
    later = client.get(f"{page_url}/plan", params={"today": "2027-01-15"}).text
    assert "study days since your last session" in later


def test_mismatched_rows_and_bad_query_get_html_errors(client, page_url):
    response = client.post("/profiles", data={**FORM, "level": ["4"]})
    assert response.status_code == 422
    assert response.text.startswith('<p class="notice error"')
    assert "every skill row needs" in response.text
    bad_date = client.get(f"{page_url}/plan", params={"today": ""})
    assert bad_date.status_code == 422
    assert "Invalid input" in bad_date.text
    assert client.get("/api/profiles/1/plan", params={"today": ""}).json()["detail"]


def test_web_edit_keeps_years_set_through_the_api(client, page_url):
    profile_id = page_url.rsplit("/", 1)[1]
    api_profile = client.get(f"/api/profiles/{profile_id}").json()
    client.put(
        f"/api/profiles/{profile_id}",
        json={**api_profile, "skills": [{"skill_id": 10, "level": 4, "years": 3}]},
    )
    page = client.get(page_url).text
    assert 'name="years" value="3.0"' in page


def test_argue_offline_then_apply_and_reset_the_order(client, page_url):
    data = {"skill": "Docker", "action": "add"}
    client.post(f"{page_url}/gap", data=data)

    note = client.post(f"{page_url}/tutor/notes/{13}").text  # Docker
    assert "Tutor offline" in note
    assert "not reachable" in note

    empty = client.post(f"{page_url}/tutor/argue", data={"message": ""})
    assert empty.status_code == 422
    assert empty.text.startswith('<p class="notice error"')

    reply = client.post(f"{page_url}/tutor/argue", data={"message": "Docker first please"}).text
    assert "Tutor offline" in reply
    order = re.findall(r'name="order" value="(\d+)"', reply)
    assert order[0] == "13"

    applied = client.post(f"{page_url}/order", data={"order": order}).text
    assert "New order applied." in applied
    assert re.search(r"Docker.*Map what you know", applied, re.S)  # Docker before React.js

    bad = client.post(f"{page_url}/order", data={"order": order[:1]})  # React.js left out
    assert bad.status_code == 422
    assert "exactly the skills of the current path" in bad.text

    reset = client.post(f"{page_url}/order").text
    assert "Back to the skill graph" in reset


def test_model_text_is_escaped_in_the_tutor_fragments(client, page_url):
    script = "<script>alert(1)</script>"
    content = {"note": script, "task": script, "reply": script, "order": [script]}

    def model(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": json.dumps(content)}})

    transport = httpx.MockTransport(model)
    app.dependency_overrides[get_tutor] = lambda: Tutor(
        httpx.Client(base_url="http://model.test", transport=transport)
    )
    note = client.post(f"{page_url}/tutor/notes/{13}")  # Docker is not on the path
    assert script not in note.text
    react = re.search(r"/tutor/notes/(\d+)", client.get(page_url).text).group(1)
    for html in (
        client.post(f"{page_url}/tutor/notes/{react}").text,
        client.post(f"{page_url}/tutor/argue", data={"message": "React.js first"}).text,
    ):
        assert "Tutor ·" in html  # the model answered
        assert script not in html
        assert "&lt;script&gt;" in html


def test_project_goal_offers_implied_skills_to_add(client):
    form = {**FORM, "goal_kind": "project", "goal_value": "An online shop in React.js"}
    page_url = client.post("/profiles", data=form, follow_redirects=False).headers["location"]
    assert "Find skills the project implies" in client.get(page_url).text

    answer = {"reply": "A shop stores orders.", "skills": ["PostgreSQL", "React.js"]}

    def model(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": json.dumps(answer)}})

    transport = httpx.MockTransport(model)
    app.dependency_overrides[get_tutor] = lambda: Tutor(
        httpx.Client(base_url="http://model.test", transport=transport)
    )
    html = client.post(f"{page_url}/tutor/project").text
    assert "Add PostgreSQL" in html
    assert "Add React.js" not in html  # already in the plan
    added = client.post(f"{page_url}/gap", data={"skill": "PostgreSQL", "action": "add"}).text
    assert "Added: SQL, PostgreSQL." in added  # with the skill it builds on
