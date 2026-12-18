# The application record (Project 2, Week 14 S2; design v0.3 section 5, ADR-008).
#
# An application is a case that moves a loan file from intake to "ready to submit". It wraps 1B's LoanFile unchanged
# (the golden files stay valid) and adds: a state, where each fact came from, documents (Week 15 S1, ADR-009), a bureau
# report (Week 15 S4), the last pre-check, and an event log that feeds the audit view (Week 16).
#
#   draft -> documents_pending -> ready_for_precheck -> checked -> ready_to_submit
#                  ^                     |                 |
#                  +---------------------+-----------------+   (back to the officer)
#   any of these -> closed (Week 16 S3, ADR-016): submitted (only from ready_to_submit), declined or withdrawn (with a
#   reason). "declined" means the officer did not submit the file; it is never a credit decision. Closed is final: the
#   retention job (precheck/retention.py) later deletes its document images.
#
# Rules this module enforces (tests/test_application.py):
#   - ready_to_submit only from checked, and only when the last pre-check said Eligible or Deviation Approval Required.
#     It never predicts the credit decision: "ready to submit" means complete and inside policy, nothing more.
#   - checked only by recording a pre-check (record_precheck), never by a plain state change.
#   - the loan file can be changed only before checked; to change a checked file, send it back to documents_pending,
#     which also clears the last pre-check (a report never describes a file other than the one on record).
#   - a pre-check that pauses for missing facts is remembered (paused_run) until the officer answers; any other
#     change cancels it, so answers always go to a run of the file on record.
#   - a value read from a document enters the loan file only after the officer has confirmed every field of that
#     document (fill_income uses the confirmed values and nothing else); when a document is discarded or its values
#     corrected, or the file's date changes, the facts it had filled leave the file.
#   - a pulled bureau report changes nothing in the file until the officer has decided every open loan on it; a pre-check
#     can't run while a report is undecided, out of date, or leaves out a joint loan nobody counts (Week 15 S4, ADR-012).
#   - every change is an event; a refused change raises ApplicationError and changes nothing.
#   - no identity fields anywhere (LoanFile's DPDP guard, applied to the whole record too).
import copy, datetime, sqlite3, threading, uuid
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from precheck import bureau as B, documents as D
from precheck.engine import OK, DEV
from precheck.schema import LoanFile, Product, _identity_keys

State = Literal["draft", "documents_pending", "ready_for_precheck", "checked", "ready_to_submit", "closed"]
Outcome = Literal["submitted", "declined", "withdrawn"]
OUTCOMES: tuple[str, ...] = Outcome.__args__
STATES: tuple[str, ...] = State.__args__
MOVES: dict[str, set[str]] = {                         # plain state changes the officer may ask for
    "draft": {"documents_pending"},
    "documents_pending": {"ready_for_precheck"},
    "ready_for_precheck": {"documents_pending"},
    "checked": {"ready_to_submit", "documents_pending"},
    "ready_to_submit": set(),                          # leaves only by close(): submitted, declined or withdrawn
    "closed": set(),                                   # final (Week 16 S3)
}
EDITABLE: set[str] = {"draft", "documents_pending", "ready_for_precheck"}
CHECKABLE: set[str] = {"ready_for_precheck"}          # to re-check a checked file, send it back first (S4, 12 Dec)
SUBMITTABLE: set[str] = {OK, DEV}
Actor = str                                            # the user id with auth on (ADR-017), else "officer"; never customer data

class ApplicationError(ValueError):
    """A refused change: the record is left exactly as it was. The data itself is invalid (API: 422)."""

class Refused(ApplicationError):
    """The data may be fine, but the record's state or version doesn't allow the change (API: 409)."""

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

class Event(_Strict):
    at: datetime.datetime
    kind: Literal["created", "file_updated", "state_changed", "precheck_paused", "precheck_recorded",
                  "document_added", "document_confirmed", "document_discarded", "month_counted", "month_not_counted", "facts_filled",
                  "bureau_pulled", "bureau_confirmed", "bureau_discarded", "switched_off", "closed", "images_deleted",
                  "notes_cleared"]
    by: Actor
    detail: dict[str, Any] = {}

class FactSource(_Strict):
    source: str = Field(pattern=r"^(typed|bureau|document:[A-Za-z0-9_-]{1,40})$")
    by: Actor
    at: datetime.datetime

