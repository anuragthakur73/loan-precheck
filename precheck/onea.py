# Client for Project 1A's /v1 API (bank-policy-qa, contract v0.7) - the parts the workflow needs.
# mask() (Week 8 S1, ADR-003): POST /v1/mask. Fails closed: if 1A cannot mask (down, 503, bad reply), MaskUnavailable is
# raised and the notes go nowhere - not to a model, not to the checkpoint file.
# answer() (Week 8 S3, ADR-005): POST /v1/answer for judgement checks. Any failure raises AnswerUnavailable; the
# judgement check then stays "needs_judgement" (officer to confirm) - a failed call never becomes a pass.
# Tests use fakes with the same methods.
import json, os, urllib.error, urllib.request

class MaskUnavailable(RuntimeError):
    """1A could not mask the text; nothing was sent on and nothing was saved."""

class AnswerUnavailable(RuntimeError):
    """1A could not answer (down, error, bad reply); the judgement check stays with the officer.
    why: the short reason the report gives (Week 11 S3); default "1A unavailable"."""
    def __init__(self, *args, why: str | None = None):
        super().__init__(*args)
        self.why = why

def _detail(e: urllib.error.HTTPError) -> str:
    """': <1A's reason>' from an error reply's JSON detail (capped), or '' - never more than 1A chose to say."""
    try:
        d = json.loads(e.read().decode("utf-8")).get("detail")
    except Exception:
        return ""
    return f": {d[:300]}" if isinstance(d, str) and d else ""

def headers(token: str | None = None) -> dict:
    """1A's service token (Week 17, ADR-017): LOANPRECHECK_1A_TOKEN, sent as a bearer token when set."""
    token = token if token is not None else os.environ.get("LOANPRECHECK_1A_TOKEN")
    return {"Authorization": f"Bearer {token}"} if token else {}

class HttpOneA:
    def __init__(self, base_url: str = "http://127.0.0.1:8000", timeout: float = 30, token: str | None = None):
        self.base, self.timeout, self.token = base_url.rstrip("/"), timeout, token

    def _post(self, path: str, body: dict, timeout: float | None = None) -> dict:
        req = urllib.request.Request(f"{self.base}{path}", data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json", **headers(self.token)})
        with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def mask(self, text: str) -> tuple[str, list[str]]:
        try:
            b = self._post("/v1/mask", {"text": text})
            masked, ents = b["masked"], list(b.get("entities") or [])
        except (urllib.error.URLError, OSError, KeyError, ValueError) as e:      # HTTPError (503) is a URLError
            raise MaskUnavailable(f"1A /v1/mask failed ({type(e).__name__}); the notes were not processed") from None
        if not isinstance(masked, str):
            raise MaskUnavailable("1A /v1/mask returned no text; the notes were not processed")
        return masked, ents

    def answer(self, query: str, product: str, as_on) -> dict:
        """POST /v1/answer -> the response as a dict (mode, answer, refused, citations, cost_usd, request_id ...)."""
        try:
            b = self._post("/v1/answer", {"query": query, "product": product, "as_on": str(as_on)},
                           timeout=90)                    # a model call; 1A itself retries its network for ~30 s
        except urllib.error.HTTPError as e:            # 8 Dec (S4): 1A says why on a 503 (key or index missing)
            raise AnswerUnavailable(f"1A /v1/answer failed (HTTP {e.code}){_detail(e)}") from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise AnswerUnavailable(f"1A /v1/answer failed ({type(e).__name__})") from None
        if not isinstance(b, dict) or "mode" not in b:
            raise AnswerUnavailable("1A /v1/answer returned an unexpected reply")
        return b
