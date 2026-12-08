import json
import re
from datetime import date
from html import escape, unescape
from unittest.mock import patch

import httpx
import pytest
from sqlmodel import select

from bridge import services
from bridge.data import POPULAR_ROLES, load_graph, load_roles
from bridge.main import app
from bridge.models import ChatRole, Completion, Profile, ProfileSkill, TutorMessage
from bridge.planner import move_first, order_problems, path_skills
from bridge.tutor import Tutor, get_tutor

FORM = {
    "name": "Demo",
    "skill": ["Vue.js", "JavaScript", ""],  # the blank row is ignored
    "level": ["4", "4", "3"],
    "goal_kind": "stack",
    "goal_value": "React.js",
}


@pytest.fixture
def page_url(client) -> str:
    response = client.post("/profiles", data=FORM, follow_redirects=False)
    assert response.status_code == 303
    return response.headers["location"]


@pytest.fixture
def multi_skill_url(client, page_url) -> str:
    assert (
        client.post(f"{page_url}/gap", data={"skill": "Docker", "action": "add"}).status_code == 200
    )
    return page_url


def test_home_shows_the_profile_form(client):
    html = client.get("/").text
    assert 'action="/profiles"' in html
    assert '<option value="Vue.js">' in html  # skill names offered from the graph


def test_create_and_edit_share_two_visible_steps_without_javascript(client, page_url):
    for url in ("/", page_url, f"{page_url}/plan"):
        html = client.get(url).text
        panels = re.findall(r'<section data-profile-step="(\d)">(.*?)</section>', html, re.S)
        assert [step for step, _ in panels] == ["0", "1"]
        starting, goal = [fields for _, fields in panels]
        assert "Step 1 of 2: Your starting point" in starting
        assert "Step 2 of 2: Your goal" in goal
        for fields in (starting, goal):
            indicator = re.search(r'<div class="steps"[^>]*>(.*?)</div>', fields, re.S)[1]
            assert indicator.count("<i ") == 2
            assert '<h2 tabindex="-1">' in fields
        assert starting.index('name="name"') < starting.index('name="skill"')
        assert "data-role=" not in starting
        assert "Your direction" not in html
        assert "Where do you want" not in html
        assert 'data-step="2"' not in html
        fields = starting + goal
        error_ids = re.findall(r'aria-describedby="([^"]+)"', fields)
        assert len(error_ids) == len(set(error_ids))
        assert all(f'id="{error_id}" aria-live="polite" hidden' in fields for error_id in error_ids)


@pytest.mark.parametrize("htmx", [False, True])
def test_editor_submits_and_retains_errors_with_and_without_javascript(client, page_url, htmx):
    html = client.get(page_url).text
    assert f'method="post" action="{page_url}/edit"' in html
    headers = {"HX-Request": "true"} if htmx else {}
    response = client.post(f"{page_url}/edit", data={**FORM, "name": "Edited"}, headers=headers)
    assert response.status_code == 200
    assert response.context["profile"].name == "Edited"
    assert ("<!DOCTYPE html>" in response.text) is not htmx
    bad = client.post(
        f"{page_url}/edit",
        data={**FORM, "skill": ["Ruby"], "level": ["3"]},
        headers=headers,
    )
    assert bad.status_code == 422
    assert "Unknown skills: Ruby" in bad.text
    assert 'id="profile-editor" open' in bad.text
    assert 'value="Ruby"' in bad.text
    assert ("<!DOCTYPE html>" in bad.text) is not htmx
    assert set(client.get(page_url).context["form"].skill) == {"Vue.js", "JavaScript"}


def test_star_ratings_render_saved_values_and_unique_groups_including_fragments(client, page_url):
    names = []
    for url in ("/", page_url, f"{page_url}/plan", "/skill-row", "/skill-row"):
        html = client.get(url).text
        rows = re.findall(r'<div class="skill-row">(.*?)\n</div>', html, re.S)
        assert rows
        for row in rows:
            level = re.search(r'name="level" value="(\d)"', row)[1]
            radios = re.findall(r'<input class="visually-hidden" type="radio"[^>]+>', row)
            assert len(radios) == 5
            group_names = {re.search(r'name="([^"]+)"', radio)[1] for radio in radios}
            assert len(group_names) == 1
            names.extend(group_names)
            assert [re.search(r'value="(\d)"', radio)[1] for radio in radios] == list("12345")
            assert [re.search(r'value="(\d)"', r)[1] for r in radios if "checked" in r] == [level]
            assert all(f'aria-label="Level {i} of 5:' in r for i, r in enumerate(radios, 1))
            assert 'role="radiogroup"' in row
            assert 'name="years"' not in row
            assert "skill-years" not in row
            assert 'data-remove-skill aria-label="Remove skill"' in row
        if url in ("/", "/skill-row"):
            assert 'name="level" value="3"' in rows[0]
    assert len(set(names)) == len(names)


def test_native_star_values_submit_in_row_order_without_javascript(client):
    skills = ["JavaScript", "Vue.js", "React.js", "Docker", "Python"]
    groups = [
        re.search(r'type="radio" name="([^"]+)"', client.get("/skill-row").text)[1] for _ in skills
    ]
    data = {
        **FORM,
        "skill": skills,
        "level": ["3"] * 5,  # hidden defaults stay unchanged without JavaScript
        **dict(zip(groups, "12345", strict=True)),
    }
    created = client.post("/profiles", data=data, follow_redirects=False)
    assert created.status_code == 303
    url = created.headers["location"]

    def saved_values():
        saved = client.get(url).context["form"]
        return dict(zip(saved.skill, saved.level, strict=True))

    assert saved_values() == dict(zip(skills, range(1, 6), strict=True))
    # Removing a middle row and changing the other ratings preserves the parallel lists.
    data["skill"].pop(2)
    data["level"].pop(2)
    del data[groups[2]]
    data[groups[0]] = "5"
    data[groups[4]] = "1"
    assert client.post(f"{url}/edit", data=data).status_code == 200
    assert saved_values() == {
        "JavaScript": 5,
        "Vue.js": 2,
        "Docker": 4,
        "Python": 1,
    }


@pytest.mark.parametrize("value", ["0", "6", "bad", ["2", "4"]])
def test_star_ratings_reject_invalid_values(client, value):
    response = client.post(
        "/profiles",
        data={
            **FORM,
            "skill": ["Python"],
            "level": ["3"],
            "skill-level-test": value,
        },
    )
    assert response.status_code == 422


def test_role_picker_and_popular_cards_are_shared_by_create_and_edit(client, page_url):
    for url in ("/", page_url, f"{page_url}/plan"):
        html = client.get(url).text
        fields = re.search(r'<section data-profile-step="1">(.*?)</section>', html, re.S)[1]
        assert "data-goal-label" in fields
        assert fields.index('name="goal_kind"') < fields.index('name="goal_value"')
        assert fields.index('name="goal_value"') < fields.index("Popular roles</h3>")
        assert "Popular roles</h3>" in html
        assert re.findall(r'data-role="([^"]+)"', html) == list(POPULAR_ROLES)
        assert len(re.findall(r'name="goal_value"', html)) == 1
    roles = re.search(r'<datalist id="role-names">(.*?)</datalist>', client.get("/").text, re.S)[1]
    assert re.findall(r'<option value="([^"]+)">', roles) == list(load_roles())


@pytest.mark.parametrize("role", [role for role in load_roles() if role not in POPULAR_ROLES])
def test_new_role_can_be_created_and_edited(client, role):
    response = client.post(
        "/profiles", data={**FORM, "goal_kind": "role", "goal_value": role}, follow_redirects=False
    )
    assert response.status_code == 303
    url = response.headers["location"]
    page = client.get(url)
    assert page.context["plan"].lessons
    assert f'name="goal_value" list="goal-options" value="{role}"' in page.text
    assert "<span data-goal-label>Choose desired role</span>" in page.text
    assert not re.search(r'data-role="[^"]+" aria-pressed="true"', page.text)
    edited = client.post(
        f"{url}/edit", data={**FORM, "goal_kind": "role", "goal_value": role, "name": "Edited"}
    )
    assert edited.status_code == 200
    assert edited.context["profile"].name == "Edited"
    assert edited.context["profile"].goal_kind == "role"
    assert edited.context["profile"].goal_value == role
    assert f'name="goal_value" list="goal-options" value="{role}"' in edited.text