class Precheck(_Strict):
    at: datetime.datetime
    status: str
    policy_version: str | None
    report: dict                                       # engine.Report as dict, as the CLI prints with --json

class Application(_Strict):
    application_id: str = Field(pattern=r"^A-[0-9a-f]{8}$")
    created_at: datetime.datetime
    product: Product
    state: State = "draft"
    loan_file: dict                                    # a LoanFile in JSON mode; validated on every change
    facts_source: dict[str, FactSource] = {}           # leaf path ("applicants[0].credit_score") -> where it came from
    documents: list[D.Document] = []                   # readers' values and the officer's, kept apart (Week 15)
    bureau: dict[Literal["0", "1", "2", "3"], B.Record] | None = None      # by applicant (Week 15 S4)
    precheck: Precheck | None = None
    outcome: Outcome | None = None                     # set when closed (Week 16 S3)
    closed_at: datetime.datetime | None = None
    paused_run: str | None = None                      # a pre-check waiting for the officer's answers (S4); cleared
                                                       # by any change to the file or the state
    events: list[Event] = []
    version: int = 0                                   # bumped on every saved change (the store refuses stale writes)

    @model_validator(mode="before")
    @classmethod
    def _no_identity(cls, data):
        found = list(_identity_keys(data))
        if found:
            raise ValueError(f"identity fields are not allowed in an application: {', '.join(found)}")
        return data

    @model_validator(mode="after")
    def _file_matches(self):
        lf = LoanFile.model_validate(self.loan_file)   # raises on identity fields or a malformed file
        if lf.product != self.product:
            raise ValueError(f"loan file product {lf.product!r} is not the application's {self.product!r}")
        if lf.file_id != self.application_id:
            raise ValueError("loan file file_id must be the application id")
        if self.state == "ready_to_submit" and (self.precheck is None or self.precheck.status not in SUBMITTABLE):
            raise ValueError("ready_to_submit needs a pre-check that is Eligible or Deviation Approval Required")
        if self.state == "checked" and self.precheck is None:
            raise ValueError("checked needs a recorded pre-check")
        if (self.state == "closed") != (self.outcome is not None) or (self.outcome is None) != (self.closed_at is None):
            raise ValueError("a closed application has an outcome and a closing time, and only a closed one")
        if self.outcome == "submitted" and (self.precheck is None or self.precheck.status not in SUBMITTABLE):
            raise ValueError("submitted needs a pre-check that is Eligible or Deviation Approval Required")
        if any(d.image_deleted_at for d in self.documents) and self.state != "closed":
            raise ValueError("images are deleted only from a closed application")
        return self

# ------------------------------------------------------------------ changes (each returns a new record)
def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)

def _leaves(x, path="") -> dict[str, Any]:
    if isinstance(x, dict):
        out = {}
        for k, v in x.items():
            out.update(_leaves(v, f"{path}.{k}" if path else k))
        return out
    if isinstance(x, list) and x and all(isinstance(v, dict) for v in x):
        out = {}
        for i, v in enumerate(x):
            out.update(_leaves(v, f"{path}[{i}]"))
        return out
    return {path: x}

def _with(app: Application, by: Actor, at, kind: str, detail: dict, **changes) -> Application:
    data = app.model_dump(mode="json")
    data.update({k: (v.model_dump(mode="json") if isinstance(v, BaseModel) else v) for k, v in changes.items()})
    data["events"] = data["events"] + [Event(at=at, kind=kind, by=by, detail=detail).model_dump(mode="json")]
    try:
        return Application.model_validate(data)
    except ValueError as e:                            # pydantic's ValidationError is a ValueError
        raise ApplicationError(str(e)) from None

def create(product: str, as_on: datetime.date | None = None, by: Actor = "officer", at=None,
           application_id: str | None = None) -> Application:
    """A new draft with an empty loan file: one primary applicant, nothing else known yet."""
    at = at or _now()
    aid = application_id or f"A-{uuid.uuid4().hex[:8]}"
    as_on = as_on or at.date()
    lf = {"file_id": aid, "product": product, "as_on": as_on.isoformat(), "loan": {},
          "applicants": [{"role": "primary"}]}
    try:
        app = Application(application_id=aid, created_at=at, product=product, loan_file=lf)
    except ValueError as e:
        raise ApplicationError(str(e)) from None
    return _with(app, by, at, "created", {"product": product, "as_on": as_on.isoformat()})

