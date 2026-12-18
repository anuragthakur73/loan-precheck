# Judgement checks through 1A's /v1/answer (Week 8 S3, ADR-005): DB-HL-001 (purpose) and DB-HL-002 (ineligible
# property or use), when the officer's notes have to be read.
#
# The question asks what the NOTES SHOW (S3b, 1 Dec, after the first live run): "Do the officer's notes show a use
# that rule DB-HL-002 excludes?" - the same standard the code applies to a file without notes (nothing on the file
# shows an exclusion -> pass). The first version asked "can Demo Bank finance this property?", which asks the model to
# vouch for facts the notes never mention; a careful model answered "Unclear" for a plain note (F20).
# The rule: NEVER A GUESS. The model's answer becomes
#   fail             - it starts "Yes" (the notes show an exclusion) and cites the rule at the version in force
#   pass             - it starts "No", cites the rule at the version in force, and states no condition or doubt in any
#                      sentence about this rule (a sentence that names only ANOTHER rule is not about this one; the
#                      rule's text or a passage the answer cites, quoted - 8 words or more, not in the "No" sentence -
#                      is not a condition, nor is the option's name "Unclear" mentioned after the "No": 4 Dec, F20)
#   needs_judgement  - anything else: "Unclear", a condition ("if", "unless", "provided"), doubt, a refusal, no
#                      citation or the wrong version, 1A switched off / down / asking to clarify, or notes cut to fit.
# needs_judgement makes the file "Query" with an "officer to confirm" item (engine.confirm_of): an undecided check is
# put back to the officer, never passed.
# Only MASKED notes reach here (graph.intake masks before the graph), and 1A masks every question again (ADR-015).
import re
from precheck import killswitch
from precheck.onea import AnswerUnavailable

# (question, what the rule covers - so a model answering about one rule does not judge the other's ground)
QUESTION = {
    "DB-HL-001": ("do the officer's notes show that the loan would pay for something that rule DB-HL-001 does not allow",
                  "DB-HL-001 is about what the loan pays for; how the property will be used is covered by another rule."),
    "DB-HL-002": ("do the officer's notes show a property or a use that rule DB-HL-002 excludes",
                  "The sanctioned building plan is on file."),
    # LAP (Week 9 S2): same standard - what the notes SHOW, each rule on its own ground
    "DB-LAP-001": ("do the officer's notes show that the money would be used for something that rule DB-LAP-001 does "
                   "not allow",
                   "DB-LAP-001 is about what the money will be used for; the property itself is covered by another rule."),
    "DB-LAP-015": ("do the officer's notes show a property that rule DB-LAP-015 excludes",
                   "The property is completed and the officer has confirmed the colony; DB-LAP-015 is about the "
                   "property, not what the money will be used for."),
}
PRODUCT_WORDS = {"home_loan": "Home loan", "lap": "Loan against property", "vehicle_loan": "Car loan"}
RULE_ID = re.compile(r"\bDB-[A-Z]{2}-\d{3}\b")
MAX_Q = 1000                                   # 1A /v1/answer limit on the question
# conditions only; "may" is left out on purpose: the rules themselves say "a home loan may be used to ..."
HEDGE = re.compile(r"\b(if|unless|provided|subject to|depends|depending|assuming|as long as)\b", re.I)
# "provided" is a condition unless it is the verb or a participle: after be / have ("they have been provided
# accommodation", 7 Dec, live B06) or before a verb or "by" ("the results provided do not include", 8 Dec, live F48).
# 8 Dec, Claude's review of 49ca5dd: counting it ONLY first in a sentence, after punctuation or before "that" let a real
# condition pass - "The flat stays residential provided the tenant does not run a business from it" was read as no
# doubt. Mid-sentence "provided" with no comma is ordinary English for a condition, so it counts.
PASSIVE = {"be", "been", "being", "is", "are", "was", "were", "has", "have", "had", "get", "got", "gets", "not"}
NOT_CONDITION_NEXT = {"do", "does", "did", "is", "are", "was", "were", "has", "have", "had", "can", "cannot", "could",
                      "will", "would", "may", "might", "should", "must", "show", "shows", "showed", "include",
                      "includes", "included", "contain", "contains", "say", "says", "state", "states", "mention",
                      "mentions", "cover", "covers", "by", "above", "below", "here", "earlier", "only"}
def _provided_as_condition(x: str, m) -> bool:
    prev = (_words(x[:m.start()])[-1:] or [""])[0]
    nxt = (_words(x[m.end():])[:1] or [""])[0]
    return prev not in PASSIVE and nxt not in NOT_CONDITION_NEXT
# a sentence that describes the rule (8 Dec: "Demo Bank does not finance ... unless regularised and charges paid")
RULE_CUE = re.compile(r"\b(rule|excludes|exclude|does not finance|bars|covers|lists)\b|\bDB-[A-Z]{2}-\d{3}\b", re.I)
STOP = {"the", "a", "an", "and", "or", "of", "in", "to", "it", "its", "has", "have", "had", "been", "be", "is", "are",
        "was", "were", "that", "this", "their", "they", "them", "by", "for", "on", "all", "any"}
