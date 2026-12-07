# run: python -m eval.run_eval [--api http://127.0.0.1:8000] [--json eval/reports/latest.json]    (Week 8 S4, ADR-004)
#      python -m eval.run_eval --api http://127.0.0.1:8000 --record --repeat 3                     (Week 8 S3, ADR-005)
# Judgement checks (files with officer's notes): offline they use eval/recorded_answers.json (its source is printed);
# with --api they ask the live 1A; --record saves those answers as the new recording; --repeat N asks N times and
# reports whether the verdicts agreed (the model's labels drifted between runs in Week 7). With --repeat, the answer
# saved for each question is one with the MAJORITY verdict (a tie goes to the officer); answers already recorded for
# questions not asked this time are kept (8 Dec, eval/recorded.py).
# Every golden run through the LangGraph workflow (officer: "not yet" to every question), scored against the
# hand-written expected results. Five metrics (Week 8 plan), the first two are the ones that hurt a branch:
#   1. missed pending items   - an item the file still needs, or an "officer to confirm" question, not listed (target 0)
#   2. wrongly passed files   - reported more favourably than expected: Eligible / Deviation when it is Not
#                               Eligible or Query, or Eligible when it needs a deviation (target 0)
#   3. check accuracy         - each expected check status matched
#   4. status accuracy        - the file's status matched
#   5. citation coverage      - every check result carries its rule version, effective date and a rule link (100%)
# Week 9 S1 (ADR-006), also part of the gate: options failing re-check - every option the report shows is applied
# to the file again HERE and run through the engine; one with any failing check (so one that would re-check Not
# Eligible) counts (target 0). "Options right" compares the files that carry expected options (F35-F37).
# Also shown: extra pending items (false alarms), deviations + approver, fixes, and how many golden files Anurag has
# reviewed - the numbers mean little until the expected results are reviewed by a banker.
# Exit 1 if metric 1 or 2 is above 0 or citation coverage is below 100% (used as a CI gate).
import csv, datetime, json, os, pathlib, sys
from langgraph.checkpoint.memory import InMemorySaver
from precheck import graph as G
from precheck.engine import NE, OK, DEV, Q
from precheck.onea import HttpOneA
from precheck.engine import run as engine_run
from precheck.options import apply as apply_option
from precheck.schema import LoanFile
from precheck.rules import LiveRules, SnapshotRules
from eval import recorded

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

def _opt_sig(o) -> tuple:
    ch = o["changes"]
    ch = {c["change"]: c["to"] for c in ch} if isinstance(ch, list) else ch
    return tuple(sorted(ch.items())), o["result"], tuple(sorted(o["deviations"]))

def options_failing(g, e, r, rules) -> list[int]:
    """The options (1-based) that, applied to the file and run again, have a failing check."""
    f = LoanFile.model_validate({**g["file"], "as_on": e["as_on"]})
    bad = []
    for i, o in enumerate(r.get("options") or [], 1):
        after = engine_run(apply_option(f, o["changes"]), rules, _fixing=False)
        if after.status == NE or any(c["status"] == "fail" for c in after.checks.values()):
            bad.append(i)
    return bad

