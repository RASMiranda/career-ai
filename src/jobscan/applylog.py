"""Application log for the browser-apply runs: one CSV row per job considered.

Lives in career-data as ``profiles/<id>/apply/log.csv`` (ADR-071). A root ``apply/log.csv`` is not read
(ADR-072). Columns: date, site, employer, role, job_id, status.
Lines starting with ``#`` are comments (TODO notes): kept on disk, skipped on read.
Dates are ISO (YYYY-MM-DD). A blank date means unknown; for ``employer_applied_recently`` an
unknown date counts as recent, so an employer is not applied to twice by accident.

Duplicate rule: ``is_duplicate`` matches any status, so a job already seen (even SKIPPED) is not
re-staged. Only the APPLIED statuses count toward ``employer_applied_recently``.
"""

import argparse
import csv
import io
import json
import re
import unicodedata
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from . import clock, layout
from .blacklist import canon

FIELDS = ("date", "site", "employer", "role", "job_id", "status")
# Single source of truth for apply statuses (ADR-049). ``bank.STATUSES`` (the jsonl outcome record)
# is this whole tuple; ``apply/log.csv`` accepts the same minus the two record-only states.
APPLY_STATUSES = ("CANDIDATE", "STAGED", "SUBMITTED", "UNCONFIRMED", "SKIPPED", "BLOCKED", "CLOSED",
                  "ALREADY_APPLIED")
STATUSES = tuple(s for s in APPLY_STATUSES if s not in ("STAGED", "CLOSED"))  # what log.csv accepts
APPLIED = ("SUBMITTED", "UNCONFIRMED", "ALREADY_APPLIED")


class ApplyLogError(ValueError):
    pass


def _data_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def read(path) -> list[dict]:
    """All rows, oldest first. A missing or empty file is an empty log."""
    p = Path(path)
    if not p.is_file():
        return []
    lines = _data_lines(p.read_text(encoding="utf-8"))
    if not lines:
        return []
    reader = csv.DictReader(io.StringIO("\n".join(lines)))
    if tuple(reader.fieldnames or ()) != FIELDS:
        raise ApplyLogError(f"{p}: header must be {','.join(FIELDS)}")
    rows = []
    for n, row in enumerate(reader, start=1):
        clean = {k: (row.get(k) or "").strip() for k in FIELDS}
        if clean["status"] not in STATUSES:
            raise ApplyLogError(f"{p}: row {n}: unknown status {clean['status']!r}")
        rows.append(clean)
    return rows


def append(path, *, site: str, employer: str, role: str, job_id: str, status: str,
           when: str | None = None) -> dict:
    """Add one row. ``when`` is an ISO date (default: today in the default timezone, ADR-085). Writes the header on first use."""
    if status not in STATUSES:
        raise ApplyLogError(f"unknown status {status!r}; one of {', '.join(STATUSES)}")
    if not str(site).strip() or not str(job_id).strip():
        raise ApplyLogError("site and job_id are required")
    stamp = when if when is not None else clock.today().isoformat()
    if stamp:
        try:
            date.fromisoformat(stamp)
        except ValueError:
            raise ApplyLogError(f"date {stamp!r} must be ISO (YYYY-MM-DD) or blank")
    row = {"date": stamp, "site": str(site).strip(), "employer": str(employer).strip(),
           "role": str(role).strip(), "job_id": str(job_id).strip(), "status": status}

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = p.read_text(encoding="utf-8") if p.is_file() else ""
    needs_header = not _data_lines(text)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    if needs_header:
        writer.writeheader()
    writer.writerow(row)
    separator = "\n" if text and not text.endswith("\n") else ""
    p.write_text(text + separator + buf.getvalue(), encoding="utf-8")
    return row


def is_duplicate(path, site: str, job_id: str) -> bool:
    """True when this site and job ID already have a row, whatever its status."""
    s, j = str(site).strip().lower(), str(job_id).strip()
    return any(r["site"].lower() == s and r["job_id"] == j for r in read(path))


