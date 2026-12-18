# The pre-check's steps as plain functions (Week 11 S2): the LangGraph workflow (graph.py) and the browser demo
# (docs/demo, Pyodide - no LangGraph there) run exactly this code, so a report from the demo is the report the graph
# would write. graph.py keeps the workflow itself: the pause (interrupt), the checkpoint and the loop back to validate.
#
#   intake -> validate -> completeness -> [questions -> apply_answers -> validate -> completeness]
#          -> policy -> checks -> judge -> report
import copy, datetime, re
from dataclasses import asdict
from typing import Any, Literal, TypedDict, get_args
from pydantic import ValidationError
from precheck import engine
from precheck.completeness import pending, Pending
from precheck.engine import Check, Report, GOVERNANCE, JUDGEMENT, NE, Q, DEV
from precheck import judge as J, killswitch
from precheck.schema import LoanFile
from precheck.onea import MaskUnavailable
from precheck.options import options

class State(TypedDict, total=False):
    file: dict                 # the loan file (notes already masked), JSON mode
    notes_masked: bool         # True once intake masked the notes (or there were none)
    mask_entities: list        # entity types 1A masked (types only, never the text)
    notes_withheld: bool       # masking switched off: the notes were replaced, every notes check goes to the officer
    pending: list              # completeness result, Pending.dict()
    deferred: list             # field paths the officer said are not available yet
    answers: list              # [{id, value, round}] - what the officer supplied, for the report's audit trail
    policy: dict | None        # {product, version, status, effective_from} of the version in force
    checks: dict               # rule_id -> Check as dict
    deviations: list
    gov: dict
    judgements: list           # one record per model call (rule, masked question, verdict, citations, cost)
    report: dict               # engine.Report as dict
    trace: list                # node names in the order they ran

WITHHELD = "[Notes withheld: masking is switched off. The officer reads the notes.]"

class Rejected(ValueError):
    """The loan file is malformed or carries an identity field: rejected before any step (ADR-001)."""

# ------------------------------------------------------------------ intake: before the graph, before any checkpoint
def intake(data: dict, onea=None, as_on: datetime.date | None = None) -> State:
    """Validate, then mask the notes through 1A. Runs BEFORE the graph so the raw notes are never written to the
    checkpoint file. No 1A client and notes present -> refuse (fail closed), as does 1A's own 503."""
    try:
        f = LoanFile.model_validate(data)
    except ValidationError as e:
        raise Rejected(str(e)) from None
    if as_on:
        f = f.model_copy(update={"as_on": as_on})
    ents: list = []
    withheld = False
    if f.notes and killswitch.off("masking"):      # Week 16 S2 (ADR-015): nothing is sent to 1A. The notes are replaced,
        f = f.model_copy(update={"notes": WITHHELD})   # not removed: with no notes DB-HL-002 would pass ("nothing shown")
        withheld = True
    elif f.notes:
        if onea is None:
            raise MaskUnavailable("the file has notes but no 1A client to mask them; nothing was processed")
        masked, ents = onea.mask(f.notes)          # raises MaskUnavailable: nothing goes further
        f = f.model_copy(update={"notes": masked})
    return {"file": f.model_dump(mode="json"), "notes_masked": True, "notes_withheld": withheld, "mask_entities": ents, "deferred": [],
            "answers": [], "trace": []}

# ------------------------------------------------------------------ helpers
_PATH = re.compile(r"^(loan|property|vehicle)\.(\w+)$|^applicants\[(\d+)\]\.(\w+)$")

def _field(path: str):
    """(model class, field name) for an answerable path, else None (e.g. 'property' as a whole, documents)."""
    m = _PATH.match(path)
    if not m:
        return None
    from precheck import schema
    if m.group(3) is not None:
        return schema.Applicant, m.group(4)
    return {"loan": schema.Loan, "property": schema.Property, "vehicle": schema.Vehicle}[m.group(1)], m.group(2)

def _kind(path: str) -> dict:
    """What kind of answer a field takes, read from the schema (for the question and the CLI)."""
    return _kind_of(*_field(path))

