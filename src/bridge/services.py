"""Use cases: load a profile from the DB, run the pure planner on it, apply changes."""

from dataclasses import dataclass, replace
from datetime import date
from threading import Lock

from sqlmodel import Session

from bridge.data import load_graph
from bridge.models import (
    ChatRole,
    Completion,
    GapAction,
    GapEdit,
    Profile,
    ProfileIn,
    ProfileSkill,
    TutorMessage,
)
from bridge.planner import (
    GapItem,
    GoalKind,
    InvalidInputError,
    Lesson,
    PathAdjustments,
    PathDiff,
    Progress,
    analyze_gap,
    build_lessons,
    diff_paths,
    keep_started_first,
    missed_days,
    order_problems,
    path_skills,
    progress,
    resolve_goal,
    schedule,
    valid_adjustments,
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
        for child in [*profile.skills, *profile.completions, *profile.tutor_messages]:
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


@dataclass(frozen=True, slots=True)
class SkillDone:
    completed: list[Lesson]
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
    if edit.action is GapAction.REPLACE:
        if edit.replacement_id is None:
            raise InvalidInputError("a replacement skill is required")
        _check_skills([edit.replacement_id])
        graph = load_graph()
        valid = valid_adjustments(
            graph,
            path_skills(before.gap),
            skill_levels(profile),
            replace=[(graph[edit.skill_id].name, graph[edit.replacement_id].name)],
        )
        if not valid.replace:
            raise InvalidInputError(
                "replace requires a path skill and a new, not already known skill"
            )
    elif edit.replacement_id is not None:
        raise InvalidInputError("a replacement skill is only valid for replace")
    added = [s for s in profile.added if s != edit.skill_id]
    removed = [s for s in profile.removed if s != edit.skill_id]
    match edit.action:
        case GapAction.ADD:
            added.append(edit.skill_id)
        case GapAction.REMOVE:
            removed.append(edit.skill_id)
        case GapAction.REPLACE:
            removed = [s for s in removed if s != edit.replacement_id] + [edit.skill_id]
            added = [s for s in added if s != edit.replacement_id] + [edit.replacement_id]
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


def complete_skill(db: Session, profile: Profile, skill_id: int, today: date) -> SkillDone:
    plan = build_plan(profile, today)
    remaining = [
        lesson
        for lesson in plan.lessons
        if lesson.skill_id == skill_id and lesson.key not in plan.done
    ]
    if not remaining:
        raise InvalidInputError(f"skill {skill_id} has no remaining lessons in the current path")
    profile.completions.extend(
        Completion(lesson_key=lesson.key, completed_on=today) for lesson in remaining
    )
    _save(db, profile)
    return SkillDone(remaining, build_plan(profile, today))


def undo_skill(db: Session, profile: Profile, skill_id: int, keys: list[str], today: date) -> Plan:
    lessons = build_plan(profile, today).lessons
    valid_keys = {lesson.key for lesson in lessons if lesson.skill_id == skill_id}
    if not keys or not set(keys) <= valid_keys:
        raise InvalidInputError("undo requires lesson keys from this skill in the current path")
    for completion in profile.completions:
        if completion.lesson_key in keys and completion.completed_on == today:
            db.delete(completion)
    db.commit()
    db.refresh(profile)
    return build_plan(profile, today)


# --- order and tutor -----------------------------------------------------------------------


def set_order(db: Session, profile: Profile, order: list[int], today: date) -> Plan:
    """Apply a new order of the path's skills (checked against the graph); [] resets it."""
    plan = build_plan(profile, today)
    path = path_skills(plan.gap)
    if order:
        order = _started_order(plan, order)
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


def _started_skills(plan: Plan) -> set[int]:
    return {lesson.skill_id for lesson in plan.lessons if lesson.key in plan.done}


def _started_order(plan: Plan, proposal: list[int]) -> list[int]:
    path = path_skills(plan.gap)
    order = keep_started_first(path, proposal, _started_skills(plan))
    return load_graph().order(order) if order != proposal else order


def _chat_path(plan: Plan) -> list[str]:
    return [lesson.key + (":done" if lesson.key in plan.done else "") for lesson in plan.lessons]


def conversation(profile: Profile, plan: Plan) -> tuple[list[TutorMessage], OrderReply | None]:
    history = profile.tutor_messages[-50:]
    latest = history[-1] if history else None
    if latest is None or latest.role != ChatRole.TUTOR:
        return history, None
    graph = load_graph()
    path = path_skills(plan.gap)
    proposal = (
        latest.proposal if latest.path == _chat_path(plan) and latest.proposal != path else []
    )
    stored = PathAdjustments.model_validate(latest.adjustments)
    adjustments = valid_adjustments(
        graph,
        path,
        skill_levels(profile),
        add=[graph[s].name for s in stored.add if s in graph],
        remove=[graph[s].name for s in stored.remove if s in graph],
        replace=[
            (graph[a].name, graph[b].name) for a, b in stored.replace if a in graph and b in graph
        ],
    )
    if not proposal and not any(adjustments.model_dump().values()):
        return history, None
    return history, OrderReply(
        latest.text,
        tuple(proposal) or None,
        tuple(graph[s].name for s in proposal),
        latest.source,
        latest.why_offline,
        adjustments=adjustments,
    )


def argue(db: Session, profile: Profile, message: str, tutor: Tutor) -> OrderReply:
    graph = load_graph()
    plan = build_plan(profile, date.today())
    reply = tutor.argue(graph, plan.gap, message, skill_levels(profile))
    if reply.proposal:
        proposal = _started_order(plan, list(reply.proposal))
        if proposal != list(reply.proposal):
            started_ids = _started_skills(plan)
            started = [s for s in path_skills(plan.gap) if s in started_ids]
            names = ", ".join(graph[s].name for s in started)
            pinned = (
                f"{names} stays first because you already started it."
                if len(started) == 1
                else f"{names} stay first, in their current order, "
                "because you already started them."
            )
            reply = replace(
                reply,
                reply=f"{reply.reply} {pinned}",
                proposal=tuple(proposal),
                proposal_names=tuple(graph[s].name for s in proposal),
            )
        if proposal == path_skills(plan.gap):
            reply = replace(reply, proposal=None, proposal_names=())
    profile.tutor_messages.extend(
        [
            TutorMessage(role=ChatRole.USER, text=message),
            TutorMessage(
                role=ChatRole.TUTOR,
                text=reply.reply,
                source=reply.source,
                why_offline=reply.why_offline,
                proposal=list(reply.proposal or ()),
                path=_chat_path(plan),
                adjustments=reply.adjustments.model_dump(mode="json"),
            ),
        ]
    )
    _save(db, profile)
    return reply


def read_project(profile: Profile, tutor: Tutor) -> ProjectRead:
    """Skills the project goal implies; the user adds the ones they want as gap edits."""
    if profile.goal_kind != GoalKind.PROJECT:
        raise InvalidInputError("only a project goal has a description to read")
    exclude = {item.skill_id for item in build_gap(profile)} | skill_levels(profile).keys()
    return tutor.read_project(load_graph(), profile.goal_value, exclude)