def employer_applied_recently(path, employer: str, days: int = 180, today: date | None = None) -> bool:
    """True when an APPLIED row for this employer is dated within ``days`` (blank date counts)."""
    name = canon(employer)
    if not name:
        return False
    cutoff = (today or clock.today()) - timedelta(days=days)
    for r in read(path):
        if r["status"] not in APPLIED or canon(r["employer"]) != name:
            continue
        if not r["date"]:
            return True
        try:
            when = date.fromisoformat(r["date"])
        except ValueError:
            raise ApplyLogError(f"bad date {r['date']!r} for {r['employer']!r}")
        if when >= cutoff:
            return True
    return False


# Gender markers in job titles, e.g. "(m/f/n)". Matched after lowercasing.
_GENDER = re.compile(r"\((?:m/f/n|m/w/d|f/m/x|m/f/d|w/m/x|all genders)\)")
# A trailing work-mode tag: "- remote", "(remote)" or " remote".
_REMOTE_TAIL = re.compile(r"(?:\s*[-–—]\s*remote|\s*\(remote\)|\s+remote)\s*$")
_PUNCT_RUN = re.compile(r"[^\w]+")


def normalise_role(role: str) -> str:
    """Compare-key for a job title: lowercase, no gender marker, no trailing remote tag, words only.

    Pure, so the duplicate check and its tests share one rule. "Senior Engineer (Java) - remote (m/f/n)"
    and "Senior Engineer (Java)" give the same key.
    """
    s = _GENDER.sub(" ", str(role or "").lower()).strip()
    s = _REMOTE_TAIL.sub("", s).strip()
    return _PUNCT_RUN.sub(" ", s).strip()


def _employer_key(name: str) -> str:
    """``canon``, except that a name with non-Latin letters keeps them (ADR-120).

    ``canon`` keeps Latin only, so a Thai employer became "" and matched nothing: the duplicate check
    missed it and ``reconcile`` reported it as a gap on every run.
    """
    text = str(name or "")
    if not any(c.isalpha() and ord(c) > 0x24F for c in text):
        return canon(text)
    kept = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in text.casefold())
    return " ".join(kept.split())


def seen(path, employer: str, role: str) -> list[dict]:
    """Every APPLIED row on ANY site for this employer and normalised role (ADR-056(a)).

    Site and job ID are ignored on purpose: an aggregator that reposts one role under new IDs is
    still one application. SKIPPED and other non-applied rows never match.
    """
    name, key = _employer_key(employer), normalise_role(role)
    if not name or not key:
        return []
    return [r for r in read(path)
            if r["status"] in APPLIED and _employer_key(r["employer"]) == name
            and normalise_role(r["role"]) == key]


def unlogged(path, entries) -> list[dict]:
    """Entries from a site's own Applied list that no APPLIED row in the log covers (ADR-062).

    ``entries`` are dicts with ``employer`` and ``role``. Matching is ``seen``: employer and
    normalised role on any site, so a reworded title or a repost does not show as a gap. An entry with
    no employer (blank, "hidden", "arc-hidden") is matched on the role alone against APPLIED
    ``<site>-hidden-<id>`` rows, one row per entry (ADR-118). The result is what the run has not logged and
    may not have submitted itself.
    """
    entries = list(entries)
    hidden = [i for i, e in enumerate(entries) if _hidden_employer(e.get("employer", ""))]
    covered = set()
    if hidden:
        rows = [r for r in read(path) if r["status"] in APPLIED
                and _HIDDEN_ROW.match(str(r["employer"]).lower())]
        done = _covered_by_hidden(rows, [entries[i].get("role", "") for i in hidden])
        covered = {hidden[n] for n in done}
    out = []
    for i, e in enumerate(entries):
        if i in covered:
            continue
        if i not in hidden and (seen(path, e.get("employer", ""), e.get("role", ""))
                                or _covered_by_prefix(path, e.get("employer", ""), e.get("role", ""))):
            continue
        out.append(e)
    return out


