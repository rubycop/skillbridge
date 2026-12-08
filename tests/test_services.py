from datetime import date, timedelta

import pytest

from bridge import services
from bridge.data import load_graph
from bridge.models import ProfileIn
from bridge.planner import GoalKind, InvalidInputError


def test_complete_skill_and_undo_preserve_earlier_completions(db):
    today = date.today()
    profile = services.create_profile(
        db, ProfileIn(name="Demo", goal_kind=GoalKind.PROJECT, goal_value="Docker, SQL")
    )
    docker = load_graph().find("Docker").id
    lessons = services.build_plan(profile, today).lessons
    topic = [lesson for lesson in lessons if lesson.skill_id == docker]
    other = next(lesson for lesson in lessons if lesson.skill_id != docker)
    services.complete_lesson(db, profile, topic[0].key, today - timedelta(days=1))
    services.complete_lesson(db, profile, topic[1].key, today)
    services.complete_lesson(db, profile, other.key, today)
    before = {c.lesson_key: c.completed_on for c in profile.completions}

    done = services.complete_skill(db, profile, docker, today)
    keys = [lesson.key for lesson in done.completed]
    assert keys == [lesson.key for lesson in topic[2:]]
    assert docker in done.plan.progress.finished_skills
    assert done.plan.done == before.keys() | set(keys)
    assert all(c.completed_on == today for c in profile.completions if c.lesson_key in keys)
    assert {
        c.lesson_key: c.completed_on for c in profile.completions if c.lesson_key in before
    } == before
    for skill_id in (docker, -1, load_graph().find("React.js").id):
        with pytest.raises(InvalidInputError, match="no remaining lessons"):
            services.complete_skill(db, profile, skill_id, today)
    for invalid_keys in ([], [*keys, other.key], ["no-such-lesson"]):
        with pytest.raises(InvalidInputError, match="undo requires"):
            services.undo_skill(db, profile, docker, invalid_keys, today)
    assert services.build_plan(profile, today).done == done.plan.done
    services.undo_skill(db, profile, docker, keys, today)
    assert {c.lesson_key: c.completed_on for c in profile.completions} == before
    services.undo_skill(db, profile, docker, keys, today)  # Repeating Undo is harmless.
    assert {c.lesson_key: c.completed_on for c in profile.completions} == before
