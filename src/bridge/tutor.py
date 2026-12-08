"""The LLM tutor: explains transfer, argues about order, and reads a project for implied skills.

This is the only module that talks to a model (a local Ollama server). Every call has a
deterministic fallback built from the skill graph, and every answer says where it came from,
so the UI can show "offline". The model only explains and proposes: a proposed order is
checked against the graph before anyone can apply it.
"""

import logging
import os
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from functools import cache
from typing import Annotated

import httpx
from pydantic import BaseModel, Field, StringConstraints

from bridge.graph import SkillGraph
from bridge.planner import (
    SESSION_MINUTES,
    SOLID_LEVEL,
    GapItem,
    PathAdjustments,
    Transfer,
    builds_on,
    lesson_titles,
    mentioned_adjustments,
    move_first,
    order_problems,
    path_skills,
    skills_mentioned,
    valid_adjustments,
)

log = logging.getLogger(__name__)

# Not secrets: a model name and a local URL.
MODEL = os.environ.get("BRIDGE_MODEL", "qwen2.5:7b")
OLLAMA_URL = os.environ.get("BRIDGE_OLLAMA_URL", "http://localhost:11434")
TIMEOUT = httpx.Timeout(30.0, connect=2.0)  # a warm 7B model answers in ~6 s
MAX_TEXT = 1000
MAX_MESSAGE = 500
MAX_SUGGESTIONS = 6

SYSTEM = (
    "You are a concise, friendly programming tutor for experienced developers. "
    "Plain text inside JSON string fields, no markdown. Never invent skills that are not listed."
)


class Source(StrEnum):
    MODEL = "model"
    OFFLINE = "offline"


class TutorOfflineError(Exception):
    """The model gave no usable answer; the message says why, for the UI badge."""


# --- what the model must return: sent as the JSON schema and used to check the answer ------


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TEXT)]


class NoteAnswer(BaseModel):
    note: Text
    task: Text


class ReplacementAnswer(BaseModel):
    source: str = Field(alias="from")
    target: str = Field(alias="to")


class OrderAnswer(BaseModel):
    reply: Text
    order: list[str]  # every path skill by name, in the order the tutor recommends
    add: list[str] = Field(default_factory=list)
    remove: list[str] = Field(default_factory=list)
    replace: list[ReplacementAnswer] = Field(default_factory=list)


class ProjectAnswer(BaseModel):
    reply: Annotated[Text, StringConstraints(max_length=400)]  # in the schema: keeps it short
    skills: list[str]  # graph skills the project needs that its text does not name


# --- what the tutor gives back -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Note:
    skill_id: int
    skill: str
    text: str
    task: str
    source: Source
    why_offline: str | None = None


@dataclass(frozen=True, slots=True)
class OrderReply:
    reply: str
    proposal: tuple[int, ...] | None  # a valid new order of the path, or None to keep it
    proposal_names: tuple[str, ...]
    source: Source
    why_offline: str | None = None
    rejected: tuple[str, ...] = ()  # why the model's own proposal was refused
    adjustments: PathAdjustments = field(default_factory=PathAdjustments)


@dataclass(frozen=True, slots=True)
class ProjectRead:
    reply: str
    skills: tuple[int, ...]  # graph skills to suggest, none already in the gap or known
    names: tuple[str, ...]
    source: Source
    why_offline: str | None = None