# A requisition number some boards append to a title ("... REMOTE US ONLY - 1129"); the log row may not hold it.
_REQ_TAIL = re.compile(r"(?:\s*[-–—]\s*\d{3,6}|\s*\(ID:?\s*\d{3,}\))\s*$", re.I)
_TRANSIT_TAIL = re.compile(r"\s+[-–—]\s*(?:BTS|MRT)\b[^-–—()]*$", re.I)
_COMPOUND = re.compile(r"\b(front|back|full) (end|stack)\b")


def _reconcile_role_key(role: str) -> str:
    """``normalise_role`` of a title without board-added tails (reconcile only, ADR-098, ADR-120).

    Dropped: a trailing "- <requisition number>" or "(ID: <number>)", then a trailing Bangkok transit
    tag ("- BTS <station>", "- MRT <station>"). "front end", "back end" and "full stack" read as one word.
    """
    s = _REQ_TAIL.sub("", str(role or "").strip())
    s = _TRANSIT_TAIL.sub("", s)
    return _COMPOUND.sub(lambda m: m.group(1) + m.group(2), normalise_role(s))


def _covered_by_prefix(path, employer: str, role: str) -> bool:
    """True when an APPLIED row has the same normalised role and an employer name that is a whole-word
    prefix of the Applied list's name or the other way round ("OLX" on Indeed, "OLX Group" on Glassdoor).

    Reconcile only (ADR-095): two sites show one employer under different names, and a name-only gap is
    noise. ADR-098: a trailing "- <requisition number>" on either title is ignored here too. The duplicate check (``seen``) stays exact, so a looser match never drops a job to apply for.
    """
    name, key = _employer_key(employer), _reconcile_role_key(role)
    if not name or not key:
        return False
    for r in read(path):
        other = _employer_key(r["employer"])
        if (r["status"] in APPLIED and other and _reconcile_role_key(r["role"]) == key
                and (other == name or (other + " ").startswith(name + " ")
                     or (name + " ").startswith(other + " "))):
            return True
    return False


# Sites that hide the employer (Arc) log rows as ``arc-hidden-<job_id>`` (ADR-062). Their Applied lists
# show no employer and often a longer title than the log row (extra "- Fulltime - EMEA" tags), so an
# employer-and-title match can never succeed there. 2 Dec 2026: ``reconcile`` listed all 20 Applied
# entries as gaps, which told the run nothing. ADR-118: only these words may extend a title, and a row
# covers one entry; any other extra word is role meaning. The owner changes the list by PR.
HIDDEN_TAG_WORDS = frozenset(
    "fulltime full time part ft pt perm contract permanent worldwide ww remote emea apac latam na eu uk us based"
    .split())
HIDDEN_PREFIX = "arc-hidden-"
_HIDDEN_ROW = re.compile(r"^[a-z]+-hidden-")
_HIDDEN_EMPLOYER = re.compile(  # JobsDB shows "Private Advertiser", or its Thai wording (ADR-120)
    r"^(?:|hidden|employer hidden|arc[- ]?hidden|private advertiser|ผู้ประกอบการไม่เปิดเผยชื่อบริษัท)$")


def _hidden_employer(employer: str) -> bool:
    """True for an Applied-list entry with no employer name (blank, "hidden", "arc-hidden")."""
    return bool(_HIDDEN_EMPLOYER.match(str(employer or "").strip().lower()))


def _tag_extension(a: list[str], b: list[str]) -> bool:
    """True when one word list is the other plus trailing words that are all in ``HIDDEN_TAG_WORDS``."""
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return long_[:len(short)] == short and all(w in HIDDEN_TAG_WORDS for w in long_[len(short):])


