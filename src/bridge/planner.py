"""Pure planning logic: goal -> gap -> 20-minute lessons -> progress, schedule and path diffs."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence, Set
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum
from functools import cache
from importlib.resources import files
from itertools import count, takewhile

from bridge.graph import SkillGraph

SESSION_MINUTES = 20
SOLID_LEVEL = 3  # level 1-5; from here a skill counts as known

FULL_STEPS = (
    "Core concepts and vocabulary",
    "Install, set up and run a hello world",
    "Main building blocks",
    "Idiomatic patterns and common pitfalls",
    "Build a small exercise",
    "Review: explain it back in your own words",
)


class InvalidInputError(ValueError):
    """Input that names no known role or skill; shown to the user, not a bug."""


class Transfer(StrEnum):
    FULL = "full"  # learn from scratch
    SHORT = "short"  # refresh, or learn the differences from a related skill
    SKIP = "skip"  # already known

    @property
    def sessions(self) -> int:
        # shortcut: fixed session counts per transfer class; upgrade to per-skill sizes if needed
        return {Transfer.FULL: len(FULL_STEPS), Transfer.SHORT: 2, Transfer.SKIP: 0}[self]


class GoalKind(StrEnum):
    ROLE = "role"
    STACK = "stack"
    PROJECT = "project"


@dataclass(frozen=True, slots=True)
class GapItem:
    skill_id: int
    name: str
    transfer: Transfer
    reason: str
    bridge_from: int | None = None  # the known skill that makes this one shorter

    @property
    def sessions(self) -> int:
        return self.transfer.sessions


@dataclass(frozen=True, slots=True)
class Lesson:
    """One 20-minute session.

    `key` stays stable when the path is rebuilt, and changes when the lesson's content does
    (another transfer class or bridge skill), so old progress never marks a new lesson done.
    """

    key: str
    skill_id: int
    skill_name: str
    number: int
    total: int
    title: str


@dataclass(frozen=True, slots=True)
class Progress:
    done: int
    total: int
    next: Lesson | None
    finished_skills: tuple[int, ...]

    @property
    def percent(self) -> int:
        return round(100 * self.done / self.total) if self.total else 100

    @property
    def minutes_left(self) -> int:
        return (self.total - self.done) * SESSION_MINUTES


@dataclass(frozen=True, slots=True)
class PathDiff:
    """What changed between two versions of a path, per skill."""

    added: tuple[str, ...]
    removed: tuple[str, ...]
    reshaped: tuple[str, ...]  # same skill, different lessons (count or content)
    lost_done: int  # completed lessons that no longer exist in the new path

    @property
    def changed(self) -> bool:
        return bool(self.added or self.removed or self.reshaped)


# --- goal and gap -------------------------------------------------------------------------


@cache
def load_roles() -> dict[str, list[str]]:
    return json.loads(files("bridge.data").joinpath("roles.json").read_text("utf-8"))


def role_skill_ids(graph: SkillGraph, role: str) -> list[int]:
    return [skill.id for name in load_roles()[role] if (skill := graph.find(name))]


@cache
def load_families() -> dict[str, list[str]]:
    """Skills that solve the same problem, so knowing one shortens another.

    The graph alone is too coarse for this: React.js and Node.js share a parent but little else.
    """
    return json.loads(files("bridge.data").joinpath("families.json").read_text("utf-8"))


def families_of(graph: SkillGraph, skill_id: int) -> Iterator[tuple[str, set[int]]]:
    """(family name, ids of the other members) for every family the skill belongs to."""
    name = graph[skill_id].name
    for family, members in load_families().items():
        if name in members:
            yield family, {s.id for m in members if (s := graph.find(m))} - {skill_id}


def skills_mentioned(graph: SkillGraph, text: str) -> list[int]:
    """Skills named in free text, in order of first mention."""
    # shortcut: whole-name matching only; the LLM tutor can extract implied skills later
    text = text.casefold()
    found = {
        skill.id: match.start()
        for skill in graph
        if (match := re.search(rf"(?<![\w.]){re.escape(skill.name.casefold())}(?!\w)", text))
    }
    return sorted(found, key=found.__getitem__)


def resolve_goal(graph: SkillGraph, kind: GoalKind, value: str) -> list[int]:
    """Skill ids a goal asks for. Raises InvalidInputError when it names nothing we know."""
    match kind:
        case GoalKind.ROLE:
            if value not in load_roles():
                raise InvalidInputError(f"unknown role: {value!r}")
            return role_skill_ids(graph, value)
        case GoalKind.STACK:
            if not (skill := graph.find(value)):
                raise InvalidInputError(f"unknown skill: {value!r}")
            return [skill.id]
        case GoalKind.PROJECT:
            if not (ids := skills_mentioned(graph, value)):
                raise InvalidInputError(
                    "the project description names no skill from the skill graph"
                )
            return ids


def required_skills(graph: SkillGraph, goal_ids: Iterable[int]) -> list[int]:
    """Goal skills plus every ancestor they build on, parents first."""
    return graph.order(a for goal in goal_ids for a in [*graph.ancestors(goal), goal])


def classify(graph: SkillGraph, skill_id: int, levels: Mapping[int, int]) -> GapItem:
    """Decide how much of one skill the user still needs, given their skill levels."""
    name = graph[skill_id].name
    level = levels.get(skill_id, 0)
    if level >= SOLID_LEVEL:
        return GapItem(skill_id, name, Transfer.SKIP, f"You already know {name} (level {level}).")
    if level:
        return GapItem(skill_id, name, Transfer.SHORT, f"Refresh {name}: you are at level {level}.")

    solid = {known for known, lvl in levels.items() if lvl >= SOLID_LEVEL and known in graph}
    if child := min((k for k in solid if graph.is_ancestor(skill_id, k)), default=None):
        return GapItem(
            skill_id,
            name,
            Transfer.SHORT,
            f"You use {graph[child].name}, which is built on {name}; fill the gaps.",
            child,
        )
    for family, relatives in families_of(graph, skill_id):
        if relative := min(relatives & solid, default=None):
            return GapItem(
                skill_id,
                name,
                Transfer.SHORT,
                f"You know {graph[relative].name}; {name} is another of the {family}, "
                "so learn the differences.",
                relative,
            )
    return GapItem(skill_id, name, Transfer.FULL, f"{name} is new to you.")


def analyze_gap(
    graph: SkillGraph,
    levels: Mapping[int, int],
    goal_ids: Iterable[int],
    *,
    added: Iterable[int] = (),
    removed: Iterable[int] = (),
    order: Sequence[int] = (),
) -> list[GapItem]:
    """Every skill the goal needs, in learning order, each with its transfer class.

    `added` and `removed` are the user's manual edits to the gap; added skills bring their
    ancestors along, removed ones are dropped even when the goal needs them. `order` is the
    user's preferred order; skills it does not list keep their place after it, and the graph
    has the last word, so a skill never comes before one it builds on.
    """
    removed = set(removed)
    rank = {skill_id: i for i, skill_id in enumerate(order)}
    needed = required_skills(graph, [*goal_ids, *added])
    needed = graph.order(sorted(needed, key=lambda skill_id: rank.get(skill_id, len(rank))))
    return [classify(graph, skill_id, levels) for skill_id in needed if skill_id not in removed]


def path_skills(gap: Iterable[GapItem]) -> list[int]:
    """Skills that still have lessons, in path order: the part of the path a user can reorder."""
    return [item.skill_id for item in gap if item.sessions]


def builds_on(graph: SkillGraph, skill_ids: Sequence[int]) -> list[tuple[int, int]]:
    """(ancestor, descendant) pairs within the given skills."""
    present = set(skill_ids)
    return [(a, s) for s in skill_ids for a in graph.ancestors(s) if a in present]


def move_first(graph: SkillGraph, path: Sequence[int], first: Iterable[int]) -> list[int]:
    """The path with `first` moved as early as the graph allows; the rest keep their order."""
    return graph.order([*(s for s in first if s in path), *path])


def order_problems(graph: SkillGraph, path: Sequence[int], proposal: Sequence[int]) -> list[str]:
    """Why a proposed order cannot be applied to the path; empty when it can."""
    if sorted(proposal) != sorted(path):
        return ["a new order must list exactly the skills of the current path, once each"]
    return [
        f"{graph[later].name} builds on {graph[first].name}, so {graph[first].name} comes first"
        for first, later in graph.order_violations(list(proposal))
    ]


# --- lessons, progress, schedule ----------------------------------------------------------


def lesson_titles(graph: SkillGraph, item: GapItem) -> list[str]:
    if item.transfer is Transfer.FULL:
        return list(FULL_STEPS)
    if item.bridge_from is not None:
        known = graph[item.bridge_from].name
        return [
            f"Map what you know from {known} onto {item.name}",
            f"Rebuild a small {known} example in {item.name}",
        ]
    return ["Refresh the core ideas", "Hands-on refresher exercise"][: item.sessions]


def lesson_key(item: GapItem, number: int) -> str:
    return f"{item.skill_id}:{item.transfer}:{item.bridge_from or 0}:{number}"


def build_lessons(graph: SkillGraph, gap: Iterable[GapItem]) -> list[Lesson]:
    return [
        Lesson(lesson_key(item, n), item.skill_id, item.name, n, item.sessions, title)
        for item in gap
        for n, title in enumerate(lesson_titles(graph, item), start=1)
    ]


def progress(lessons: Sequence[Lesson], done: Set[str]) -> Progress:
    per_skill = Counter(lesson.skill_id for lesson in lessons)
    done_per_skill = Counter(lesson.skill_id for lesson in lessons if lesson.key in done)
    return Progress(
        done=sum(done_per_skill.values()),
        total=len(lessons),
        next=next((lesson for lesson in lessons if lesson.key not in done), None),
        finished_skills=tuple(s for s, n in per_skill.items() if done_per_skill[s] == n),
    )


def study_days(start: date) -> Iterator[date]:
    """Weekdays from `start` on: the 20 minutes before standup."""
    return (day for day in (start + timedelta(n) for n in count()) if day.weekday() < 5)


def schedule(lessons: Sequence[Lesson], done: Set[str], start: date) -> list[tuple[date, Lesson]]:
    """Remaining lessons, one per study day from `start`.

    It always starts from today, so missed days shift the dates instead of piling up.
    """
    remaining = (lesson for lesson in lessons if lesson.key not in done)
    return list(zip(study_days(start), remaining, strict=False))  # days never end


def missed_days(last_done: date | None, today: date) -> int:
    """Study days skipped between the last completed lesson and today."""
    if last_done is None:
        return 0
    between = takewhile(lambda day: day < today, study_days(last_done + timedelta(1)))
    return sum(1 for _ in between)


def _keys_by_skill(lessons: Sequence[Lesson]) -> dict[int, tuple[str, ...]]:
    grouped: dict[int, list[str]] = {}
    for lesson in lessons:
        grouped.setdefault(lesson.skill_id, []).append(lesson.key)
    return {skill_id: tuple(keys) for skill_id, keys in grouped.items()}


def diff_paths(old: Sequence[Lesson], new: Sequence[Lesson], done: Set[str]) -> PathDiff:
    names = {lesson.skill_id: lesson.skill_name for lesson in [*old, *new]}
    before, after = _keys_by_skill(old), _keys_by_skill(new)
    new_keys = {lesson.key for lesson in new}
    return PathDiff(
        added=tuple(names[s] for s in after if s not in before),
        removed=tuple(names[s] for s in before if s not in after),
        reshaped=tuple(names[s] for s in after if s in before and before[s] != after[s]),
        lost_done=sum(1 for lesson in old if lesson.key in done and lesson.key not in new_keys),
    )
