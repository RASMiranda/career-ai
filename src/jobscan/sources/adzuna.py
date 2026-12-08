"""Adzuna: country-scoped job API. Free developer tier; needs app id + key."""

from ..models import Candidate
from ..normalize import candidate_key, truncate
from ._http import SourceError, fetch_json


# Countries Adzuna serves (the {country} segment of its URL). Maintained by hand; no pt.
SUPPORTED_COUNTRIES = frozenset(
    "at au be br ca ch de es fr gb in it mx nl nz pl sg us za".split())


def fetch(query: dict, profile: str, secrets: dict) -> list[Candidate]:
    app_id, app_key = secrets.get("ADZUNA_APP_ID"), secrets.get("ADZUNA_APP_KEY")
    missing = [n for n, v in (("ADZUNA_APP_ID", app_id), ("ADZUNA_APP_KEY", app_key)) if not v]
    if missing:
        raise SourceError("adzuna", "missing-key", detail=f"{' and '.join(missing)} not set")
    country = str(query.get("country", "gb")).strip().lower()
    if country not in SUPPORTED_COUNTRIES:   # fail before any request or budget spend
        raise SourceError("adzuna", "unsupported-country", detail=country)
    try:
        payload = fetch_json(
            "adzuna",
            f"https://api.adzuna.com/v1/api/jobs/{country}/search/1",
            {
                "app_id": app_id, "app_key": app_key,
                "what": query["query"], "results_per_page": query.get("limit", 30),
                "max_days_old": query.get("max_days_old", 7),
                "content-type": "application/json",
            },
            secrets=[app_id, app_key],
        )
    except SourceError as exc:   # name the query's country; the detail never holds a key
        raise SourceError("adzuna", exc.kind, exc.status,
                          f"country {country}: {exc.detail}" if exc.detail else f"country {country}") from exc
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list):   # an empty list is a result; a missing one is not
        raise SourceError("adzuna", "bad-response", 200, "unexpected response shape")
    out = []
    for job in results:
        company = (job.get("company") or {}).get("display_name", "")
        title = job.get("title", "")
        salary = ""
        if job.get("salary_min"):
            salary = f"{job.get('salary_min')}-{job.get('salary_max')} {job.get('currency','')}".strip()
        out.append(Candidate(
            candidate_key=candidate_key("adzuna", str(job.get("id", "")), title, company),
            profile=profile, source="adzuna", title=title, company=company,
            location=(job.get("location") or {}).get("display_name", ""),
            contract_type=job.get("contract_type", ""), salary=salary,
            description=truncate(job.get("description", "")),
            url=job.get("redirect_url", ""), posted_at=job.get("created", ""),
            source_id=str(job.get("id", "")),
        ))
    return out