def _covered_by_hidden(rows, roles) -> set[int]:
    """Indexes of the hidden-employer entry ``roles`` that APPLIED ``arc-hidden-`` ``rows`` cover (ADR-118).

    Each row covers at most one entry. Pass 1 pairs equal normalised titles, pass 2 pairs a title with one
    that adds only tag words (either one longer), both in input order and taking the first unused row.
    An empty title never matches, so an uncertain entry stays a gap.
    """
    keys = [normalise_role(role).split() for role in roles]
    pool = [normalise_role(r["role"]).split() for r in rows]
    free = [i for i, k in enumerate(pool) if k]
    covered: set[int] = set()
    for same in (lambda a, b: a == b, _tag_extension):
        for i, key in enumerate(keys):
            if i in covered or not key:
                continue
            j = next((j for j in free if same(key, pool[j])), None)
            if j is not None:
                free.remove(j)
                covered.add(i)
    return covered


def read_entries(path) -> list[dict]:
    """Rows of an Applied-list file: CSV with header ``employer,role`` (extra columns are ignored)."""
    p = Path(path)
    if not p.is_file():
        raise ApplyLogError(f"{p}: entries file not found")
    reader = csv.DictReader(io.StringIO(p.read_text(encoding="utf-8")))
    if not {"employer", "role"} <= set(reader.fieldnames or ()):
        raise ApplyLogError(f"{p}: header must include employer,role")
    return [{"employer": (r.get("employer") or "").strip(), "role": (r.get("role") or "").strip()}
            for r in reader if (r.get("employer") or "").strip() or (r.get("role") or "").strip()]


# ---- command line: upsert / outcome / check / batch (ADR-050, ADR-053) ------------------------

# Rows file for ``batch``: the log columns plus the outcome fields (ADR-053).
ROWS_FIELDS = ("date", "site", "employer", "role", "job_id", "status", "verified_by", "ts")
# Government ID shapes (ADR-049(c)): a formatted CPF, or a label followed by 6+ digits.
_ID_SHAPE = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")
_ID_LABEL = re.compile(r"(?i)(?:cpf|documento|passport|tax\s*id|ssn)\W{0,3}\d{6,}")


def _csv_line(row: dict) -> str:
    buf = io.StringIO()
    csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="").writerow(row)
    return buf.getvalue()


def _build_row(*, site, employer, role, job_id, status, when) -> dict:
    from .bank import _SITE  # lazy: bank imports this module
    if status not in STATUSES:
        raise ApplyLogError(f"unknown status {status!r}; one of {', '.join(STATUSES)}")
    if not str(site).strip() or not str(job_id).strip():
        raise ApplyLogError("site and job_id are required")
    if not _SITE.fullmatch(str(site).strip()):
        raise ApplyLogError(f"site {site!r} must be a lowercase slug such as greenhouse")
    try:
        date.fromisoformat(when)
    except ValueError:
        raise ApplyLogError(f"date {when!r} must be ISO (YYYY-MM-DD)")
    return {"date": when, "site": str(site).strip(), "employer": str(employer).strip(),
            "role": str(role).strip(), "job_id": str(job_id).strip(), "status": status}


def _apply_row_text(raw: str, row: dict) -> tuple[str, str]:
    """Put ``row`` into the log text. Returns (new text, "new" | "updated" | "unchanged").

    The row replaces the line with the same (site, job_id); every other line stays byte-identical.
    """
    lines = raw.splitlines(keepends=True)
    eol = "\r\n" if any(ln.endswith("\r\n") for ln in lines) else "\n"
    new = _csv_line(row)
    data_idx = [i for i, ln in enumerate(lines) if ln.strip() and not ln.lstrip().startswith("#")]
    if data_idx:
        header = next(csv.reader([lines[data_idx[0]].strip("\r\n")]))
        if tuple(header) != FIELDS:
            raise ApplyLogError(f"header must be {','.join(FIELDS)}")
        for i in data_idx[1:]:
            cells = next(csv.reader([lines[i].strip("\r\n")]), [])
            if (len(cells) == len(FIELDS) and cells[1].strip().lower() == row["site"].lower()
                    and cells[4].strip() == row["job_id"]):
                tail = lines[i][len(lines[i].rstrip("\r\n")):]
                if lines[i] == new + tail:
                    return raw, "unchanged"
                lines[i] = new + tail
                return "".join(lines), "updated"
    if not data_idx:
        lines.append(",".join(FIELDS) + eol)
    elif lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += eol
    lines.append(new + eol)
    return "".join(lines), "new"


