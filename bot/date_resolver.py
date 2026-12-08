"""Deterministic clinic-date parsing for booking tools."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import config


WEEKDAYS = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}


def clinic_today(timezone_name: str | None = None) -> date:
    return datetime.now(
        ZoneInfo(timezone_name or config.CLINIC_TIMEZONE)
    ).date()


def resolve_date(
    value: str | None,
    timezone_name: str | None = None,
) -> date | None:
    if not value:
        return None
    text = value.strip().lower()
    today = clinic_today(timezone_name)
    if text in {"today", "tonight"}:
        return today
    if text == "tomorrow":
        return today + timedelta(days=1)
    try:
        return date.fromisoformat(text)
    except ValueError:
        pass

    words = text.replace(",", " ").split()
    weekday_word = next((word for word in words if word in WEEKDAYS), None)
    if not weekday_word:
        return None
    target = WEEKDAYS[weekday_word]
    days_ahead = (target - today.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    return today + timedelta(days=days_ahead)


def resolve_window(
    date_from: str | None,
    date_to: str | None,
    timezone_name: str | None = None,
) -> tuple[str | None, str | None]:
    start = resolve_date(date_from, timezone_name)
    end = resolve_date(date_to, timezone_name)
    if start and not end:
        end = start
    return start.isoformat() if start else date_from, end.isoformat() if end else date_to
