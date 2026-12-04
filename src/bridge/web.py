"""HTML pages: Jinja2 templates and HTMX partials over the same services as the JSON API."""

from datetime import date
from html import escape
from pathlib import Path
from typing import Annotated, Any, Self

from fastapi import APIRouter, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ValidationError, model_validator
from sqlmodel import Session, col, select

from bridge import services
from bridge.api import ProfileDep, TutorDep, ViewDateDep
from bridge.db import SessionDep
from bridge.graph import load_graph
from bridge.models import ArgueIn, GapAction, GapEdit, Profile, ProfileIn, SkillLevel
from bridge.planner import SESSION_MINUTES, GoalKind, InvalidInputError, load_roles
from bridge.tutor import MODEL

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.globals |= {
    "skill_names": [skill.name for skill in load_graph()],
    "role_names": list(load_roles()),
    "goal_kinds": list(GoalKind),
    "session_minutes": SESSION_MINUTES,
    "tutor_model": MODEL,
}

router = APIRouter(include_in_schema=False)


class ProfileForm(BaseModel):
    """The profile form as posted: one skill per row, in parallel `skill` / `level` / `years`."""

    name: str = ""
    goal_kind: GoalKind = GoalKind.ROLE
    goal_value: str = ""
    skill: list[str] = []
    level: list[int] = []
    years: list[float] = []

    @model_validator(mode="after")
    def _rows_line_up(self) -> Self:
        if not len(self.skill) == len(self.level) == len(self.years):
            raise ValueError("every skill row needs a skill, a level and years")
        return self

    def rows(self) -> list[tuple[str, int, float]]:
        rows = zip(self.skill, self.level, self.years, strict=True)
        return [(name.strip(), level, years) for name, level, years in rows if name.strip()]

    def to_input(self) -> ProfileIn:
        """Raises InvalidInputError for unknown skill names, ValidationError for bad fields."""
        graph = load_graph()
        found = [(graph.find(name), name, level, years) for name, level, years in self.rows()]
        if unknown := [name for skill, name, _, _ in found if skill is None]:
            raise InvalidInputError(f"Unknown skills: {', '.join(unknown)}")
        return ProfileIn(
            name=self.name.strip(),
            goal_kind=self.goal_kind,
            goal_value=self.goal_value.strip(),
            skills=[
                SkillLevel(skill_id=skill.id, level=level, years=years)
                for skill, _, level, years in found
            ],
        )

    @classmethod
    def blank(cls) -> Self:
        return cls(skill=[""], level=[3], years=[0])

    @classmethod
    def from_profile(cls, profile: Profile) -> Self:
        graph = load_graph()
        return cls(
            name=profile.name,
            goal_kind=profile.goal_kind,
            goal_value=profile.goal_value,
            skill=[graph[s.skill_id].name for s in profile.skills],
            level=[s.level for s in profile.skills],
            years=[s.years for s in profile.skills],
        )


ProfileFormDep = Annotated[ProfileForm, Form()]


def error_text(exc: InvalidInputError | ValidationError) -> str:
    if isinstance(exc, InvalidInputError):
        return str(exc)
    return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())


def error_fragment(message: str) -> HTMLResponse:
    """A bare error notice, for input that only a hand-made request can send."""
    return HTMLResponse(
        f'<p class="notice error" role="alert">{escape(message)}</p>',
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )


def render_plan(
    request: Request,
    profile: Profile,
    today: date | None = None,
    status_code: int = status.HTTP_200_OK,
    **extra: Any,
) -> HTMLResponse:
    """The #plan region. Writes pass no date, so they always show the real today."""
    context = plan_context(profile, today or date.today()) | extra
    return templates.TemplateResponse(request, "_plan.html", context, status_code=status_code)


def plan_error(request: Request, profile: Profile, message: str) -> HTMLResponse:
    """The unchanged plan with the error on top, as 422 (htmx swaps it, see base.html)."""
    return render_plan(
        request, profile, status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, error=message
    )


def plan_context(profile: Profile, on: date) -> dict[str, Any]:
    plan = services.build_plan(profile, on)
    return {
        "profile": profile,
        "plan": plan,
        "on": on,
        "dates": {lesson.key: day for day, lesson in plan.schedule},
        "removed": [load_graph()[skill_id].name for skill_id in profile.removed],
    }


def render_home(
    request: Request,
    db: Session,
    form: ProfileForm,
    error: str | None = None,
    status_code: int = status.HTTP_200_OK,
) -> HTMLResponse:
    profiles = db.exec(select(Profile).order_by(col(Profile.id).desc())).all()
    context = {"profiles": profiles, "form": form, "error": error}
    return templates.TemplateResponse(request, "home.html", context, status_code=status_code)