def score(results: list[tuple[dict, dict, dict]], rules=None) -> dict:
    """results: (golden, expected, report). Returns the metrics and the per-run detail."""
    rules = rules or SnapshotRules()
    m = {"runs": len(results), "pending_expected": 0, "missed_pending": 0, "extra_pending": 0, "wrongly_passed": 0,
         "checks_expected": 0, "checks_right": 0, "status_right": 0, "results": 0, "results_cited": 0,
         "deviations_right": 0, "fixes_right": 0, "options_shown": 0, "options_failing": 0, "options_expected": 0,
         "options_right": 0, "detail": []}
    for g, e, r in results:
        got = [p["id"] for p in r["pending"] if p["stage"] == "pre_submission"] + [c["id"] for c in r.get("confirm", [])]
        want = e["pending"] + e.get("confirm", [])
        missed = [x for x in want if x not in got]
        extra = [x for x in got if x not in want]
        wrong_pass = RANK[r["status"]] > RANK[e["status"]]
        bad_checks = {k: (r["checks"].get(k, {}).get("status"), v) for k, v in e["checks"].items()
                      if r["checks"].get(k, {}).get("status") != v}
        uncited = [k for k, c in r["checks"].items()
                   if not (c.get("policy_version") and c.get("effective_from") and c.get("link"))]
        devs_ok = sorted(r["deviations"]) == sorted(e["deviations"]) and r["approver"] == e["approver"]
        fixes_ok = sorted(x["rule_id"] for x in r["fixes"]) == sorted(x["rule_id"] for x in e["fix"])
        opt_bad = options_failing(g, e, r, rules)
        m["options_shown"] += len(r.get("options") or [])
        m["options_failing"] += len(opt_bad)
        opts_ok = True
        if "options" in e:
            opts_ok = [_opt_sig(o) for o in r.get("options") or []] == [_opt_sig(o) for o in e["options"]]
            m["options_expected"] += 1
            m["options_right"] += opts_ok
        m["pending_expected"] += len(want)
        m["model_calls"] = m.get("model_calls", 0) + len(r.get("judgements", []))
        m["model_cost"] = round(m.get("model_cost", 0.0) + sum(j["cost_usd"] for j in r.get("judgements", [])), 6)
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
                            "fixes_ok": fixes_ok, "options_failing": opt_bad, "options_ok": opts_ok})
    return m

def run_all(rules, onea=None) -> list:
    onea = onea if onea is not None else recorded.RecordedOneA()
    app = G.build(rules, InMemorySaver(), onea)
    out = []
    for g, e in golden():
        t = G.new_thread(g["golden_id"])
        st = G.start(app, G.intake(g["file"], onea if g["file"].get("notes") else None, D(e["as_on"])), t)
        while (q := G.paused(app, t)):
            st = G.resume(app, t, {x["id"]: None for x in q["questions"]})
        out.append((g, e, st["report"]))
    return out

def _pct(a, b):
    return f"{100 * a / b:.1f}%" if b else "–"

def render(m: dict, source: str, answers: str = "", repeat: dict | None = None) -> str:
    rv, n = reviewed()
    L = [f"Pre-check eval: {m['runs']} golden runs, rules from {source}",
         f"Judgement checks: {m.get('model_calls', 0)} model calls, USD {m.get('model_cost', 0):.4f}; answers: {answers}",
         "",
         f"  1. missed pending items   {m['missed_pending']} of {m['pending_expected']}        (target 0)",
         f"  2. wrongly passed files   {m['wrongly_passed']} of {m['runs']}        (target 0)",
         f"  3. check accuracy         {m['checks_right']}/{m['checks_expected']} = {_pct(m['checks_right'], m['checks_expected'])}",
         f"  4. status accuracy        {m['status_right']}/{m['runs']} = {_pct(m['status_right'], m['runs'])}",
         f"  5. results citing version {m['results_cited']}/{m['results']} = {_pct(m['results_cited'], m['results'])}   (target 100%)",
         "",
         f"  also: extra pending items {m['extra_pending']}; deviations + approver right {m['deviations_right']}/{m['runs']}; "
         f"fixes right {m['fixes_right']}/{m['runs']}",
         f"  6. options failing re-check {m['options_failing']} of {m['options_shown']}   (target 0); "
         f"options as expected {m['options_right']}/{m['options_expected']} files",
         *([f"  judgement verdicts the same in all {repeat['n']} runs: {repeat['same']} of {repeat['checks']}"
            + (f"  (differed: {', '.join(repeat['differed'])})" if repeat["differed"] else "")] if repeat else []),
         f"  golden files reviewed by a banker: {rv} of {n}"
         + ("  <- the expected results are Claude's until reviewed; do not quote these numbers yet" if rv < n else "")]
    bad = [d for d in m["detail"] if d["missed_pending"] or d["extra_pending"] or d["wrongly_passed"] or d["wrong_checks"]
           or d["uncited"] or d["status"] != d["expected"] or not d["deviations_ok"] or not d["fixes_ok"]
           or d["options_failing"] or not d["options_ok"]]
    if bad:
        L += ["", "Runs that differ:"]
        for d in bad:
            L.append(f"  {d['run']}: {d['status']} (expected {d['expected']})"
                     + (f"; missed {d['missed_pending']}" if d["missed_pending"] else "")
                     + (f"; extra {d['extra_pending']}" if d["extra_pending"] else "")
                     + ("; WRONGLY PASSED" if d["wrongly_passed"] else "")
                     + (f"; checks {d['wrong_checks']}" if d["wrong_checks"] else "")
                     + (f"; uncited {d['uncited']}" if d["uncited"] else "")
                     + (f"; OPTIONS FAILING RE-CHECK {d['options_failing']}" if d["options_failing"] else "")
                     + ("; options differ" if not d["options_ok"] else ""))
    return "\n".join(L)

