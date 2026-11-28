# run: python -m eval.run_eval [--api http://127.0.0.1:8000] [--json eval/reports/latest.json]    (Week 8 S4, ADR-004)
# Every golden run through the LangGraph workflow (officer: "not yet" to every question), scored against the
# hand-written expected results. Five metrics (Week 8 plan), the first two are the ones that hurt a branch:
#   1. missed pending items   - an item the file still needs that the check did not list (target 0)
#   2. wrongly passed files   - reported more favourably than expected: Eligible / Deviation when it is Not
#                               Eligible or Query, or Eligible when it needs a deviation (target 0)
#   3. check accuracy         - each expected check status matched
#   4. status accuracy        - the file's status matched
#   5. citation coverage      - every check result carries its rule version, effective date and a rule link (100%)
# Also shown: extra pending items (false alarms), deviations + approver, fixes, and how many golden files Anurag has
# reviewed - the numbers mean little until the expected results are reviewed by a banker.
# Exit 1 if metric 1 or 2 is above 0 or citation coverage is below 100% (used as a CI gate).
import csv, datetime, json, os, pathlib, sys
from langgraph.checkpoint.memory import InMemorySaver
from precheck import graph as G
from precheck.engine import NE, OK, DEV, Q
from precheck.rules import LiveRules, SnapshotRules

ROOT = pathlib.Path(__file__).resolve().parent.parent
D = datetime.date.fromisoformat
RANK = {Q: 0, NE: 0, DEV: 1, OK: 2}                      # how favourable a status is for the file

def golden():
    for p in sorted((ROOT / "golden").glob("F*.json")):
        g = json.loads(p.read_text(encoding="utf-8"))
        for e in g["expected"]:
            yield g, e

def reviewed() -> tuple[int, int]:
    with open(ROOT / "golden" / "reviews.csv", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return sum(bool((r.get("reviewed_by") or "").strip()) for r in rows), len(rows)

def score(results: list[tuple[dict, dict, dict]]) -> dict:
    """results: (golden, expected, report). Returns the metrics and the per-run detail."""
    m = {"runs": len(results), "pending_expected": 0, "missed_pending": 0, "extra_pending": 0, "wrongly_passed": 0,
         "checks_expected": 0, "checks_right": 0, "status_right": 0, "results": 0, "results_cited": 0,
         "deviations_right": 0, "fixes_right": 0, "detail": []}
    for g, e, r in results:
        got = [p["id"] for p in r["pending"] if p["stage"] == "pre_submission"]
        missed = [x for x in e["pending"] if x not in got]
        extra = [x for x in got if x not in e["pending"]]
        wrong_pass = RANK[r["status"]] > RANK[e["status"]]
        bad_checks = {k: (r["checks"].get(k, {}).get("status"), v) for k, v in e["checks"].items()
                      if r["checks"].get(k, {}).get("status") != v}
        uncited = [k for k, c in r["checks"].items()
                   if not (c.get("policy_version") and c.get("effective_from") and c.get("link"))]
        devs_ok = sorted(r["deviations"]) == sorted(e["deviations"]) and r["approver"] == e["approver"]
        fixes_ok = sorted(x["rule_id"] for x in r["fixes"]) == sorted(x["rule_id"] for x in e["fix"])
        m["pending_expected"] += len(e["pending"])
        m["missed_pending"] += len(missed)
        m["extra_pending"] += len(extra)
        m["wrongly_passed"] += wrong_pass
        m["checks_expected"] += len(e["checks"])
        m["checks_right"] += len(e["checks"]) - len(bad_checks)
        m["status_right"] += r["status"] == e["status"]
        m["results"] += len(r["checks"])
        m["results_cited"] += len(r["checks"]) - len(uncited)
        m["deviations_right"] += devs_ok
        m["fixes_right"] += fixes_ok
        m["detail"].append({"run": f'{g["golden_id"]}@{e["as_on"]}', "status": r["status"], "expected": e["status"],
                            "missed_pending": missed, "extra_pending": extra, "wrongly_passed": wrong_pass,
                            "wrong_checks": bad_checks, "uncited": uncited, "deviations_ok": devs_ok,
                            "fixes_ok": fixes_ok})
    return m

def run_all(rules) -> list:
    app = G.build(rules, InMemorySaver())
    out = []
    for g, e in golden():
        t = G.new_thread(g["golden_id"])
        st = G.start(app, G.intake(g["file"], None, D(e["as_on"])), t)
        while (q := G.paused(app, t)):
            st = G.resume(app, t, {x["id"]: None for x in q["questions"]})
        out.append((g, e, st["report"]))
    return out

def _pct(a, b):
    return f"{100 * a / b:.1f}%" if b else "–"

def render(m: dict, source: str) -> str:
    rv, n = reviewed()
    L = [f"Pre-check eval: {m['runs']} golden runs, rules from {source}",
         "",
         f"  1. missed pending items   {m['missed_pending']} of {m['pending_expected']}        (target 0)",
         f"  2. wrongly passed files   {m['wrongly_passed']} of {m['runs']}        (target 0)",
         f"  3. check accuracy         {m['checks_right']}/{m['checks_expected']} = {_pct(m['checks_right'], m['checks_expected'])}",
         f"  4. status accuracy        {m['status_right']}/{m['runs']} = {_pct(m['status_right'], m['runs'])}",
         f"  5. results citing version {m['results_cited']}/{m['results']} = {_pct(m['results_cited'], m['results'])}   (target 100%)",
         "",
         f"  also: extra pending items {m['extra_pending']}; deviations + approver right {m['deviations_right']}/{m['runs']}; "
         f"fixes right {m['fixes_right']}/{m['runs']}",
         f"  golden files reviewed by a banker: {rv} of {n}"
         + ("  <- the expected results are Claude's until reviewed; do not quote these numbers yet" if rv < n else "")]
    bad = [d for d in m["detail"] if d["missed_pending"] or d["extra_pending"] or d["wrongly_passed"] or d["wrong_checks"]
           or d["uncited"] or d["status"] != d["expected"] or not d["deviations_ok"] or not d["fixes_ok"]]
    if bad:
        L += ["", "Runs that differ:"]
        for d in bad:
            L.append(f"  {d['run']}: {d['status']} (expected {d['expected']})"
                     + (f"; missed {d['missed_pending']}" if d["missed_pending"] else "")
                     + (f"; extra {d['extra_pending']}" if d["extra_pending"] else "")
                     + ("; WRONGLY PASSED" if d["wrongly_passed"] else "")
                     + (f"; checks {d['wrong_checks']}" if d["wrong_checks"] else "")
                     + (f"; uncited {d['uncited']}" if d["uncited"] else ""))
    return "\n".join(L)

def gate(m: dict) -> bool:
    return m["missed_pending"] == 0 and m["wrongly_passed"] == 0 and m["results_cited"] == m["results"]

def main(argv) -> int:
    api = argv[argv.index("--api") + 1] if "--api" in argv else None
    rules = LiveRules(api) if api else SnapshotRules()
    m = score(run_all(rules))
    text = render(m, api or "rules_snapshot/ (offline)")
    print(text)
    if "--json" in argv:
        p = pathlib.Path(argv[argv.index("--json") + 1])
        p.parent.mkdir(parents=True, exist_ok=True)
        rv, n = reviewed()
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({**m, "rules": api or "snapshot", "reviewed": [rv, n]}, indent=1, ensure_ascii=False) + "\n")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("### Pre-check eval\n\n```\n" + text + "\n```\n")
    return 0 if gate(m) else 1

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