def upsert(path, *, site, employer, role, job_id, status, when) -> str:
    """Replace the row with this (site, job_id) in place, or append it. Other lines stay byte-identical."""
    row = _build_row(site=site, employer=employer, role=role, job_id=job_id, status=status, when=when)
    p = Path(path)
    raw = p.read_bytes().decode("utf-8") if p.is_file() else ""
    text, action = _apply_row_text(raw, row)
    if action != "unchanged":
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))
    return _csv_line(row)


def _id_problems(text: str, name: str) -> list[str]:
    """Lines that look like a government ID number. Names the place, never the matched value."""
    return [f"{name}:{n}: looks like a government ID number; remove it (value not shown)"
            for n, line in enumerate(text.splitlines(), start=1)
            if _ID_SHAPE.search(line) or _ID_LABEL.search(line)]


def _outcome_keys(root: Path, profile: str | None = None) -> tuple[set, list[str]]:
    """(site, job_id) pairs with a jsonl outcome under the profile's logs/apply, and any problems."""
    keys, problems = set(), []
    folder = layout.apply_path(root, "logs/apply", profile)
    for f in sorted(folder.glob("*.jsonl")) if folder.is_dir() else []:
        text = f.read_text(encoding="utf-8")
        problems += _id_problems(text, str(f))
        for n, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                problems.append(f"{f}:{n}: not valid JSON")
                continue
            if isinstance(rec, dict) and "error_code" not in rec:  # failure lines (faillog) share the folder
                keys.add((str(rec.get("site", "")), str(rec.get("job_id", ""))))
    return keys, problems


LEGACY_FIELDS = ("site", "job_id", "reason")
LEGACY_FILE = "apply/legacy-outcomes.csv"  # under the profile folder (ADR-054, ADR-071)


def _legacy_allowlist(p: Path) -> dict[tuple[str, str], int]:
    """(site, job_id) -> line number from the legacy-outcomes file. A missing file is an empty list."""
    if not p.is_file():
        return {}
    numbered = [(n, ln) for n, ln in enumerate(p.read_text(encoding="utf-8").splitlines(), start=1)
                if ln.strip() and not ln.lstrip().startswith("#")]
    if not numbered or tuple(h.strip() for h in next(csv.reader([numbered[0][1]]))) != LEGACY_FIELDS:
        raise ApplyLogError(f"{p}: header must be {','.join(LEGACY_FIELDS)}")
    out: dict[tuple[str, str], int] = {}
    for n, ln in numbered[1:]:
        cells = next(csv.reader([ln]), [])
        if len(cells) != len(LEGACY_FIELDS):
            raise ApplyLogError(f"{p}:{n}: expected {len(LEGACY_FIELDS)} fields")
        site, job_id, reason = (c.strip() for c in cells)
        if not site or not job_id or not reason:
            raise ApplyLogError(f"{p}:{n}: site, job_id and reason are all required")
        key = (site, job_id)
        if key in out:
            raise ApplyLogError(f"{p}:{n}: duplicate entry (first at line {out[key]})")
        out[key] = n
    return out


