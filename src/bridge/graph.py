"""The skill graph: a forest of skills linked by `parent_id`, loaded from skills.json."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import cache
from importlib.resources import files


@dataclass(frozen=True, slots=True)
class Skill:
    id: int
    name: str
    parent_id: int | None


class SkillGraph:
    def __init__(self, skills: Iterable[Skill]) -> None:
        self._skills = {skill.id: skill for skill in skills}
        missing = {
            s.parent_id
            for s in self._skills.values()
            if s.parent_id is not None and s.parent_id not in self._skills
        }
        if missing:
            raise ValueError(f"unknown parent ids: {sorted(missing)}")
        self._by_name = {skill.name.casefold(): skill for skill in self._skills.values()}

    @classmethod
    def from_json(cls, text: str) -> SkillGraph:
        return cls(Skill(**item) for item in json.loads(text))

    def __getitem__(self, skill_id: int) -> Skill:
        return self._skills[skill_id]

    def __contains__(self, skill_id: object) -> bool:
        return skill_id in self._skills

    def __iter__(self) -> Iterator[Skill]:
        return iter(sorted(self._skills.values(), key=lambda s: s.name.casefold()))

    def find(self, name: str) -> Skill | None:
        return self._by_name.get(name.strip().casefold())

    def ancestors(self, skill_id: int) -> list[int]:
        """Ancestor ids, root first, excluding the skill itself."""
        chain = []
        parent = self[skill_id].parent_id
        while parent is not None:
            if parent in chain or parent == skill_id:
                raise ValueError(f"cycle in skill graph at {parent}")
            chain.append(parent)
            parent = self[parent].parent_id
        return chain[::-1]

    def is_ancestor(self, ancestor_id: int, skill_id: int) -> bool:
        return ancestor_id in self.ancestors(skill_id)

    def siblings(self, skill_id: int) -> set[int]:
        parent = self[skill_id].parent_id
        if parent is None:
            return set()  # roots are unrelated to each other
        return {s.id for s in self._skills.values() if s.parent_id == parent} - {skill_id}

    def order(self, skill_ids: Iterable[int]) -> list[int]:
        """Order ids so every ancestor in the set comes before its descendants.

        Keeps the input order otherwise, so related skills stay close together.
        """
        wanted = dict.fromkeys(skill_ids)
        ordered: dict[int, None] = {}
        for skill_id in wanted:
            for step in [*self.ancestors(skill_id), skill_id]:
                if step in wanted:
                    ordered.setdefault(step)
        return list(ordered)

    def order_violations(self, skill_ids: list[int]) -> list[tuple[int, int]]:
        """(ancestor, descendant) pairs where the descendant comes first."""
        position = {skill_id: i for i, skill_id in enumerate(skill_ids)}
        return [
            (ancestor, skill_id)
            for skill_id in skill_ids
            for ancestor in self.ancestors(skill_id)
            if ancestor in position and position[ancestor] > position[skill_id]
        ]


@cache
def load_graph() -> SkillGraph:
    return SkillGraph.from_json(files("bridge.data").joinpath("skills.json").read_text("utf-8"))
