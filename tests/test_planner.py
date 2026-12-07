from datetime import date

import pytest

from bridge.data import POPULAR_ROLES, load_families, load_graph, load_roles
from bridge.graph import SkillGraph
from bridge.planner import (
    GoalKind,
    InvalidInputError,
    Transfer,
    analyze_gap,
    build_lessons,
    diff_paths,
    earned_level,
    missed_days,
    move_first,
    order_problems,
    progress,
    resolve_goal,
    role_skill_ids,
    schedule,
    skills_mentioned,
)


@pytest.fixture
def graph() -> SkillGraph:
    return load_graph()


def sid(graph: SkillGraph, name: str) -> int:
    return graph.find(name).id


def by_name(graph, gap):
    return {graph[item.skill_id].name: item for item in gap}


def test_goal_pulls_in_ancestors_in_order(graph):
    gap = analyze_gap(graph, {}, [sid(graph, "Next.js")])
    assert [graph[i.skill_id].name for i in gap] == ["JavaScript", "Node.js", "Next.js"]
    assert all(i.transfer is Transfer.FULL for i in gap)


def test_known_skill_is_skipped_and_weak_one_is_short(graph):
    levels = {sid(graph, "JavaScript"): 4, sid(graph, "Node.js"): 1}
    gap = by_name(graph, analyze_gap(graph, levels, [sid(graph, "Next.js")]))
    assert gap["JavaScript"].transfer is Transfer.SKIP
    assert gap["Node.js"].transfer is Transfer.SHORT
    assert gap["Next.js"].transfer is Transfer.FULL


def test_family_member_gives_transfer_credit(graph):
    levels = {sid(graph, "Vue.js"): 4, sid(graph, "JavaScript"): 4}
    gap = by_name(
        graph, analyze_gap(graph, levels, [sid(graph, "React.js"), sid(graph, "Node.js")])
    )
    assert gap["React.js"].transfer is Transfer.SHORT
    assert gap["React.js"].bridge_from == sid(graph, "Vue.js")
    assert gap["React.js"].sessions < Transfer.FULL.sessions
    assert gap["Node.js"].transfer is Transfer.FULL  # a graph sibling of Vue.js, but unrelated


def test_known_child_shortens_its_parent(graph):
    gap = by_name(graph, analyze_gap(graph, {sid(graph, "Django"): 4}, [sid(graph, "Flask")]))
    assert gap["Python"].transfer is Transfer.SHORT
    assert gap["Python"].bridge_from == sid(graph, "Django")
    assert gap["Flask"].transfer is Transfer.SHORT  # both Python web frameworks


def test_language_family_transfer(graph):
    gap = by_name(graph, analyze_gap(graph, {sid(graph, "Java"): 5}, [sid(graph, "C#")]))
    assert gap["C#"].transfer is Transfer.SHORT
    assert gap[".NET"].transfer is Transfer.FULL


@pytest.mark.parametrize("family", list(load_families()))
def test_every_family_names_known_skills(graph, family):
    assert all(graph.find(name) for name in load_families()[family])


def test_manual_add_and_remove(graph):
    gap = analyze_gap(
        graph,
        {},
        [sid(graph, "Next.js")],
        added=[sid(graph, "Docker")],
        removed=[sid(graph, "Node.js")],
    )
    names = [graph[i.skill_id].name for i in gap]
    assert "Docker" in names
    assert "Node.js" not in names


@pytest.mark.parametrize("role", list(load_roles()))
def test_every_role_resolves_to_known_skills(graph, role):
    assert len(role_skill_ids(graph, role)) == len(load_roles()[role])
    assert set(load_roles()[role]) <= {skill.name for skill in graph}


def test_popular_roles_are_exactly_the_original_seven():
    assert len(POPULAR_ROLES) == 7
    assert set(POPULAR_ROLES) == {
        "Backend developer (Python)",
        "Frontend developer (React)",
        "Full-stack developer (Node.js)",
        "DevOps engineer",
        "AI engineer",
        "Mobile developer (Flutter)",
        "QA automation engineer",
    }
    assert set(POPULAR_ROLES) <= load_roles().keys()


@pytest.mark.parametrize("role", [role for role in load_roles() if role not in POPULAR_ROLES])
def test_new_role_builds_a_nonempty_plan(graph, role):
    goals = resolve_goal(graph, GoalKind.ROLE, role)
    assert build_lessons(graph, analyze_gap(graph, {}, goals))


# --- goals, lessons, progress, schedule, diff ---------------------------------------------

MONDAY = date(2026, 12, 7)


def test_project_text_finds_skills_in_mention_order(graph):
    text = "A Next.js shop on PostgreSQL, deployed with Docker. Not Java, but JavaScript."
    names = [graph[i].name for i in skills_mentioned(graph, text)]
    assert names == ["Next.js", "PostgreSQL", "Docker", "Java", "JavaScript"]


def test_resolve_goal_rejects_unknown_input(graph):
    with pytest.raises(InvalidInputError):
        resolve_goal(graph, GoalKind.STACK, "COBOL")
    with pytest.raises(InvalidInputError):
        resolve_goal(graph, GoalKind.ROLE, "Astronaut")
    with pytest.raises(InvalidInputError):
        resolve_goal(graph, GoalKind.PROJECT, "a nice website")


def lessons_for(graph, levels, goal):
    return build_lessons(graph, analyze_gap(graph, levels, [sid(graph, goal)]))