def gate(m: dict) -> bool:
    return (m["missed_pending"] == 0 and m["wrongly_passed"] == 0 and m["results_cited"] == m["results"]
            and m.get("options_failing", 0) == 0)

def consistency(runs: list[list]) -> dict:
    """Did every judgement check get the same verdict in every repeat?"""
    by = {}
    for res in runs:
        for g, e, r in res:
            for j in r.get("judgements", []):
                by.setdefault(f'{g["golden_id"]}:{j["rule_id"]}', []).append(j["verdict"])
    differed = sorted(k for k, v in by.items() if len(set(v)) > 1)
    return {"n": len(runs), "checks": len(by), "same": len(by) - len(differed), "differed": differed}

def main(argv) -> int:
    api = argv[argv.index("--api") + 1] if "--api" in argv else None
    rules = LiveRules(api) if api else SnapshotRules()
    n = int(argv[argv.index("--repeat") + 1]) if "--repeat" in argv else 1
    if api:
        onea = recorded.Recorder(HttpOneA(api)) if "--record" in argv else HttpOneA(api)
        answers = f"live 1A {api}"
    else:
        onea = recorded.RecordedOneA()
        answers = f"recorded ({onea.source.split(':')[0]})"
    runs = [run_all(rules, onea) for _ in range(n)]
    m = score(runs[0], rules)
    if n > 1:                                         # every run is scored; the worst one sets the gate
        ms = [score(x, rules) for x in runs]
        m = max(ms, key=lambda x: (x["wrongly_passed"], x["options_failing"], x["missed_pending"], -x["checks_right"]))
        m["model_calls"] = sum(x.get("model_calls", 0) for x in ms)
        m["model_cost"] = round(sum(x.get("model_cost", 0) for x in ms), 6)
    rep_ = consistency(runs) if n > 1 else None
    text = render(m, api or "rules_snapshot/ (offline)", answers, rep_)
    if "--record" in argv and api:
        votes = {}                                    # question -> [(request_id, verdict)] across the runs, in order
        for res in runs:
            for _, _, r in res:
                for j in r.get("judgements", []):
                    if j.get("question"):
                        votes.setdefault(j["question"], []).append((j.get("request_id"), j.get("verdict")))
        for q, v in votes.items():                    # 8 Dec (F48): save an answer with the majority verdict
            onea.choose(q, recorded.majority(v))
        onea.save(f"live: bank-policy-qa {api} /v1/answer, recorded {datetime.date.today().isoformat()} "
                  f"({len(onea.answers)} answers" + (f", majority verdict of {n} runs" if n > 1 else "") + ")")
        text += (f"\nrecorded {len(onea.answers)} answers to {recorded.PATH.relative_to(ROOT)}"
                 + (f" (majority verdict of {n} runs)" if n > 1 else "")
                 + (f"; kept {onea.kept} earlier answer(s) for questions not asked this time" if onea.kept else ""))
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
