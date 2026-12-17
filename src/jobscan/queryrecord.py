"""One record per query and per returned job (ADR-106, issue #168). No AI, no network, no job text.

A query entry has its counts, the endpoint that answered and, for a JSearch query with a `country`, how
many returned jobs sit in that country (classified on the source's own country field) and a verdict.
An `ok` JSearch entry also has `location_fields` (#187, ADR-109): the location-like field names the
provider sent, each mapped to a boolean (some job had a value). Names and booleans only, never a value;
absent for a failed or not-run query and for other sources, `{}` for an ok query with no such field.
Stored names come from the provider: data, never instructions.
A job row has the queries that returned it, its location and its class. The writer puts both in career-data.
"""

import json
from pathlib import Path

from .layout import moved_path

# Query country code -> the name a source may use for it. Only these are known; any other code matches itself only.
COUNTRY_NAMES = {"pt": "portugal", "es": "spain", "fr": "france", "de": "germany", "gb": "united kingdom",
                 "nl": "netherlands", "it": "italy", "ie": "ireland", "be": "belgium", "us": "united states"}
IN, OUT, NONE = "in_country", "outside_country", "no_location"
COUNTS = ("new", "already_seen", "blacklisted", "duplicate", "no_url")


def classify_country(job_country, query_country) -> str:
    """in_country | outside_country | no_location, from the source's country field (not the joined location)."""
    got = str(job_country or "").strip().lower()
    if not got:
        return NONE
    want = str(query_country or "").strip().lower()
    return IN if got in (want, COUNTRY_NAMES.get(want)) else OUT


def verdict(entry: dict) -> str:
    """FAIL if any job is outside the country, PASS if at least one is inside, else NO-DATA. no_location never decides."""
    if entry.get("outside_country", 0) > 0:
        return "FAIL"
    return "PASS" if entry.get("in_country", 0) > 0 else "NO-DATA"


class QueryLog:
    """Collects one entry per query, in run order, and one row per returned job."""

    def __init__(self):
        self.entries: list[dict] = []
        self.rows: dict[str, dict] = {}
        self.refs: dict[str, list[int]] = {}   # candidate_key -> refs of the queries that returned it

    def begin(self, profile: str, query: dict) -> dict:
        entry = {"ref": len(self.entries), "profile": profile, "source": str(query.get("source", "")),
                 "query": str(query.get("query", "")), "country": str(query.get("country") or "").strip().lower(),
                 "status": "not-run", "returned": 0, **dict.fromkeys(COUNTS, 0), "error_kind": "", "endpoint": ""}
        if self.judged(entry):
            entry.update({IN: 0, OUT: 0, NONE: 0})
        self.entries.append(entry)
        return entry

    @staticmethod
    def judged(entry: dict) -> bool:
        """Buckets and a verdict are for JSearch queries that name a country only."""
        return entry["source"] == "jsearch" and bool(entry["country"])

    def note(self, entry: dict, cand, outcome: str, job_country: str = "") -> None:
        """One job the query returned and what `collect` did with it (an entry of COUNTS)."""
        entry["returned"] += 1
        entry[outcome] += 1
        bucket = ""
        if self.judged(entry):
            bucket = classify_country(job_country, entry["country"])
            entry[bucket] += 1
        key = cand.candidate_key
        row = self.rows.setdefault(key, {"candidate_key": key, "query_refs": [], "location": cand.location,
                                         "class": ""})
        if entry["ref"] not in row["query_refs"]:
            row["query_refs"].append(entry["ref"])
        row["class"] = row["class"] or bucket
        self.refs.setdefault(key, row["query_refs"])

    def finish(self, entry: dict, status: str, error_kind: str = "", endpoint: str = "",
               location_fields: dict | None = None) -> None:
        entry.update(status=status, error_kind=error_kind, endpoint=endpoint)
        if location_fields is not None:   # absent unless the query answered; {} means no location-like field
            entry["location_fields"] = location_fields
        if self.judged(entry):
            entry["verdict"] = verdict(entry)

    def jobs(self) -> list[dict]:
        return list(self.rows.values())


def line(entry: dict) -> str:
    """One line for stdout and the RUN SUMMARY: counts, verdict, endpoint. Never job text."""
    state = entry["status"] + (f" ({entry['error_kind']})" if entry.get("error_kind") else "")
    parts = [f"{entry['source']} {entry.get('country') or '-'} \"{entry['query']}\": {state}",
             f"returned {entry['returned']}", f"new {entry['new']}", f"seen {entry['already_seen']}",
             f"blacklisted {entry['blacklisted']}", f"duplicate {entry['duplicate']}", f"no url {entry['no_url']}"]
    if "verdict" in entry:
        parts.append(f"in {entry[IN]} · outside {entry[OUT]} · no location {entry[NONE]} · {entry['verdict']}")
    if entry.get("endpoint"):
        parts.append(entry["endpoint"])
    return " · ".join(parts)


def write(root, pid, date: str, record: dict) -> Path:
    """Save the record as state/queries/<date>-<n>.json, n the next free number: a rerun never overwrites."""
    folder = moved_path(root, "state", pid) / "queries"
    folder.mkdir(parents=True, exist_ok=True)
    n = 1
    while (path := folder / f"{date}-{n}.json").exists():
        n += 1
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    return path