@pytest.mark.parametrize("count", [0, 1, 2])
def test_home_pluralizes_profile_count(client, count):
    for _ in range(count):
        assert client.post("/profiles", data=FORM, follow_redirects=False).status_code == 303
    noun = "profile" if count == 1 else "profiles"
    assert f'<span class="badge">{count} {noun}</span>' in client.get("/").text


@pytest.mark.parametrize("htmx", [False, True])
def test_delete_profile_removes_progress_and_returns_home(client, db, page_url, htmx):
    profile_id = int(page_url.rsplit("/", 1)[1])
    key = client.get(page_url).context["plan"].progress.next.key
    assert client.post(f"{page_url}/lessons/{key}/done").status_code == 200
    assert db.exec(select(ProfileSkill)).all()
    assert db.exec(select(Completion)).all()
    assert (
        client.post(f"{page_url}/tutor/argue", data={"message": "Why this order?"}).status_code
        == 200
    )
    assert db.exec(select(TutorMessage)).all()

    response = client.post(
        f"{page_url}/delete", headers={"HX-Request": "true"} if htmx else {}, follow_redirects=False
    )
    if htmx:
        assert response.status_code == 200
        assert 'class="notice success" role="status"' in response.text
        assert "Deleted Demo." in response.text
        html = response.text
    else:
        assert response.status_code == 303
        assert response.headers["location"] == "/"
        html = client.get("/").text
    assert '<span class="badge">0 profiles</span>' in html
    assert "No saved profiles yet." in html
    assert f'href="{page_url}"' not in html
    assert db.get(Profile, profile_id) is None
    assert not db.exec(select(ProfileSkill)).all()
    assert not db.exec(select(Completion)).all()
    assert not db.exec(select(TutorMessage)).all()
    assert client.get(page_url).status_code == 404
    assert client.post(f"{page_url}/delete").status_code == 404


def test_htmx_delete_preserves_other_profile_and_escapes_notice(client, page_url):
    other = client.post(
        "/profiles", data={**FORM, "name": "<script>test</script>"}, follow_redirects=False
    ).headers["location"]
    response = client.post(f"{other}/delete", headers={"HX-Request": "true"})
    assert response.status_code == 200
    assert '<span class="badge">1 profile</span>' in response.text
    assert f'href="{page_url}"' in response.text
    assert f'href="{other}"' not in response.text
    assert "No saved profiles yet." not in response.text
    assert "Deleted &lt;script&gt;test&lt;/script&gt;." in response.text
    assert "<script>test</script>" not in response.text


def test_home_delete_control_is_outside_link_and_has_inline_confirmation(client, page_url):
    html = client.get("/").text
    row = re.search(r'<li>\s*<div class="saved-profile-row">.*?</li>', html, re.S)[0]
    link, controls = row.split("</a>", 1)
    assert f'href="{page_url}"' in link
    assert "data-delete-profile" not in link
    assert 'aria-label="Delete Demo"' in controls
    assert '<use href="#i-trash"' in controls
    assert f'action="{page_url}/delete"' in controls
    assert f'hx-post="{page_url}/delete" hx-target="#saved-profiles"' in controls
    assert "Delete Demo and its progress?" in controls
    assert '<button type="submit" class="danger small">Delete</button>' in controls
    assert "data-cancel-delete>Cancel</button>" in controls
    assert "hx-confirm" not in row


def test_home_links_to_versioned_stylesheet(client):
    html = client.get("/").text
    link = re.search(r'<link rel="stylesheet" href="(/static/app\.css\?v=[0-9a-f]{16})">', html)
    assert link is not None
    response = client.get(link[1])
    assert response.status_code == 200
    assert "font-family: Inter;" in response.text
    assert "font-weight: 100 700;" in response.text


def test_profile_page_shows_gap_path_and_today(client, page_url):
    html = client.get(page_url).text
    assert "Bridge" in html  # React.js bridged from Vue.js
    assert "Map what you know from Vue.js onto React.js" in html
    assert "Mark as done" in html
    assert "1 foundation already known" in html
    assert "Edit profile" not in html
    assert html.count("Edit skills and goal") == 1
    assert f'hx-post="{page_url}/edit" hx-target="#plan"' in html


@pytest.mark.parametrize("suffix", ["", "/plan"])
def test_sections_and_editor_survive_plan_swaps(client, page_url, suffix):
    html = client.get(f"{page_url}{suffix}").text
    html = html.split("</main>", 1)[0]
    cards = re.findall(r'<(?:header|section) class="card ([^"]+)"', html)
    assert cards == [
        "profile-header",
        "action-card",
        "skill-graph",
        "gap-analysis",
        "path-card",
    ]
    header = html.split('id="profile-header"', 1)[1].split("</header>", 1)[0]
    assert 'class="plan-notices"' not in html
    assert header.count("Edit skills and goal") == 1
    assert f'hx-post="{page_url}/edit" hx-target="#plan"' in header
    nav = re.search(r'<nav class="section-nav".*?</nav>', html, re.S)[0]
    assert re.findall(r'<a href="#([^"]+)"', nav) == [
        "next-session",
        "skill-graph",
        "skill-gap",
        "learning-path",
    ]
    assert re.findall(r'<use href="#([^"]+)"', nav) == [
        "i-clock",
        "i-graph",
        "i-stack",
        "i-calendar",
    ]
    assert re.findall(r'title="([^"]+)"', nav) == re.findall(
        r'<span class="section-nav-label">([^<]+)</span>', nav
    )
    assert nav.count('aria-current="location"') == 1
    assert '<details class="detail-disclosure" open>' in html
    assert '<ol class="sessions">' in html
    assert f'hx-get="{page_url}/plan"' in html


def test_goal_tiles_keep_native_radio_values_and_descriptions(client, page_url):
    for url in ("/", page_url, f"{page_url}/plan"):
        html = client.get(url).text
        assert re.findall(r'type="radio" name="goal_kind" value="([^"]+)"', html) == [
            "role",
            "stack",
            "project",
        ]
        for subtitle in (
            "Aim for a job, e.g. DevOps",
            "Learn a specific technology",
            "Describe what you want to build",
        ):
            assert subtitle in html


def test_invalid_edit_keeps_the_relocated_editor_and_submitted_values(client, page_url):
    response = client.post(
        f"{page_url}/edit", data={**FORM, "goal_kind": "role", "goal_value": "Unknown role"}
    )
    assert response.status_code == 422
    assert 'id="profile-editor" open' in response.text
    assert 'value="Unknown role"' in response.text
    assert client.get(page_url).context["profile"].goal_value == "React.js"


def test_skill_graph_uses_plan_transfers_and_current_session(client, page_url):
    response = client.get(page_url)
    html = response.text
    assert 'aria-controls="skill-radar-view"' in html
    assert 'aria-controls="skill-flow-view"' in html
    assert "Starting level" in html
    assert "Earned level" in html
    assert "Solid (" not in html
    assert 'data-level="4"><strong>Vue.js</strong><span>4 → 4 / 5</span>' in html
    assert 'data-level="0"><strong>React.js</strong><span>0 → 0 / 5</span>' in html
    skills = {skill.name: skill for skill in response.context["visual_skills"]}
    react_id = skills["React.js"].id
    react_node = html.split(f'class="skill-flow-node" data-skill="{react_id}"', 1)[1]
    assert f'data-source="{skills["Vue.js"].id}"' in react_node.split("</button>", 1)[0]
    assert f'data-next-skill="{react_id}"' in html
    assert "skill-study-panel" not in html
    assert "data-skill-detail" not in html

    for _ in range(2):
        key = re.search(r'/lessons/([^/"]+)/done', html)[1]
        html = client.post(f"{page_url}/lessons/{key}/done").text
    react_node = html.split(f'class="skill-flow-node" data-skill="{react_id}"', 1)[1]
    assert 'data-status="Done"' in react_node.split("</button>", 1)[0]
    assert 'data-next-skill=""' in html


