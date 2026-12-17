"""Seen-set, API budget and delivery journal.

State is persisted in the private data repo so history and criteria stay
together and neither leaks into the public code repo.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from . import clock
from . import layout
from .layout import moved_path


def _read(path: Path, default):
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)  # atomic: a crash mid-write never leaves a truncated file


class Seen:
    def __init__(self, root: Path, pid: str | None = None, tz: str | None = None):
        self.tz = tz
        self.path = moved_path(root, "state/job-scan-seen.json", pid)
        self.data = _read(self.path, {})

    def __contains__(self, key: str) -> bool:
        return key in self.data

    def add(self, key: str, title: str, company: str) -> None:
        self.data[key] = {
            "title": title,
            "company": company,
            "first_seen": clock.today(self.tz).isoformat(),  # run date, in the profile timezone
        }

    def save(self) -> None:
        _write(self.path, self.data)


class Budget:
    """Monthly request counter for quota-limited APIs."""

    def __init__(self, root: Path, limits: dict, pid: str | None = None, tz: str | None = None,
                 share: dict | None = None, keyed: tuple = ()):
        """``share`` is None for the owner. For a guest it is the most the guest may itself spend per
        source in a month; a keyed or limited source that it does not name gets 0 (ADR-107)."""
        self.share, self.keyed = share, keyed
        self.path = moved_path(root, "state/job-scan-budget.json", pid)
        self.limits = limits or {}
        self.data = _read(self.path, {})
        self.month = clock.today(tz).strftime("%Y-%m")  # rolls over on the profile-timezone date, not UTC
        self.data.setdefault(self.month, {})
        # One monthly limit per source for all profiles: add up what the others spent this month.
        self.others: dict[str, int] = {}
        for other in layout.profile_ids(root):
            path = moved_path(root, "state/job-scan-budget.json", other)
            if path != self.path:
                for source, n in _read(path, {}).get(self.month, {}).items():
                    self.others[source] = self.others.get(source, 0) + n

    def remaining(self, source: str) -> int:
        own = self.data[self.month].get(source, 0)
        limit = self.limits.get(source)
        left = 10**6 if limit is None else limit - own - self.others.get(source, 0)
        if self.share is not None and (limit is not None or source in self.keyed):
            left = min(left, self.share.get(source, 0) - own)
        return max(0, left)

    def _classify(self, source: str) -> str:
        """Why `remaining` is 0, in one place for every reader: "unset" (a guest never granted a share, absent
        or 0), "used" (its share is spent) or "exhausted" (the shared pool is spent)."""
        limit = self.limits.get(source)
        pool = 10**6 if limit is None else limit - self.data[self.month].get(source, 0) - self.others.get(source, 0)
        if pool > 0 and self.share is not None and (limit is not None or source in self.keyed):
            return "unset" if self.share.get(source, 0) <= 0 else "used"
        return "exhausted"

    def stop_reason(self, source: str) -> str:
        """Why `remaining` is 0: the guest's own share (0 or used up) or the spent shared pool."""
        return {"unset": "budget share 0", "used": "guest budget share used"}.get(
            self._classify(source), "monthly budget exhausted")

    def never_granted(self, source: str) -> str | None:
        """Why a guest never had a share of ``source``: "no share set" (key absent) or "share set to 0".
        None for a used-up share, a spent pool or the owner. Reporting only: `remaining` decides access."""
        if self._classify(source) != "unset":
            return None
        return "no share set" if source not in self.share else "share set to 0"

    def spend(self, source: str, n: int = 1) -> None:
        self.data[self.month][source] = self.data[self.month].get(source, 0) + n

    def save(self) -> None:
        for month in list(self.data):  # keep the file small: 12 months is plenty
            if month < self.month and len(self.data) > 12:
                self.data.pop(month)
        _write(self.path, self.data)


class Journal:
    """Append-only delivery journal. A run left in `sending` is never retried
    automatically: the outcome is unknown and a human must look."""

    STATES = ("prepared", "sending", "sent", "completed", "skipped", "failed")

    def __init__(self, root: Path, pid: str | None = None):
        self.path = moved_path(root, "state/job-scan-delivery.json", pid)
        self.data = _read(self.path, {"runs": []})

    def has_open_send(self) -> bool:
        return any(r.get("state") == "sending" for r in self.data["runs"])

    def record(self, run_id: str, state: str, **extra) -> None:
        if state not in self.STATES:
            raise ValueError(f"unknown journal state: {state}")
        self.data["runs"].append(
            {
                "run_id": run_id,
                "state": state,
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                **extra,
            }
        )
        self.data["runs"] = self.data["runs"][-200:]

    def save(self) -> None:
        _write(self.path, self.data)
