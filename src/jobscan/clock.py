"""The one place that knows what "today" is (ADR-084).

The scan is scheduled in Bangkok time, but the cloud container's clock is UTC, so ``date.today()``
labelled a Mon 06:30 Bangkok run as Sunday and silently skipped the weekly sources. Every run date
and weekday gate goes through :func:`today` instead. Genuine machine timestamps (``at`` in the
delivery journal, queue times, logs) stay UTC and do not use this module.

Timezone, first match wins: ``timezone`` in the profile's profile.yaml, ``timezone`` at the top of
config.yaml, then ``Asia/Bangkok``. "Now" is :func:`utcnow`; tests pin it by patching that function
or by passing ``now=``.
"""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import ConfigError

DEFAULT_TIMEZONE = "Asia/Bangkok"


def utcnow() -> datetime:
    """The injectable clock: an aware UTC datetime."""
    return datetime.now(timezone.utc)


def timezone_for(cfg: dict | None = None, profile: dict | str | None = None) -> str:
    """Timezone name for a run: profile, else config.yaml, else Asia/Bangkok.

    ``profile`` is a profile dict or an id. None means the only profile, when there is exactly one.
    """
    cfg = cfg or {}
    profiles = cfg.get("profiles") or []
    if isinstance(profile, str):
        profile = next((p for p in profiles if p.get("id") == profile), None)
    elif profile is None and len(profiles) == 1:
        profile = profiles[0]
    own = profile.get("timezone") if isinstance(profile, dict) else None
    return str(own or cfg.get("timezone") or DEFAULT_TIMEZONE)


def today(tz: str | None = None, now: datetime | None = None) -> date:
    """The calendar date in ``tz`` (default Asia/Bangkok) at ``now`` (default: the clock)."""
    moment = now if now is not None else utcnow()
    if moment.tzinfo is None:  # a naive datetime is taken as UTC, never as local time
        moment = moment.replace(tzinfo=timezone.utc)
    try:
        zone = ZoneInfo(tz or DEFAULT_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ConfigError(f"unknown timezone {tz!r}: use an IANA name such as {DEFAULT_TIMEZONE}") from None
    return moment.astimezone(zone).date()


def local_date(stamp: str | datetime, tz: str | None = None) -> date:
    """The calendar date in ``tz`` of a stored timestamp (an ISO string or a datetime).

    A naive timestamp is taken as UTC, like :func:`today`.
    """
    moment = datetime.fromisoformat(stamp) if isinstance(stamp, str) else stamp
    return today(tz, now=moment)
