"""HTML pages: Jinja2 templates and HTMX partials over the same services as the JSON API."""

from collections import Counter
from dataclasses import dataclass
from datetime import date
from hashlib import blake2s
from html import escape
from pathlib import Path
from typing import Annotated, Any, Self
from uuid import uuid4

from fastapi import APIRouter, Form, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ValidationError, model_validator
from sqlmodel import Session, col, select

from bridge import services
from bridge.api import ProfileDep, TutorDep, ViewDateDep
from bridge.calendar import calendar_months
from bridge.data import POPULAR_ROLES, load_graph, load_resources, load_roles
from bridge.db import SessionDep
from bridge.models import ArgueIn, GapAction, GapEdit, Profile, ProfileIn, SkillLevel
from bridge.planner import (
    SESSION_MINUTES,
    SOLID_LEVEL,
    GoalKind,
    InvalidInputError,
    Transfer,
    earned_level,
    next_lesson,
)
from bridge.tutor import MODEL

STATIC_DIR = Path(__file__).parent / "static"


def static_version(filename: str) -> str:
    # Asset edits should get a new URL without restarting the service.
    return blake2s((STATIC_DIR / filename).read_bytes(), digest_size=8).hexdigest()


templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.globals |= {
    "static_version": static_version,
    "skill_names": [skill.name for skill in load_graph()],
    "graph": load_graph(),
    "role_names": list(load_roles()),
    "popular_roles": POPULAR_ROLES,
    "role_skills": load_roles(),
    "goal_kinds": list(GoalKind),
    "session_minutes": SESSION_MINUTES,
    "solid_level": SOLID_LEVEL,
    "tutor_model": MODEL,
    "skill_resources": load_resources(),
    "skill_row_id": uuid4,
}

router = APIRouter(include_in_schema=False)