def test_lessons_are_20_minute_sessions_per_transfer_class(graph):
    lessons = lessons_for(graph, {sid(graph, "Vue.js"): 4, sid(graph, "JavaScript"): 4}, "React.js")
    react, vue = sid(graph, "React.js"), sid(graph, "Vue.js")
    assert [lesson.key for lesson in lessons] == [
        f"{react}:short:{vue}:1",
        f"{react}:short:{vue}:2",
    ]
    assert "Vue.js" in lessons[0].title


def test_progress_reports_next_and_finished_skills(graph):
    lessons = lessons_for(graph, {}, "Node.js")  # JavaScript (6) then Node.js (6)
    done = {lesson.key for lesson in lessons[:6]}
    state = progress(lessons, done)
    assert state.done == 6
    assert state.percent == 50
    assert state.minutes_left == 6 * 20
    assert state.next == lessons[6]
    assert state.finished_skills == (sid(graph, "JavaScript"),)
    assert progress(lessons, {lesson.key for lesson in lessons}).next is None


@pytest.mark.parametrize(
    "start,done,total,expected",
    [
        (0, 0, 6, 0),
        (0, 1, 6, 5 / 6),
        (0, 6, 6, 5),
        (0, 1, 2, 2.5),
        (1, 1, 2, 3),
        (2, 1, 2, 3.5),
        (2, 2, 2, 5),
        (4, 1, 2, 4.5),
        (4, 2, 2, 5),
        (3, 0, 0, 3),
        (4, 0, 0, 4),
        (5, 2, 2, 5),
        (0, 0, 0, 0),
    ],
)
def test_earned_level_interpolates_to_five_without_changing_known_skills(
    start, done, total, expected
):
    assert earned_level(start, done, total) == expected


def test_schedule_uses_weekdays_and_restarts_from_today(graph):
    lessons = lessons_for(graph, {}, "JavaScript")
    friday = date(2026, 12, 11)
    days = [day for day, _ in schedule(lessons, set(), friday)]
    assert days[:2] == [friday, MONDAY.replace(day=14)]  # weekend skipped
    later = schedule(lessons, {lessons[0].key}, MONDAY.replace(day=21))
    assert later[0] == (MONDAY.replace(day=21), lessons[1])  # no backlog after a gap


def test_missed_days_counts_study_days_only():
    friday = date(2026, 12, 4)
    assert missed_days(None, MONDAY) == 0
    assert missed_days(friday, MONDAY) == 0  # weekend is not a miss
    assert missed_days(friday, date(2026, 12, 9)) == 2  # Mon and Tue missed


def test_diff_paths_reports_skill_changes_and_lost_progress(graph):
    old = lessons_for(graph, {}, "Next.js")
    new = lessons_for(graph, {sid(graph, "Node.js"): 1}, "React.js")
    done = {old[0].key, old[7].key}  # one JavaScript lesson, one Node.js lesson
    diff = diff_paths(old, new, done)
    assert diff.added == ("React.js",)
    assert diff.removed == ("Node.js", "Next.js")
    assert diff.lost_done == 1
    assert diff.changed
    assert not diff_paths(old, old, done).changed


def test_new_lesson_content_does_not_inherit_old_progress(graph):
    js = {sid(graph, "JavaScript"): 4}  # pin JavaScript so only React.js changes
    old = lessons_for(graph, js, "React.js")  # React.js from scratch: 6 lessons
    new = lessons_for(graph, {**js, sid(graph, "Vue.js"): 4}, "React.js")  # bridged from Vue.js
    done = {lesson.key for lesson in old if lesson.skill_name == "React.js"}
    assert not done & {lesson.key for lesson in new}
    diff = diff_paths(old, new, done)
    assert diff.reshaped == ("React.js",)
    assert diff.lost_done == 6


def test_same_size_but_different_bridge_counts_as_reshaped(graph):
    js = {sid(graph, "JavaScript"): 4}
    old = lessons_for(graph, {**js, sid(graph, "Vue.js"): 4}, "React.js")
    new = lessons_for(graph, {**js, sid(graph, "jQuery"): 4}, "React.js")
    assert diff_paths(old, new, set()).reshaped == ("React.js",)


# --- user order -----------------------------------------------------------------------------


def test_user_order_is_kept_where_the_graph_allows_it(graph):
    docker, next_js, node = sid(graph, "Docker"), sid(graph, "Next.js"), sid(graph, "Node.js")
    goal = [next_js]

    def names(order):
        gap = analyze_gap(graph, {}, goal, added=[docker], order=order)
        return [graph[i.skill_id].name for i in gap]

    assert names([docker])[0] == "Docker"
    assert names([next_js, node]).index("Node.js") < names([next_js, node]).index("Next.js")


def test_order_problems_explain_what_the_graph_forbids(graph):
    js, node, docker = sid(graph, "JavaScript"), sid(graph, "Node.js"), sid(graph, "Docker")
    path = [js, node, docker]
    assert order_problems(graph, path, [docker, js, node]) == []
    assert order_problems(graph, path, [node, js, docker]) == [
        "Node.js builds on JavaScript, so JavaScript comes first"
    ]
    assert order_problems(graph, path, [js, node])  # a skill went missing
    assert move_first(graph, path, [node]) == [js, node, docker]  # JavaScript stays in front
    assert move_first(graph, path, [docker]) == [docker, js, node]