def update_file(app: Application, loan_file: dict, by: Actor = "officer", at=None,
                source: str = "typed") -> Application:
    """Replace the loan file. Every leaf that changed is recorded with its source; removed leaves lose theirs."""
    at = at or _now()
    if app.state not in EDITABLE:
        raise Refused(f"the loan file can't be changed in state {app.state!r}; "
                               "send it back to documents_pending first")
    new = copy.deepcopy(loan_file)
    if new.get("file_id", app.application_id) != app.application_id or new.get("product", app.product) != app.product:
        raise ApplicationError("file_id and product are fixed by the application")
    new["file_id"], new["product"] = app.application_id, app.product
    records = app.bureau or {}
    for i in {d.applicant for d in app.documents} | {int(k) for k in records}:       # both belong to an applicant by position
        theirs = new.get("applicants")
        if not isinstance(theirs, list) or len(theirs) <= i or theirs[i].get("role") != app.loan_file["applicants"][i]["role"]:
            what = "documents" if any(d.applicant == i for d in app.documents) else "a bureau report"
            raise Refused(f"applicant {i} has {what} on the application; discard before removing or replacing the applicant")
    redated = any(d.filled for d in app.documents) and new.get("as_on") != app.loan_file["as_on"]
    if redated:                                        # worked out for the old date: they leave, to be filled again
        for p in {p for d in app.documents for p in d.filled}:
            i, k = int(p[len("applicants["):p.index("]")]), p.rsplit(".", 1)[1]
            held = app.facts_source.get(p)
            if held and held.source != "typed" and new["applicants"][i].get(k) == app.loan_file["applicants"][i].get(k):
                new["applicants"][i].pop(k, None)
        codes = {D.KINDS[d.type][3] for d in app.documents if d.ticked}
        new["documents"] = [c for c in new.get("documents", []) if c not in codes]
    redated_bureau = [k for k, r in records.items() if r.confirmed_at] if new.get("as_on") != app.loan_file["as_on"] else []
    for k in redated_bureau:                           # decided for the old date: to be confirmed again
        old, mine = app.loan_file["applicants"][int(k)], new["applicants"][int(k)]
        for f in _from_bureau(app, int(k)):
            if mine.get(f) == old.get(f):
                mine.pop(f, None)
    before, after = _leaves(app.loan_file), _leaves(new)
    changed = sorted(p for p in after if p not in before or before[p] != after[p])
    removed = sorted(p for p in before if p not in after)
    fs = {p: s for p, s in app.facts_source.items() if p in after}
    for p in changed:
        fs[p] = FactSource(source=source, by=by, at=at)
    docs = [d.model_copy(update={"filled": [], "ticked": False}) if redated else d for d in app.documents]
    return _with(app, by, at, "file_updated", {"changed": changed, "removed": removed, "source": source},
                 loan_file=new, facts_source={p: s.model_dump(mode="json") for p, s in fs.items()}, paused_run=None,
                 documents=[d.model_dump(mode="json") for d in docs],
                 bureau=_bureau_with(app, **{k: _undecided(records[k]) for k in redated_bureau}))

# ------------------------------------------------------------------ documents (Week 15 S1, ADR-009)
def _editable(app: Application):
    if app.state not in EDITABLE:
        raise Refused(f"documents and bureau reports can't be changed in state {app.state!r}; send it back to documents_pending first")

def _doc(app: Application, doc_id: str) -> D.Document:
    for d in app.documents:
        if d.id == doc_id:
            return d
    raise ApplicationError(f"no document {doc_id!r} on this application")

def _docs_with(app: Application, *changed: D.Document) -> list[dict]:
    new = {d.id: d for d in changed}
    return [new.get(d.id, d).model_dump(mode="json") for d in app.documents]