class ProfileForm(BaseModel):
    """The profile form as posted: one skill per row, in parallel `skill` / `level`."""

    name: str = ""
    goal_kind: GoalKind = GoalKind.ROLE
    goal_value: str = ""
    skill: list[str] = []
    level: list[int] = []

    @model_validator(mode="before")
    @classmethod
    def _radio_levels(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Unique radio groups arrive in row order, including without JavaScript.
            levels = [value for key, value in data.items() if key.startswith("skill-level-")]
            if levels:
                return {**data, "level": levels}
        return data

    @model_validator(mode="after")
    def _rows_line_up(self) -> Self:
        if len(self.skill) != len(self.level):
            raise ValueError("every skill row needs a skill and a level")
        return self

    def rows(self) -> list[tuple[str, int]]:
        rows = zip(self.skill, self.level, strict=True)
        return [(name.strip(), level) for name, level in rows if name.strip()]

    def to_input(self) -> ProfileIn:
        """Raises InvalidInputError for unknown skill names, ValidationError for bad fields."""
        graph = load_graph()
        found = [(graph.find(name), name, level) for name, level in self.rows()]
        if unknown := [name for skill, name, _ in found if skill is None]:
            raise InvalidInputError(f"Unknown skills: {', '.join(unknown)}")
        return ProfileIn(
            name=self.name.strip(),
            goal_kind=self.goal_kind,
            goal_value=self.goal_value.strip(),
            skills=[SkillLevel(skill_id=skill.id, level=level) for skill, _, level in found],
        )

    @classmethod
    def blank(cls) -> Self:
        return cls(skill=[""], level=[3])

    @classmethod
    def from_profile(cls, profile: Profile) -> Self:
        graph = load_graph()
        return cls(
            name=profile.name,
            goal_kind=profile.goal_kind,
            goal_value=profile.goal_value,
            skill=[graph[s.skill_id].name for s in profile.skills],
            level=[s.level for s in profile.skills],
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
    template: str = "_plan.html",
    **extra: Any,
) -> HTMLResponse:
    """The #plan region. Writes pass no date, so they always show the real today."""
    context = (
        plan_context(profile, today or date.today(), request.query_params.get("focus")) | extra
    )
    return templates.TemplateResponse(request, template, context, status_code=status_code)


def plan_error(request: Request, profile: Profile, message: str) -> HTMLResponse:
    """The unchanged plan with the error on top, as 422 (htmx swaps it, see base.html)."""
    return render_plan(
        request, profile, status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, error=message
    )


@dataclass(frozen=True, slots=True)
class VisualSkill:
    id: int
    name: str
    level: int | None
    earned_level: float
    parent_id: int | None
    parent_name: str | None
    source_id: int | None
    source_name: str | None
    remaining: int
    status: str
    tone: Transfer
    reason: str
    total: int
    completed: int
    percent: int
    effort_percent: int
    saved_minutes: int
    saved_percent: int

    @property
    def weeks(self) -> float:
        return self.total / 5

    @property
    def full_weeks(self) -> float:
        return Transfer.FULL.sessions / 5


def visual_skills(profile: Profile, plan: services.Plan) -> list[VisualSkill]:
    graph = load_graph()
    gap = {item.skill_id: item for item in plan.gap}
    sources = [item.bridge_from for item in plan.gap if item.bridge_from is not None]
    levels = services.skill_levels(profile)
    remaining = Counter(lesson.skill_id for lesson in plan.lessons if lesson.key not in plan.done)
    result: list[VisualSkill] = []
    for skill_id in dict.fromkeys([*gap, *sources]):
        skill = graph[skill_id]
        item = gap.get(skill_id)
        tone = item.transfer if item else Transfer.SKIP
        source_id = item.bridge_from if item else None
        count = remaining[skill_id]
        total = item.sessions if item else 0
        saved = Transfer.FULL.sessions - total if total else 0
        status = {
            Transfer.SKIP: "Known",
            Transfer.SHORT: "Bridge" if source_id is not None else "Refresh",
            Transfer.FULL: "Learn",
        }[tone]
        reason = item.reason if item else "You already know this transfer source."
        if tone != Transfer.SKIP and count == 0:
            status, tone = "Done", Transfer.SKIP
            reason = "You completed the sessions for this skill."
        result.append(
            VisualSkill(
                id=skill_id,
                name=skill.name,
                level=levels.get(skill_id),
                earned_level=earned_level(levels.get(skill_id, 0), total - count, total),
                parent_id=skill.parent_id,
                parent_name=graph[skill.parent_id].name if skill.parent_id is not None else None,
                source_id=source_id,
                source_name=graph[source_id].name if source_id is not None else None,
                remaining=count,
                status=status,
                tone=tone,
                reason=reason,
                total=total,
                completed=total - count,
                percent=round(100 * (total - count) / total) if total else 100,
                effort_percent=round(100 * total / Transfer.FULL.sessions),
                saved_minutes=saved * SESSION_MINUTES,
                saved_percent=round(100 * saved / Transfer.FULL.sessions),
            )
        )
    return result


def plan_context(profile: Profile, on: date, focus: str | None = None) -> dict[str, Any]:
    plan = services.build_plan(profile, on)
    tutor_history, pending_reply = services.conversation(profile, plan)
    skills = visual_skills(profile, plan)
    focus_id = next(
        (skill.id for skill in skills if str(skill.id) == focus and skill.remaining), None
    )
    learning_skills = sum(bool(item.sessions) for item in plan.gap)
    baseline = learning_skills * Transfer.FULL.sessions
    saved = baseline - plan.progress.total
    dates = {lesson.key: day for day, lesson in plan.schedule}
    completion_dates = {c.lesson_key: c.completed_on for c in profile.completions}
    months = calendar_months(plan.lessons, dates, completion_dates, on)
    shown = next_lesson(plan.lessons, plan.done, focus_id)
    start_month = dates[shown.key].replace(day=1) if shown else None
    return {
        "profile": profile,
        "form": ProfileForm.from_profile(profile),
        "plan": plan,
        "shown_lesson": shown,
        "focus": focus_id,
        "tutor_history": tutor_history,
        "pending_reply": pending_reply,
        "visual_skills": skills,
        "path_stages": [skill for skill in skills if skill.total],
        "plan_stats": {
            "weeks": plan.progress.total / 5,
            "remaining_weeks": (plan.progress.total - plan.progress.done) / 5,
            "learning_skills": learning_skills,
            "known_skills": len(plan.gap) - learning_skills,
            "saved_minutes": saved * SESSION_MINUTES,
            "saved_percent": round(100 * saved / baseline) if baseline else 0,
        },
        "on": on,
        "dates": dates,
        "completion_dates": completion_dates,
        "calendar_months": months,
        "calendar_start": next(
            (i for i, month in enumerate(months) if month.date == start_month), len(months) - 1
        ),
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
def profile_page(
    request: Request, profile: ProfileDep, on: ViewDateDep, focus: str | None = None
) -> HTMLResponse:
    context = plan_context(profile, on, focus)
    return templates.TemplateResponse(request, "profile.html", context)


@router.post("/profiles/{profile_id}/delete")
def delete_profile_form(request: Request, profile: ProfileDep, db: SessionDep) -> Response:
    name = profile.name
    services.delete_profile(db, profile)
    if request.headers.get("HX-Request") == "true":
        profiles = db.exec(select(Profile).order_by(col(Profile.id).desc())).all()
        return templates.TemplateResponse(
            request, "_saved_profiles.html", {"profiles": profiles, "deleted_name": name}
        )
    return RedirectResponse("/", status.HTTP_303_SEE_OTHER)


@router.get("/profiles/{profile_id}/plan")
def plan_part(request: Request, profile: ProfileDep, on: ViewDateDep) -> HTMLResponse:
    return render_plan(request, profile, on)


@router.post("/profiles/{profile_id}/edit")
def edit_profile_part(
    request: Request, profile: ProfileDep, form: ProfileFormDep, db: SessionDep
) -> HTMLResponse:
    template = "_plan.html" if request.headers.get("HX-Request") else "profile.html"
    try:
        change = services.update_profile(db, profile, form.to_input(), date.today())
    except (InvalidInputError, ValidationError) as exc:  # raised before anything is changed
        return render_plan(
            request,
            profile,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            error=error_text(exc),
            form=form,
            edit_error=True,
            template=template,
        )
    return render_plan(request, profile, diff=change.diff, template=template)


@router.post("/profiles/{profile_id}/gap")
def edit_gap_part(
    request: Request,
    profile: ProfileDep,
    db: SessionDep,
    skill: Annotated[str, Form()],
    action: Annotated[GapAction, Form()],
    replacement: Annotated[str | None, Form()] = None,
    tutor_adjustment: Annotated[bool, Form()] = False,
) -> HTMLResponse:
    if (found := load_graph().find(skill.strip())) is None:
        return plan_error(request, profile, f"Unknown skill: {skill}")
    target = load_graph().find(replacement) if replacement else None
    if replacement is not None and target is None:
        return plan_error(request, profile, f"Unknown replacement skill: {replacement}")
    try:
        edit = GapEdit(
            skill_id=found.id, action=action, replacement_id=target.id if target else None
        )
        change = services.edit_gap(db, profile, edit, date.today())
    except InvalidInputError as exc:
        return plan_error(request, profile, str(exc))
    label = (
        f"Replace {found.name} with {target.name}"
        if action is GapAction.REPLACE
        else f"{action.value.capitalize()} {found.name}"
    )
    return render_plan(
        request,
        profile,
        diff=change.diff,
        applied_adjustment=label if tutor_adjustment else None,
    )


@router.post("/profiles/{profile_id}/lessons/{key}/done")
def complete_lesson_part(
    request: Request, key: str, profile: ProfileDep, db: SessionDep
) -> HTMLResponse:
    try:
        done = services.complete_lesson(db, profile, key, date.today())
    except InvalidInputError as exc:
        return plan_error(request, profile, str(exc))
    return render_plan(
        request,
        profile,
        completed=done.completed,
        skill_finished=done.skill_finished,
        template="_plan.html" if request.headers.get("HX-Request") else "profile.html",
    )


@router.post("/profiles/{profile_id}/lessons/{key}/undo")
def undo_lesson_part(
    request: Request, key: str, profile: ProfileDep, db: SessionDep
) -> HTMLResponse:
    services.undo_lesson(db, profile, key, date.today())
    return render_plan(request, profile)


@router.post("/profiles/{profile_id}/skills/{skill_id}/done")
def complete_skill_part(
    request: Request, skill_id: int, profile: ProfileDep, db: SessionDep
) -> HTMLResponse:
    try:
        done = services.complete_skill(db, profile, skill_id, date.today())
    except InvalidInputError as exc:
        return plan_error(request, profile, str(exc))
    return render_plan(
        request,
        profile,
        completed_skill=done.completed,
        template="_plan.html" if request.headers.get("HX-Request") else "profile.html",
    )


@router.post("/profiles/{profile_id}/skills/{skill_id}/undo")
def undo_skill_part(
    request: Request,
    skill_id: int,
    profile: ProfileDep,
    db: SessionDep,
    keys: Annotated[list[str], Form()],
) -> HTMLResponse:
    try:
        services.undo_skill(db, profile, skill_id, keys, date.today())
    except InvalidInputError as exc:
        return plan_error(request, profile, str(exc))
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
    request: Request,
    profile: ProfileDep,
    tutor: TutorDep,
    db: SessionDep,
    data: Annotated[ArgueIn, Form()],
) -> HTMLResponse:
    reply = services.argue(db, profile, data.message, tutor)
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
    context = {"name": "", "level": 3}
    return templates.TemplateResponse(request, "_skill_row.html", context)
