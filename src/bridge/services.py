"""Use cases: load a profile from the DB, run the pure planner on it, apply changes."""

from dataclasses import dataclass
from datetime import date
from threading import Lock

from sqlmodel import Session

from bridge.data import load_graph
from bridge.models import Completion, GapAction, GapEdit, Profile, ProfileIn, ProfileSkill
from bridge.planner import (
    GapItem,
    GoalKind,
    InvalidInputError,
    Lesson,
    PathDiff,
    Progress,
    analyze_gap,
    build_lessons,
    diff_paths,
    missed_days,
    order_problems,
    path_skills,
    progress,
    resolve_goal,
    schedule,
)
from bridge.tutor import Note, OrderReply, ProjectRead, Tutor

_notes: dict[tuple[int | None, int], Note] = {}
_notes_lock = Lock()


@dataclass(frozen=True, slots=True)
class Plan:
    gap: list[GapItem]
    lessons: list[Lesson]
    done: frozenset[str]
    progress: Progress
    schedule: list[tuple[date, Lesson]]
    missed_days: int


def skill_levels(profile: Profile) -> dict[int, int]:
    return {skill.skill_id: skill.level for skill in profile.skills}


def build_gap(profile: Profile) -> list[GapItem]:
    graph = load_graph()
    return analyze_gap(
        graph,
        skill_levels(profile),
        resolve_goal(graph, profile.goal_kind, profile.goal_value),
        added=profile.added,
        removed=profile.removed,
        order=profile.order,
    )


def build_plan(profile: Profile, today: date) -> Plan:
    graph = load_graph()
    gap = build_gap(profile)
    lessons = build_lessons(graph, gap)
    done = frozenset(c.lesson_key for c in profile.completions)
    last_done = max((c.completed_on for c in profile.completions), default=None)
    return Plan(
        gap=gap,
        lessons=lessons,
        done=done,
        progress=progress(lessons, done),
        schedule=schedule(lessons, done, today),
        missed_days=missed_days(last_done, today),
    )


def _check_skills(skill_ids: list[int]) -> None:
    graph = load_graph()
    if unknown := [s for s in skill_ids if s not in graph]:
        raise InvalidInputError(f"unknown skill ids: {unknown}")


def _validate(data: ProfileIn) -> None:
    _check_skills([s.skill_id for s in data.skills])
    resolve_goal(load_graph(), data.goal_kind, data.goal_value)


def _skills(data: ProfileIn) -> list[ProfileSkill]:
    latest = {s.skill_id: s for s in data.skills}  # a repeated skill keeps its last entry
    return [ProfileSkill(**s.model_dump()) for s in latest.values()]


def create_profile(db: Session, data: ProfileIn) -> Profile:
    _validate(data)
    profile = Profile(name=data.name, goal_kind=data.goal_kind, goal_value=data.goal_value)
    profile.skills = _skills(data)
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


def delete_profile(db: Session, profile: Profile) -> None:
    with _notes_lock:
        # SQLite foreign keys are disabled; delete children explicitly in this transaction.
        for child in [*profile.skills, *profile.completions]:
            db.delete(child)
        db.delete(profile)
        db.commit()
        for key in [key for key in _notes if key[0] == profile.id]:
            del _notes[key]


@dataclass(frozen=True, slots=True)
class Change:
    diff: PathDiff
    plan: Plan


@dataclass(frozen=True, slots=True)
class LessonDone:
    completed: Lesson
    skill_finished: bool
    plan: Plan


def _save(db: Session, profile: Profile) -> None:
    db.add(profile)
    db.commit()
    db.refresh(profile)


def _save_and_diff(db: Session, profile: Profile, before: Plan, today: date) -> Change:
    _save(db, profile)
    after = build_plan(profile, today)
    return Change(diff_paths(before.lessons, after.lessons, before.done), after)


def update_profile(db: Session, profile: Profile, data: ProfileIn, today: date) -> Change:
    _validate(data)
    before = build_plan(profile, today)
    profile.skills = []
    db.flush()  # delete-orphan frees the (profile_id, skill_id) keys before re-adding them
    profile.name, profile.goal_kind, profile.goal_value = data.name, data.goal_kind, data.goal_value
    profile.skills = _skills(data)
    return _save_and_diff(db, profile, before, today)


def edit_gap(db: Session, profile: Profile, edit: GapEdit, today: date) -> Change:
    _check_skills([edit.skill_id])
    before = build_plan(profile, today)
    added = [s for s in profile.added if s != edit.skill_id]
    removed = [s for s in profile.removed if s != edit.skill_id]
    match edit.action:
        case GapAction.ADD:
            added.append(edit.skill_id)
        case GapAction.REMOVE:
            removed.append(edit.skill_id)
    profile.added, profile.removed = added, removed  # new lists so the JSON columns are saved
    return _save_and_diff(db, profile, before, today)


def complete_lesson(db: Session, profile: Profile, key: str, today: date) -> LessonDone:
    lessons = build_plan(profile, today).lessons
    lesson = next((lesson for lesson in lessons if lesson.key == key), None)
    if lesson is None:
        raise InvalidInputError(f"no lesson {key!r} in the current path")
    if key not in {c.lesson_key for c in profile.completions}:
        profile.completions.append(Completion(lesson_key=key, completed_on=today))
        _save(db, profile)
    plan = build_plan(profile, today)
    return LessonDone(lesson, lesson.skill_id in plan.progress.finished_skills, plan)


def undo_lesson(db: Session, profile: Profile, key: str, today: date) -> Plan:
    for completion in profile.completions:
        if completion.lesson_key == key:
            db.delete(completion)
    db.commit()
    db.refresh(profile)
    return build_plan(profile, today)


# --- order and tutor -----------------------------------------------------------------------


def set_order(db: Session, profile: Profile, order: list[int], today: date) -> Plan:
    """Apply a new order of the path's skills (checked against the graph); [] resets it."""
    path = path_skills(build_gap(profile))
    if order and (problems := order_problems(load_graph(), path, order)):
        raise InvalidInputError("; ".join(problems))
    profile.order = list(order)  # a new list so the JSON column is saved
    _save(db, profile)
    return build_plan(profile, today)


def explain(profile: Profile, skill_id: int, tutor: Tutor) -> Note:
    gap = build_gap(profile)
    if (item := next((i for i in gap if i.skill_id == skill_id and i.sessions), None)) is None:
        raise InvalidInputError(f"skill {skill_id} has no lessons in the current path")
    key = (profile.id, skill_id)
    with _notes_lock:
        if key not in _notes:
            _notes[key] = tutor.transfer_note(load_graph(), item, skill_levels(profile))
        return _notes[key]


def argue(profile: Profile, message: str, tutor: Tutor) -> OrderReply:
    return tutor.argue(load_graph(), build_gap(profile), message)


def read_project(profile: Profile, tutor: Tutor) -> ProjectRead:
    """Skills the project goal implies; the user adds the ones they want as gap edits."""
    if profile.goal_kind != GoalKind.PROJECT:
        raise InvalidInputError("only a project goal has a description to read")
    exclude = {item.skill_id for item in build_gap(profile)} | skill_levels(profile).keys()
    return tutor.read_project(load_graph(), profile.goal_value, exclude)