def add_document(app: Application, applicant: int, sha256: str, media_type: str, size: int,
                 readings: dict | None = None, by: Actor = "officer", at=None, kind: str = "salary_slip") -> Application:
    """A salary slip or ITR for one applicant, with what the readers made of it. Nothing reaches the loan file here."""
    at = at or _now()
    _editable(app)
    if not 0 <= applicant < len(app.loan_file["applicants"]):
        raise ApplicationError(f"no applicant {applicant} on this application")
    if any(d.sha256 == sha256 for d in app.documents):
        raise Refused("this image is already on the application")
    if kind not in D.KINDS:
        raise ApplicationError(f"unknown document kind {kind!r}")
    most = D.KINDS[kind][4]
    if sum(d.applicant == applicant and d.type == kind for d in app.documents) >= most:
        raise Refused(f"applicant {applicant} already has {most} documents of kind {kind}; discard one first")
    n = 1 + sum(e.kind == "document_added" for e in app.events)                     # a number is never used twice
    doc = D.Document(id=f"D{n}", type=kind, applicant=applicant, added_at=at, sha256=sha256, media_type=media_type, size=size,
                     readings=readings or {})
    return _with(app, by, at, "document_added", {"document": doc.id, "type": doc.type, "applicant": applicant,
                                                 "readers": {k: r.error or "read" for k, r in sorted(doc.readings.items())},
                                                 "switched_off": sorted(k for k, r in doc.readings.items() if r.error == "switched off")},
                 documents=[d.model_dump(mode="json") for d in app.documents] + [doc.model_dump(mode="json")],
                 paused_run=None)

def confirm_document(app: Application, doc_id: str, fields: dict, by: Actor = "officer", at=None) -> Application:
    """The officer's values for all five fields. Where they differ from a reader's, that is recorded as a correction."""
    at = at or _now()
    _editable(app)
    doc = _doc(app, doc_id)
    try:
        values = D.KINDS[doc.type][2].model_validate(fields)
    except ValueError as e:
        raise ApplicationError(str(e)) from None
    if doc.filled and doc.confirmed != values:
        app = _withdraw(app, doc_id, by, at)
        doc = _doc(app, doc_id)
    corrected = {name: D.corrections(r, values) for name, r in doc.readings.items() if not r.error}  # a failed read is not a misread
    new = doc.model_copy(update={"confirmed": values, "confirmed_by": by, "confirmed_at": at, "corrected": corrected,
                                  "count_reason": doc.count_reason if doc.confirmed == values else None})
    return _with(app, by, at, "document_confirmed", {"document": doc_id, "corrected": corrected},
                 documents=_docs_with(app, new), paused_run=None)

def count_month(app: Application, doc_id: str, reason: str | None, by: Actor = "officer", at=None) -> Application:
    """Count a month that stands well above the others (an increment, say), with the reason; None takes it back."""
    at = at or _now()
    _editable(app)
    doc = _doc(app, doc_id)
    if doc.type != "salary_slip":
        raise Refused(f"{doc_id} is not a salary slip; only a month's pay is counted with a reason")
    if doc.confirmed is None:
        raise Refused(f"{doc_id} is not confirmed yet")
    reason = reason.strip() if reason is not None else None                         # so blanks fail the length check
    if doc.filled and reason != doc.count_reason:
        app = _withdraw(app, doc_id, by, at)
        doc = _doc(app, doc_id)
    new = doc.model_copy(update={"count_reason": reason})
    return _with(app, by, at, "month_not_counted" if reason is None else "month_counted",
                 {"document": doc_id} | ({"reason": reason} if reason else {}),
                 documents=_docs_with(app, new), paused_run=None)

def discard_document(app: Application, doc_id: str, by: Actor = "officer", at=None) -> Application:
    at = at or _now()
    _editable(app)
    if _doc(app, doc_id).filled:
        app = _withdraw(app, doc_id, by, at)
    return _with(app, by, at, "document_discarded", {"document": doc_id},
                 documents=[d.model_dump(mode="json") for d in app.documents if d.id != doc_id], paused_run=None)

def _withdraw(app: Application, doc_id: str, by: Actor, at) -> Application:
    """Take back what this document filled: a fact never stays on file after the document behind it has gone. A fact
    the officer has since typed over is his, and stays."""
    this = _doc(app, doc_id)
    group = [d for d in app.documents if d.applicant == this.applicant and d.type == this.type and d.filled]
    source = D.source(group)
    lf = copy.deepcopy(app.loan_file)
    for path in group[0].filled:
        held = app.facts_source.get(path)
        if held and held.source == source:
            lf["applicants"][group[0].applicant].pop(path.rsplit(".", 1)[1], None)
    code = D.KINDS[this.type][3]
    if any(d.ticked and d.type == this.type for d in app.documents):   # ticked for every earner: one earner's going unticks it
        lf["documents"] = [c for c in lf.get("documents", []) if c != code]
    app = update_file(app, lf, by, at)
    return app.model_copy(update={"documents": [
        d.model_copy(update={"filled": [] if d in group else d.filled, "ticked": d.ticked and d.type != this.type})
        for d in app.documents]})

