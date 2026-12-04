# The pre-check as a LangGraph workflow (Week 8 S1, ADR-003).
#
#   intake (outside the graph): validate -> mask notes via 1A /v1/mask        nothing raw reaches the checkpoint
#   graph:  validate -> completeness -> [ask_officer -> validate -> completeness]* -> rules -> checks -> judge -> report
# judge (Week 8 S3, ADR-005): judgement checks the code left "needs_judgement" because the notes must be read are put to
# 1A /v1/answer, one call per rule; precheck/judge.py turns the answer into pass / fail / needs_judgement. The report
# node decides the status (engine.status_of, with "officer to confirm" items from engine.confirm_of).
#
# ask_officer PAUSES the graph (LangGraph interrupt) when a pre-submission FACT is missing (a field, not a document).
# The officer answers, or says "not yet" (None); the answers are applied to the file, which is then re-validated and
# re-checked from the start (never patched). A checkpointer (SQLite in logs/ from the CLI) keeps a paused file, so it
# can be resumed in a later run. The checking itself is engine.py (ADR-002) unchanged: the nodes call its functions,
# and tests/test_graph.py proves the graph's report equals engine.run() on every golden run.
# State holds only plain JSON (dicts, lists, str, numbers), so the checkpoint file can be read and searched.
import copy, datetime, re, uuid
from dataclasses import asdict
from typing import Any, Literal, TypedDict, get_args
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command
from pydantic import ValidationError
from precheck import engine
from precheck.completeness import pending, Pending
from precheck.engine import Check, Report, GOVERNANCE, JUDGEMENT, NE, Q, DEV
from precheck import judge as J
from precheck.rules import SnapshotRules
from precheck.schema import LoanFile
from precheck.onea import MaskUnavailable
from precheck.options import options

