# run: python -m eval.banker                       banker-set score, offline (snapshot rules, recorded 1A answers)
#      python -m eval.banker --write               ... and rewrite banker/RESULTS.md
#      python -m eval.banker --api http://127.0.0.1:8000 [--record] [--repeat 3]     live 1A (Week 9 S3)
# banker/RESULTS.md is always written OFFLINE (snapshot rules + banker/recorded_answers.json), so CI can check it is
# current: record live first (--api ... --record), then `python -m eval.banker --write`.
#
# The banker set's own score (design section 7; Week 9 S3, 7 Dec 2026): loan files written by Anurag, scored against
# the result HE WROTE BEFORE ANY RUN (banker/expected.json), as written - a later decision that changed the policy is
# named as the reason for a disagreement, never folded into the expected result.
# NOT a CI gate, and never used for tuning: the exit code is always 0 unless the script itself breaks. Golden files are
# the gate; this is the second, independent number next to it.
#
# Measures, for each file and in total:
#   status agreement            the engine's status = the banker's
#   missing items found         each item the banker listed is pending in the report (any one of the mapped ids)
#   extra pending items         pending in the report, not in the banker's list (listed, not an error by itself)
#   rules named and flagged     each rule the banker said fails or needs a deviation is not "pass" in the report
#   rules flagged, not named    the engine's failures and deviations the banker did not name
#   passed where the banker did not   the engine says Eligible (with or without deviation) where the banker expected
#                                    Not Eligible or Query - the costly direction, listed first
#   judgement checks left to the officer   no recorded / live answer for the notes (offline: "run live")
# Live answers for the banker files are recorded in banker/recorded_answers.json (--api ... --record), separate from
# the golden recording, so re-recording one set never replaces the other.
import datetime, json, os, pathlib, sys
from langgraph.checkpoint.memory import InMemorySaver
from precheck import graph as G
from precheck.engine import OK, DEV, NE, Q
from precheck.onea import HttpOneA
from precheck.rules import LiveRules, SnapshotRules
from eval import recorded

ROOT = pathlib.Path(__file__).resolve().parent.parent
BANKER = ROOT / "banker"
RECORDING = BANKER / "recorded_answers.json"
RESULTS = BANKER / "RESULTS.md"
D = datetime.date.fromisoformat
PASSING = {OK, DEV}

def expected() -> dict:
    return json.loads((BANKER / "expected.json").read_text(encoding="utf-8"))["files"]

def files() -> list[tuple[str, dict, dict]]:
    exp = expected()
    return [(p.stem, json.loads(p.read_text(encoding="utf-8")), exp[p.stem])
            for p in sorted(BANKER.glob("B*.json")) if p.stem in exp]

def run_one(app, onea, bid, f) -> dict:
    t = G.new_thread(bid)
    st = G.start(app, G.intake(f, onea if f.get("notes") else None, D(f["as_on"])), t)
    while (q := G.paused(app, t)):                  # the banker gave no answer to the officer's questions: "not yet"
        st = G.resume(app, t, {x["id"]: None for x in q["questions"]})
    return st["report"]

def score_one(bid: str, e: dict, r: dict) -> dict:
    pend = [p["id"] for p in r["pending"]]
    found = [m["words"] for m in e["missing"] if set(m["ids"]) & set(pend)]
    missed = [m["words"] for m in e["missing"] if not set(m["ids"]) & set(pend)]
    mapped = {i for m in e["missing"] for i in m["ids"]}
    extra = [p for p in pend if p not in mapped]
    flagged = {k: c["status"] for k, c in r["checks"].items() if c["status"] != "pass"}
    judged = r.get("judgements", [])                 # S4: kept so a live --record can save every repeat
    named = {x["rule_id"]: x for x in e["rules"]}
    rules_found = [k for k in named if k in flagged]
    rules_missed = [k for k in named if k not in flagged]
    # a rule still open (pending, or the notes not yet read) is "flagged" but not decided: no kind to compare
    kind_differs = [k for k in rules_found if flagged[k] in ("fail", "deviation") and named[k]["kind"] != flagged[k]]
    unnamed = sorted(k for k, s in flagged.items() if s in ("fail", "deviation") and k not in named)
    left = sorted({c["rule_id"] for c in r.get("confirm", [])})
    return {"file": bid, "status": r["status"], "expected": e["status"], "status_ok": r["status"] == e["status"],
            "missing_found": found, "missing_missed": missed, "extra_pending": extra,
            "rules_named": list(named), "rules_found": rules_found, "rules_missed": rules_missed,
            "kind_differs": {k: [named[k]["kind"], flagged[k]] for k in kind_differs}, "rules_unnamed": unnamed,
            "passed_where_banker_did_not": r["status"] in PASSING and e["status"] not in PASSING,
            "stricter_than_banker": r["status"] == NE and e["status"] != NE,
            "officer_to_confirm": left, "confirm_notes": {c["rule_id"]: c.get("note") or "" for c in r.get("confirm", [])},
            "options": len(r.get("options") or []),
            "independence": e["independence"], "reasons": e.get("reasons", {}), "judgements": judged}

