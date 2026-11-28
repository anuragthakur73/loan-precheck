# Judgement checks through 1A's /v1/answer (Week 8 S3, ADR-005): DB-HL-001 (purpose) and DB-HL-002 (ineligible
# property or use), when the officer's notes have to be read.
#
# The rule: NEVER A GUESS. The model's answer becomes
#   fail             - it starts "No" and cites the rule, at the version in force (a "No" blocks the file: the safe side)
#   pass             - it starts "Yes", cites the rule at the version in force, and nowhere states a condition or doubt
#   needs_judgement  - anything else: "Unclear", a condition ("if", "unless", "provided"), a refusal, no citation or
#                      the wrong version, 1A switched off / down / asking to clarify, or notes cut to fit the question.
# needs_judgement makes the file "Query" with an "officer to confirm" item (engine.confirm_of): an undecided check is
# put back to the officer, never passed.
# Only MASKED notes reach here (graph.intake masks before the graph), and 1A masks every question again (ADR-015).
import re
from precheck.onea import AnswerUnavailable

QUESTION = {
    "DB-HL-001": "is this an eligible purpose for a Demo Bank home loan",
    "DB-HL-002": "can Demo Bank finance this property and this use",
}
MAX_Q = 1000                                   # 1A /v1/answer limit on the question
# conditions only; "may" is left out on purpose: the rules themselves say "a home loan may be used to ..."
HEDGE = re.compile(r"\b(if|unless|provided|subject to|depends|depending|assuming|as long as)\b", re.I)
UNSURE = re.compile(r"\b(unclear|not clear|not enough|insufficient|cannot (tell|determine|say|confirm)|"
                    r"does not say|do not say|not stated|unknown)\b", re.I)

def facts(f) -> str:
    pr = f.property
    bits = [f"purpose: {(f.loan.purpose or 'not given').replace('_', ' ')}"]
    if pr is not None:
        bits.append(f"property: {(pr.type or 'not given').replace('_', ' ')}")
        if pr.under_construction is not None:
            bits.append("under construction" if pr.under_construction else "ready")
    return "; ".join(bits)

def question(rule_id: str, title: str, f) -> tuple[str, bool]:
    """(question for /v1/answer, notes_cut). Notes are cut to fit 1A's 1000-character limit; a cut is reported."""
    head = f"Home loan pre-submission check against Demo Bank rule {rule_id} ({title}). Facts from the loan file: {facts(f)}. "
    tail = (f" Question: under rule {rule_id}, {QUESTION[rule_id]}? Start your answer with Yes, No or Unclear. "
            "Answer Unclear if the notes do not say enough to decide.")
    room = MAX_Q - len(head) - len(tail) - len("Branch officer's notes: \"\".")
    notes = " ".join((f.notes or "").split())
    cut = len(notes) > room
    if cut:
        notes = notes[:max(room - 3, 0)].rsplit(" ", 1)[0] + "..."
    return f"{head}Branch officer's notes: \"{notes}\".{tail}", cut

def clean(text: str) -> str:
    return " ".join(re.sub(r"[*_#>`]", "", text or "").split())

def excerpt(text: str, n: int = 240) -> str:
    """The start of the answer for the report: whole sentences up to about n characters."""
    t = clean(text)
    if len(t) <= n:
        return t
    cut = t[:n].rsplit(". ", 1)[0]
    return (cut if len(cut) > 40 else t[:n].rsplit(" ", 1)[0]) + " ..."

def verdict(resp: dict, rule_id: str, version: str, notes_cut: bool = False) -> tuple[str, str]:
    """(status, reason) from a /v1/answer response. See the rule at the top of this file."""
    if resp.get("mode") != "answer":
        return "needs_judgement", f"1A answered in {resp.get('mode')} mode (no model answer)"
    if resp.get("refused"):
        return "needs_judgement", "1A found nothing in the policy that answers it"
    cited = [c for c in resp.get("citations") or [] if c.get("rule_id") == rule_id]
    if not cited:
        return "needs_judgement", f"the answer did not cite {rule_id}"
    if not any(c.get("policy_version") == version for c in cited):
        return "needs_judgement", (f"the answer cited {rule_id} v{cited[0].get('policy_version')}, "
                                   f"not v{version} in force")
    whole = clean(resp.get("answer") or "")
    word = (re.match(r"\W*(\w+)", whole) or [None, ""])[1].lower()
    # the WHOLE answer is scanned: 1A often writes "Yes." as its own sentence and the condition in the next one
    if word == "unclear" or UNSURE.search(whole):
        return "needs_judgement", "the notes do not say enough (model: unclear)"
    if word == "no":
        return "fail", "model, citing the rule: No"
    if word == "yes":
        if HEDGE.search(whole):
            return "needs_judgement", "model said yes, with a condition"
        if notes_cut:
            return "needs_judgement", "notes were cut to fit the question; a yes on part of the notes is not enough"
        return "pass", "model, citing the rule: Yes"
    return "needs_judgement", "the answer did not start with Yes, No or Unclear"

def judge(rule_id: str, f, pol, onea) -> tuple[str, str, dict]:
    """Ask 1A once; (status, note for the report, record for the audit trail and the cost line)."""
    title = pol.rule(rule_id)["title"]
    q, cut = question(rule_id, title, f)
    rec = {"rule_id": rule_id, "question": q, "notes_cut": cut, "request_id": None, "answer": None, "cited": [],
           "cost_usd": 0.0, "verdict": "needs_judgement", "reason": ""}
    if onea is None:
        rec["reason"] = "no 1A client to read the notes"
        return "needs_judgement", "notes not read (no 1A connection): officer to confirm", rec
    try:
        resp = onea.answer(q, f.product, f.as_on)
    except AnswerUnavailable as e:
        rec["reason"] = str(e)
        return "needs_judgement", "notes not read (1A unavailable): officer to confirm", rec
    st, why = verdict(resp, rule_id, pol.version, cut)
    rec.update(request_id=resp.get("request_id"), answer=excerpt(resp.get("answer") or ""),
               cited=[f"{c.get('rule_id') or c.get('clause_no')}@{c.get('policy_version') or ''}".rstrip("@")
                      for c in resp.get("citations") or []],
               cost_usd=float(resp.get("cost_usd") or 0.0), verdict=st, reason=why)
    note = {"pass": "notes read by the model via 1A: nothing excluded",
            "fail": "notes read by the model via 1A: excluded"}.get(st, f"officer to confirm: {why}")
    if rec["answer"]:
        note += f' ("{rec["answer"]}")'
    return st, note, rec
