"""Pure calendar projection of scheduled and completed lessons."""

from calendar import Calendar
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from bridge.planner import Lesson


@dataclass(frozen=True, slots=True)
class CalendarDay:
    date: date
    sessions: tuple[Lesson, ...]
    in_month: bool
    is_today: bool


@dataclass(frozen=True, slots=True)
class CalendarMonth:
    date: date
    weeks: tuple[tuple[CalendarDay, ...], ...]


def calendar_months(
    lessons: Sequence[Lesson],
    dates: Mapping[str, date],
    done_dates: Mapping[str, date],
    today: date,
) -> list[CalendarMonth]:
    """Monday-first months containing sessions; actual completion dates take precedence."""
    sessions: dict[date, list[Lesson]] = defaultdict(list)
    for lesson in lessons:
        if (day := done_dates.get(lesson.key, dates.get(lesson.key))) is not None:
            sessions[day].append(lesson)
    return [
        CalendarMonth(
            month,
            tuple(
                tuple(
                    CalendarDay(
                        day,
                        tuple(sessions.get(day, ())) if day.month == month.month else (),
                        day.month == month.month,
                        day == today,
                    )
                    for day in week
                )
                for week in Calendar().monthdatescalendar(month.year, month.month)
            ),
        )
        for month in sorted({day.replace(day=1) for day in sessions})
    ]
