# The rules in force on a date, from 1A's /v1/rules (Week 7 S5, ADR-002).
# Snapshots (default): rules_snapshot/<product>_<version>.json, written by scripts/snapshot_rules.py from the live API.
# Live: LiveRules("http://127.0.0.1:8000") asks GET /v1/rules?product=&as_on= each time.
# Either way the version is chosen by date (ADR-010 in 1A), never by search.
import datetime, json, pathlib, urllib.parse, urllib.request
from dataclasses import dataclass

SNAP = pathlib.Path(__file__).resolve().parent.parent / "rules_snapshot"

@dataclass(frozen=True)
class Policy:
    product: str
    version: str
    status: str
    effective_from: str
    effective_to: str | None
    rules: dict                                  # rule_id -> rule as returned by /v1/rules (params, text, link ...)

    def rule(self, rule_id: str) -> dict:
        return self.rules[rule_id]

    def params(self, rule_id: str) -> dict:
        return self.rules[rule_id].get("params") or {}

class SnapshotRules:
    def __init__(self, folder: pathlib.Path = SNAP):
        self.policies = []
        for p in sorted(folder.glob("*.json")):
            s = json.loads(p.read_text(encoding="utf-8"))
            self.policies.append(Policy(s["product"], s["version"], s["status"], s["effective_from"], s["effective_to"],
                                        {r["rule_id"]: r for r in s["rules"]}))

    def in_force(self, product: str, as_on: datetime.date) -> Policy | None:
        d = as_on.isoformat()
        for p in self.policies:
            if p.product == product and p.effective_from <= d and (p.effective_to is None or d <= p.effective_to):
                return p
        return None

class LiveRules:
    """Rules from a running 1A. One GET per (product, date) per instance: a run, its fix re-checks and every graph
    node see the same version, and 1A is not asked again (Week 8 S2). `calls` counts the GETs actually made."""
    def __init__(self, base_url: str = "http://127.0.0.1:8000"):
        self.base = base_url.rstrip("/")
        self._seen: dict = {}
        self.calls = 0

    def in_force(self, product: str, as_on: datetime.date) -> Policy | None:
        if (product, as_on) in self._seen:
            return self._seen[product, as_on]
        q = urllib.parse.urlencode({"product": product, "as_on": as_on.isoformat()})
        from precheck.onea import headers           # 1A's service token, if set (Week 17, ADR-017)
        url, h = f"{self.base}/v1/rules?{q}", headers()
        with urllib.request.urlopen(urllib.request.Request(url, headers=h) if h else url, timeout=30) as r:
            b = json.loads(r.read().decode("utf-8"))
        self.calls += 1
        if b.get("api") != "v1":
            raise RuntimeError(f"1A answered with api {b.get('api')!r}; 1B speaks /v1 only")
        pol = None
        if b["rules"]:
            r0 = b["rules"][0]
            pol = Policy(product, r0["policy_version"], r0["policy_status"], r0["effective_from"], r0["effective_to"],
                         {r["rule_id"]: r for r in b["rules"]})
        self._seen[product, as_on] = pol
        return pol
