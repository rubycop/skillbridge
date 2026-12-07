"""Packaged data files, read once and cached. The only module that reads them."""

import json
from functools import cache
from importlib.resources import files
from typing import Literal, NotRequired, TypedDict

from bridge.graph import SkillGraph

POPULAR_ROLES = (
    "Backend developer (Python)",
    "Frontend developer (React)",
    "Full-stack developer (Node.js)",
    "DevOps engineer",
    "AI engineer",
    "Mobile developer (Flutter)",
    "QA automation engineer",
)


class Resource(TypedDict):
    title: str
    url: str
    kind: Literal["docs", "book", "course"]
    minutes: NotRequired[int]  # measured reading time; absent when the page cannot be measured


def _read(name: str) -> str:
    return files("bridge.data").joinpath(name).read_text("utf-8")


@cache
def load_graph() -> SkillGraph:
    return SkillGraph.from_json(_read("skills.json"))


@cache
def load_roles() -> dict[str, list[str]]:
    return json.loads(_read("roles.json"))


@cache
def load_families() -> dict[str, list[str]]:
    """Skills that solve the same problem, so knowing one shortens another.

    The graph alone is too coarse for this: React.js and Node.js share a parent but little else.
    """
    return json.loads(_read("families.json"))


@cache
def load_resources() -> dict[str, list[Resource]]:
    return json.loads(_read("resources.json"))