def kind_of(app: Application, applicant: int) -> str:
    """Which documents carry this applicant's income: ITRs if any are on file, else salary slips."""
    return "itr" if any(d.applicant == applicant and d.type == "itr" for d in app.documents) else "salary_slip"

def income(app: Application, applicant: int) -> D.Summary:
    """What this applicant's confirmed slips or returns would put in the file, and what stops them."""
    if not 0 <= applicant < len(app.loan_file["applicants"]):
        raise ApplicationError(f"no applicant {applicant} on this application")
    return D.summarise_any([d for d in app.documents if d.applicant == applicant], kind_of(app, applicant), app.product,
                           datetime.date.fromisoformat(app.loan_file["as_on"]), app.loan_file["applicants"][applicant])

def fill_income(app: Application, applicant: int, by: Actor = "officer", at=None) -> Application:
    """Put the income facts from the confirmed slips into the loan file, each with the slips as its source."""
    at = at or _now()
    _editable(app)
    s = income(app, applicant)
    if not s.ready:
        raise Refused("the slips can't fill the file: " + "; ".join(p.text for p in s.problems))
    kind = kind_of(app, applicant)
    code = D.KINDS[kind][3]
    docs = [d for d in app.documents if d.applicant == applicant and d.type == kind]
    lf = copy.deepcopy(app.loan_file)
    lf["applicants"][applicant].update(s.facts)
    # Home loan and LAP list "salary slips, 3 months" and "ITR, 2 years" once for the whole file, so each is ticked only when
    # every earner of that kind is in (and, for ITRs, with 2 years). A car loan's "income proof" needs more: the officer ticks it.
    salaried = kind == "salary_slip"
    earners = [i for i, a in enumerate(lf["applicants"])
               if (a.get("type") == "salaried") == salaried and a.get("type")
               and (a["role"] == "primary" or a.get("income_counted", True))]
    done = {d.applicant for d in app.documents if d.filled and d.type == kind} | {applicant}
    enough = salaried or all((lf["applicants"][i].get("itr_years") or 0) >= 2 for i in earners if i in done)
    codes = lf.setdefault("documents", [])
    ticked = app.product != "vehicle_loan" and code not in codes and set(earners) <= done and enough
    if ticked:
        codes.append(code)
    paths = [f"applicants[{applicant}].{k}" for k in s.facts]
    was, checklist = any(d.ticked for d in docs), app.facts_source.get("documents")
    app = update_file(app, lf, by, at, source=D.source(docs))
    # facts that already held the same value don't show up as changed; they are now backed by the slips all the same
    fs = {p: v.model_dump(mode="json") for p, v in app.facts_source.items()}
    for p in paths:
        fs[p] = FactSource(source=D.source(docs), by=by, at=at).model_dump(mode="json")
    if checklist:                                      # the checklist stays the officer's; the tick is in the event
        fs["documents"] = checklist.model_dump(mode="json")
    new = [d.model_copy(update={"filled": paths, "ticked": ticked or was}) for d in docs]
    return _with(app, by, at, "facts_filled", {"documents": [d.id for d in docs], "facts": paths, "ticked": ticked},
                 documents=_docs_with(app, *new), facts_source=fs)

# ------------------------------------------------------------------ credit bureau (Week 15 S4, ADR-012)
def _undecided(rec: B.Record) -> B.Record:
    return rec.model_copy(update={"decisions": [], "also": [], "confirmed_by": None, "confirmed_at": None})

def _bureau_with(app: Application, **changed: B.Record | None) -> dict | None:
    """The records with some replaced; None drops one."""
    new = {**(app.bureau or {}), **changed}
    return {k: r.model_dump(mode="json") for k, r in new.items() if r is not None} or None

def _from_bureau(app: Application, applicant: int) -> list[str]:
    """The facts of this applicant that still stand as the bureau step filled them; one the officer typed over is his."""
    out = []
    for f in B.FILLS:
        base = f"applicants[{applicant}].{f}"
        held = [s.source for p, s in app.facts_source.items() if p == base or p.startswith(base + "[")]
        if held and set(held) == {"bureau"}:
            out.append(f)
    return out

def _record(app: Application, applicant: int) -> B.Record:
    rec = (app.bureau or {}).get(str(applicant))
    if rec is None:
        raise ApplicationError(f"no bureau report for applicant {applicant}")
    return rec

