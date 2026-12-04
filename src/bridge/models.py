"""Database tables and API input/output schemas."""

from datetime import date
from enum import StrEnum

from pydantic import ConfigDict
from sqlalchemy import JSON, Column
from sqlmodel import Field, Relationship, SQLModel

from bridge.planner import GoalKind, Transfer
from bridge.tutor import MAX_MESSAGE, Source


class Profile(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    goal_kind: GoalKind
    goal_value: str
    # Manual gap edits. JSON columns: always assign a new list, never mutate in place.
    added: list[int] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    removed: list[int] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    order: list[int] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))

    skills: list["ProfileSkill"] = Relationship(cascade_delete=True)
    completions: list["Completion"] = Relationship(cascade_delete=True)


class ProfileSkill(SQLModel, table=True):
    profile_id: int = Field(foreign_key="profile.id", primary_key=True, ondelete="CASCADE")
    skill_id: int = Field(primary_key=True)
    level: int
    years: float = 0


class Completion(SQLModel, table=True):
    profile_id: int = Field(foreign_key="profile.id", primary_key=True, ondelete="CASCADE")
    lesson_key: str = Field(primary_key=True)
    completed_on: date


# --- API input (validated, unlike table models) --------------------------------------------


class SkillLevel(SQLModel):
    skill_id: int
    level: int = Field(ge=1, le=5)
    years: float = Field(default=0, ge=0, le=60)


class ProfileIn(SQLModel):
    name: str = Field(min_length=1, max_length=80)
    skills: list[SkillLevel] = Field(default_factory=list, max_length=200)
    goal_kind: GoalKind
    goal_value: str = Field(min_length=1, max_length=2000)


class GapAction(StrEnum):
    ADD = "add"
    REMOVE = "remove"
    RESET = "reset"  # undo any manual edit of this skill


class GapEdit(SQLModel):
    skill_id: int
    action: GapAction


class OrderIn(SQLModel):
    order: list[int] = Field(default_factory=list, max_length=200)  # empty: back to graph order


class ArgueIn(SQLModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE)


# --- API output: read straight from planner dataclasses (properties included) ---------------


class Out(SQLModel):
    model_config = ConfigDict(from_attributes=True)


class GapItemOut(Out):
    skill_id: int
    name: str
    transfer: Transfer
    reason: str
    bridge_from: int | None
    sessions: int


class LessonOut(Out):
    key: str
    skill_id: int
    skill_name: str
    number: int
    total: int
    title: str


class ProgressOut(Out):
    done: int
    total: int
    percent: int
    minutes_left: int
    next: LessonOut | None
    finished_skills: list[int]


class PlanOut(Out):
    gap: list[GapItemOut]
    lessons: list[LessonOut]
    done: list[str]
    progress: ProgressOut
    schedule: list[tuple[date, LessonOut]]
    missed_days: int


class PathDiffOut(Out):
    added: list[str]
    removed: list[str]
    reshaped: list[str]
    lost_done: int
    changed: bool


class SkillLevelOut(Out):
    skill_id: int
    level: int
    years: float


class ProfileOut(Out):
    id: int
    name: str
    goal_kind: GoalKind
    goal_value: str
    added: list[int]
    removed: list[int]
    order: list[int]
    skills: list[SkillLevelOut]


class ChangeOut(Out):
    diff: PathDiffOut
    plan: PlanOut


class LessonDoneOut(Out):
    completed: LessonOut
    skill_finished: bool
    plan: PlanOut


class NoteOut(Out):
    skill_id: int
    skill: str
    text: str
    task: str
    source: Source
    why_offline: str | None


class ProjectReadOut(Out):
    reply: str
    skills: list[int]
    names: list[str]
    source: Source
    why_offline: str | None


class OrderReplyOut(Out):
    reply: str
    proposal: list[int] | None
    proposal_names: list[str]
    source: Source
    why_offline: str | None
    rejected: list[str]