@pytest.mark.parametrize("start", [0, 2])
def test_radar_earned_level_changes_on_done_and_undo(client, start):
    form = {
        **FORM,
        "skill": ["Vue.js", "JavaScript", "React.js"] if start else FORM["skill"],
        "level": ["4", "4", str(start)] if start else FORM["level"],
    }
    url = client.post("/profiles", data=form, follow_redirects=False).headers["location"]
    response = client.get(url)

    def check_level(response, expected):
        assert response.status_code == 200
        assert (
            f'data-start-level="{start}" data-level="{expected:g}">'
            f"<strong>React.js</strong><span>{start} → {expected:g} / 5</span>"
        ) in response.text
        assert 'data-level="4"><strong>JavaScript</strong><span>4 → 4 / 5</span>' in response.text

    check_level(response, start)
    keys = [lesson.key for lesson in response.context["plan"].lessons]
    for key, expected in zip(keys, [(start + 5) / 2, 5], strict=True):
        check_level(client.post(f"{url}/lessons/{key}/done"), expected)
    check_level(client.post(f"{url}/lessons/{keys[-1]}/undo"), (start + 5) / 2)
    check_level(client.post(f"{url}/lessons/{keys[0]}/undo"), start)


def test_learning_resources_render_on_next_session_sessions_and_gap_rows(client, page_url):
    html = client.get(page_url).text
    link = 'href="https://react.dev/learn" target="_blank" rel="noopener"'
    next_card = html.split('class="today next-session"', 1)[1].split('id="route"', 1)[0]
    assert "Study with:" in next_card
    assert link in next_card
    gap = html.split('id="skill-gap"', 1)[1].split("</section>", 1)[0]
    assert link in gap
    assert 'href="https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide"' in gap
    sessions = html.split('<ol class="sessions">', 1)[1].split("</ol>", 1)[0]
    rows = re.findall(r'<li class="session-row.*?</li>', sessions, re.S)
    assert len(rows) == 2
    assert all("Study with:" in row and link in row for row in rows)
    key = re.search(r"/lessons/([^/\"]+)/done", html)[1]
    assert link in client.post(f"{page_url}/lessons/{key}/done").text


def test_path_stages_follow_route_order_and_session_completions(client):
    url = client.post(
        "/profiles",
        data={**FORM, "goal_kind": "project", "goal_value": "React.js, Docker"},
        follow_redirects=False,
    ).headers["location"]
    response = client.get(url)
    stages = response.context["path_stages"]
    assert 'data-session-cards="3"' in response.text
    assert [(s.name, s.total, s.completed) for s in stages] == [
        ("React.js", 2, 0),
        ("Docker", 6, 0),
    ]
    order = [s.id for s in reversed(stages)]
    response = client.post(f"{url}/order", data={"order": order})
    assert [s.id for s in response.context["path_stages"]] == order
    lessons = response.context["plan"].lessons
    for completed, lesson in enumerate(lessons[:7], 1):
        response = client.post(f"{url}/lessons/{lesson.key}/done")
        assert f'data-session-cards="{min(3, len(lessons) - completed)}"' in response.text
    stages = response.context["path_stages"]
    assert [(s.name, s.completed, s.remaining) for s in stages] == [
        ("Docker", 6, 0),
        ("React.js", 1, 1),
    ]
    assert sum(s.total for s in stages) == response.context["plan"].progress.total == 8
    html = response.text
    progress = html.split('class="path-progress"', 1)[1].split('class="next-session-grid"')[0]
    assert 'role="img" aria-label="Path progress: 7 of 8 sessions complete.' in progress
    assert "Docker: 6 of 6 sessions complete; React.js: 1 of 2 sessions complete." in progress
    assert "7 of 8 sessions · 88%" in progress
    assert re.findall(r'class="path-stage" style="flex: (\d+)"', progress) == ["6", "2"]
    assert re.findall(r'class="stage-fill" style="flex: (\d+)"', progress) == ["6", "1"]
    assert re.findall(r'class="stage-name" title="([^"]+)"', progress) == ["Docker", "React.js"]
    response = client.post(f"{url}/lessons/{lessons[-1].key}/done")
    assert all(s.percent == 100 for s in response.context["path_stages"])
    assert "Every session complete." in response.text
    assert "8 of 8 sessions · 100%" in response.text
    assert 'data-session-cards="0"' in response.text
    response = client.post(f"{url}/lessons/{lessons[-1].key}/undo")
    assert response.context["path_stages"][-1].completed == 1
    assert 'data-session-cards="1"' in response.text


def test_session_and_route_share_a_card_and_keep_accessible_anchors(client, page_url):
    html = client.get(page_url).text
    combined = html.split('<section class="card action-card" id="next-session">', 1)[1]
    assert html.count('id="next-session"') == 1
    assert combined.index('class="path-progress"') < combined.index('class="next-session-grid"')
    assert '<section class="today next-session">' in combined
    assert '<section class="route-card" id="route" aria-labelledby="route-title">' in combined
    assert (
        'class="route-scroll" tabindex="0" role="region" aria-label="Your route timeline"' in html
    )
    assert 'class="path-item next"' in html
    assert 'class="next-session-support"' not in html
    assert 'class="skill-progress"' not in html
    skill_id = load_graph().find("React.js").id
    assert f'href="#gap-{skill_id}" hx-post="{page_url}/tutor/notes/{skill_id}"' in html


@pytest.mark.parametrize("suffix", ["", "/plan"])
def test_focus_switches_shown_session_without_reordering(client, db, multi_skill_url, suffix):
    url = multi_skill_url
    before = client.get(url).context["plan"]
    docker = load_graph().find("Docker").id
    shown = next(lesson for lesson in before.lessons if lesson.skill_id == docker)
    response = client.get(f"{url}{suffix}", params={"focus": docker, "today": "2027-01-15"})
    assert response.status_code == 200
    assert response.context["focus"] == docker
    assert response.context["shown_lesson"] == shown
    assert response.context["plan"].lessons == before.lessons
    assert response.context["plan"].progress.next == before.progress.next
    assert db.get(Profile, int(url.rsplit("/", 1)[1])).order == []
    panel = response.text.split('class="today next-session"', 1)[1].split('id="route"', 1)[0]
    assert "Next in Docker" in panel
    assert shown.title in panel
    assert "Session 1 of 6" in panel
    day = response.context["dates"][shown.key]
    assert f'<time datetime="{day.isoformat()}"' in panel
    assert 'href="https://docs.docker.com/learn/"' in panel
    assert f'action="{url}/lessons/{shown.key}/done?focus={docker}"' in panel
    assert f'hx-post="{url}/lessons/{shown.key}/done?focus={docker}"' in panel
    assert f'hx-post="{url}/tutor/notes/{docker}"' in panel
    assert f'hx-target="#note-session-{docker}"' in panel
    assert f'href="#gap-{docker}"' in panel
    assert f'id="gap-{docker}"' in response.text
    assert (
        f'href="{url}" hx-get="{url}/plan" hx-target="#plan" hx-push-url="{url}">Back to plan order'
        in panel
    )
    route = response.text.split('id="route"', 1)[1].split("</section>", 1)[0]
    assert (
        f'href="{url}?focus={docker}" hx-get="{url}/plan?focus={docker}" '
        f'hx-target="#plan" hx-push-url="{url}?focus={docker}" aria-current="true"' in route
    )
    rows = re.findall(r'<li class="path-item.*?</li>', route, re.S)
    assert len(rows) == 2
    assert "React.js" in rows[0] and "Up next" in rows[0]
    assert "Docker" in rows[1] and "Up next" not in rows[1]
    # The regular session list still marks the real next lesson.
    sessions = response.text.split('<ol class="sessions">', 1)[1].split("</ol>", 1)[0]
    up_next = re.search(r'<li class="session-row next">.*?</li>', sessions, re.S)[0]
    assert before.progress.next.title in up_next
    assert "React.js" in up_next and "Up next" in up_next
    cleared = client.get(url)
    assert cleared.context["shown_lesson"] == before.progress.next
    assert cleared.context["focus"] is None