def _take_back(app: Application, applicant: int, by: Actor, at) -> Application:
    lf = copy.deepcopy(app.loan_file)
    for f in _from_bureau(app, applicant):
        lf["applicants"][applicant].pop(f, None)
    return update_file(app, lf, by, at)

def add_bureau(app: Application, applicant: int, report: B.Report, by: Actor = "officer", at=None) -> Application:
    """A pulled report, in place of any earlier one. Nothing reaches the loan file; what the earlier one filled leaves it."""
    at = at or _now()
    _editable(app)
    if not 0 <= applicant < len(app.loan_file["applicants"]):
        raise ApplicationError(f"no applicant {applicant} on this application")
    old = (app.bureau or {}).get(str(applicant))
    if old and old.confirmed_at:
        app = _take_back(app, applicant, by, at)
    return _with(app, by, at, "bureau_pulled", {"applicant": applicant, "source": report.source, "case": report.case,
                                                "pulled_on": report.pulled_on.isoformat(), "replaces": old is not None},
                 bureau=_bureau_with(app, **{str(applicant): B.Record(report=report, pulled_at=at)}), paused_run=None)

def confirm_bureau(app: Application, applicant: int, decisions: list[dict], also: list[dict] | None = None,
                   by: Actor = "officer", at=None) -> Application:
    """The officer's decision on every open loan; the score, EMIs, loans and card outstanding then go into the file."""
    at = at or _now()
    _editable(app)
    rec = _record(app, applicant)
    try:
        mine = [B.Decision.model_validate(d) for d in decisions]
        extra = [B.ExistingLoan.model_validate(x) for x in also or []]
    except ValueError as e:
        raise ApplicationError(str(e)) from None
    if s := B.stale(rec.report, datetime.date.fromisoformat(app.loan_file["as_on"])):
        raise Refused(s)
    others = {int(k): r for k, r in app.bureau.items() if k != str(applicant)}
    if wrong := B.problems(rec, mine, applicant, others, app.loan_file["loan"].get("purpose")):
        raise ApplicationError("; ".join(wrong))
    new_facts = B.facts(rec, mine, extra)
    if "existing_emis" not in _from_bureau(app, applicant) and (
            lost := B.unaccounted(rec, mine, extra, app.loan_file["applicants"][applicant])):
        raise ApplicationError(f"{lost}; add the loan the report doesn't show, or clear the typed figure first")
    lf = copy.deepcopy(app.loan_file)
    for f in B.FILLS:
        lf["applicants"][applicant].pop(f, None)
    lf["applicants"][applicant].update(new_facts)
    app = update_file(app, lf, by, at, source="bureau")
    fs = {p: v.model_dump(mode="json") for p, v in app.facts_source.items()}
    for p in fs:                                       # same value as before: now backed by the report all the same
        if any(p == (b := f"applicants[{applicant}].{f}") or p.startswith(b + "[") for f in B.FILLS):
            fs[p] = FactSource(source="bureau", by=by, at=at).model_dump(mode="json")
    new = rec.model_copy(update={"decisions": mine, "also": extra, "confirmed_by": by, "confirmed_at": at})
    emi = {a.ref: a.emi for a in rec.report.loans()}
    return _with(app, by, at, "bureau_confirmed",
                 {"applicant": applicant, "counted": sorted(new.counted()),
                  "left_out": {d.ref: d.leave_out for d in mine if d.leave_out},
                  "emi_changed": {d.ref: {"report": emi[d.ref], "used": d.emi} for d in mine if d.emi and d.emi != emi[d.ref]},
                  "not_on_report": len(extra)},
                 bureau=_bureau_with(app, **{str(applicant): new}), facts_source=fs)

def discard_bureau(app: Application, applicant: int, by: Actor = "officer", at=None) -> Application:
    at = at or _now()
    _editable(app)
    if _record(app, applicant).confirmed_at:
        app = _take_back(app, applicant, by, at)
    return _with(app, by, at, "bureau_discarded", {"applicant": applicant},
                 bureau=_bureau_with(app, **{str(applicant): None}), paused_run=None)

def bureau_summary(app: Application, applicant: int) -> B.Summary:
    people = app.loan_file["applicants"]
    return B.summarise(_record(app, applicant), people[applicant], datetime.date.fromisoformat(app.loan_file["as_on"]), len(people) - 1)