def check_log(log, data=None, profile: str | None = None):
    """Validate apply/log.csv and, given ``data``, the profile's jsonl outcomes (ADR-071).

    Returns (errors, gaps, warnings, rows, legacy). A structural error in the CSV raises ApplyLogError,
    as ``read`` does. ``gaps``: SUBMITTED rows with no outcome and not on the legacy allowlist; these
    fail --strict. ``legacy``: SUBMITTED log rows with no outcome that the allowlist covers, one per row. ``warnings``: stale
    allowlist entries; they never fail. A job ID is echoed only when it is in the log.
    """
    p = Path(log)
    rows = read(p)
    text = p.read_text(encoding="utf-8") if p.is_file() else ""
    errors = _id_problems(text, str(p))
    raw = p.read_bytes() if p.is_file() else b""
    if b"\r" in raw:
        errors.append(f"{p}: contains CR line endings; the log is LF only")
    for n, line in enumerate(text.splitlines(), start=1):
        if line.startswith(("<<<<<<<", "=======", ">>>>>>>")):
            errors.append(f"{p}:{n}: merge conflict marker")
    for r in rows:
        # ADR-115: a hidden-employer Arc row must carry its job ID in the employer label
        # (arc-hidden-<job_id>), or reconcile cannot match it to the Applied list.
        if r["site"] == "arc" and _hidden_employer(r["employer"]) and r["employer"] != HIDDEN_PREFIX + r["job_id"]:
            errors.append(f"{p}: arc row for job {r['job_id']} has employer '{r['employer']}'; "
                          f"a hidden employer must be {HIDDEN_PREFIX}<job_id> (ADR-115)")
    gaps, warnings, legacy = [], [], 0
    if data is not None:
        root = Path(data)
        if not root.is_dir():
            raise ApplyLogError(f"data folder not found: {root}")
        keys, outcome_problems = _outcome_keys(root, profile)
        errors += outcome_problems
        allow_path = layout.apply_path(root, LEGACY_FILE, profile)
        allow = _legacy_allowlist(allow_path)
        if allow_path.is_file():
            errors += _id_problems(allow_path.read_text(encoding="utf-8"), str(allow_path))
        submitted = {(r["site"], r["job_id"]) for r in rows if r["status"] == "SUBMITTED"}
        for r in rows:
            key = (r["site"], r["job_id"])
            if r["status"] != "SUBMITTED" or key in keys:
                continue
            if key in allow:
                legacy += 1  # one per log row: a key can repeat (e.g. several rows with the same ID)
            else:
                gaps.append(f"no outcome for {r['site']} {r['job_id']}")
        for key in sorted(keys - {(r["site"], r["job_id"]) for r in rows}):
            # jsonl outcome with no log row at all: the reverse of a gap (ADR-061)
            warnings.append(f"outcome without a log row: {key[0]} {key[1]}")
        for key, line in allow.items():
            if key in submitted and key in keys:
                warnings.append(f"legacy entry has an outcome: {key[0]} {key[1]}")
            elif key not in submitted:
                # no echo: this job ID is not in the log
                warnings.append(f"legacy entry at line {line} has no SUBMITTED row in the log")
    return errors, gaps, warnings, len(rows), legacy


def read_rows(path) -> list[tuple[int, dict]]:
    """Rows of a batch file as (row number, fields). Row numbers count data rows from 1."""
    p = Path(path)
    if not p.is_file():
        raise ApplyLogError(f"{p}: rows file not found")
    lines = _data_lines(p.read_text(encoding="utf-8"))
    if not lines:
        return []
    reader = csv.DictReader(io.StringIO("\n".join(lines)))
    if tuple(reader.fieldnames or ()) != ROWS_FIELDS:
        raise ApplyLogError(f"{p}: header must be {','.join(ROWS_FIELDS)}")
    out = []
    for n, raw in enumerate(reader, start=1):
        if None in raw:
            raise ApplyLogError(f"row {n}: more cells than the header")
        out.append((n, {k: (raw.get(k) or "").strip() for k in ROWS_FIELDS}))
    return out


