"""JSearch via RapidAPI: broad aggregation, monthly quota. Budget-tracked."""

from ..models import Candidate
from ..normalize import candidate_key, truncate
from ._http import SourceError, request_json

HOST = "jsearch.p.rapidapi.com"
# Newest endpoint first; older ones are the fallback if RapidAPI retires or renames a version.
ENDPOINTS = tuple(f"https://{HOST}{path}" for path in ("/search-v2", "/search"))
# /search-v2 is slow (about 10 s, sometimes over 20 s): wait longer and retry once.
TIMEOUT = 60
RETRIES = 1


def jobs_of(payload) -> list | None:
    """Job list from either response shape: data=[...] (/search) or data={"jobs": [...]} (/search-v2)."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if isinstance(data, dict):
        data = data.get("jobs")
    return data if isinstance(data, list) else None


def fetch(query: dict, profile: str, secrets: dict) -> list[Candidate]:
    key = secrets.get("RAPIDAPI_KEY")
    if not key and "jsearch" not in secrets.get("_proxy", ()):
        raise SourceError("jsearch", None, "missing-key", "RAPIDAPI_KEY not set and no auth: proxy")
    # With `auth: proxy` the environment adds X-RapidAPI-Key itself; never send our own.
    headers = {"X-RapidAPI-Host": HOST, **({"X-RapidAPI-Key": key} if key else {})}
    params = {"query": query["query"], "page": "1",
              "num_pages": "1", "date_posted": query.get("date_posted", "week")}
    payload, error = None, None
    for api in ENDPOINTS:
        try:
            payload = request_json("jsearch", api, params, headers=headers, timeout=TIMEOUT,
                                   retries=RETRIES, secrets=[key])
        except SourceError as exc:
            error = exc
            if exc.kind in ("auth", "quota"):   # the older endpoint will say the same
                raise
            continue
        if jobs_of(payload) is not None:
            break
        error = SourceError("jsearch", 200, "bad-response", "unexpected response shape")
    else:
        raise error
    out = []
    for job in jobs_of(payload) or []:
        title, company = job.get("job_title", ""), job.get("employer_name", "")
        loc = ", ".join(x for x in (job.get("job_city"), job.get("job_country")) if x)
        out.append(Candidate(
            candidate_key=candidate_key("jsearch", job.get("job_id", ""), title, company),
            profile=profile, source="jsearch", title=title, company=company,
            location=loc, remote=job.get("job_is_remote"),
            contract_type=job.get("job_employment_type", ""),
            description=truncate(job.get("job_description", "")),
            url=job.get("job_apply_link", ""),
            posted_at=str(job.get("job_posted_at_datetime_utc", "")),
            source_id=job.get("job_id", ""),
        ))
    return out