def bureau_open(app: Application) -> list[str]:
    """What must be settled on the bureau reports before a pre-check. A report that was pulled can't simply be ignored."""
    out, records = [], {int(k): r for k, r in (app.bureau or {}).items()}
    for i, r in sorted(records.items()):
        if r.confirmed_at is None:
            out.append(f"applicant {i}: the bureau report is waiting for the officer's decisions (or discard it)")
        elif s := B.stale(r.report, datetime.date.fromisoformat(app.loan_file["as_on"])):
            out.append(f"applicant {i}: {s}")
        for d in r.decisions:
            if d.leave_out == "on_other_applicant" and not any(d.ref in o.counted() for j, o in records.items() if j != i):
                out.append(f"applicant {i}: {d.ref} was left out as counted with another applicant, and no longer is")
    return out

def _settled(app: Application):
    if wrong := bureau_open(app):
        raise Refused("; ".join(wrong))

def move(app: Application, to: str, by: Actor = "officer", at=None, reason: str | None = None) -> Application:
    """A plain state change. checked is reached only through record_precheck."""
    at = at or _now()
    if to not in STATES:
        raise ApplicationError(f"unknown state {to!r}")
    if to not in MOVES[app.state]:
        raise Refused(f"can't move from {app.state!r} to {to!r}")
    if to == "ready_to_submit" and app.precheck.status not in SUBMITTABLE:
        raise Refused(f"can't submit: the last pre-check says {app.precheck.status!r}")
    if to == "ready_for_precheck":
        _settled(app)
    extra = {"precheck": None} if to == "documents_pending" else {}
    detail = {"from": app.state, "to": to} | ({"reason": reason[:200]} if reason else {})
    return _with(app, by, at, "state_changed", detail, state=to, paused_run=None, **extra)

def close(app: Application, outcome: str, reason: str | None = None, by: Actor = "officer", at=None) -> Application:
    """End the case (Week 16 S3, ADR-016). submitted: handed to the bank's loan system, only from ready_to_submit.
    declined: the officer is not submitting it (say why); never a credit decision. withdrawn: the customer or the officer
    stopped (say why). The retention clock starts here (Anurag, 18 Dec 2026)."""
    at = at or _now()
    if app.state == "closed":
        raise Refused(f"{app.application_id} is already closed ({app.outcome})")
    if outcome not in OUTCOMES:
        raise ApplicationError(f"unknown outcome {outcome!r} (known: {', '.join(OUTCOMES)})")
    if outcome == "submitted" and app.state != "ready_to_submit":
        raise Refused(f"only a file ready to submit can be submitted; this one is {app.state!r}")
    reason = reason.strip() if reason else None
    if outcome != "submitted":
        if not reason or not 5 <= len(reason) <= 200:
            raise ApplicationError(f"{outcome}: give the reason in 5 to 200 characters")
        if D._IDENTITY.search(reason):
            raise ApplicationError("the reason looks like it holds a PAN or Aadhaar number")
    detail = {"from": app.state, "outcome": outcome} | ({"reason": reason} if reason else {})
    return _with(app, by, at, "closed", detail, state="closed", outcome=outcome, closed_at=at, paused_run=None)

def delete_images(app: Application, by: Actor = "system", at=None) -> Application:
    """Record that the document images are gone (the caller deletes the files). Kept: confirmed figures, each image's
    SHA-256, who confirmed what and when. Cleared with the image: employer name and date of joining (Anurag, 18 Dec
    2026, decision 3d), in the readers' values and the officer's."""
    at = at or _now()
    if app.state != "closed":
        raise Refused("images are deleted only from a closed application")
    todo = [d for d in app.documents if d.image_deleted_at is None]
    if not todo:
        raise Refused("no images left to delete")
    return _with(app, by, at, "images_deleted",
                 {"documents": [d.id for d in todo], "cleared": list(D.CLEARED_WITH_IMAGE)},
                 documents=_docs_with(app, *[D.without_image(d, at) for d in todo]))

NOTES_CLEARED = "(cleared by the retention rule)"      # the notes, once cleared; a closed file is never checked again

def has_notes(app: Application) -> bool:
    n = app.loan_file.get("notes")
    return bool(n and n.strip() and n != NOTES_CLEARED)