@router.get("/")
def home_page(request: Request, db: SessionDep) -> HTMLResponse:
    return render_home(request, db, ProfileForm.blank())


@router.post("/profiles")
def create_profile_form(request: Request, form: ProfileFormDep, db: SessionDep) -> Response:
    try:
        profile = services.create_profile(db, form.to_input())
    except (InvalidInputError, ValidationError) as exc:
        return render_home(
            request, db, form, error_text(exc), status.HTTP_422_UNPROCESSABLE_CONTENT
        )
    return RedirectResponse(f"/profiles/{profile.id}", status.HTTP_303_SEE_OTHER)


@router.get("/profiles/{profile_id}")
def profile_page(request: Request, profile: ProfileDep, on: ViewDateDep) -> HTMLResponse:
    context = plan_context(profile, on) | {"form": ProfileForm.from_profile(profile)}
    return templates.TemplateResponse(request, "profile.html", context)


@router.get("/profiles/{profile_id}/plan")
def plan_part(request: Request, profile: ProfileDep, on: ViewDateDep) -> HTMLResponse:
    return render_plan(request, profile, on)


@router.post("/profiles/{profile_id}/edit")
def edit_profile_part(
    request: Request, profile: ProfileDep, form: ProfileFormDep, db: SessionDep
) -> HTMLResponse:
    try:
        change = services.update_profile(db, profile, form.to_input(), date.today())
    except (InvalidInputError, ValidationError) as exc:  # raised before anything is changed
        return plan_error(request, profile, error_text(exc))
    return render_plan(request, profile, diff=change.diff)


@router.post("/profiles/{profile_id}/gap")
def edit_gap_part(
    request: Request,
    profile: ProfileDep,
    db: SessionDep,
    skill: Annotated[str, Form()],
    action: Annotated[GapAction, Form()],
) -> HTMLResponse:
    if (found := load_graph().find(skill.strip())) is None:
        return plan_error(request, profile, f"Unknown skill: {skill}")
    change = services.edit_gap(db, profile, GapEdit(skill_id=found.id, action=action), date.today())
    return render_plan(request, profile, diff=change.diff)


@router.post("/profiles/{profile_id}/lessons/{key}/done")
def complete_lesson_part(
    request: Request, key: str, profile: ProfileDep, db: SessionDep
) -> HTMLResponse:
    try:
        done = services.complete_lesson(db, profile, key, date.today())
    except InvalidInputError as exc:
        return plan_error(request, profile, str(exc))
    return render_plan(
        request, profile, completed=done.completed, skill_finished=done.skill_finished
    )


@router.post("/profiles/{profile_id}/lessons/{key}/undo")
def undo_lesson_part(
    request: Request, key: str, profile: ProfileDep, db: SessionDep
) -> HTMLResponse:
    services.undo_lesson(db, profile, key, date.today())
    return render_plan(request, profile)


@router.post("/profiles/{profile_id}/order")
def set_order_part(
    request: Request,
    profile: ProfileDep,
    db: SessionDep,
    order: Annotated[list[int] | None, Form()] = None,  # no ids: back to the graph's order
) -> HTMLResponse:
    order = order or []
    try:
        services.set_order(db, profile, order, date.today())
    except InvalidInputError as exc:
        return plan_error(request, profile, str(exc))
    return render_plan(request, profile, order_changed=bool(order), order_reset=not order)


@router.post("/profiles/{profile_id}/tutor/notes/{skill_id}")
def note_part(
    request: Request, skill_id: int, profile: ProfileDep, tutor: TutorDep
) -> HTMLResponse:
    try:
        note = services.explain(profile, skill_id, tutor)
    except InvalidInputError as exc:
        return error_fragment(str(exc))
    return templates.TemplateResponse(request, "_note.html", {"note": note})


@router.post("/profiles/{profile_id}/tutor/argue")
def argue_part(
    request: Request, profile: ProfileDep, tutor: TutorDep, data: Annotated[ArgueIn, Form()]
) -> HTMLResponse:
    reply = services.argue(profile, data.message, tutor)
    context = {"reply": reply, "profile": profile}
    return templates.TemplateResponse(request, "_order_reply.html", context)


@router.post("/profiles/{profile_id}/tutor/project")
def project_part(request: Request, profile: ProfileDep, tutor: TutorDep) -> HTMLResponse:
    try:
        reply = services.read_project(profile, tutor)
    except InvalidInputError as exc:
        return error_fragment(str(exc))
    context = {"reply": reply, "profile": profile}
    return templates.TemplateResponse(request, "_project_read.html", context)


@router.get("/skill-row")
def skill_row_part(request: Request) -> HTMLResponse:
    context = {"name": "", "level": 3, "years": 0}
    return templates.TemplateResponse(request, "_skill_row.html", context)