@dataclass(frozen=True, slots=True)
class Tutor:
    client: httpx.Client
    model: str = MODEL

    def ask[T: BaseModel](self, answer: type[T], prompt: str) -> T:
        """One chat turn whose reply must match `answer`'s schema. Raises TutorOfflineError."""
        body = {
            "model": self.model,
            "stream": False,
            "format": answer.model_json_schema(),
            "keep_alive": "30m",
            "options": {"temperature": 0.2},
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt},
            ],
        }
        try:
            response = self.client.post("/api/chat", json=body)
            response.raise_for_status()
            return answer.model_validate_json(response.json()["message"]["content"])
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise TutorOfflineError("the model server is not reachable") from exc
        except httpx.TimeoutException as exc:
            raise TutorOfflineError("the model took too long to answer") from exc
        except httpx.HTTPStatusError as exc:
            raise TutorOfflineError(
                f"the model server answered {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            raise TutorOfflineError("the request to the model server failed") from exc
        # Bad JSON or wrong shape; RecursionError: absurdly nested JSON in the body.
        except (ValueError, KeyError, TypeError, RecursionError) as exc:
            raise TutorOfflineError("the model's answer was not usable") from exc

    def warm_up(self) -> None:
        """Load the model into memory so the first real question is not a cold start."""
        try:
            self.client.post(
                "/api/generate", json={"model": self.model, "keep_alive": "30m"}, timeout=120
            )
        except httpx.HTTPError as exc:
            log.info("tutor warm-up skipped: %s", type(exc).__name__)

    def transfer_note(self, graph: SkillGraph, item: GapItem, levels: Mapping[int, int]) -> Note:
        known = ", ".join(f"{graph[s].name} (level {lvl})" for s, lvl in levels.items()) or "none"
        prompt = (
            f"Skill to learn: {item.name}.\n"
            f"Plan: {item.sessions} sessions of {SESSION_MINUTES} minutes. Reason: {item.reason}\n"
            f"Skills the developer has, levels 1-5: {known}.\n"
            "Write `note`: two or three sentences on what carries over from what they know "
            f"and the main differences to watch in {item.name}. "
            f"Write `task`: one concrete exercise that fits in {SESSION_MINUTES} minutes."
        )
        try:
            answer = self.ask(NoteAnswer, prompt)
        except TutorOfflineError as exc:
            log.warning("tutor note offline: %s", exc)
            return fallback_note(graph, item, why_offline=str(exc))
        return Note(item.skill_id, item.name, answer.note, answer.task, Source.MODEL)

    def argue(
        self,
        graph: SkillGraph,
        gap: Sequence[GapItem],
        message: str,
        levels: Mapping[int, int] | None = None,
    ) -> OrderReply:
        path = path_skills(gap)
        levels = levels or {
            item.skill_id: SOLID_LEVEL for item in gap if item.transfer is Transfer.SKIP
        }
        message = message.strip()[:MAX_MESSAGE]
        rules = "; ".join(
            f"{graph[d].name} builds on {graph[a].name}" for a, d in builds_on(graph, path)
        )
        # The graph, not the model, works out what is possible; the model argues about it.
        wanted = [s for s in skills_mentioned(graph, message) if s in path]
        allowed = move_first(graph, path, wanted)
        option = f"The earliest order the graph allows for what they ask: {_names(graph, allowed)}."
        prompt = (
            f"The developer's learning path, in order: {_names(graph, path)}.\n"
            f"Hard rules from the skill graph (and only these): {rules or 'none'}.\n"
            f"The developer says: {message!r}\n"
            f"{option if allowed != path else ''}\n"
            "Agree when their reason is sound and the graph allows it; otherwise defend the "
            "current order and name the rule. "
            "Write `reply`: two to four sentences to the developer. "
            "Set `order` to the order you recommend: all the same skill names, each once.\n"
            f"Graph skills (use only these names): {', '.join(s.name for s in graph)}.\n"
            f"Already known: {_names(graph, [s for s in levels if levels[s] >= SOLID_LEVEL])}.\n"
            "Optionally suggest at most 3 `add`, 3 `remove`, and 3 `replace` edits. "
            "Add only skills outside the path that are not already known (level >= 3); "
            "remove only path skills. Each replacement has `from` (on the path) and `to` "
            "(a valid add). Do not repeat skills or conflict with another edit. "
            "Keep these edits separate from `order`; the user applies each explicitly."
        )
        try:
            answer = self.ask(OrderAnswer, prompt)
        except TutorOfflineError as exc:
            log.warning("tutor argue offline: %s", exc)
            return fallback_argue(graph, gap, message, levels=levels, why_offline=str(exc))
        return replace(
            checked_reply(graph, path, answer),
            adjustments=valid_adjustments(
                graph,
                path,
                levels,
                add=answer.add,
                remove=answer.remove,
                replace=[(pair.source, pair.target) for pair in answer.replace],
            ),
        )

    def read_project(self, graph: SkillGraph, text: str, exclude: Collection[int]) -> ProjectRead:
        """Skills from the graph that a project needs but its text does not name."""
        text = text.strip()[:MAX_MESSAGE]
        have = _names(graph, sorted(exclude)) or "none"
        everything = ", ".join(skill.name for skill in graph)
        prompt = (
            f"Project description: {text!r}\n"
            f"Skills in the skill graph (use only these names): {everything}.\n"
            f"Already in the developer's plan or known: {have}.\n"
            "Which skills will this project need that the description does not name? Keep to "
            "the technologies it names (a Python backend does not need C#), and include the "
            "platform it implies (a mobile app needs Mobile, a web app needs HTML and CSS). "
            f"Set `skills` to at most {MAX_SUGGESTIONS} of them, most needed first. "
            "Write `reply`: one sentence that says what the project needs them for, for example "
            "'A runner app needs a mobile framework and somewhere to host its API.'"
        )
        try:
            answer = self.ask(ProjectAnswer, prompt)
        except TutorOfflineError as exc:
            log.warning("tutor project read offline: %s", exc)
            return fallback_project(graph, text, exclude, why_offline=str(exc))
        found = [skill.id for name in answer.skills if (skill := graph.find(name))]
        return _suggest(answer.reply, graph, found, exclude, Source.MODEL)


def checked_reply(graph: SkillGraph, path: list[int], answer: OrderAnswer) -> OrderReply:
    """The model's reply, with its proposed order kept only if the graph allows it."""
    ids = {name: skill.id for name in answer.order if (skill := graph.find(name))}
    if unknown := [name for name in answer.order if name not in ids]:
        problems = [f"unknown skills in the proposal: {', '.join(unknown)}"]
    else:
        proposal = [ids[name] for name in answer.order]
        if not (problems := order_problems(graph, path, proposal)):
            return _proposal(answer.reply, graph, path, proposal, Source.MODEL)
    return OrderReply(answer.reply, None, (), Source.MODEL, rejected=tuple(problems))


def _proposal(
    reply: str,
    graph: SkillGraph,
    path: list[int],
    proposal: list[int],
    source: Source,
    why_offline: str | None = None,
) -> OrderReply:
    if proposal == path:
        return OrderReply(reply, None, (), source, why_offline)
    names = tuple(graph[s].name for s in proposal)
    return OrderReply(reply, tuple(proposal), names, source, why_offline)


def _suggest(
    reply: str,
    graph: SkillGraph,
    found: Sequence[int],
    exclude: Collection[int],
    source: Source,
    why_offline: str | None = None,
) -> ProjectRead:
    """Keep each new skill once, in the order given, and cap the list."""
    new = [s for s in dict.fromkeys(found) if s not in exclude][:MAX_SUGGESTIONS]
    return ProjectRead(reply, tuple(new), tuple(graph[s].name for s in new), source, why_offline)


# --- deterministic fallbacks: always available, built only from the graph ------------------


def fallback_note(graph: SkillGraph, item: GapItem, *, why_offline: str | None = None) -> Note:
    match item.transfer, item.bridge_from:
        case Transfer.SHORT, int(bridge):
            hint = (
                f"Take one small thing you have built with {graph[bridge].name} "
                f"and map each part onto {item.name}."
            )
        case Transfer.SHORT, None:
            hint = "Skim what changed since you last used it, then write one small example."
        case _:
            hint = "Go through the official getting-started guide in short steps."
    first_lesson = lesson_titles(graph, item)[0] if item.sessions else "Nothing to do"
    task = f"{first_lesson}: spend {SESSION_MINUTES} minutes and write down three takeaways."
    return Note(
        item.skill_id, item.name, f"{item.reason} {hint}", task, Source.OFFLINE, why_offline
    )


def fallback_argue(
    graph: SkillGraph,
    gap: Sequence[GapItem],
    message: str,
    *,
    levels: Mapping[int, int] | None = None,
    why_offline: str | None = None,
) -> OrderReply:
    """Move the skills the message names as early as the graph allows, and say why."""
    path = path_skills(gap)
    levels = levels or {
        item.skill_id: SOLID_LEVEL for item in gap if item.transfer is Transfer.SKIP
    }
    adjustments = mentioned_adjustments(graph, path, levels, message)
    wanted = [s for s in skills_mentioned(graph, message) if s in path]
    if not wanted:
        rules = [f"{graph[d].name} builds on {graph[a].name}" for a, d in builds_on(graph, path)]
        reply = (
            "Each skill comes after the skills it builds on"
            + (f" ({'; '.join(rules)})" if rules else "")
            + ". Name a skill from your path to move it earlier."
        )
        return OrderReply(reply, None, (), Source.OFFLINE, why_offline, adjustments=adjustments)
    proposal = move_first(graph, path, wanted)
    names = _names(graph, wanted)
    blockers = _names(
        graph, sorted({a for a, d in builds_on(graph, path) if d in wanted and a not in wanted})
    )
    it, comes, builds = ("they", "come", "build") if len(wanted) > 1 else ("it", "comes", "builds")
    if proposal == path:
        reply = f"{names} already {comes} as early as {it} can."
    else:
        reply = f"Moved {names} as early as the skill graph allows."
    if blockers:
        reply += f" {it.capitalize()} still {comes} after {blockers}, which {it} {builds} on."
    return replace(
        _proposal(reply, graph, path, proposal, Source.OFFLINE, why_offline),
        adjustments=adjustments,
    )


def fallback_project(
    graph: SkillGraph, text: str, exclude: Collection[int], *, why_offline: str | None = None
) -> ProjectRead:
    """Without a model only skills named in the text count; say so."""
    found = skills_mentioned(graph, text)
    reply = "Only the skills your project names by name are used while the tutor is offline."
    return _suggest(reply, graph, found, exclude, Source.OFFLINE, why_offline)


@cache
def get_tutor() -> Tutor:
    """One shared client per process; tests override this dependency."""
    return Tutor(httpx.Client(base_url=OLLAMA_URL, timeout=TIMEOUT))


def _names(graph: SkillGraph, skill_ids: Sequence[int]) -> str:
    return ", ".join(graph[s].name for s in skill_ids)