def clear_notes(app: Application, by: Actor = "system", at=None) -> Application:
    """Clear the officer's notes with the images (Anurag, 19 Dec 2026): they are free text and may hold a name or an
    address, stored as typed (masking applies only to what goes to a model). Kept: who wrote them and when (the fact's
    source), the event, and the masked copy the pre-check worked from (what the model was shown, ADR-016)."""
    at = at or _now()
    if app.state != "closed":
        raise Refused("notes are cleared only from a closed application")
    if not has_notes(app):
        raise Refused("no notes to clear")
    lf = copy.deepcopy(app.loan_file)
    lf["notes"] = NOTES_CLEARED
    return _with(app, by, at, "notes_cleared", {"chars": len(app.loan_file["notes"])}, loan_file=lf)

def record_pause(app: Application, run: str, questions: list[str], by: Actor = "officer", at=None) -> Application:
    """The pre-check stopped to ask the officer for missing facts (the LangGraph pause): remember the run."""
    at = at or _now()
    if app.state not in CHECKABLE:
        raise Refused(f"a pre-check runs only in {sorted(CHECKABLE)}, not {app.state!r}")
    return _with(app, by, at, "precheck_paused", {"run": run, "questions": questions}, paused_run=run)

def record_switched_off(app: Application, component: str, action: str, by: Actor = "officer", at=None) -> Application:
    """A step refused because its kill switch is on (Week 16 S2, ADR-015): the refusal is on record even though nothing
    else changed (RAAI Guidance paras 162-164: fallbacks are tested and their use is traceable)."""
    return _with(app, by, at or _now(), "switched_off", {"component": component, "action": action})

def record_precheck(app: Application, report: dict, by: Actor = "officer", at=None,
                    switched_off: list[str] | None = None) -> Application:
    """Store a pre-check of the file on record and move to checked. switched_off: components whose switch was on during the
    run (their checks went to the officer)."""
    at = at or _now()
    if app.state not in CHECKABLE:
        raise Refused(f"a pre-check runs only in {sorted(CHECKABLE)}, not {app.state!r}")
    if report.get("file_id") != app.application_id:
        raise ApplicationError("the report is for another file")
    _settled(app)
    pc = Precheck(at=at, status=report["status"], policy_version=report.get("policy_version"), report=report)
    return _with(app, by, at, "precheck_recorded",
                 {"from": app.state, "status": pc.status, "policy_version": pc.policy_version,
                  "switched_off": sorted(switched_off or [])},
                 state="checked", precheck=pc, paused_run=None)

# ------------------------------------------------------------------ store
class Store:
    """SQLite, one JSON document per application (decision 12 Dec: SQLite until hosting in Week 17).
    save() refuses a record whose version is not the stored one + 1 (two officers editing at once)."""
    def __init__(self, path: str = ":memory:"):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA secure_delete = ON")    # overwrite replaced text (cleared notes) instead of leaving it in
        self._lock = threading.Lock()                     # free pages of the file (19 Dec 2026)
        self._db.execute("CREATE TABLE IF NOT EXISTS applications (id TEXT PRIMARY KEY, version INTEGER NOT NULL, "
                         "state TEXT NOT NULL, updated_at TEXT NOT NULL, doc TEXT NOT NULL)")
        self._db.commit()

    def get(self, application_id: str) -> Application | None:
        row = self._db.execute("SELECT doc FROM applications WHERE id = ?", (application_id,)).fetchone()
        return Application.model_validate_json(row[0]) if row else None

    def list(self, state: str | None = None) -> list[Application]:
        q, args = "SELECT doc FROM applications", ()
        if state:
            q, args = q + " WHERE state = ?", (state,)
        return [Application.model_validate_json(r[0]) for r in self._db.execute(q + " ORDER BY id", args)]

    def save(self, app: Application, expected_version: int) -> Application:
        new = app.model_copy(update={"version": expected_version + 1})
        doc = new.model_dump_json()
        with self._lock:
            if expected_version == 0:
                try:
                    self._db.execute("INSERT INTO applications VALUES (?, ?, ?, ?, ?)",
                                     (new.application_id, new.version, new.state, new.events[-1].at.isoformat(), doc))
                except sqlite3.IntegrityError:
                    raise Refused(f"{new.application_id} already exists") from None
            else:
                cur = self._db.execute("UPDATE applications SET version = ?, state = ?, updated_at = ?, doc = ? "
                                       "WHERE id = ? AND version = ?",
                                       (new.version, new.state, new.events[-1].at.isoformat(), doc,
                                        new.application_id, expected_version))
                if cur.rowcount != 1:
                    raise Refused(f"{new.application_id} was changed by someone else; reload and retry")
            self._db.commit()
        return new

    def close(self):
        self._db.close()
