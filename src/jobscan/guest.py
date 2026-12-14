"""Who is a scan-only guest, and what a guest may cost (ADR-107).

With one profile there is no guest: that profile is the owner's own scan, unchanged. With several, every
profile without ``apply_allowed: true`` is a guest, and so is one whose authorization cannot be read.
"""

from . import layout
from .apply import authz
from .config import ConfigError, load_authorization

MAX_GUESTS = 1
MAX_TO_SCORE = 20
KEYED_SOURCES = ("adzuna", "jsearch")  # share one key and one monthly quota with the owner


def guests(root) -> set[str]:
    ids = layout.profile_ids(root)
    if len(ids) < 2:
        return set()
    out = set()
    for pid in ids:
        try:
            if authz.scan_only(load_authorization(root, pid)):
                out.add(pid)
        except ConfigError:
            out.add(pid)
    return out