def _kind_of(cls, name: str) -> dict:
    """The same, for a schema class and field name (the demo's blank-file form, Week 12)."""
    ann = cls.model_fields[name].annotation
    args = [a for a in get_args(ann) if a is not type(None)] or [ann]
    lits = [v for a in args for v in (get_args(a) if getattr(a, "__origin__", None) is Literal else ())]
    if lits:
        return {"type": "choice", "choices": lits}
    t = args[0]
    return {"type": {bool: "yes/no", int: "whole number", float: "number", str: "text"}.get(t, "value")}

def _set(d: dict, path: str, value):
    m = _PATH.match(path)
    if m.group(3) is not None:
        d["applicants"][int(m.group(3))][m.group(4)] = value
    else:
        d[m.group(1)][m.group(2)] = value

def _lf(state: State) -> LoanFile:
    return LoanFile.model_validate(state["file"])

def _checks_from(state: State) -> dict[str, Check]:
    return {k: Check(**v) for k, v in state["checks"].items()}

def _pend_from(state: State) -> list[Pending]:
    return [Pending(**p) for p in state["pending"]]

def _t(state: State, name: str) -> list:
    return state.get("trace", []) + [name]


# ------------------------------------------------------------------ the steps (graph nodes call these)
def askable(state) -> list[dict]:
    """Pre-submission FACTS still missing that the officer can supply (a field, not a document), not yet deferred."""
    done = set(state.get("deferred", []))
    return [p for p in state["pending"] if p["stage"] == "pre_submission" and p["kind"] == "field"
            and p["id"] not in done and _field(p["id"]) is not None]

def questions(state) -> list[dict]:
    return [{"id": p["id"], "label": p["label"], "rule_id": p["rule_id"], **_kind_for(state, p["id"])}
            for p in askable(state)]

def _kind_for(state, path: str) -> dict:
    """_kind, but the purpose question offers only the file's own product's purposes (Week 12: a car file was offered
    home-loan and LAP purposes, which the file then refused; 'takeover' showed twice)."""
    k = _kind(path)
    if path == "loan.purpose":
        from precheck import schema
        name = {"home_loan": "HLPurpose", "vehicle_loan": "CarPurpose", "lap": "LAPPurpose"}.get(state["file"].get("product"))
        if name:
            k["choices"] = list(get_args(getattr(schema, name)))
    return k

def apply_answers(state, ans: dict, qs: list[dict]) -> tuple[dict | None, str | None]:
    """Apply the officer's answers ({id: value or None = not available yet}) to a copy of the file. Returns the state
    update, or (None, error) when the answers would make an invalid file (the caller asks again)."""
    ans = {k: v for k, v in (ans or {}).items() if k in {q["id"] for q in qs}}
    d = copy.deepcopy(state["file"])
    for k, v in ans.items():
        if v is not None:
            _set(d, k, v)
    try:
        d = LoanFile.model_validate(d).model_dump(mode="json")          # store the typed value ("760" -> 760)
    except ValidationError as e:
        return None, "; ".join(f'{".".join(map(str, x["loc"]))}: {x["msg"]}' for x in e.errors())
    rnd = 1 + max((a["round"] for a in state.get("answers", [])), default=0)
    not_yet = [q["id"] for q in qs if ans.get(q["id"]) is None]
    return {"file": d, "deferred": state.get("deferred", []) + not_yet,
            "answers": state.get("answers", []) + [{"id": k, "value": v, "round": rnd} for k, v in ans.items()
                                                   if v is not None]}, None

def completeness_step(state) -> dict:
    return {"pending": [p.dict() for p in pending(_lf(state))]}

def policy_step(state, in_force) -> dict:
    f = _lf(state)
    pol = in_force(f.product, f.as_on)
    return {"policy": None if pol is None else {"product": pol.product, "version": pol.version, "status": pol.status,
                                                 "effective_from": pol.effective_from}}

