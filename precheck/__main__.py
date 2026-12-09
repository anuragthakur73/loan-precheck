# run: python -m precheck golden/F12.json [--as-on 2026-12-15] [--api http://127.0.0.1:8000] [--json] [--engine]
#      python -m precheck golden/F13.json --report reports/ --no-ask   (officer report: reports/F13.md + .html)
#      python -m precheck --resume F07-1a2b3c4d --answer applicants[0].credit_score=760   (a paused file, later)
# Prints the pre-submission report: 1. pending items, 2. policy checks with rule + version, 3. deviations, fixes.
# Default: the LangGraph workflow (Week 8 S1, ADR-003); a missing fact pauses it and the officer is asked. Paused
# files are kept in logs/checkpoints.sqlite (git-ignored) and can be resumed in a later run. --engine: the checks
# without the workflow (ADR-002), same result for a complete file. --api: rules from a running 1A, and notes masked
# by its /v1/mask (a file with notes needs it; without it the run refuses, nothing is processed).
import datetime, json, pathlib, sqlite3, sys
from precheck.schema import LoanFile
from precheck.engine import run
from precheck.rules import SnapshotRules, LiveRules

ICON = {"pass": "ok  ", "fail": "FAIL", "deviation": "DEV ", "pending": "....", "needs_judgement": "?   "}
LOGS = pathlib.Path(__file__).resolve().parent.parent / "logs"
VALUED = ("--as-on", "--api", "--resume", "--answer", "--report")

def _opt(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None

def _value(s: str):
    if s.strip().lower() in ("null", "none", "not yet", "-", ""):
        return None
    try:
        return json.loads(s)                          # 760, 8.5, true
    except ValueError:
        return s                                      # purchase_new

def format_report(r: dict) -> str:
    out = [f"{r['file_id']} · {r['product']} · as on {r['as_on']} · policy v{r['policy_version']}\n\n"
           f"  STATUS: {r['status']}\n"]
    out += [f"  note: {n}" for n in r["notices"]]
    pend = [p for p in r["pending"] if p["stage"] == "pre_submission"]
    later = [p for p in r["pending"] if p["stage"] != "pre_submission"]
    out.append("1. Pending before submission" + ("" if pend else ": none"))
    out += [f"   - {p['label']}  ({p['rule_id']})" for p in pend]
    out += [f"   - before disbursement: {p['label']}  ({p['rule_id']})" for p in later]
    out.append("2. Policy checks")
    for rid, c in r["checks"].items():
        lim = f" (limit {c['limit']})" if c["limit"] is not None else ""
        obs = f" {c['observed']}" if c["observed"] is not None else ""
        out.append(f"   {ICON[c['status']]} {rid} v{c['policy_version']}{obs}{lim}  {c['note']}".rstrip())
    if r["deviations"]:
        out.append(f"3. Deviation approval required: {', '.join(r['deviations'])} -> {r['approver'] or 'see fixes'}"
                   " (no prediction of approval)")
    out += [f"   fix {x['rule_id']}: {x['text']}  [re-checked: {x['rechecked']}]" for x in r["fixes"]]
    return "\n".join(out)

def _write_report(r: dict, rules, folder: str, answers=(), file=None):
    from precheck.report import view, to_markdown, to_html
    pol = rules.in_force(r["product"], datetime.date.fromisoformat(r["as_on"])) if r["policy_version"] else None
    v = view(r, pol, answers, file)
    out = pathlib.Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    for ext, text in (("md", to_markdown(v)), ("html", to_html(v))):
        with open(out / f"{r['file_id']}.{ext}", "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    print(f"report: {out / (r['file_id'] + '.md')} and .html")

def _show(r: dict, as_json: bool, answers=()):
    if as_json:
        print(json.dumps(r, indent=2, ensure_ascii=False, default=str))
        return
    print(format_report(r))
    for a in answers:
        print(f"   officer answered {a['id']} = {a['value']} (round {a['round']})")

def _ask_tty(q: dict) -> dict:
    if q.get("error"):
        print(f"  not accepted: {q['error']}")
    ans = {}
    for x in q["questions"]:
        hint = f"one of {', '.join(x['choices'])}" if x["type"] == "choice" else x["type"]
        ans[x["id"]] = _value(input(f"  {x['label']} ({x['rule_id']}; {hint}; blank = not yet): "))
    return ans

def main(argv):
    as_json = "--json" in argv
    api = _opt(argv, "--api")
    rules = LiveRules(api) if api else SnapshotRules()
    as_on = datetime.date.fromisoformat(_opt(argv, "--as-on")) if "--as-on" in argv else None
    files = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] not in VALUED)]

    if "--engine" in argv:                            # Week 7 path: checks only, no workflow, no notes
        data = json.loads(open(files[0], encoding="utf-8").read())
        r = run(LoanFile.model_validate(data.get("file", data)), rules, as_on=as_on).dict()
        _show(r, as_json)
        if "--report" in argv:
            _write_report(r, rules, _opt(argv, "--report"), (), data.get("file", data))
        return 0

    from langgraph.checkpoint.sqlite import SqliteSaver
    from precheck import graph as G
    from precheck.onea import HttpOneA
    LOGS.mkdir(exist_ok=True)
    conn = sqlite3.connect(LOGS / "checkpoints.sqlite", check_same_thread=False)
    try:
        app = G.build(rules, SqliteSaver(conn), HttpOneA(api) if api else None)   # judgement checks need 1A
        if "--resume" in argv:
            thread = _opt(argv, "--resume")
            if not G.paused(app, thread):
                print(f"{thread}: nothing is waiting (finished, or no such run)")
                return 2
            given = [argv[i + 1] for i, a in enumerate(argv) if a == "--answer"]
            out = G.resume(app, thread, {k: _value(v) for k, v in (s.split("=", 1) for s in given)})
        else:
            data = json.loads(open(files[0], encoding="utf-8").read())
            data = data.get("file", data)                 # a golden file or a bare loan file
            thread = G.new_thread(data.get("file_id", "file"))
            out = G.start(app, G.intake(data, HttpOneA(api) if api else None, as_on), thread)
        while (q := G.paused(app, thread)):
            print(f"{q['file_id']}: paused (run {thread}) - the officer is asked:")
            if "--no-ask" in argv:                    # batch: "not yet" to every question, report what is missing
                out = G.resume(app, thread, {x["id"]: None for x in q["questions"]})
                continue
            if not sys.stdin.isatty():
                for x in q["questions"]:
                    print(f"   - {x['label']} ({x['rule_id']}): --answer {x['id']}=<value>")
                print(f"  resume later: python -m precheck --resume {thread} --answer <id>=<value>")
                return 3
            out = G.resume(app, thread, _ask_tty(q))
        _show(out["report"], as_json, out.get("answers", []))
        if "--report" in argv:
            _write_report(out["report"], rules, _opt(argv, "--report"), out.get("answers", []), out.get("file"))
    finally:
        conn.close()
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