def score(rows: list[dict]) -> dict:
    s = lambda k: sum(len(x[k]) for x in rows)
    decided = [x for x in rows if not x["officer_to_confirm"]]
    return {"files": len(rows), "status_ok": sum(x["status_ok"] for x in rows),
            "decided": len(decided), "decided_ok": sum(x["status_ok"] for x in decided),
            "missing_found": s("missing_found"), "missing_expected": s("missing_found") + s("missing_missed"),
            "extra_pending": s("extra_pending"), "rules_found": s("rules_found"), "rules_named": s("rules_named"),
            "rules_unnamed": s("rules_unnamed"),
            "passed_where_banker_did_not": [x["file"] for x in rows if x["passed_where_banker_did_not"]],
            "stricter": [x["file"] for x in rows if x["stricter_than_banker"]],
            "left_to_officer": [x["file"] for x in rows if x["officer_to_confirm"]]}

def run_all(rules, onea) -> list[dict]:
    app = G.build(rules, InMemorySaver(), onea)
    return [score_one(bid, e, run_one(app, onea, bid, f)) for bid, f, e in files()]

def _left(rule_id: str, note: str) -> str:
    """Why the notes were left to the officer, from the judge's own reason (7 Dec: B03 said "run live" after a live run;
    its notes were cut to fit 1A's question, and cut notes never pass)."""
    if not note or note.startswith("notes not read"):
        return f"notes not read here ({rule_id}): run live (--api) or record answers"
    why = note.removeprefix("officer to confirm: ").split(' ("')[0]
    if why.startswith("notes were cut"):
        why = "the notes are longer than 1A's question allows and were cut; a check on cut notes is never passed"
    return f"notes left to the officer ({rule_id}): {why}"

def _why(x: dict) -> str:
    """The recorded reason for each difference, else 'no reason recorded - for Anurag'."""
    out = []
    if not x["status_ok"]:
        out.append(x["reasons"].get("status") or ("status depends on the officer's notes" if x["officer_to_confirm"]
                                                  else "status: no reason recorded - for Anurag"))
    for k in x["rules_missed"] + list(x["kind_differs"]) + x["rules_unnamed"]:
        out.append(f"{k}: " + x["reasons"].get(k, "no reason recorded - for Anurag").removeprefix(f"{k}: "))
    for w in x["missing_missed"]:
        out.append(f"missing item not found: {w} - for Anurag")
    if x["officer_to_confirm"]:
        out += [_left(k, x.get("confirm_notes", {}).get(k, "")) for k in x["officer_to_confirm"]]
    return "; ".join(dict.fromkeys(out)) or "-"

def render(rows: list[dict], m: dict, source: str, answers: str) -> str:
    L = [f"Banker set: {m['files']} files written by Anurag, scored against his result written before any run",
         f"Rules from {source}; judgement answers: {answers}. Not a CI gate; never used for tuning.", "",
         f"  status agrees                     {m['status_ok']} of {m['files']}   "
         f"(files with nothing left to the officer: {m['decided_ok']} of {m['decided']})",
         f"  missing items found               {m['missing_found']} of {m['missing_expected']}   "
         f"(extra pending items: {m['extra_pending']})",
         f"  rules named and flagged           {m['rules_found']} of {m['rules_named']}   "
         f"(flagged, not named: {m['rules_unnamed']})",
         f"  passed where the banker did not   {len(m['passed_where_banker_did_not'])}"
         + (f"  ({', '.join(m['passed_where_banker_did_not'])})" if m["passed_where_banker_did_not"] else ""),
         f"  stricter than the banker          {len(m['stricter'])}" + (f"  ({', '.join(m['stricter'])})" if m["stricter"] else ""),
         f"  notes left to the officer         {len(m['left_to_officer'])}"
         + (f"  ({', '.join(m['left_to_officer'])})" if m["left_to_officer"] else "")]
    return "\n".join(L)

