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


MESSAGE_MAX = 80


class SourceError(Exception):
    """A keyed source failed, and why. str() is one short line that holds no key and no response body."""

    KINDS = ("auth", "quota", "server", "network", "bad-response", "missing-key")

    def __init__(self, source: str, status: int | None, kind: str, message: str = ""):
        self.source, self.status, self.kind, self.message = source, status, kind, message
        super().__init__(str(self))

    def __str__(self) -> str:
        what = f"HTTP {self.status} {self.kind}" if self.status else self.kind
        return f"{self.source}: {what}" + (f" ({self.message})" if self.message else "")


def _provider_message(error: str, payload: object, secrets: list) -> str:
    """The provider's own short message (JSON message/error/detail only), redacted, then truncated.
    Redact first: cutting a key in half would let it past the redaction."""
    from ..redact import scrub_text   # lazy: redact.py is an unrelated, heavier module
    raw = ""
    if not isinstance(payload, dict) and error.startswith("HTTPError: "):
        try:
            payload = json.loads(error[len("HTTPError: "):])
        except ValueError:
            payload = None
    if isinstance(payload, dict):
        for field in ("message", "error", "detail"):
            value = payload.get(field)
            if isinstance(value, str):
                raw = value
                break
    if not raw and error and not error.startswith(("HTTPError", "JSONDecodeError")):
        raw = error   # no response at all: the network error itself, e.g. "URLError: timed out"
    terms = [s for s in secrets if isinstance(s, str) and len(s) >= 4]
    return scrub_text(" ".join(raw.split()), terms)[:MESSAGE_MAX]


def classify(status: int | None) -> str:
    if status is None:
        return "network"
    if status in (401, 403):
        return "auth"
    if status == 429:
        return "quota"
    if status >= 500:
        return "server"
    return "bad-response"


def request_json(source: str, url: str, params: dict | None = None, headers: dict | None = None,
                 timeout: int = 20, retries: int = 0, secrets: list | None = None) -> object:
    """JSON payload from a 2xx response, or SourceError with the real status. One more try (`retries`)
    only after a 5xx or a timeout; a 401/403/429 will not change."""
    for attempt in range(retries + 1):
        status, payload, error = probe_json(url, params, headers=headers, timeout=timeout)
        if status is not None and 200 <= status < 300:
            if error:   # 2xx whose body is not JSON
                raise SourceError(source, status, "bad-response", "not JSON")
            return payload
        transient = (status is not None and status >= 500) or (status is None and "timed out" in error.lower()) \
            or (status is None and error.startswith("TimeoutError"))
        if attempt == retries or not transient:
            raise SourceError(source, status, classify(status), _provider_message(error, payload, secrets or []))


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
