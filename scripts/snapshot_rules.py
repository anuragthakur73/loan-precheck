# run: python -m scripts.snapshot_rules [--api http://127.0.0.1:8000]            write the snapshots (Week 7 S5)
#      python -m scripts.snapshot_rules --check [--api ...]                         drift check (Week 8 S2)
# Saves 1A's GET /v1/rules response for every policy version listed by GET /v1/health into rules_snapshot/, one
# file per product and version. The engine and the tests read these files, so tests run offline and CI needs no 1A.
# Re-run after any policy change in bank-policy-qa (start it first: uvicorn app.api:app --port 8000), then commit.
# --check writes nothing: it compares every saved file with what 1A serves now and exits 1 on any difference -
# a version added or gone, status or dates changed, a rule added or removed, or any field of a rule changed
# (content_hash = the text, params = the limits the code checks read, and the citation fields). Exit 0: "no drift".
import json, pathlib, sys, urllib.parse, urllib.request

OUT = pathlib.Path(__file__).resolve().parent.parent / "rules_snapshot"
PRODUCTS = ("home_loan", "vehicle_loan", "lap")
META = ("status", "effective_from", "effective_to", "api", "contract")
FIRST = ("content_hash", "params")                     # reported first: text and limits

def _http_get(base):
    def get(path, params=None):
        url = base.rstrip("/") + path + ("?" + urllib.parse.urlencode(params) if params else "")
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    return get

def _live(get):
    """{(product, version): snapshot dict} as 1A serves it now."""
    health = get("/v1/health")
    out = {}
    for product in PRODUCTS:
        for v in health["policies"].get(product, []):
            body = get("/v1/rules", {"product": product, "as_on": v["effective_from"]})
            assert body["in_force"]["in_force"] == v["version"], (product, v, body["in_force"])
            out[product, v["version"]] = {
                "source": "bank-policy-qa GET /v1/rules", "api": body["api"], "contract": body["contract"],
                "product": product, "version": v["version"], "status": v["status"],
                "effective_from": v["effective_from"], "effective_to": v["effective_to"], "rules": body["rules"]}
    return out

def snapshot(get) -> list[pathlib.Path]:
    """get(path, params) -> parsed JSON. Writes one file per product version; returns the paths written."""
    OUT.mkdir(exist_ok=True)
    written = []
    for (product, version), snap in _live(get).items():
        p = OUT / f"{product}_{version}.json"
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(snap, indent=1, ensure_ascii=False) + "\n")
        written.append(p)
    return written

def _leaves(a, b, path=""):
    """The exact places two JSON values differ: [(path, saved, live)], e.g. ('foir_bands[1].max_foir', 0.55, 0.58)."""
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b), key=str)
                for d in _leaves(a.get(k), b.get(k), f"{path}.{k}" if path else str(k))]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in _leaves(x, y, f"{path}[{i}]")]
    return [] if a == b else [(path, a, b)]

def _short(x, n=70):
    s = json.dumps(x, ensure_ascii=False, sort_keys=True)
    return s if len(s) <= n else s[:n - 3] + "..."

def check(get, folder: pathlib.Path = OUT) -> list[str]:
    """Differences between the saved snapshots and live 1A; [] means no drift."""
    live = _live(get)
    saved = {}
    for p in sorted(folder.glob("*.json")):
        s = json.loads(p.read_text(encoding="utf-8"))
        saved[s["product"], s["version"]] = s
    out = []
    for k in sorted(set(live) - set(saved)):
        out.append(f"{k[0]} v{k[1]}: served by 1A, no snapshot saved")
    for k in sorted(set(saved) - set(live)):
        out.append(f"{k[0]} v{k[1]}: snapshot saved, 1A no longer serves it")
    for k in sorted(set(live) & set(saved)):
        a, b = saved[k], live[k]
        tag = f"{k[0]} v{k[1]}"
        for f in META:
            if a.get(f) != b.get(f):
                out.append(f"{tag}: {f} {a.get(f)!r} saved, {b.get(f)!r} live")
        ra = {r["rule_id"]: r for r in a["rules"]}
        rb = {r["rule_id"]: r for r in b["rules"]}
        for rid in sorted(set(rb) - set(ra)):
            out.append(f"{tag} {rid}: new rule in 1A")
        for rid in sorted(set(ra) - set(rb)):
            out.append(f"{tag} {rid}: rule gone from 1A")
        for rid in sorted(set(ra) & set(rb)):
            keys = sorted(set(ra[rid]) | set(rb[rid]), key=lambda x: (x not in FIRST, x))
            for f in keys:
                for path, x, y in _leaves(ra[rid].get(f), rb[rid].get(f), f):
                    out.append(f"{tag} {rid}: {path} {_short(x)} saved, {_short(y)} live")
        if [r["rule_id"] for r in a["rules"]] != [r["rule_id"] for r in b["rules"]] and set(ra) == set(rb):
            out.append(f"{tag}: rule order differs")
    return out

def main(argv, get=None) -> int:
    base = argv[argv.index("--api") + 1] if "--api" in argv else "http://127.0.0.1:8000"
    get = get or _http_get(base)
    if "--check" in argv:
        problems = check(get)
        n = sum(len(json.loads(p.read_text(encoding="utf-8"))["rules"]) for p in OUT.glob("*.json"))
        if problems:
            print(f"DRIFT: {len(problems)} difference(s) between rules_snapshot/ and {base}")
            for x in problems:
                print("  -", x)
            print("Refresh: python -m scripts.snapshot_rules, re-run the tests, and commit the snapshots.")
            return 1
        print(f"no drift: {len(list(OUT.glob('*.json')))} policy versions, {n} rules match {base}")
        return 0
    for p in snapshot(get):
        print("wrote", p.relative_to(OUT.parent))
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
