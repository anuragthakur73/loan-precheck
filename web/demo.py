# The demo page's Python (Week 11 S2). Runs in the browser under Pyodide, next to the precheck package: the same
# flow.check() the LangGraph workflow runs (precheck/flow.py), the same rules snapshots, the recorded 1A answers for
# officer's notes. No network, no model calls. JS calls figures(), run() and gets JSON back.
#   figures(gid)                        -> the file's editable main figures
#   run(gid, edits_json, answers_json)  -> {"status", "html", "questions", "error", "changed"}
import copy, datetime, json, pathlib, re
from pydantic import ValidationError
from precheck import flow as F
from precheck.rules import SnapshotRules
from precheck.schema import LoanFile
from precheck.report import view, to_html
from eval.recorded import RecordedOneA

HERE = pathlib.Path(__file__).resolve().parent
EXAMPLES = json.loads((HERE / "examples.json").read_text(encoding="utf-8"))   # written by scripts/build_demo.py
RULES, ONEA = SnapshotRules(), RecordedOneA()
_P = re.compile(r"(\w+)|\[(\d+)\]")

def _steps(path):
    return [m.group(1) if m.group(1) is not None else int(m.group(2)) for m in _P.finditer(path)]

def _get(d, path):
    for s in _steps(path):
        if d is None:
            return None
        d = d.get(s) if isinstance(s, str) else (d[s] if s < len(d) else None)
    return d

def _put(d, path, value):
    *head, last = _steps(path)
    for s in head:
        d = d[s]
    d[last] = value

def _spec(f: dict) -> list[tuple[str, str]]:
    """(path, label) of the main figures an officer would change, for this file's product."""
    a = f["applicants"][0]
    income = (("applicants[0].net_monthly_income", "Net monthly income (Rs)")
              if a.get("net_monthly_income") is not None or a.get("type") == "salaried"
              else ("applicants[0].annual_income_itr", "Annual income in latest ITR (Rs)"))
    emis = ([(f"applicants[0].existing_loans[{i}].emi", f"Other EMI: {x.get('kind') or 'loan'} (Rs/month)")
             for i, x in enumerate(a["existing_loans"])] if a.get("existing_loans")
            else [("applicants[0].existing_emis", "Other EMIs (Rs/month)")])
    if f["product"] == "vehicle_loan":
        value = [("vehicle.ex_showroom", "Ex-showroom price (Rs)")]
    else:
        value = ([("property.cost", "Property cost (Rs)")] if f["product"] == "home_loan" else []) \
                + [("property.market_value", "Market value, valuation (Rs)")]
    return ([("loan.amount", "Loan amount (Rs)"), ("loan.tenure_months", "Tenure (months)"), income] + emis
            + [("applicants[0].credit_score", "Credit score (-1 = no history)")] + value)

def examples() -> str:
    return json.dumps([{"id": k, "caption": v["caption"], "product": v["file"]["product"],
                        "as_on": v["file"]["as_on"]} for k, v in EXAMPLES.items()])

def figures(gid: str) -> str:
    f = EXAMPLES[gid]["file"]
    return json.dumps([{"path": p, "label": l, "value": _get(f, p)} for p, l in _spec(f)])

def _edited(gid, edits):
    f = copy.deepcopy(EXAMPLES[gid]["file"])
    allowed = {p for p, _ in _spec(f)}
    changed = []
    for p, v in edits.items():
        if p not in allowed:
            continue
        old = _get(f, p)
        if v != old:
            _put(f, p, v)
            changed.append({"path": p, "from": old, "to": v})
    if any(".existing_loans[" in c["path"] for c in changed):
        f["applicants"][0]["existing_emis"] = None            # the schema adds the loans up again
    return f, changed

def run(gid: str, edits_json: str = "{}", answers_json: str = "null") -> str:
    edits, answers = json.loads(edits_json), json.loads(answers_json)
    f, changed = _edited(gid, edits)
    labels = dict(_spec(f))
    for c in changed:
        c["label"] = labels.get(c["path"], c["path"])
    out = {"status": None, "status_label": None, "html": None, "questions": [], "error": None, "changed": changed}
    try:
        LoanFile.model_validate(f)                             # a figure the schema refuses: name the field
        r = F.check(f, RULES, ONEA if f.get("notes") else None, answers)
    except ValidationError as e:
        out["error"] = "; ".join(f'{labels.get(_path(x["loc"]), _path(x["loc"]))}: {x["msg"].lower()}' for x in e.errors())
        return json.dumps(out)
    except Exception as e:                                     # Rejected and the like: say so, do not hide it
        out["error"] = str(e)
        return json.dumps(out)
    if "questions" in r:
        out["questions"], out["error"] = r["questions"], r["error"]
        for q in r["questions"]:                               # name the question, not the field path
            dotted = re.sub(r"\[(\d+)\]", r".\1", q["id"])
            out["error"] = out["error"] and out["error"].replace(f"{dotted}: Input", f"{q['label']}: input")
        return json.dumps(out)
    rep = r["report"]
    pol = RULES.in_force(rep["product"], datetime.date.fromisoformat(rep["as_on"]))
    v = view(rep, pol, r["answers"], r["file"])
    out.update(status=v["status"], status_label=v["status_label"], html=to_html(v))
    return json.dumps(out)

def _path(loc) -> str:
    s = ""
    for x in loc:
        s += f"[{x}]" if isinstance(x, int) else (("." if s else "") + str(x))
    return s