def _batch_outcome(n: int, r: dict, seen: set):
    """Validate one rows-file row. Returns the outcome record to write, or None when there is none."""
    from . import bank

    def fail(msg: str):
        raise ApplyLogError(f"row {n}: {msg}")

    for f in ("date", "site", "job_id", "status", "ts"):
        if not r[f]:
            fail(f"{f} is required")
    if r["status"] not in STATUSES:
        fail(f"unknown status {r['status']!r}; one of {', '.join(STATUSES)}")
    if r["verified_by"] and r["verified_by"] not in bank.VERIFIED_BY:
        fail(f"verified_by must be one of {', '.join(bank.VERIFIED_BY)}, or blank")
    if r["status"] == "SUBMITTED" and not r["verified_by"]:
        fail("a SUBMITTED row must say how it was verified (verified_by)")
    if r["status"] == "ALREADY_APPLIED" and r["verified_by"] not in ("site_applied_list", "human"):
        fail("an ALREADY_APPLIED row must be verified by site_applied_list or human")
    if not bank._SITE.fullmatch(r["site"]):
        fail(f"site {r['site']!r} must be a lowercase slug such as greenhouse")
    try:
        date.fromisoformat(r["date"])
    except ValueError:
        fail(f"date {r['date']!r} must be ISO (YYYY-MM-DD)")
    try:
        datetime.fromisoformat(r["ts"])
    except ValueError:
        fail(f"ts {r['ts']!r} must be ISO")
    key = (r["site"], r["job_id"])
    if key in seen:
        fail(f"site and job_id {r['site']} {r['job_id']} appear twice in the file")
    seen.add(key)
    if not (r["verified_by"] or r["status"] in ("SUBMITTED", "ALREADY_APPLIED")):
        return None
    outcome = bank.ApplyOutcome(job_id=r["job_id"], employer=r["employer"], role=r["role"],
                                site=r["site"], status=r["status"], verified_by=r["verified_by"],
                                ts=r["ts"])
    try:
        return bank.validate_outcome(outcome)
    except bank.ApplyOutcomeError as e:
        fail(str(e))


def batch(log, data, rows_file, profile: str | None = None) -> dict:
    """Validate every row first, then write the log rows and jsonl outcomes. All or nothing.

    Idempotent: a row already in the log is left alone, and an outcome line already on disk is not
    written twice. Returns counts: new, updated, unchanged, outcomes (lines written).
    """
    from dataclasses import asdict
    from . import bank
    from .config import data_root

    rows = read_rows(rows_file)
    seen: set = set()
    plan = [(n, r, _batch_outcome(n, r, seen)) for n, r in rows]

    p = Path(log)
    raw = p.read_bytes().decode("utf-8") if p.is_file() else ""
    counts = {"new": 0, "updated": 0, "unchanged": 0}
    text = raw
    for _n, r, _outcome in plan:
        row = _build_row(site=r["site"], employer=r["employer"], role=r["role"], job_id=r["job_id"],
                         status=r["status"], when=r["date"])
        text, action = _apply_row_text(text, row)
        counts[action] += 1

    root = data_root(data)
    problems = _id_problems(text, str(p))
    outcome_writes = []  # (path, line) still to be written
    for _n, _r, outcome in plan:
        if outcome is None:
            continue
        clean = bank.ApplyOutcome(**{k: bank.redact(v) for k, v in asdict(outcome).items()})
        line = json.dumps(asdict(clean), sort_keys=True, ensure_ascii=False)
        target = bank.outcome_path(root, clean.site, clean.ts, profile)
        have = target.read_text(encoding="utf-8").splitlines() if target.is_file() else []
        problems += _id_problems(line, str(target))
        if line not in have:
            outcome_writes.append((target, line))
    if problems:
        raise ApplyLogError("; ".join(problems))

    for target, line in outcome_writes:
        target.parent.mkdir(parents=True, exist_ok=True)
        lead = ""
        if target.is_file() and target.read_bytes()[-1:] not in (b"", b"\n"):
            lead = "\n"
        with target.open("a", encoding="utf-8") as fh:
            fh.write(lead + line + "\n")
    if text != raw:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))
    return {**counts, "outcomes": len(outcome_writes)}


def _log_arg(a) -> Path:
    """``--log`` as given (relative to the cwd), else the profile's apply/log.csv under ``--data`` (ADR-071)."""
    from .config import data_root
    if a.log:
        return Path(a.log)
    if not a.data:
        raise ApplyLogError("pass --log, or --data (and --profile) for the profile's apply/log.csv")
    return layout.apply_path(data_root(a.data), "apply/log.csv", a.profile)


