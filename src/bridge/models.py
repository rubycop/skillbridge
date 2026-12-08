"""Database tables and API input/output schemas."""

from datetime import UTC, date, datetime
from enum import StrEnum

from pydantic import ConfigDict
from sqlalchemy import JSON, Column
from sqlmodel import Field, Relationship, SQLModel

from bridge.planner import GoalKind, PathAdjustments, Transfer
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
    tutor_messages: list["TutorMessage"] = Relationship(
        cascade_delete=True, sa_relationship_kwargs={"order_by": "TutorMessage.id"}
    )


class ProfileSkill(SQLModel, table=True):
    profile_id: int = Field(foreign_key="profile.id", primary_key=True, ondelete="CASCADE")
    skill_id: int = Field(primary_key=True)
    level: int


class Completion(SQLModel, table=True):
    profile_id: int = Field(foreign_key="profile.id", primary_key=True, ondelete="CASCADE")
    lesson_key: str = Field(primary_key=True)
    completed_on: date


class ChatRole(StrEnum):
    USER = "user"
    TUTOR = "tutor"


class TutorMessage(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    profile_id: int = Field(foreign_key="profile.id", index=True, ondelete="CASCADE")
    role: ChatRole
    text: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source: Source = Source.MODEL
    why_offline: str | None = None
    proposal: list[int] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    # Lesson keys and completion state invalidate controls when the path changes.
    path: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    adjustments: dict[str, list[int] | list[list[int]]] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )


# --- API input (validated, unlike table models) --------------------------------------------


class SkillLevel(SQLModel):
    skill_id: int
    level: int = Field(ge=1, le=5)


class ProfileIn(SQLModel):
    name: str = Field(min_length=1, max_length=80)
    skills: list[SkillLevel] = Field(default_factory=list, max_length=200)
    goal_kind: GoalKind
    goal_value: str = Field(min_length=1, max_length=2000)


class GapAction(StrEnum):
    ADD = "add"
    REMOVE = "remove"
    RESET = "reset"  # undo any manual edit of this skill
    REPLACE = "replace"


class GapEdit(SQLModel):
    skill_id: int
    action: GapAction
    replacement_id: int | None = None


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


class SkillDoneOut(Out):
    completed: list[LessonOut]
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
    adjustments: PathAdjustments
