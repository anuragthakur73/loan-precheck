# run: python -m scripts.live_golden [--api http://127.0.0.1:8000]        (Week 8 S2; 1A must be running)
# Every golden run through the LangGraph workflow with LIVE rules from 1A (GET /v1/rules) and 1A's masking, compared
#   1. with the hand-written expected result (status, version, pending, every check, deviations, approver, fixes), and
#   2. with the same file checked offline on rules_snapshot/ (the two reports must be identical).
# Files with officer's notes (F17-F20) also run their judgement checks through 1A /v1/answer (model calls, about
# USD 0.001 each); for them the comparison is with the expected result only, as the engine alone cannot read notes.
# Plus one live masking check: F07 with a name and a PAN in the notes, masked by 1A's real /v1/mask before the graph.
# Exit 0 only if everything matches. Writes nothing to the repo (checkpoints in memory).
import datetime, json, pathlib, sys, time
from langgraph.checkpoint.memory import InMemorySaver
from precheck import graph as G
from precheck.engine import run
from precheck.onea import HttpOneA
from precheck.rules import LiveRules, SnapshotRules
from precheck.schema import LoanFile

ROOT = pathlib.Path(__file__).resolve().parent.parent
D = datetime.date.fromisoformat

def golden_runs():
    for p in sorted((ROOT / "golden").glob("F*.json")):
        g = json.loads(p.read_text(encoding="utf-8"))
        for e in g["expected"]:
            yield g, e

def compare(r: dict, e: dict) -> list[str]:
    """What differs between a report and a hand-written expected result ([] = match). Same fields as test_golden."""
    out = []
    for k in ("status", "policy_version", "approver"):
        if r[k] != e[k]:
            out.append(f"{k}: {r[k]!r}, expected {e[k]!r}")
    got = [p["id"] for p in r["pending"] if p["stage"] == "pre_submission"]
    if got != e["pending"]:
        out.append(f"pending: {got}, expected {e['pending']}")
    for rid, want in e["checks"].items():
        have = r["checks"].get(rid, {}).get("status")
        if have != want:
            out.append(f"{rid}: {have}, expected {want}")
    if sorted(r["deviations"]) != sorted(e["deviations"]):
        out.append(f"deviations: {r['deviations']}, expected {e['deviations']}")
    got_c, want_c = [c["id"] for c in r.get("confirm", [])], e.get("confirm", [])
    if got_c != want_c:
        out.append(f"officer to confirm: {got_c}, expected {want_c}")
    if sorted(x["rule_id"] for x in r["fixes"]) != sorted(x["rule_id"] for x in e["fix"]):
        out.append(f"fixes: {[x['rule_id'] for x in r['fixes']]}, expected {[x['rule_id'] for x in e['fix']]}")
    return out

def run_graph(app, data, as_on, onea=None) -> dict:
    t = G.new_thread(data["file_id"])
    out = G.start(app, G.intake(data, onea, as_on), t)
    while (q := G.paused(app, t)):                    # officer: "not yet" to every question (as the expected results)
        out = G.resume(app, t, {x["id"]: None for x in q["questions"]})
    return out

def main(base: str) -> int:
    live, snap = LiveRules(base), SnapshotRules()
    onea = HttpOneA(base)
    app = G.build(live, InMemorySaver(), onea)           # files with notes: judgement checks ask the live 1A
    t0, ok, rows = time.time(), 0, []
    for g, e in golden_runs():
        rid = f'{g["golden_id"]}@{e["as_on"]}'
        r = run_graph(app, g["file"], D(e["as_on"]), onea)["report"]
        diff = compare(r, e)
        if not g["file"].get("notes") and r != run(LoanFile.model_validate(g["file"]), snap, as_on=D(e["as_on"])).dict():
            diff.append("live report differs from the offline (snapshot) report")
        ok += not diff
        rows.append((rid, r["status"], r["policy_version"], diff))
    secs = time.time() - t0
    for rid, st, v, diff in rows:
        print(f"  {'ok  ' if not diff else 'FAIL'} {rid:<16} v{v}  {st}")
        for d in diff:
            print(f"         - {d}")
    print(f"\nlive golden runs: {ok}/{len(rows)} match  ({live.calls} GET /v1/rules, {secs:.1f} s, {base})")

    name, pan = "Ramesh Sharma", "ABCDE1234F"
    f07 = json.loads((ROOT / "golden" / "F07.json").read_text(encoding="utf-8"))["file"]
    f07["notes"] = f"Customer {name}, PAN {pan}, resale flat; society NOC awaited"
    out = run_graph(G.build(live, InMemorySaver(), onea), f07, None, onea)
    masked = out["file"]["notes"]
    mask_ok = name not in masked and "Ramesh" not in masked and pan not in masked and "NOC" in masked
    print(f"live masking: {'ok  ' if mask_ok else 'FAIL'} notes -> {masked!r}  entities {out['mask_entities']}")
    return 0 if ok == len(rows) and mask_ok else 1

if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--api") + 1] if "--api" in sys.argv else "http://127.0.0.1:8000"))