QUOTE_WORDS = 8       # a condition word followed by this many words of the rule's own text is the rule quoted, not a hedge
# "do not say" is doubt only when an open question follows ("do not say whether the colony is authorised") or nothing
# does; "the notes do not say the flat will be used commercially" states that nothing is shown (7 Dec, live B06)
UNSURE = re.compile(r"\b(unclear|not clear|not enough|insufficient|cannot (tell|determine|say|confirm)|"
                    r"(?:does|do) not say(?=\s+(?:whether|if|how|what|when|where|who|whom|which|why|enough)\b"
                    r"|\s*[.;:,!?]|\s*$)|not stated|unknown)\b", re.I)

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
    q, scope = QUESTION[rule_id]
    head = (f"{PRODUCT_WORDS[f.product]} pre-submission check against Demo Bank rule {rule_id} ({title}). Facts from the loan file: "
            f"{facts(f)}. {scope} ")
    tail = (f" Question: {q}? Start your answer with Yes, No or Unclear and answer only about rule {rule_id}. Answer No if "
            "the notes show nothing that the rule excludes; answer Unclear only if the notes mention something the rule "
            "might exclude but do not say enough to decide.")
    room = MAX_Q - len(head) - len(tail) - len("Branch officer's notes: \"\".")
    notes = " ".join((f.notes or "").split())
    cut = len(notes) > room
    if cut:
        notes = notes[:max(room - 3, 0)].rsplit(" ", 1)[0] + "..."
    return f"{head}Branch officer's notes: \"{notes}\".{tail}", cut

def sentences(text: str) -> list[str]:
    return [x for x in re.split(r"(?<=[.!?;])\s+", text) if x]

def clean(text: str) -> str:
    return " ".join(re.sub(r"[*_#>`]", "", text or "").split())

def reasoning(text: str, n: int = 320) -> str:
    """The model's reasoning about the NOTES, for the officer: sentences that mention the notes or the officer, not the
    restatement of the rule that answers usually open with (1 Dec, Anurag's read of F19: the reason was cut off)."""
    out = []
    for x in sentences(clean(text))[1:]:                  # [0] is "Yes." / "No." / "Unclear." or the verdict sentence
        if re.search(r"\b(notes?|officer)\b", x, re.I) and len(" ".join(out + [x])) <= n:
            out.append(x)
    return " ".join(out) or excerpt(text, n)

def excerpt(text: str, n: int = 240) -> str:
    """The start of the answer for the report: whole sentences up to about n characters."""
    t = clean(text)
    if len(t) <= n:
        return t
    cut = t[:n].rsplit(". ", 1)[0]
    return (cut if len(cut) > 40 else t[:n].rsplit(" ", 1)[0]) + " ..."

def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())

def _clause(text: str, start: int) -> list[str]:
    """Content words from start to the end of the clause (, ; . : ( ) or a dash)."""
    return [w for w in _words(re.split(r"[,;.:()\u2013\u2014]| - ", text[start:], maxsplit=1)[0]) if w not in STOP]

def _restates(x: str, m, raw_sources: list[str]) -> bool:
    """The condition is the rule's own exception said in other words: the sentence describes the rule, and every content
    word of the clause after the condition word is in a source's clause after the same word ("unless regularised and
    charges paid" against "unless the colony has been regularised and the development and other charges have been
    paid"). Two content words at least, so a bare "unless" is never waved through."""
    if not RULE_CUE.search(x):
        return False
    mine = _clause(x, m.end())
    if len(mine) < 2:
        return False
    word = re.compile(rf"\b{re.escape(m.group(0))}\b", re.I)
    for t in raw_sources:
        for r in word.finditer(t):
            if set(mine) <= set(_clause(t, r.end())):
                return True
    return False

def hedges(about: str, sources=(), verdict_sentence: str = "") -> list[str]:
    """Condition words that are the model's own. 4 Dec, live F20: the model answered "No." and then restated DB-HL-002
    ("property in an unauthorised colony, unless the colony has been regularised ...") or quoted RBI para 92 ("unless
    and until they have been regularized"); that "unless" is the rule's exception, not a doubt about the notes. A
    condition word counts unless it starts QUOTE_WORDS words copied from one of the sources (the rule's text and the
    passages the answer cites), or (8 Dec, live B06/F20) restates a source's own exception in fewer words in a sentence
    that describes the rule (_restates); "provided" counts only as a conjunction (8 Dec, live F48: "the results provided
    do not include"). One in the verdict sentence ("No, unless the colony has been regularised") always counts."""
    raw = [t for t in ([sources] if isinstance(sources, str) else sources) if t]
    texts = [" " + " ".join(_words(t)) + " " for t in raw]
    out = []
    for x in sentences(about):
        for m in HEDGE.finditer(x):
            if m.group(0).lower() == "provided" and not _provided_as_condition(x, m):
                continue
            if x == verdict_sentence:
                out.append(m.group(0))
                continue
            run = _words(x[m.start():])[:QUOTE_WORDS]
            quoted = len(run) == QUOTE_WORDS and any(f" {' '.join(run)} " in t for t in texts)
            if not (quoted or _restates(x, m, raw)):
                out.append(m.group(0))
    return out