class State(TypedDict, total=False):
    file: dict                 # the loan file (notes already masked), JSON mode
    notes_masked: bool         # True once intake masked the notes (or there were none)
    mask_entities: list        # entity types 1A masked (types only, never the text)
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
    if f.notes:
        if onea is None:
            raise MaskUnavailable("the file has notes but no 1A client to mask them; nothing was processed")
        masked, ents = onea.mask(f.notes)          # raises MaskUnavailable: nothing goes further
        f = f.model_copy(update={"notes": masked})
    return {"file": f.model_dump(mode="json"), "notes_masked": True, "mask_entities": ents, "deferred": [],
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
    cls, name = _field(path)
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

# ------------------------------------------------------------------ the graph
def build(rules=None, checkpointer=None, onea=None):
    rules = rules or SnapshotRules()
    seen = {}                                         # one /v1/rules read per (product, date) per process: every node
    def in_force(product, as_on):                     # of a run sees the same version, and LiveRules is called once
        if (product, as_on) not in seen:
            seen[product, as_on] = rules.in_force(product, as_on)
        return seen[product, as_on]

    def validate(state: State):
        if not state.get("notes_masked"):
            raise RuntimeError("notes not masked: use graph.intake() before the graph")   # guard for every caller
        _lf(state)                                    # re-validation after answers; raises if the file broke
        return {"trace": _t(state, "validate")}

    def completeness(state: State):
        return {"pending": [p.dict() for p in pending(_lf(state))], "trace": _t(state, "completeness")}

    def askable(state: State) -> list[dict]:
        done = set(state.get("deferred", []))
        return [p for p in state["pending"] if p["stage"] == "pre_submission" and p["kind"] == "field"
                and p["id"] not in done and _field(p["id"]) is not None]

    def after_completeness(state: State) -> str:
        return "ask_officer" if askable(state) else "rules"

    def ask_officer(state: State):
        qs = [{"id": p["id"], "label": p["label"], "rule_id": p["rule_id"], **_kind(p["id"])} for p in askable(state)]
        error = None
        while True:                                   # re-ask until the answers make a valid file
            ans = interrupt({"file_id": state["file"]["file_id"], "questions": qs, "error": error,
                             "how": "answer each id with a value, or null if not available yet"})
            ans = {k: v for k, v in (ans or {}).items() if k in {q["id"] for q in qs}}
            d = copy.deepcopy(state["file"])
            for k, v in ans.items():
                if v is not None:
                    _set(d, k, v)
            try:
                d = LoanFile.model_validate(d).model_dump(mode="json")      # store the typed value ("760" -> 760)
                break
            except ValidationError as e:
                error = "; ".join(f'{".".join(map(str, x["loc"]))}: {x["msg"]}' for x in e.errors())
        rnd = 1 + max((a["round"] for a in state.get("answers", [])), default=0)
        not_yet = [q["id"] for q in qs if ans.get(q["id"]) is None]
        return {"file": d, "deferred": state.get("deferred", []) + not_yet,
                "answers": state.get("answers", []) + [{"id": k, "value": v, "round": rnd} for k, v in ans.items()
                                                       if v is not None],
                "trace": _t(state, "ask_officer")}

    def rules_node(state: State):
        f = _lf(state)
        pol = in_force(f.product, f.as_on)
        meta = None if pol is None else {"product": pol.product, "version": pol.version, "status": pol.status,
                                          "effective_from": pol.effective_from}
        return {"policy": meta, "trace": _t(state, "rules")}

    def after_rules(state: State) -> str:
        return "checks" if state["policy"] else "report"

    def checks_node(state: State):
        f = _lf(state)
        pol = in_force(f.product, f.as_on)
        if f.product == "home_loan":
            checks = engine.hl_checks(f, pol)
        elif f.product == "vehicle_loan":
            checks = engine.car_checks(f, pol)
        else:
            raise NotImplementedError("LAP checks: Week 9")
        gov_id = GOVERNANCE[f.product]
        devs, gov = engine.deviations(checks, pol, gov_id)
        checks[gov_id] = gov
        for rid, c in checks.items():                  # cite the version in force for every result
            r = pol.rule(rid)
            c.policy_version, c.effective_from, c.rbi_ref, c.link = (r["policy_version"], r["effective_from"],
                                                                     r["rbi_ref"], r["link"])
        return {"checks": {k: asdict(v) for k, v in checks.items()}, "deviations": devs, "gov": asdict(gov),
                "trace": _t(state, "checks")}

    def judge_node(state: State):
        f = _lf(state)
        pol = in_force(f.product, f.as_on)
        checks, recs = dict(state["checks"]), []
        for rid in JUDGEMENT.get(f.product, ()):
            c = checks.get(rid)
            if not c or c["status"] != "needs_judgement":
                continue                              # decided by code (pass / fail / pending): no model call
            st, note, rec = J.judge(rid, f, pol, onea)
            checks[rid] = {**c, "status": st, "note": note}
            recs.append(rec)
        return {"checks": checks, "judgements": recs, "trace": _t(state, "judge")}

    def report_node(state: State):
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

    g = StateGraph(State)
    g.add_node("validate", validate)
    g.add_node("completeness", completeness)
    g.add_node("ask_officer", ask_officer)
    g.add_node("rules", rules_node)
    g.add_node("checks", checks_node)
    g.add_node("judge", judge_node)
    g.add_node("report", report_node)
    g.add_edge(START, "validate")
    g.add_edge("validate", "completeness")
    g.add_conditional_edges("completeness", after_completeness, ["ask_officer", "rules"])
    g.add_edge("ask_officer", "validate")             # answers -> re-validate and re-check from the start
    g.add_conditional_edges("rules", after_rules, ["checks", "report"])
    g.add_edge("checks", "judge")
    g.add_edge("judge", "report")
    g.add_edge("report", END)
    return g.compile(checkpointer=checkpointer)

# ------------------------------------------------------------------ running it
def new_thread(file_id: str) -> str:
    return f"{file_id}-{uuid.uuid4().hex[:8]}"

def paused(app, thread_id: str) -> dict | None:
    """The question the graph is waiting on, or None if the thread finished (or does not exist)."""
    st = app.get_state({"configurable": {"thread_id": thread_id}})
    for t in st.tasks:
        for i in t.interrupts:
            return i.value
    return None

def start(app, state: State, thread_id: str) -> dict:
    return app.invoke(state, {"configurable": {"thread_id": thread_id}})

def resume(app, thread_id: str, answers: dict[str, Any]) -> dict:
    return app.invoke(Command(resume=answers), {"configurable": {"thread_id": thread_id}})