@pytest.mark.parametrize("htmx", [False, True])
def test_done_keeps_focus_on_next_unfinished_lesson(client, db, multi_skill_url, htmx):
    url = multi_skill_url
    docker = load_graph().find("Docker").id
    focused_url = f"{url}?focus={docker}"
    first = client.get(focused_url).context["shown_lesson"]
    headers = {"HX-Request": "true"} if htmx else {}
    response = client.post(f"{url}/lessons/{first.key}/done?focus={docker}", headers=headers)
    assert response.status_code == 200
    assert ("<!DOCTYPE html>" in response.text) is not htmx
    assert response.context["completed"] == first
    assert response.context["focus"] == docker
    shown = response.context["shown_lesson"]
    assert shown.skill_id == docker and shown.number == 2
    assert response.context["plan"].progress.next.skill_name == "React.js"
    assert {c.lesson_key for c in db.exec(select(Completion)).all()} == {first.key}
    assert f'hx-post="{url}/lessons/{shown.key}/done?focus={docker}"' in response.text
    assert f'hx-post="{url}/lessons/{first.key}/undo?focus={docker}"' in response.text
    # Reloading the canonical URL keeps the same skill and next lesson.
    assert client.get(focused_url).context["shown_lesson"] == shown
    # Other whole-plan swaps retain the selection too.
    added = client.post(f"{url}/gap?focus={docker}", data={"skill": "SQL", "action": "add"})
    assert added.context["shown_lesson"] == shown
    assert added.context["focus"] == docker


@pytest.mark.parametrize("htmx", [False, True])
@pytest.mark.parametrize("focused", [False, True])
def test_complete_topic_and_undo_restore_exact_progress(client, db, multi_skill_url, htmx, focused):
    url = multi_skill_url
    docker = load_graph().find("Docker").id
    query = f"?focus={docker}" if focused else ""
    initial = client.get(f"{url}{query}")
    skill_id = initial.context["shown_lesson"].skill_id
    topic = [lesson for lesson in initial.context["plan"].lessons if lesson.skill_id == skill_id]
    profile = db.get(Profile, int(url.rsplit("/", 1)[1]))
    services.complete_lesson(db, profile, topic[0].key, date.today())
    before = client.get(f"{url}{query}")
    panel = before.text.split('class="today next-session"', 1)[1].split('id="route"', 1)[0]
    assert f'action="{url}/skills/{skill_id}/done{query}"' in panel
    assert f'hx-post="{url}/skills/{skill_id}/done{query}" hx-target="#plan"' in panel
    assert '<use href="#i-checks"/></svg>Mark all topic done' in panel

    headers = {"HX-Request": "true"} if htmx else {}
    response = client.post(f"{url}/skills/{skill_id}/done{query}", headers=headers)
    assert response.status_code == 200
    assert ("<!DOCTYPE html>" in response.text) is not htmx
    assert response.context["focus"] is None
    assert response.context["shown_lesson"] == response.context["plan"].progress.next
    assert response.context["shown_lesson"].skill_id != skill_id
    assert response.context["plan"].progress.done == len(topic)
    stage = next(s for s in response.context["path_stages"] if s.id == skill_id)
    assert stage.completed == stage.total and stage.earned_level == 5
    notice = response.text.split('<div class="plan-notices">', 1)[1].split("<header ", 1)[0]
    count = len(topic) - 1
    assert (
        f"{topic[0].skill_name} complete · {count} session{'s' if count != 1 else ''} marked done"
        in notice
    )
    undo_url = f"{url}/skills/{skill_id}/undo"
    assert f'hx-post="{undo_url}"' in notice
    keys = json.loads(unescape(re.search(r"hx-vals='([^']+)'", notice)[1]))
    assert keys == {"keys": [lesson.key for lesson in topic[1:]]}
    assert client.post(f"{url}/skills/{skill_id}/done{query}").status_code == 422
    assert client.post(f"{url}/skills/-1/done").status_code == 422

    undone = client.post(undo_url, data=keys, headers={"HX-Request": "true"})
    assert undone.status_code == 200
    assert undone.context["plan"] == before.context["plan"]
    assert undone.context["path_stages"] == before.context["path_stages"]
    assert 'class="plan-notices"' not in undone.text
    assert {c.lesson_key for c in db.exec(select(Completion)).all()} == {topic[0].key}
    assert client.post(undo_url, data={"keys": ["no-such-lesson"]}).status_code == 422


def test_saved_time_explanation_is_described_for_keyboard_and_screen_readers(client, page_url):
    html = client.get(page_url).text
    assert 'aria-label="About saved study time" aria-describedby="saved-time-help"' in html
    assert '<span role="tooltip" id="saved-time-help">' in html
    assert (
        "Study time you skip because you already know a related skill (transfer) "
        "or part of this one (refresh): full courses minus the sessions assigned to you."
    ) in html


def test_complete_topic_finishes_the_whole_path_and_undo_reopens_it(client, page_url):
    before = client.get(page_url)
    skill_id = before.context["shown_lesson"].skill_id
    done = client.post(f"{page_url}/skills/{skill_id}/done", headers={"HX-Request": "true"})
    assert done.status_code == 200
    assert done.context["shown_lesson"] is None
    assert done.context["plan"].progress.percent == 100
    assert "Every session complete." in done.text
    assert "React.js complete · 2 sessions marked done" in done.text
    assert "Mark all topic done" not in done.text
    assert 'data-session-cards="0"' in done.text
    keys = [lesson.key for lesson in done.context["completed_skill"]]
    undone = client.post(f"{page_url}/skills/{skill_id}/undo", data={"keys": keys})
    assert undone.context["plan"] == before.context["plan"]


@pytest.mark.parametrize("suffix", ["", "/plan"])
@pytest.mark.parametrize("focus", ["999999", "Python", "JavaScript", "not-an-id", ""])
def test_invalid_or_unavailable_focus_falls_back(client, multi_skill_url, suffix, focus):
    skill = load_graph().find(focus)
    response = client.get(
        f"{multi_skill_url}{suffix}", params={"focus": skill.id if skill else focus}
    )
    assert response.status_code == 200
    assert response.context["focus"] is None
    assert response.context["shown_lesson"] == response.context["plan"].progress.next
    route = response.text.split('id="route"', 1)[1].split("</section>", 1)[0]
    assert 'aria-current="true"' not in route
    assert "Next in " not in response.text
    assert "Back to plan order" not in response.text


def test_finished_focus_falls_back_and_is_no_longer_clickable(client, multi_skill_url):
    url = multi_skill_url
    docker = load_graph().find("Docker").id
    lessons = client.get(url).context["plan"].lessons
    for lesson in (lesson for lesson in lessons if lesson.skill_id == docker):
        response = client.post(
            f"{url}/lessons/{lesson.key}/done?focus={docker}", headers={"HX-Request": "true"}
        )
    responses = (
        response,
        client.get(f"{url}?focus={docker}"),
        client.get(f"{url}/plan?focus={docker}"),
    )
    for response in responses:
        assert response.context["focus"] is None
        assert response.context["shown_lesson"] == response.context["plan"].progress.next
        assert response.context["shown_lesson"].skill_name == "React.js"
        route = response.text.split('id="route"', 1)[1].split("</section>", 1)[0]
        assert f'href="{url}?focus={docker}"' not in route
        assert ">Done</span>" in route
        assert 'aria-current="true"' not in route
        assert "Back to plan order" not in response.text