def doubts(about: str, verdict_sentence: str = "") -> list[str]:
    """Words of doubt. 4 Dec, live F20: after "No." the model wrote "... not a reason to treat the case as Unclear" -
    "Unclear" with a capital is the name of the answer option (the question offers "Yes, No or Unclear"), mentioned, not
    a doubt. It is skipped outside the verdict sentence unless it stands alone ("Unclear."); "unclear" in lower case,
    "do not say", "cannot tell" and the rest always count."""
    out = []
    for x in sentences(about):
        for m in UNSURE.finditer(x):
            if m.group(0) == "Unclear" and x != verdict_sentence and _words(x) != ["unclear"]:
                continue
            out.append(m.group(0))
    return out

def verdict(resp: dict, rule_id: str, version: str, notes_cut: bool = False, rule_text: str = "") -> tuple[str, str]:
    """(status, reason) from a /v1/answer response. See the rule at the top of this file. rule_text: the rule's own
    words; with the passages the answer cites, the model quoting them is not taken for a condition (hedges())."""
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
    # every sentence about THIS rule is scanned, not only the first: 1A often writes "No." as its own sentence and the
    # condition in the next one. A sentence naming only other rules ("the colony is DB-HL-002's question, which
    # excludes it unless regularised") is about them, not this one.
    about = " ".join(x for x in sentences(whole) if rule_id in x or not RULE_ID.search(x))
    first = (sentences(whole) or [""])[0]
    if word == "unclear" or doubts(about, first):
        return "needs_judgement", "the notes do not say enough (model: unclear)"
    if word == "yes":
        return "fail", "model, citing the rule: the notes show an exclusion"
    if word == "no":
        quoted_from = [rule_text] + [c.get("cited_text") or "" for c in resp.get("citations") or []]
        if hedges(about, quoted_from, first):
            return "needs_judgement", "model said nothing is excluded, with a condition"
        if notes_cut:
            return "needs_judgement", "notes were cut to fit the question; nothing shown in part of the notes is not enough"
        return "pass", "model, citing the rule: the notes show nothing excluded"
    return "needs_judgement", "the answer did not start with Yes, No or Unclear"

def judge(rule_id: str, f, pol, onea, withheld: bool = False) -> tuple[str, str, dict]:
    """Ask 1A once; (status, note for the report, record for the audit trail and the cost line).
    Switched off (KILL_SWITCH_JUDGEMENT_CHECKS) or notes withheld (masking switched off): no call, the officer confirms."""
    rule = pol.rule(rule_id)
    title = rule["title"]
    q, cut = question(rule_id, title, f)
    rec = {"rule_id": rule_id, "question": q, "notes_cut": cut, "request_id": None, "answer": None, "why": None, "cited": [],
           "cost_usd": 0.0, "verdict": "needs_judgement", "reason": ""}
    if withheld:
        rec["reason"], rec["not_read"] = "masking is switched off: the notes were withheld", "masking switched off"
        return "needs_judgement", "notes not read (masking switched off): officer to confirm", rec
    if killswitch.off("judgement_checks"):
        rec["reason"], rec["not_read"] = "judgement checks are switched off", "switched off"
        return "needs_judgement", "notes not read (judgement checks switched off): officer to confirm", rec
    if onea is None:
        rec["reason"], rec["not_read"] = "no 1A client to read the notes", "no 1A connection"
        return "needs_judgement", "notes not read (no 1A connection): officer to confirm", rec
    try:
        resp = onea.answer(q, f.product, f.as_on)
    except AnswerUnavailable as e:
        rec["reason"], rec["not_read"] = str(e), e.why or "1A unavailable"
        return "needs_judgement", f"notes not read ({e.why or '1A unavailable'}): officer to confirm", rec
    st, why = verdict(resp, rule_id, pol.version, cut, rule.get("text") or "")
    rec.update(request_id=resp.get("request_id"), answer=excerpt(resp.get("answer") or ""),
               why=reasoning(resp.get("answer") or ""),
               cited=[f"{c.get('rule_id') or c.get('clause_no')}@{c.get('policy_version') or ''}".rstrip("@")
                      for c in resp.get("citations") or []],
               cost_usd=float(resp.get("cost_usd") or 0.0), verdict=st, reason=why)
    note = {"pass": "notes read by the model via 1A: nothing excluded",
            "fail": "notes read by the model via 1A: excluded"}.get(st, f"officer to confirm: {why}")
    if rec["why"] or rec["answer"]:
        note += f' ("{rec["why"] or rec["answer"]}")'
    return st, note, rec
