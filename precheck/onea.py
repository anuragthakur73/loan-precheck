# Client for Project 1A's /v1 API (bank-policy-qa, contract v0.7) - the parts the workflow needs (Week 8 S1, ADR-003).
# mask(): POST /v1/mask. Fails closed: if 1A cannot mask (down, 503, bad reply), MaskUnavailable is raised and the
# notes go nowhere - not to a model, not to the checkpoint file. Tests use a fake with the same two methods.
import json, urllib.error, urllib.request

class MaskUnavailable(RuntimeError):
    """1A could not mask the text; nothing was sent on and nothing was saved."""

class HttpOneA:
    def __init__(self, base_url: str = "http://127.0.0.1:8000", timeout: float = 30):
        self.base, self.timeout = base_url.rstrip("/"), timeout

    def _post(self, path: str, body: dict) -> dict:
        req = urllib.request.Request(f"{self.base}{path}", data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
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