@pytest.mark.parametrize(
    ("skill", "title", "url", "reading_time"),
    [
        ("React.js", "Learn React", "https://react.dev/learn", "~8m to read"),
        (
            "SQL",
            "PostgreSQL SQL tutorial",
            "https://www.postgresql.org/docs/current/tutorial-sql.html",
            None,
        ),
    ],
)
def test_study_links_show_only_measured_reading_times(client, skill, title, url, reading_time):
    page_url = client.post(
        "/profiles", data={**FORM, "goal_value": skill}, follow_redirects=False
    ).headers["location"]
    html = client.get(page_url).text
    resources = re.findall(r'<span class="study-resource">(.*?)</a>(.*?)</span>', html, re.S)
    matching = [(link, after) for link, after in resources if f'href="{url}"' in link]
    assert len(matching) >= 3  # next session, learning-path sessions and gap card
    for link, after in matching:
        assert 'target="_blank" rel="noopener"' in link
        assert '<use href="#i-book"/>' in link
        assert f'<span class="visually-hidden">docs: </span>{title}' in link
        assert "(opens in a new tab)</span>" in link
        assert "to read" not in link
        if reading_time is not None:
            assert after.strip() == f'<small class="muted">{reading_time}</small>'
        else:
            assert not after.strip()


def test_unknown_skill_or_goal_rerenders_the_form_with_422(client):
    response = client.post("/profiles", data={**FORM, "skill": ["Vue.jss"], "level": ["4"]})
    assert response.status_code == 422
    assert "Unknown skills: Vue.jss" in response.text
    assert 'value="Vue.jss"' in response.text  # what the user typed is kept
    response = client.post("/profiles", data={**FORM, "goal_value": "COBOL"})
    assert response.status_code == 422
    assert "unknown skill: &#39;COBOL&#39;" in response.text


def test_removed_goal_skill_can_be_added_back_to_the_gap(client, page_url):
    response = client.post(f"{page_url}/gap", data={"skill": "React.js", "action": "remove"})
    assert response.status_code == 200
    assert "React.js" not in {item.name for item in response.context["plan"].gap}
    gap = response.text.split('id="skill-gap"', 1)[1].split("</section>", 1)[0]
    assert "Removed by you:" not in gap
    assert "Restore" not in gap
    assert "Keep what matters. Add or remove skills any time." in gap
    assert "Add a skill to the gap" in gap
    assert '<input type="hidden" name="action" value="add">' in gap

    response = client.post(f"{page_url}/gap", data={"skill": "React.js", "action": "add"})
    assert response.status_code == 200
    assert "React.js" in {item.name for item in response.context["plan"].gap}
    assert "<h3>React.js</h3>" in response.text
    assert "React.js" in {item.name for item in client.get(page_url).context["plan"].gap}


def test_done_gap_and_edit_swap_the_plan_region(client, page_url):
    key = re.search(r'/lessons/([^/"]+)/done', client.get(page_url).text)[1]

    done = client.post(f"{page_url}/lessons/{key}/done", headers={"HX-Request": "true"}).text
    assert "React.js · Session 1 of 2" in done
    assert "<html" not in done  # a fragment, not a page

    added = client.post(f"{page_url}/gap", data={"skill": "Docker", "action": "add"}).text
    assert "Added: Docker." in added
    assert "All finished sessions still count." in added

    edited = client.post(f"{page_url}/edit", data={**FORM, "goal_value": "Angular"}).text
    assert "Removed: React.js." in edited

    bad = client.post(f"{page_url}/edit", data={**FORM, "goal_kind": "role", "goal_value": "x"})
    assert bad.status_code == 422
    assert "unknown role" in bad.text
    assert 'id="profile-editor" open' in bad.text
    assert 'aria-expanded="true"' in bad.text
    for html in (done, added, edited, bad.text):
        notices = html.split('<div class="plan-notices">', 1)[1].split("<header ", 1)[0]
        assert 'class="notice' in notices
        assert html.index("</nav>") < html.index('class="plan-notices"')
        assert html.index('class="plan-notices"') < html.index('id="profile-header"')
        header = html.split('id="profile-header"', 1)[1].split("</header>", 1)[0]
        assert 'class="notice' not in header
    done_notice = done.split('<div class="plan-notices">', 1)[1].split("<header ", 1)[0]
    assert 'class="notice success lesson-complete"' in done_notice
    assert 'role="status"' in done_notice
    assert "Session complete" in done_notice
    assert f'hx-post="{page_url}/lessons/{key}/undo"' in done_notice
    assert '<use href="#i-undo"/></svg>Undo</button>' in done_notice
    assert 'class="notice error" role="alert"' in bad.text
    undone = client.post(f"{page_url}/lessons/{key}/undo")
    assert undone.status_code == 200
    assert 'class="plan-notices"' not in undone.text


def test_preview_date_shows_missed_days(client, page_url):
    key = re.search(r'/lessons/([^/"]+)/done', client.get(page_url).text)[1]
    client.post(f"{page_url}/lessons/{key}/done")
    later = client.get(f"{page_url}/plan", params={"today": "2027-01-15"}).text
    notices = later.split('<div class="plan-notices">', 1)[1].split("<header ", 1)[0]
    assert "study days since your last session" in notices
    # A path edit during a missed-day preview stacks both notices in the same area.
    with patch("bridge.web.date") as clock:
        clock.today.return_value = date(2027, 1, 15)
        added = client.post(f"{page_url}/gap", data={"skill": "Docker", "action": "add"}).text
    notices = added.split('<div class="plan-notices">', 1)[1].split("<header ", 1)[0]
    assert notices.count('role="status"') == 2
    assert "Your path changed." in notices
    assert "study days since your last session" in notices


def test_mismatched_rows_and_bad_query_get_html_errors(client, page_url):
    response = client.post("/profiles", data={**FORM, "level": ["4"]})
    assert response.status_code == 422
    assert response.text.startswith('<p class="notice error"')
    assert "every skill row needs a skill and a level" in response.text
    bad_date = client.get(f"{page_url}/plan", params={"today": ""})
    assert bad_date.status_code == 422
    assert "Invalid input" in bad_date.text
    assert client.get("/api/profiles/1/plan", params={"today": ""}).json()["detail"]


def test_web_edit_keeps_level_set_through_the_api(client, page_url):
    profile_id = page_url.rsplit("/", 1)[1]
    api_profile = client.get(f"/api/profiles/{profile_id}").json()
    response = client.put(
        f"/api/profiles/{profile_id}",
        json={**api_profile, "skills": [{"skill_id": 10, "level": 5}]},
    )
    assert response.status_code == 200
    page = client.get(page_url).text
    assert 'name="level" value="5"' in page
    assert 'name="years"' not in page
    response = client.post(f"{page_url}/edit", data={**FORM, "skill": ["Vue.js"], "level": ["5"]})
    assert response.status_code == 200
    assert client.get(f"/api/profiles/{profile_id}").json()["skills"] == [
        {"skill_id": 10, "level": 5}
    ]


def test_argue_offline_then_apply_and_reset_the_order(client, page_url):
    data = {"skill": "Docker", "action": "add"}
    client.post(f"{page_url}/gap", data=data)

    note = client.post(f"{page_url}/tutor/notes/{13}").text  # Docker
    assert "data-note-loaded" in note
    assert "fallback-answer" in note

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
    for html, message, role in (
        (applied, "New order applied.", "status"),
        (bad.text, "exactly the skills of the current path", "alert"),
        (reset, "Back to the skill graph", "status"),
    ):
        notices = html.split('<div class="plan-notices">', 1)[1].split("<header ", 1)[0]
        assert message in notices
        assert f'role="{role}"' in notices