def table(rows: list[dict]) -> str:
    L = ["| File | Written by | Banker expected | Engine | Missing found | Rules named / flagged | Why they differ |",
         "|---|---|---|---|---|---|---|"]
    for x in rows:
        n = len(x["missing_found"]) + len(x["missing_missed"])
        L.append(f"| {x['file']} | {x['independence']} | {x['expected']} | {x['status']}"
                 f"{'' if x['status_ok'] else ' ✗'} | {len(x['missing_found'])}/{n}"
                 + (f" (+{len(x['extra_pending'])} extra)" if x["extra_pending"] else "")
                 + f" | {len(x['rules_found'])}/{len(x['rules_named'])}"
                 + (f" (+{', '.join(x['rules_unnamed'])})" if x["rules_unnamed"] else "")
                 + f" | {_why(x)} |")
    return "\n".join(L)

def results_md(rows, m, source, answers) -> str:
    return "\n".join([
        "# Banker set: results",
        "",
        "Written by `python -m eval.banker --write` (Week 9 S3). Do not edit by hand: change `banker/expected.json` only to",
        "correct a transcription Anurag has checked, never to match the engine.",
        "",
        "How to read it: each file is scored against the result Anurag wrote **before any run** (`expected.json`, from his",
        "forms). Where a later decision of his changed the policy, the old expectation stays and the decision is named as",
        "the reason. B01–B04 are fully his; for B05–B08 Claude suggested the situation and Anurag gave the verdict.",
        "\"Notes left to the officer\" means the model's reading of the officer's notes was not available in this run.",
        "",
        "```", render(rows, m, source, answers), "```", "",
        table(rows), "",
    ])

def offline_label(onea) -> str:
    """What RESULTS.md says about the recorded answers: their source and how often the live repeats agreed (S4)."""
    return (f"recorded ({onea.source.split(':')[0]}); {recorded.agreement_line(onea.repeats)}"
            if RECORDING.is_file() else "none recorded")

def main(argv) -> int:
    api = argv[argv.index("--api") + 1] if "--api" in argv else None
    if api and "--write" in argv:
        print("--write is offline only: run with --api ... --record first, then python -m eval.banker --write")
        return 2
    n = int(argv[argv.index("--repeat") + 1]) if "--repeat" in argv else 1
    rules = LiveRules(api) if api else SnapshotRules()
    if api:
        onea = recorded.Recorder(HttpOneA(api)) if "--record" in argv else HttpOneA(api)
        answers = f"live 1A {api}" + (f", {n} runs" if n > 1 else "")
    else:
        onea = recorded.RecordedOneA(RECORDING)
        answers = offline_label(onea)
    runs = [run_all(rules, onea) for _ in range(n)]
    rows = runs[-1]
    text = render(rows, score(rows), api or "rules_snapshot/ (offline)", answers)
    if n > 1:                                        # how stable the banker result is across live runs
        per = {x["file"]: [r[i]["status"] for r in runs] for i, x in enumerate(rows)}
        text += "\n\n  status in each run:\n" + "\n".join(
            f"    {k}: {' / '.join(v)}" + ("" if len(set(v)) == 1 else "   <- varied") for k, v in per.items())
    if "--record" in argv and api:                  # S4 (8 Dec): as the golden recording - replay the majority
        tallied = recorded.tally([[(x["file"], {"judgements": x["judgements"]}) for x in res] for res in runs])
        for q, t in tallied.items():                 # verdict, keep every repeat with its verdict
            onea.choose(q, recorded.majority(list(zip(t["request_ids"], t["verdicts"]))))
        onea.save(f"live: bank-policy-qa {api} /v1/answer, banker set, recorded {datetime.date.today().isoformat()} "
                  f"({len(onea.answers)} answers" + (f", majority verdict of {n} runs" if n > 1 else "") + ")",
                  RECORDING, tallied=tallied)
        text += f"\nrecorded {len(onea.answers)} answers to {RECORDING.relative_to(ROOT)}"
    print(text)
    print("\n" + table(rows))
    if "--write" in argv:
        RESULTS.write_text(results_md(rows, score(rows), api or "rules_snapshot/ (offline)", answers),
                           encoding="utf-8", newline="\n")
        print(f"\nwrote {RESULTS.relative_to(ROOT)}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("### Banker set (not a gate)\n\n```\n" + text + "\n```\n")
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
