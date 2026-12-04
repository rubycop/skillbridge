import re

import pytest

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
