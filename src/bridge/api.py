"""JSON API. Handlers only parse, call a service and shape the answer."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from bridge import services
from bridge.data import load_graph, load_roles
from bridge.db import SessionDep
from bridge.graph import Skill
from bridge.models import (
    ArgueIn,
    ChangeOut,
    GapEdit,
    LessonDoneOut,
    NoteOut,
    OrderIn,
    OrderReplyOut,
    PlanOut,
    Profile,
    ProfileIn,
    ProfileOut,
    ProjectReadOut,
    SkillDoneOut,
)
from bridge.tutor import Tutor, get_tutor

router = APIRouter(prefix="/api", tags=["api"])


def view_date(today: date | None = None) -> date:
    """The date a plan is viewed on; `?today=YYYY-MM-DD` lets a demo jump ahead in time.

    Only read endpoints take it: writes always use the real date, so clients cannot
    store made-up completion dates.
    """
    return today or date.today()


def get_profile(profile_id: int, db: SessionDep) -> Profile:
    if profile := db.get(Profile, profile_id):
        return profile
    raise HTTPException(status.HTTP_404_NOT_FOUND, f"profile {profile_id} not found")


ViewDateDep = Annotated[date, Depends(view_date)]
ProfileDep = Annotated[Profile, Depends(get_profile)]
TutorDep = Annotated[Tutor, Depends(get_tutor)]


@router.get("/skills")
def list_skills() -> list[Skill]:
    return list(load_graph())


@router.get("/roles")
def list_roles() -> dict[str, list[str]]:
    return load_roles()


@router.post("/profiles", status_code=status.HTTP_201_CREATED)
def create_profile(data: ProfileIn, db: SessionDep) -> ProfileOut:
    return ProfileOut.model_validate(services.create_profile(db, data))


@router.get("/profiles/{profile_id}")
def read_profile(profile: ProfileDep) -> ProfileOut:
    return ProfileOut.model_validate(profile)


@router.delete("/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_profile(profile: ProfileDep, db: SessionDep) -> None:
    services.delete_profile(db, profile)


@router.put("/profiles/{profile_id}")
def update_profile(data: ProfileIn, profile: ProfileDep, db: SessionDep) -> ChangeOut:
    return ChangeOut.model_validate(services.update_profile(db, profile, data, date.today()))


@router.get("/profiles/{profile_id}/plan")
def read_plan(profile: ProfileDep, on: ViewDateDep) -> PlanOut:
    return PlanOut.model_validate(services.build_plan(profile, on))


@router.post("/profiles/{profile_id}/gap")
def edit_gap(edit: GapEdit, profile: ProfileDep, db: SessionDep) -> ChangeOut:
    return ChangeOut.model_validate(services.edit_gap(db, profile, edit, date.today()))


@router.post("/profiles/{profile_id}/lessons/{key}/done")
def complete_lesson(key: str, profile: ProfileDep, db: SessionDep) -> LessonDoneOut:
    return LessonDoneOut.model_validate(services.complete_lesson(db, profile, key, date.today()))


@router.delete("/profiles/{profile_id}/lessons/{key}/done")
def undo_lesson(key: str, profile: ProfileDep, db: SessionDep) -> PlanOut:
    return PlanOut.model_validate(services.undo_lesson(db, profile, key, date.today()))


@router.post("/profiles/{profile_id}/skills/{skill_id}/done")
def complete_skill(skill_id: int, profile: ProfileDep, db: SessionDep) -> SkillDoneOut:
    return SkillDoneOut.model_validate(services.complete_skill(db, profile, skill_id, date.today()))


@router.put("/profiles/{profile_id}/order")
def set_order(data: OrderIn, profile: ProfileDep, db: SessionDep) -> PlanOut:
    return PlanOut.model_validate(services.set_order(db, profile, data.order, date.today()))


@router.post("/profiles/{profile_id}/tutor/notes/{skill_id}")
def explain(skill_id: int, profile: ProfileDep, tutor: TutorDep) -> NoteOut:
    return NoteOut.model_validate(services.explain(profile, skill_id, tutor))


@router.post("/profiles/{profile_id}/tutor/argue")
def argue(data: ArgueIn, profile: ProfileDep, tutor: TutorDep, db: SessionDep) -> OrderReplyOut:
    return OrderReplyOut.model_validate(services.argue(db, profile, data.message, tutor))


@router.post("/profiles/{profile_id}/tutor/project")
def read_project(profile: ProfileDep, tutor: TutorDep) -> ProjectReadOut:
    return ProjectReadOut.model_validate(services.read_project(profile, tutor))
