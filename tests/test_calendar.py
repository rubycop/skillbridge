from datetime import date

from bridge.calendar import calendar_months
from bridge.planner import Lesson, schedule


def lessons(count: int) -> list[Lesson]:
    return [Lesson(str(n), 1, "Python", n, count, f"Lesson {n}") for n in range(1, count + 1)]


def test_calendar_places_sessions_on_weekdays_in_monday_first_weeks():
    path = lessons(5)
    today = date(2027, 1, 29)
    dates = {lesson.key: day for day, lesson in schedule(path, set(), today)}
    months = calendar_months(path, dates, {}, today)
    assert [month.date for month in months] == [date(2027, 1, 1), date(2027, 2, 1)]
    placed = {}
    for month in months:
        for week in month.weeks:
            assert len(week) == 7
            assert [day.date.weekday() for day in week] == list(range(7))
            for day in week:
                assert day.is_today == (day.date == today)
                assert day.in_month == (day.date.month == month.date.month)
                if day.date.weekday() >= 5 or not day.in_month:
                    assert not day.sessions
                for lesson in day.sessions:
                    assert lesson.key not in placed
                    placed[lesson.key] = day.date
    assert placed == dates


def test_completed_sessions_use_actual_dates_even_on_weekends_and_can_share_a_day():
    path = lessons(3)
    completed = date(2026, 12, 5)
    months = calendar_months(
        path,
        {"1": date(2027, 1, 4), "2": date(2027, 1, 5), "3": date(2027, 3, 1)},
        {"1": completed, "2": completed, "obsolete": date(2020, 1, 1)},
        completed,
    )
    assert [month.date for month in months] == [date(2026, 12, 1), date(2027, 3, 1)]
    occupied = [day for month in months for week in month.weeks for day in week if day.sessions]
    assert [(day.date, day.sessions) for day in occupied] == [
        (completed, tuple(path[:2])),
        (date(2027, 3, 1), (path[2],)),
    ]


def test_calendar_handles_leap_day_and_iso_year_boundary():
    path = lessons(2)
    months = calendar_months(
        path, {"1": date(2028, 2, 29), "2": date(2027, 1, 1)}, {}, date(2028, 2, 29)
    )
    assert months[0].weeks[0][0].date == date(2026, 12, 28)
    assert months[0].weeks[0][0].date.isocalendar()[:2] == (2026, 53)
    assert any(day.sessions == (path[0],) for week in months[1].weeks for day in week)


def test_empty_or_undated_lessons_produce_no_months():
    today = date(2026, 12, 8)
    assert calendar_months([], {}, {"obsolete": today}, today) == []
    assert calendar_months(lessons(1), {}, {}, today) == []
