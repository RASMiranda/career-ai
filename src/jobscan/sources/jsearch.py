"""JSearch via RapidAPI: broad aggregation, monthly quota. Budget-tracked."""

from urllib.parse import urlparse

from ..models import Candidate
from ..normalize import candidate_key, truncate
from ._http import SourceError, fetch_json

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


class Results(list):
    """The candidates, plus what collect records about the query (#168): the path of the endpoint that
    answered and each job's raw `job_country` by candidate_key. A plain list for every other caller."""

    def __init__(self, *args, endpoint: str = "", countries: dict | None = None):
        super().__init__(*args)
        self.endpoint = endpoint
        self.countries = countries if countries is not None else {}


def fetch(query: dict, profile: str, secrets: dict) -> Results:
    key = secrets.get("RAPIDAPI_KEY")
    if not key and "jsearch" not in secrets.get("_proxy", ()):
        raise SourceError("jsearch", "missing-key", detail="RAPIDAPI_KEY is not set and config.yaml has no auth: proxy")
    # With `auth: proxy` the environment adds X-RapidAPI-Key itself; never send our own.
    headers = {"X-RapidAPI-Host": HOST, **({"X-RapidAPI-Key": key} if key else {})}
    params = {"query": query["query"], "page": "1",
              "num_pages": "1", "date_posted": query.get("date_posted", "week")}
    if query.get("country"):   # without it the request is unchanged (provider default)
        params["country"] = str(query["country"]).strip().lower()
    payload, error, answered = None, None, ""
    for api in ENDPOINTS:
        try:
            payload = fetch_json("jsearch", api, params, headers=headers, timeout=TIMEOUT,
                                 retries=RETRIES, secrets=[key])
        except SourceError as exc:
            if exc.kind in ("auth", "quota"):   # another endpoint will not change a key or a quota
                raise
            error = exc
            continue
        if jobs_of(payload) is not None:   # a 200 with an empty list is a result, not an error
            answered = urlparse(api).path
            break
        error = SourceError("jsearch", "bad-response", 200, "unexpected response shape")
        payload = None
    if payload is None:   # collect records the error and spends no budget
        raise error
    out = Results(endpoint=answered)
    for job in jobs_of(payload) or []:
        title, company = job.get("job_title", ""), job.get("employer_name", "")
        loc = ", ".join(x for x in (job.get("job_city"), job.get("job_country")) if x)
        key = candidate_key("jsearch", job.get("job_id", ""), title, company)
        out.countries[key] = str(job.get("job_country") or "")
        out.append(Candidate(
            candidate_key=key,
            profile=profile, source="jsearch", title=title, company=company,
            location=loc, remote=job.get("job_is_remote"),
            contract_type=job.get("job_employment_type", ""),
            description=truncate(job.get("job_description", "")),
            url=job.get("job_apply_link", ""),
            posted_at=str(job.get("job_posted_at_datetime_utc", "")),
            source_id=job.get("job_id", ""),
        ))
    return out
