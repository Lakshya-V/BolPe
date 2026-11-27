"""Clock helpers. Call `timeutil.now_utc()` through the module so tests can patch it."""

from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value)


def ist_day(moment: datetime) -> str:
    return moment.astimezone(IST).date().isoformat()