def _check(log, data, strict: bool, profile: str | None = None) -> int:
    errors, gaps, warnings, rows, legacy = check_log(log, data, profile)
    if errors:
        for e in errors:
            print(f"error: {e}", file=sys.stderr)
        return 2
    for g in gaps:
        print(f"warning: {g}")
    for w in warnings:
        print(f"warning: {w}")
    if data is not None:
        print(f"legacy: {legacy}")
    if strict and gaps:
        print(f"error: --strict: {len(gaps)} SUBMITTED row(s) without an outcome", file=sys.stderr)
        return 2
    print(f"ok, {rows} rows")
    return 0


def main(argv=None) -> int:
    from . import bank
    ap = argparse.ArgumentParser(prog="python -m jobscan.applylog")
    sub = ap.add_subparsers(dest="cmd", required=True)
    def log_arg(q, data=True):
        q.add_argument("--log", default=None,
                       help="log file (relative to the cwd); default: profiles/<id>/apply/log.csv in --data")
        q.add_argument("--profile", help="profile id when the data repo has several (default: the only one)")
        if data:
            q.add_argument("--data", help="data repo; with no --log, the profile's apply/log.csv is used; "
                                          "for check, also check the jsonl outcomes")

    for name in ("upsert", "outcome"):
        q = sub.add_parser(name)
        if name == "upsert":
            log_arg(q)
            q.add_argument("--date", required=True)
        else:
            q.add_argument("--data", required=True)
            q.add_argument("--profile", help="profile id when the data repo has several (default: the only one)")
            q.add_argument("--ts", required=True)
            q.add_argument("--verified-by", default="", choices=["", *bank.VERIFIED_BY])
        for f in ("site", "employer", "role", "job-id", "status"):
            q.add_argument("--" + f, required=True)
    b = sub.add_parser("batch", help="validate a rows file, then write its log rows and outcomes")
    log_arg(b, data=False)
    b.add_argument("--data", required=True)
    b.add_argument("--file", required=True)
    s = sub.add_parser("seen", help="list APPLIED rows for this employer and role on any site; exit 1 if any")
    log_arg(s)
    s.add_argument("--employer", required=True)
    s.add_argument("--role", required=True)
    r = sub.add_parser("reconcile", help="list Applied-list entries that no APPLIED log row covers; exit 1 if any")
    log_arg(r)
    r.add_argument("--file", required=True, help="CSV of the site's Applied list, header employer,role")
    c = sub.add_parser("check")
    log_arg(c)
    c.add_argument("--strict", action="store_true", help="exit 2 when a SUBMITTED row has no outcome")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "upsert":
            print(upsert(_log_arg(a), site=a.site, employer=a.employer, role=a.role, job_id=a.job_id,
                         status=a.status, when=a.date))
        elif a.cmd == "outcome":
            path = bank.append_outcome(bank.ApplyOutcome(
                job_id=a.job_id, employer=a.employer, role=a.role, site=a.site, status=a.status,
                verified_by=a.verified_by, ts=a.ts), data=a.data, profile=a.profile)
            print(path)
        elif a.cmd == "batch":
            counts = batch(_log_arg(a), a.data, a.file, a.profile)
            print(f"{counts['new']} new, {counts['updated']} updated, {counts['unchanged']} unchanged")
            print(f"outcomes: {counts['outcomes']} written")
            return _check(_log_arg(a), a.data, strict=False, profile=a.profile)
        elif a.cmd == "seen":
            matches = seen(_log_arg(a), a.employer, a.role)
            for r in matches:
                print(",".join((r["site"], r["job_id"], r["date"], r["status"])))
            return 1 if matches else 0
        elif a.cmd == "reconcile":
            missing = unlogged(_log_arg(a), read_entries(a.file))
            for e in missing:
                print(",".join(f'"{v}"' if "," in v else v for v in (e["employer"], e["role"])))
            return 1 if missing else 0
        else:
            return _check(_log_arg(a), a.data, a.strict, a.profile)
    except (ApplyLogError, bank.ApplyOutcomeError, ValueError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