@pytest.mark.parametrize(
    ("message", "label", "added", "removed"),
    [
        ("Add Docker", "Add Docker", ["Docker"], []),
        ("Skip React.js", "Remove React.js", [], ["React.js"]),
        ("Replace React.js with Docker", "Replace React.js with Docker", ["Docker"], ["React.js"]),
    ],
)
def test_tutor_adjustment_buttons_update_plan_and_diff(
    client, page_url, message, label, added, removed
):
    reply = client.post(f"{page_url}/tutor/argue", data={"message": message})
    assert reply.status_code == 200
    assert 'role="group" aria-label="Adjust the path"' in reply.text
    button = re.search(
        rf'<button[^>]*aria-label="{re.escape(label)}".*?</button>', reply.text, re.S
    )[0]
    assert f'hx-post="{page_url}/gap" hx-target="#plan"' in button
    assert '<svg class="icon" aria-hidden="true">' in button
    data = json.loads(unescape(re.search(r"hx-vals='([^']+)'", button)[1]))
    assert "replacement" in data if data["action"] == "replace" else "replacement" not in data
    applied = client.post(f"{page_url}/gap", data=data)
    assert applied.status_code == 200
    assert applied.template.name == "_plan.html"
    assert "Your path changed" in applied.text
    assert list(applied.context["diff"].added) == added
    assert list(applied.context["diff"].removed) == removed
    assert f'disabled aria-label="Applied: {label}"' in applied.text
    path = {item.name for item in applied.context["plan"].gap if item.sessions}
    assert set(added) <= path and not set(removed) & path
    assert "data-path-adjustment" not in applied.text
    assert "data-path-adjustment" not in client.get(page_url).text


@pytest.mark.parametrize("replacement", ["COBOL", "Vue.js", "React.js", None])
def test_invalid_tutor_replace_leaves_original_path_and_edits_unchanged(
    client, page_url, replacement
):
    before = client.get(page_url).context["plan"]
    data = {"skill": "React.js", "action": "replace"}
    if replacement is not None:
        data["replacement"] = replacement
    result = client.post(f"{page_url}/gap", data=data)
    assert result.status_code == 422
    after = client.get(page_url).context["plan"]
    assert after.lessons == before.lessons
    assert after.done == before.done
    profile = client.get(f"/api{page_url}").json()
    assert profile["added"] == profile["removed"] == []


def test_tutor_adjustments_persist_and_old_replies_are_text_only(client, page_url):
    client.post(f"{page_url}/tutor/argue", data={"message": "Add Docker and SQL"})
    page = client.get(page_url)
    assert page.text.count("data-path-adjustment") == 2
    client.post(f"{page_url}/gap", data={"skill": "Docker", "action": "add"})
    page = client.get(page_url)
    assert page.text.count("data-path-adjustment") == 1
    assert 'aria-label="Add SQL"' in page.text
    assert 'aria-label="Add Docker"' not in page.text
    client.post(f"{page_url}/tutor/argue", data={"message": "Why this order?"})
    page = client.get(page_url)
    assert "data-path-adjustment" not in page.text
    assert '<span class="path-adjustment-label">Add Docker</span>' in page.text
    assert '<span class="path-adjustment-label">Add SQL</span>' in page.text
    assert len(page.context["tutor_history"]) == 4


@pytest.mark.parametrize("online", [False, True])
@pytest.mark.parametrize("completed", [1, 6])
def test_devops_reorder_keeps_linux_progress_at_the_front(client, online, completed):
    url = client.post(
        "/profiles",
        data={
            "name": "DevOps learner",
            "goal_kind": "role",
            "goal_value": "DevOps engineer",
            "skill": "Python",
            "level": "3",
        },
        follow_redirects=False,
    ).headers["location"]
    plan = client.get(url).context["plan"]
    linux = plan.lessons[0].skill_id
    assert plan.lessons[0].skill_name == "Linux"
    for lesson in plan.lessons[:completed]:
        assert client.post(f"{url}/lessons/{lesson.key}/done").status_code == 200
    next_lesson = client.get(url).context["plan"].progress.next
    graph = load_graph()
    path = path_skills(plan.gap)
    unpinned = move_first(graph, path, [graph.find("Kubernetes").id])
    assert unpinned[0] != linux
    if online:
        answer = {
            "reply": "Kubernetes can move earlier.",
            "order": [graph[s].name for s in unpinned],
        }
        app.dependency_overrides[get_tutor] = lambda: Tutor(
            httpx.Client(
                base_url="http://model.test",
                transport=httpx.MockTransport(
                    lambda request: httpx.Response(
                        200, json={"message": {"content": json.dumps(answer)}}
                    )
                ),
            )
        )
    reply = client.post(f"{url}/tutor/argue", data={"message": "Move Kubernetes earlier"})
    assert reply.status_code == 200
    assert "Linux stays first because you already started it." in reply.text
    proposal = [int(s) for s in re.findall(r'name="order" value="(\d+)"', reply.text)]
    assert proposal[0] == linux
    assert not order_problems(graph, path, proposal)
    applied = client.post(f"{url}/order", data={"order": proposal})
    assert applied.status_code == 200
    after = applied.context["plan"]
    assert path_skills(after.gap) == proposal
    assert after.progress.next == next_lesson
    if completed == 1:
        assert after.progress.next.skill_id == linux
        assert after.progress.next.number == 2
    # An old or handmade proposal must obey the same rule at the write boundary.
    applied = client.post(f"{url}/order", data={"order": unpinned})
    assert path_skills(applied.context["plan"].gap)[0] == linux
    assert applied.context["plan"].progress.next == next_lesson
    bad = client.post(f"{url}/order", data={"order": [*proposal, linux]})
    assert bad.status_code == 422
    if completed == 6 and not online:
        client.post(f"{url}/tutor/argue", data={"message": "Move AWS earlier"})
        assert "Apply this order" in client.get(url).text
        client.post(f"{url}/gap", data={"skill": "Linux", "action": "remove"})
        # Even removing a finished skill changes the path snapshot.
        assert "Apply this order" not in client.get(url).text


def test_conversation_survives_reload_and_is_per_profile(client, page_url):
    other = client.post("/profiles", data=FORM, follow_redirects=False).headers["location"]
    client.post(f"{page_url}/gap", data={"skill": "Docker", "action": "add"})
    messages = ["Docker first please", "Move Docker earlier <again>"]
    replies = [
        client.post(f"{page_url}/tutor/argue", data={"message": message}).context["reply"].reply
        for message in messages
    ]
    page = client.get(page_url)
    history = page.context["tutor_history"]
    assert [m.role for m in history] == [ChatRole.USER, ChatRole.TUTOR] * 2
    assert [m.text for m in history] == [messages[0], replies[0], messages[1], replies[1]]
    assert all(m.created_at for m in history)
    dialog = page.text.split('id="tutor-reply"', 1)[1].split("</dialog>", 1)[0]
    assert dialog.count('class="chat-bubble user-bubble"') == 2
    assert dialog.count("Tutor offline") == 2
    assert "&lt;again&gt;" in dialog and "<again>" not in dialog
    assert dialog.count("Apply this order") == 1
    assert dialog.count("Keep current order") == 1
    assert page.context["pending_reply"].reply == replies[-1]
    assert client.get(other).context["tutor_history"] == []


@pytest.mark.parametrize("change", ["apply", "gap", "progress"])
def test_old_tutor_proposals_have_no_controls_after_path_changes(client, page_url, change):
    client.post(f"{page_url}/gap", data={"skill": "Docker", "action": "add"})
    reply = client.post(f"{page_url}/tutor/argue", data={"message": "Docker first"})
    assert "Apply this order" in client.get(page_url).text
    if change == "apply":
        client.post(f"{page_url}/order", data={"order": list(reply.context["reply"].proposal)})
    elif change == "gap":
        client.post(f"{page_url}/gap", data={"skill": "Bash", "action": "add"})
    else:
        key = client.get(page_url).context["plan"].progress.next.key
        client.post(f"{page_url}/lessons/{key}/done")
    page = client.get(page_url)
    assert len(page.context["tutor_history"]) == 2
    assert "Docker first" in page.text
    assert "Tutor offline" in page.text
    assert "Apply this order" not in page.text
    assert "Keep current order" not in page.text


