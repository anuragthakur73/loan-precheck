# run: python -m scripts.snapshot_rules [--api http://127.0.0.1:8000]      (Week 7 S5, ADR-002)
# Saves 1A's GET /v1/rules response for every policy version listed by GET /v1/health into rules_snapshot/, one
# file per product and version. The engine and the tests read these files, so tests run offline and CI needs no 1A.
# Re-run after any policy change in bank-policy-qa (start it first: uvicorn app.api:app --port 8000), then commit.
import json, pathlib, sys, urllib.parse, urllib.request

OUT = pathlib.Path(__file__).resolve().parent.parent / "rules_snapshot"
PRODUCTS = ("home_loan", "vehicle_loan", "lap")

def _http_get(base):
    def get(path, params=None):
        url = base.rstrip("/") + path + ("?" + urllib.parse.urlencode(params) if params else "")
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    return get

def snapshot(get) -> list[pathlib.Path]:
    """get(path, params) -> parsed JSON. Writes one file per product version; returns the paths written."""
    health = get("/v1/health")
    OUT.mkdir(exist_ok=True)
    written = []
    for product in PRODUCTS:
        for v in health["policies"].get(product, []):
            body = get("/v1/rules", {"product": product, "as_on": v["effective_from"]})
            assert body["in_force"]["in_force"] == v["version"], (product, v, body["in_force"])
            snap = {"source": "bank-policy-qa GET /v1/rules", "api": body["api"], "contract": body["contract"],
                    "product": product, "version": v["version"], "status": v["status"],
                    "effective_from": v["effective_from"], "effective_to": v["effective_to"], "rules": body["rules"]}
            p = OUT / f"{product}_{v['version']}.json"
            with open(p, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(snap, indent=1, ensure_ascii=False) + "\n")
            written.append(p)
    return written

if __name__ == "__main__":
    base = sys.argv[sys.argv.index("--api") + 1] if "--api" in sys.argv else "http://127.0.0.1:8000"
    for p in snapshot(_http_get(base)):
        print("wrote", p.relative_to(OUT.parent))