def checks_step(state, in_force) -> dict:
    f = _lf(state)
    pol = in_force(f.product, f.as_on)
    if f.product == "home_loan":
        checks = engine.hl_checks(f, pol)
    elif f.product == "vehicle_loan":
        checks = engine.car_checks(f, pol)
    else:
        checks = engine.lap_checks(f, pol)
    gov_id = GOVERNANCE[f.product]
    devs, gov = engine.deviations(checks, pol, gov_id)
    checks[gov_id] = gov
    for rid, c in checks.items():                  # cite the version in force for every result
        r = pol.rule(rid)
        c.policy_version, c.effective_from, c.rbi_ref, c.link = (r["policy_version"], r["effective_from"],
                                                                 r["rbi_ref"], r["link"])
    return {"checks": {k: asdict(v) for k, v in checks.items()}, "deviations": devs, "gov": asdict(gov),
            "trace": _t(state, "checks")}

def judge_step(state, in_force, onea) -> dict:
    f = _lf(state)
    pol = in_force(f.product, f.as_on)
    checks, recs = dict(state["checks"]), []
    for rid in JUDGEMENT.get(f.product, ()):
        c = checks.get(rid)
        if not c or c["status"] != "needs_judgement":
            continue                              # decided by code (pass / fail / pending): no model call
        st, note, rec = J.judge(rid, f, pol, onea, withheld=bool(state.get("notes_withheld")))
        checks[rid] = {**c, "status": st, "note": note}
        recs.append(rec)
    return {"checks": checks, "judgements": recs, "trace": _t(state, "judge")}

def report_step(state, in_force, rules) -> dict:
    f, pend = _lf(state), _pend_from(state)
    pol_meta = state.get("policy")
    if not pol_meta:
        r = Report(f.file_id, f.product, f.as_on.isoformat(), None, Q if pend else NE, [p.dict() for p in pend],
                   {}, [], None, notices=[f"No {f.product} policy in force on {f.as_on}: checks cannot run"])
    else:
        pol = in_force(f.product, f.as_on)
        checks = _checks_from(state)
        conf = engine.confirm_of(f.product, checks)
        st = engine.status_of(pend, checks, conf)
        fixes = engine._fixes(f, rules, checks, Check(**state["gov"]), state["deviations"]) if st == NE else []
        opts = options(f, rules, pol, checks, state["deviations"])     # Week 9 S1: after the judgement checks
        gov_id = GOVERNANCE[f.product]
        r = Report(f.file_id, f.product, f.as_on.isoformat(), pol.version, st, [p.dict() for p in pend],
                   state["checks"], state["deviations"], pol.params(gov_id)["approver"] if st == DEV else None,
                   fixes, [f"{f.product} policy v{pol.version} is a {pol.status}"] if pol.status != "approved" else [],
                   conf, state.get("judgements", []), opts)
    return {"report": r.dict(), "trace": _t(state, "report")}

# ------------------------------------------------------------------ one pass, without LangGraph (the browser demo)
def memo_in_force(rules):
    seen = {}
    def in_force(product, as_on):
        if (product, as_on) not in seen:
            seen[product, as_on] = rules.in_force(product, as_on)
        return seen[product, as_on]
    return in_force

def check(data: dict, rules, onea, answers: dict | None = None, as_on: datetime.date | None = None) -> dict:
    """The graph's path in one call. Missing facts and no answers -> {"questions": [...]} (the graph would pause here);
    with answers ({id: value or None}) they are applied once, as the graph's ask_officer does, and the file is checked
    from the start. -> {"report", "file", "answers"} or {"questions", "error"} when the answers make an invalid file."""
    in_force = memo_in_force(rules)
    state = intake(data, onea, as_on)
    _lf(state)
    state.update(completeness_step(state))
    qs = questions(state)
    if qs:
        if answers is None:
            return {"questions": qs, "error": None}
        upd, error = apply_answers(state, answers, qs)
        if error:
            return {"questions": qs, "error": error}
        state.update(upd)
        _lf(state)
        state.update(completeness_step(state))
    state.update(policy_step(state, in_force))
    if state["policy"]:
        state.update(checks_step(state, in_force))
        state.update(judge_step(state, in_force, onea))
    state.update(report_step(state, in_force, rules))
    return {"report": state["report"], "file": state["file"], "answers": state.get("answers", [])}