def test_conversation_shows_only_the_latest_fifty_messages(client, db, page_url):
    profile_id = int(page_url.rsplit("/", 1)[1])
    db.add_all(
        TutorMessage(
            profile_id=profile_id,
            role=ChatRole.USER if i % 2 == 0 else ChatRole.TUTOR,
            text=f"Conversation message {i:02d}",
        )
        for i in range(54)
    )
    db.commit()
    page = client.get(page_url)
    assert len(page.context["tutor_history"]) == 50
    assert page.context["tutor_history"][0].text == "Conversation message 04"
    assert page.context["tutor_history"][-1].text == "Conversation message 53"
    assert "Conversation message 00" not in page.text
    assert "Conversation message 53" in page.text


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
    note_html = client.post(f"{page_url}/tutor/notes/{react}").text
    reply_html = client.post(f"{page_url}/tutor/argue", data={"message": "React.js first"}).text
    assert "Tutor ·" in reply_html
    for html in (note_html, reply_html):
        assert script not in html
        assert "&lt;script&gt;" in html
    page = client.get(page_url)
    assert page.context["tutor_history"][-1].text == script
    assert script not in page.text
    assert "&lt;script&gt;" in page.text
    assert "Tutor offline" not in page.text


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


def test_effort_and_rings_follow_plan_completions(client, page_url):
    response = client.get(page_url)
    stats = response.context["plan_stats"]
    assert stats == {
        "weeks": 0.4,
        "remaining_weeks": 0.4,
        "learning_skills": 1,
        "known_skills": 1,
        "saved_minutes": 80,
        "saved_percent": 67,
    }
    react = next(skill for skill in response.context["visual_skills"] if skill.name == "React.js")
    assert (react.total, react.completed, react.percent, react.effort_percent) == (2, 0, 0, 33)
    assert (react.source_name, react.saved_minutes, react.saved_percent) == ("Vue.js", 80, 67)
    assert (react.weeks, react.full_weeks) == (0.4, 1.2)

    for count in (1, 2):
        key = response.context["plan"].progress.next.key
        response = client.post(f"{page_url}/lessons/{key}/done")
        react = next(s for s in response.context["visual_skills"] if s.name == "React.js")
        assert (react.completed, react.percent, react.remaining) == (count, count * 50, 2 - count)
        assert response.context["plan_stats"]["saved_minutes"] == 80
        assert response.context["plan_stats"]["remaining_weeks"] == (2 - count) / 5
    assert "Every session complete." in response.text

    response = client.post(f"{page_url}/lessons/{key}/undo")
    react = next(s for s in response.context["visual_skills"] if s.name == "React.js")
    assert (react.completed, react.percent) == (1, 50)


@pytest.mark.parametrize("level,total,saved", [(0, 6, 0), (2, 2, 80), (3, 0, 0)])
def test_effort_for_full_refresh_and_known_skills(client, level, total, saved):
    form = {
        **FORM,
        "goal_value": "Docker",
        "skill": ["Docker"] if level else [""],
        "level": [str(level or 3)],
    }
    url = client.post("/profiles", data=form, follow_redirects=False).headers["location"]
    response = client.get(url)
    stats = response.context["plan_stats"]
    assert stats["weeks"] == total / 5
    assert stats["saved_minutes"] == saved
    assert stats["saved_percent"] == (67 if saved else 0)
    assert stats["learning_skills"] == bool(total)
    skill = response.context["visual_skills"][0]
    assert skill.total == total
    assert skill.saved_minutes == saved
    if not total:
        assert "Nothing to learn for this goal." in response.text
        assert response.context["path_stages"] == []
        assert "No sessions needed for this path." in response.text
        assert "No sessions to schedule." in response.text
        response = client.post(f"{url}/gap", data={"skill": "Docker", "action": "remove"})
        assert response.context["plan_stats"]["saved_minutes"] == 0
        assert "Your path starts here." in response.text
        assert response.context["path_stages"] == []
    count = response.context["plan_stats"]["known_skills"]
    noun = "foundation" if count == 1 else "foundations"
    assert f"{count} {noun} already known" in response.text


def test_role_effort_excludes_known_foundations_from_savings(client):
    form = {
        "name": "Backend path",
        "goal_kind": "role",
        "goal_value": "Backend developer (Python)",
        "skill": ["Python", "SQL", "MySQL", "Django", "Git", "Linux", "API"],
        "level": ["4", "3", "3", "3", "3", "3", "3"],
    }
    url = client.post("/profiles", data=form, follow_redirects=False).headers["location"]
    response = client.get(url)
    assert response.context["plan"].progress.total == 16
    assert response.context["plan_stats"] == {
        "weeks": 3.2,
        "remaining_weeks": 3.2,
        "learning_skills": 4,
        "known_skills": 5,
        "saved_minutes": 160,
        "saved_percent": 33,
    }
    assert 'data-role-skills="Backend developer (Python)"' in response.text
    assert "5 foundations already known" in response.text
    assert "Django → FastAPI" in response.text
    assert "MySQL → PostgreSQL" in response.text


@pytest.mark.parametrize("completed_sessions", [0, 1, 2])
def test_header_shows_plan_metrics_without_now_studying(client, page_url, completed_sessions):
    for _ in range(completed_sessions):
        key = re.search(r"/lessons/([^/\"]+)/done", client.get(page_url).text)[1]
        client.post(f"{page_url}/lessons/{key}/done")
    html = client.get(page_url).text
    header = html.split('id="profile-header"', 1)[1].split("</header>", 1)[0]
    assert [
        (value, label.strip())
        for value, label in re.findall(
            r'<div class="kpi"><strong>(.*?)</strong><small>([^<]+)', header
        )
    ] == [
        ("0.4 wk", "Total plan length"),
        ("1", "Skills to learn"),
        ("1 h 20 min", "Saved by what you already know"),
    ]
    assert "2 \u00d7 20-minute sessions · 5 weekdays / week" not in header
    assert "now-studying" not in html
    assert "Now studying" not in header


def test_explanations_are_cached_per_profile_and_skill_and_render_plain_text(client, page_url):
    note_text = "First line.\n\nSecond line <keep this>."
    task = "Try one thing.\nThen another."
    answer = {"note": note_text, "task": task}
    calls = 0

    def model(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"message": {"content": json.dumps(answer)}})

    app.dependency_overrides[get_tutor] = lambda: Tutor(
        httpx.Client(base_url="http://model.test", transport=httpx.MockTransport(model))
    )
    endpoint = f"{page_url}/tutor/notes/9"
    first = client.post(endpoint)
    assert first.status_code == 200
    assert escape(note_text) in first.text
    assert task in first.text
    assert "Try this" not in first.text
    assert "<h" not in first.text
    client.get(page_url)  # a full page render does not invalidate the first explanation
    assert client.post(endpoint).text == first.text
    profile_id = page_url.rsplit("/", 1)[1]
    assert client.post(f"/api/profiles/{profile_id}/tutor/notes/9").json()["text"] == note_text
    assert calls == 1

    client.post(f"{page_url}/gap", data={"skill": "Docker", "action": "add"})
    assert client.post(f"{page_url}/tutor/notes/13").status_code == 200
    other = client.post("/profiles", data=FORM, follow_redirects=False).headers["location"]
    assert client.post(f"{other}/tutor/notes/9").status_code == 200
    assert calls == 3  # neither another skill nor another profile shares the cache entry
    client.post(f"{page_url}/gap", data={"skill": "React.js", "action": "remove"})
    assert client.post(endpoint).status_code == 422  # cached notes still validate path membership
    assert calls == 3


def test_offline_explanation_stays_cached_if_the_tutor_recovers(client, page_url):
    endpoint = f"{page_url}/tutor/notes/9"
    first = client.post(endpoint)
    with patch.object(
        Tutor, "transfer_note", side_effect=AssertionError("must use cached fallback")
    ):
        assert client.post(endpoint).text == first.text


