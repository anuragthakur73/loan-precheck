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
import uuid
from typing import Any
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command
from precheck.rules import SnapshotRules
# The steps themselves live in flow.py (Week 11 S2), shared with the browser demo; re-exported here for callers.
from precheck.flow import (State, Rejected, intake, _field, _kind, _set, _lf, _checks_from, _pend_from, _t, askable,
                           questions, apply_answers, completeness_step, policy_step, checks_step, judge_step,
                           report_step, memo_in_force)

# ------------------------------------------------------------------ the graph
def build(rules=None, checkpointer=None, onea=None):
    rules = rules or SnapshotRules()
    in_force = memo_in_force(rules)                   # one /v1/rules read per (product, date) per process: every node
                                                      # of a run sees the same version, and LiveRules is called once
    def validate(state: State):
        if not state.get("notes_masked"):
            raise RuntimeError("notes not masked: use graph.intake() before the graph")   # guard for every caller
        _lf(state)                                    # re-validation after answers; raises if the file broke
        return {"trace": _t(state, "validate")}

    def completeness(state: State):
        return {**completeness_step(state), "trace": _t(state, "completeness")}

    def after_completeness(state: State) -> str:
        return "ask_officer" if askable(state) else "rules"

    def ask_officer(state: State):
        qs = questions(state)
        error = None
        while True:                                   # re-ask until the answers make a valid file
            ans = interrupt({"file_id": state["file"]["file_id"], "questions": qs, "error": error,
                             "how": "answer each id with a value, or null if not available yet"})
            upd, error = apply_answers(state, ans, qs)
            if upd is not None:
                return {**upd, "trace": _t(state, "ask_officer")}

    def rules_node(state: State):
        return {**policy_step(state, in_force), "trace": _t(state, "rules")}

    def after_rules(state: State) -> str:
        return "checks" if state["policy"] else "report"

    def checks_node(state: State):
        return checks_step(state, in_force)

    def judge_node(state: State):
        return judge_step(state, in_force, onea)

    def report_node(state: State):
        return report_step(state, in_force, rules)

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
