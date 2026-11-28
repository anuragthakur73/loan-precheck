# run: python -m precheck golden/F12.json [--as-on 2026-12-15] [--api http://127.0.0.1:8000] [--json]
# Prints the pre-submission report: 1. pending items, 2. policy checks with rule + version, 3. deviations, fixes.
import datetime, json, sys
from precheck.schema import LoanFile
from precheck.engine import run
from precheck.rules import SnapshotRules, LiveRules

ICON = {"pass": "ok  ", "fail": "FAIL", "deviation": "DEV ", "pending": "....", "needs_judgement": "?   "}

def main(argv):
    path = next(a for a in argv if not a.startswith("--") and argv[argv.index(a) - 1] not in ("--as-on", "--api"))
    data = json.loads(open(path, encoding="utf-8").read())
    f = LoanFile.model_validate(data.get("file", data))                   # a golden file or a bare loan file
    as_on = datetime.date.fromisoformat(argv[argv.index("--as-on") + 1]) if "--as-on" in argv else None
    rules = LiveRules(argv[argv.index("--api") + 1]) if "--api" in argv else SnapshotRules()
    r = run(f, rules, as_on=as_on)
    if "--json" in argv:
        print(json.dumps(r.dict(), indent=2, ensure_ascii=False, default=str)); return
    print(f"{r.file_id} · {r.product} · as on {r.as_on} · policy v{r.policy_version}\n\n  STATUS: {r.status}\n")
    for n in r.notices:
        print(f"  note: {n}")
    pend = [p for p in r.pending if p["stage"] == "pre_submission"]
    later = [p for p in r.pending if p["stage"] != "pre_submission"]
    print("1. Pending before submission" + ("" if pend else ": none"))
    for p in pend:
        print(f"   - {p['label']}  ({p['rule_id']})")
    for p in later:
        print(f"   - before disbursement: {p['label']}  ({p['rule_id']})")
    print("2. Policy checks")
    for rid, c in r.checks.items():
        lim = f" (limit {c['limit']})" if c["limit"] is not None else ""
        obs = f" {c['observed']}" if c["observed"] is not None else ""
        print(f"   {ICON[c['status']]} {rid} v{c['policy_version']}{obs}{lim}  {c['note']}".rstrip())
    if r.deviations:
        print(f"3. Deviation approval required: {', '.join(r.deviations)} -> {r.approver or 'see fixes'}"
              " (no prediction of approval)")
    for x in r.fixes:
        print(f"   fix {x['rule_id']}: {x['text']}  [re-checked: {x['rechecked']}]")

if __name__ == "__main__":
    main(sys.argv[1:])