def test_completed_session_uses_recorded_date_during_future_preview_and_undo(client, page_url):
    recorded = date(2026, 12, 4)
    key = client.get(page_url).context["plan"].progress.next.key
    with patch("bridge.web.date") as clock:
        clock.today.return_value = recorded
        assert client.post(f"{page_url}/lessons/{key}/done").status_code == 200
    html = client.get(f"{page_url}/plan?today=2027-01-15").text
    rows = re.findall(r'<li class="session-row.*?</li>', html, re.S)
    assert 'class="session-date completed-date"' in rows[0]
    assert '<time datetime="2026-12-04" aria-label="Completed 04 December 2026">' in rows[0]
    assert "Fri<strong>04</strong>Dec" in rows[0]
    assert 'datetime="2027-01-15"' in rows[1]
    assert "completed-date" not in rows[1]
    response = client.post(f"{page_url}/lessons/{key}/undo")
    assert "completed-date" not in response.text


@pytest.mark.parametrize("suffix", ["", "/plan"])
def test_learning_path_renders_both_views_with_focus_links_and_month_bounds(
    client, page_url, suffix
):
    response = client.get(f"{page_url}{suffix}?today=2027-01-29")
    path = response.text.split('id="learning-path"', 1)[1]
    assert 'data-path-switch role="group" aria-label="Learning path view" hidden' in path
    assert 'aria-label="List view" title="List view" aria-pressed="true"' in path
    assert 'aria-label="Calendar view" title="Calendar view" aria-pressed="false"' in path
    assert 'href="#i-list"' in path and 'href="#i-calendar"' in path
    assert '<div id="path-list">' in path and '<ol class="sessions">' in path
    assert '<div id="path-calendar" data-start-month="0" hidden>' in path
    assert 'aria-label="January 2027"' in path and 'aria-label="February 2027"' in path
    assert 'aria-label="Previous month" title="Previous month" disabled' in path
    assert 'aria-label="Next month" title="Next month" disabled' in path
    assert 'datetime="2027-01-29" aria-label="Friday, 29 January 2027" aria-current="date"' in path
    lesson = response.context["shown_lesson"]
    calendar = path.split('id="path-calendar"', 1)[1]
    assert escape(lesson.title, quote=True) in calendar
    assert f"Session {lesson.number}" in calendar and lesson.skill_name in calendar
    assert (
        f'href="{page_url}?focus={lesson.skill_id}" '
        f'hx-get="{page_url}/plan?focus={lesson.skill_id}" hx-target="#plan" '
        f'hx-push-url="{page_url}?focus={lesson.skill_id}"' in calendar
    )
    assert [month.date for month in response.context["calendar_months"]] == [
        date(2027, 1, 1),
        date(2027, 2, 1),
    ]


def test_calendar_completed_chips_and_initial_month_follow_completion_and_next_session(
    client, page_url
):
    first = client.get(page_url).context["plan"].progress.next
    with patch("bridge.web.date") as clock:
        clock.today.return_value = date(2026, 12, 5)
        client.post(f"{page_url}/lessons/{first.key}/done")
    response = client.get(f"{page_url}/plan?today=2027-01-15")
    assert response.context["calendar_start"] == 1
    calendar = response.text.split('id="path-calendar"', 1)[1]
    assert (
        'class="calendar-month" data-calendar-month hidden aria-label="December 2026"' in calendar
    )
    assert 'class="calendar-month" data-calendar-month aria-label="January 2027"' in calendar
    assert 'class="badge skip calendar-session completed"' in calendar
    assert 'aria-label="Completed: ' in calendar and 'href="#i-check"' in calendar
    first_day = next(
        day for week in response.context["calendar_months"][0].weeks for day in week if day.sessions
    )
    assert first_day.date == date(2026, 12, 5)
    assert first_day.sessions == (first,)
    last = response.context["shown_lesson"]
    client.post(f"{page_url}/lessons/{last.key}/done")
    finished = client.get(f"{page_url}/plan?today=2027-01-15")
    assert finished.context["calendar_start"] == len(finished.context["calendar_months"]) - 1


@pytest.mark.parametrize("completed_count", [3, 4, 6])
def test_calendar_collapses_only_sessions_after_the_first_three(
    client, db, multi_skill_url, completed_count
):
    docker = load_graph().find("Docker").id
    response = client.get(f"{multi_skill_url}?focus={docker}")
    topic = [lesson for lesson in response.context["plan"].lessons if lesson.skill_id == docker]
    profile = response.context["profile"]
    for lesson in topic[:completed_count]:
        services.complete_lesson(db, profile, lesson.key, date(2026, 12, 5))
    response = client.get(f"{multi_skill_url}/plan?today=2026-12-07")
    calendar = response.text.split('id="path-calendar"', 1)[1]
    day = calendar.split('datetime="2026-12-05"', 1)[1].split("</div>", 1)[0]
    assert day.count('class="badge skip calendar-session completed"') == completed_count
    assert day.count("data-calendar-extra hidden") == completed_count - 3
    for lesson in topic[:completed_count]:
        assert escape(f"Docker · Session {lesson.number}: {lesson.title}", quote=True) in day
    if completed_count > 3:
        assert (
            f'data-calendar-more="{completed_count - 3}" aria-expanded="false">'
            f"+{completed_count - 3} more</button>" in day
        )
    else:
        assert "data-calendar-more" not in day


def test_profile_cards_and_chat_keep_existing_actions(client, page_url):
    html = client.get(page_url).text
    header = html.split('id="profile-header"', 1)[1].split("</header>", 1)[0]
    assert header.index('class="profile-name-row"') < header.index("Edit skills and goal")
    assert header.index('class="goal-description"') < header.index("Total plan length")
    assert 'class="card metrics"' not in html
    metrics = header.split('aria-label="Path summary"', 1)[1].split("</section>", 1)[0]
    assert metrics.count('class="kpi"') == 3
    assert "<strong>0.4 wk</strong><small>Total plan length</small>" in metrics
    assert "<strong>1</strong><small>Skills to learn</small>" in metrics
    assert "Saved by what you already know" in metrics
    assert "2 \u00d7 20-minute sessions · 5 weekdays / week" not in metrics
    assert header.count("Total plan length") == 1
    route = html.split('id="route"', 1)[1].split("</section>", 1)[0]
    assert 'class="effort"' not in route
    assert "instead of" not in route
    assert 'id="path-tutor"' not in html
    dialog = html.split("<dialog ", 1)[1].split("</dialog>", 1)[0]
    assert 'id="tutor-chat" aria-labelledby="tutor-chat-title"' in dialog
    assert 'aria-label="Ask the tutor" aria-haspopup="dialog"' in html
    assert 'aria-label="Close tutor"' in dialog
    assert (
        f'hx-post="{page_url}/tutor/argue" hx-target="#tutor-reply" hx-swap="beforeend"' in dialog
    )
    assert 'name="message"' in dialog
    assert 'href="#i-brain"' in dialog


def test_project_skill_reader_is_reachable_inside_chat(client):
    form = {**FORM, "goal_kind": "project", "goal_value": "A shop in React.js"}
    url = client.post("/profiles", data=form, follow_redirects=False).headers["location"]
    dialog = client.get(url).text.split("<dialog ", 1)[1].split("</dialog>", 1)[0]
    assert f'hx-post="{url}/tutor/project" hx-target="#project-read"' in dialog
    assert 'id="project-read"' in dialog


def test_radar_lists_every_skill_for_a_large_plan(client):
    form = {**FORM, "goal_kind": "role", "goal_value": "Backend developer (Python)"}
    url = client.post("/profiles", data=form, follow_redirects=False).headers["location"]
    response = client.get(url)
    skills = response.context["visual_skills"]
    assert len(skills) > 6
    levels = response.text.split('<ul class="skill-radar-levels">', 1)[1].split("</ul>", 1)[0]
    assert levels.count("<li ") == len(skills)
    assert all(f"<strong>{skill.name}</strong>" in levels for skill in skills)
    assert "skill-radar-pages" not in response.text
