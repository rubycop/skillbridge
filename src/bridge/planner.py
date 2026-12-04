"""Gap analysis: which skills a goal needs, and how much of each the user must still learn."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from importlib.resources import files

from bridge.graph import SkillGraph

SESSION_MINUTES = 20
SOLID_LEVEL = 3  # level 1-5; from here a skill counts as known


class Transfer(StrEnum):
    FULL = "full"  # learn from scratch
    SHORT = "short"  # refresh, or learn the differences from a related skill
    SKIP = "skip"  # already known

    @property
    def sessions(self) -> int:
        # shortcut: fixed session counts per transfer class; upgrade to per-skill sizes if needed

        return {Transfer.FULL: 6, Transfer.SHORT: 2, Transfer.SKIP: 0}[self]


@dataclass(frozen=True, slots=True)
class GapItem:
    skill_id: int
    transfer: Transfer
    reason: str
    bridge_from: int | None = None  # the known skill that makes this one shorter

    @property
    def sessions(self) -> int:
        return self.transfer.sessions


@cache
def load_roles() -> dict[str, list[str]]:
    return json.loads(files("bridge.data").joinpath("roles.json").read_text("utf-8"))


def role_skill_ids(graph: SkillGraph, role: str) -> list[int]:
    return [skill.id for name in load_roles()[role] if (skill := graph.find(name))]


def required_skills(graph: SkillGraph, goal_ids: Iterable[int]) -> list[int]:
    """Goal skills plus every ancestor they build on, parents first."""
    return graph.order(a for goal in goal_ids for a in [*graph.ancestors(goal), goal])


def classify(graph: SkillGraph, skill_id: int, levels: Mapping[int, int]) -> GapItem:
    """Decide how much of one skill the user still needs, given their skill levels."""
    name = graph[skill_id].name
    level = levels.get(skill_id, 0)
    if level >= SOLID_LEVEL:
        return GapItem(skill_id, Transfer.SKIP, f"You already know {name} (level {level}).")
    if level:
        return GapItem(skill_id, Transfer.SHORT, f"Refresh {name}: you are at level {level}.")

    solid = {known for known, lvl in levels.items() if lvl >= SOLID_LEVEL and known in graph}
    if child := min((k for k in solid if graph.is_ancestor(skill_id, k)), default=None):
        return GapItem(
            skill_id,
            Transfer.SHORT,
            f"You use {graph[child].name}, which is built on {name}; fill the gaps.",
            child,
        )
    parent_id = graph[skill_id].parent_id
    if parent_id is not None and (sibling := min(graph.siblings(skill_id) & solid, default=None)):
        return GapItem(
            skill_id,
            Transfer.SHORT,
            f"You know {graph[sibling].name}; {name} is its sibling under {graph[parent_id].name}, "
            "so learn the differences.",
            sibling,
        )
    return GapItem(skill_id, Transfer.FULL, f"{name} is new to you.")


def analyze_gap(
    graph: SkillGraph,
    levels: Mapping[int, int],
    goal_ids: Iterable[int],
    *,
    added: Iterable[int] = (),
    removed: Iterable[int] = (),
) -> list[GapItem]:
    """Every skill the goal needs, in learning order, each with its transfer class.

    `added` and `removed` are the user's manual edits to the gap; added skills bring their
    ancestors along, removed ones are dropped even when the goal needs them.
    """
    removed = set(removed)
    needed = required_skills(graph, [*goal_ids, *added])
    return [classify(graph, skill_id, levels) for skill_id in needed if skill_id not in removed]
