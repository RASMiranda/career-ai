import json
import urllib.error
import urllib.parse
import urllib.request

UA = "career-ai-jobscan/0.1 (+https://github.com/RASMiranda)"


def _transient(exc: Exception) -> bool:
    """Worth one more try: a timeout or a 5xx. A 401/403/404/429 will not change on retry."""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code >= 500
    return isinstance(getattr(exc, "reason", exc), TimeoutError)


def get_json(url: str, params: dict | None = None, headers: dict | None = None,
             timeout: int = 20, retries: int = 0) -> dict | list | None:
    """JSON from url, or None on any failure. `retries` extra tries, only after a transient failure."""
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError,
                json.JSONDecodeError, OSError) as exc:
            if attempt == retries or not _transient(exc):
                return None


def probe_json(url: str, params: dict | None = None, headers: dict | None = None,
               timeout: int = 20) -> tuple[int | None, object, str]:
    """Like get_json but says what went wrong: (HTTP status or None, payload, error class)."""
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            try:
                return resp.status, json.loads(resp.read().decode("utf-8", "replace")), ""
            except json.JSONDecodeError:
                return resp.status, None, "JSONDecodeError"
    except urllib.error.HTTPError as exc:
        try:
            body = " ".join(exc.read(300).decode("utf-8", "replace").split())
        except Exception:
            body = ""
        return exc.code, None, f"HTTPError: {body}" if body else "HTTPError"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", None) or exc
        return None, None, f"{type(exc).__name__}: {reason}"


class SourceError(ConnectionError):
    """A keyed source failed, with the reason the owner can act on (ADR-086).

    ``kind`` is one of: missing-key, auth (401/403), quota (429), not-found (404), server (5xx),
    network (no response), bad-response (200 but not usable JSON). The text never holds a key.
    """

    def __init__(self, source: str, kind: str, status: int | None = None, detail: str = ""):
        self.source, self.kind, self.status, self.detail = source, kind, status, detail
        head = f"HTTP {status} {kind}" if status else kind
        super().__init__(f"{source}: {head}" + (f" ({detail})" if detail else ""))


def _kind(status: int | None, error: str) -> str:
    if status is None:
        return "network"
    if status in (401, 403):
        return "auth"
    if status == 429:
        return "quota"
    if status == 404:
        return "not-found"
    if status >= 500:
        return "server"
    return "bad-response" if status == 200 else "http-error"


def _detail(error: str, secrets) -> str:
    """The provider's short message, key-free and at most 80 characters."""
    text = error.split(": ", 1)[1] if error.startswith("HTTPError: ") else error
    try:
        data = json.loads(text)
        text = str(data.get("message") or data.get("error") or text) if isinstance(data, dict) else text
    except (ValueError, TypeError):
        pass
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    from ..redact import scrub_text   # emails and phone numbers a provider may echo back
    return scrub_text(" ".join(text.split()))[:80]


def fetch_json(source: str, url: str, params: dict | None = None, headers: dict | None = None,
               timeout: int = 20, retries: int = 0, secrets=()):
    """JSON from a keyed source, or SourceError saying why not. One retry only after a timeout or a 5xx."""
    for attempt in range(retries + 1):
        status, payload, error = probe_json(url, params, headers, timeout)
        if status is not None and 200 <= status < 300 and payload is not None:
            return payload
        kind = _kind(status, error)
        transient = kind == "server" or (kind == "network" and "imeout" in error)
        if attempt < retries and transient:
            continue
        raise SourceError(source, kind, status, _detail(error, secrets))
