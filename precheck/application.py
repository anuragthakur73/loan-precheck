# The application record (Project 2, Week 14 S2; design v0.3 section 5, ADR-008).
#
# An application is a case that moves a loan file from intake to "ready to submit". It wraps 1B's LoanFile unchanged
# (the golden files stay valid) and adds: a state, where each fact came from, documents and a bureau report (empty
# until Week 15), the last pre-check, and an event log that feeds the audit view (Week 16).
#
#   draft -> documents_pending -> ready_for_precheck -> checked -> ready_to_submit
#                  ^                     |                 |
#                  +---------------------+-----------------+   (back to the officer)
#
# Rules this module enforces (tests/test_application.py):
#   - ready_to_submit only from checked, and only when the last pre-check said Eligible or Deviation Approval Required.
#     It never predicts the credit decision: "ready to submit" means complete and inside policy, nothing more.
#   - checked only by recording a pre-check (record_precheck), never by a plain state change.
#   - the loan file can be changed only before checked; to change a checked file, send it back to documents_pending,
#     which also clears the last pre-check (a report never describes a file other than the one on record).
#   - a pre-check that pauses for missing facts is remembered (paused_run) until the officer answers; any other
#     change cancels it, so answers always go to a run of the file on record.
#   - every change is an event; a refused change raises ApplicationError and changes nothing.
#   - no identity fields anywhere (LoanFile's DPDP guard, applied to the whole record too).
import copy, datetime, sqlite3, threading, uuid
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from precheck.engine import OK, DEV
from precheck.schema import LoanFile, Product, _identity_keys

State = Literal["draft", "documents_pending", "ready_for_precheck", "checked", "ready_to_submit"]
STATES: tuple[str, ...] = State.__args__
MOVES: dict[str, set[str]] = {                         # plain state changes the officer may ask for
    "draft": {"documents_pending"},
    "documents_pending": {"ready_for_precheck"},
    "ready_for_precheck": {"documents_pending"},
    "checked": {"ready_to_submit", "documents_pending"},
    "ready_to_submit": set(),                          # end of the flow in Week 14 (submission is out of scope)
}
EDITABLE: set[str] = {"draft", "documents_pending", "ready_for_precheck"}
CHECKABLE: set[str] = {"ready_for_precheck"}          # to re-check a checked file, send it back first (S4, 12 Dec)
SUBMITTABLE: set[str] = {OK, DEV}
Actor = str                                            # "officer" until auth (Week 17); never a person's name

class ApplicationError(ValueError):
    """A refused change: the record is left exactly as it was. The data itself is invalid (API: 422)."""

class Refused(ApplicationError):
    """The data may be fine, but the record's state or version doesn't allow the change (API: 409)."""

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

class Event(_Strict):
    at: datetime.datetime
    kind: Literal["created", "file_updated", "state_changed", "precheck_paused", "precheck_recorded"]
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
    documents: list[dict] = []                         # Week 15
    bureau: dict | None = None                         # Week 15
    precheck: Precheck | None = None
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
    before, after = _leaves(app.loan_file), _leaves(new)
    changed = sorted(p for p in after if p not in before or before[p] != after[p])
    removed = sorted(p for p in before if p not in after)
    fs = {p: s for p, s in app.facts_source.items() if p in after}
    for p in changed:
        fs[p] = FactSource(source=source, by=by, at=at)
    return _with(app, by, at, "file_updated", {"changed": changed, "removed": removed, "source": source},
                 loan_file=new, facts_source={p: s.model_dump(mode="json") for p, s in fs.items()}, paused_run=None)

def move(app: Application, to: str, by: Actor = "officer", at=None, reason: str | None = None) -> Application:
    """A plain state change. checked is reached only through record_precheck."""
    at = at or _now()
    if to not in STATES:
        raise ApplicationError(f"unknown state {to!r}")
    if to not in MOVES[app.state]:
        raise Refused(f"can't move from {app.state!r} to {to!r}")
    if to == "ready_to_submit" and app.precheck.status not in SUBMITTABLE:
        raise Refused(f"can't submit: the last pre-check says {app.precheck.status!r}")
    extra = {"precheck": None} if to == "documents_pending" else {}
    detail = {"from": app.state, "to": to} | ({"reason": reason[:200]} if reason else {})
    return _with(app, by, at, "state_changed", detail, state=to, paused_run=None, **extra)

def record_pause(app: Application, run: str, questions: list[str], by: Actor = "officer", at=None) -> Application:
    """The pre-check stopped to ask the officer for missing facts (the LangGraph pause): remember the run."""
    at = at or _now()
    if app.state not in CHECKABLE:
        raise Refused(f"a pre-check runs only in {sorted(CHECKABLE)}, not {app.state!r}")
    return _with(app, by, at, "precheck_paused", {"run": run, "questions": questions}, paused_run=run)

def record_precheck(app: Application, report: dict, by: Actor = "officer", at=None) -> Application:
    """Store a pre-check of the file on record and move to checked."""
    at = at or _now()
    if app.state not in CHECKABLE:
        raise Refused(f"a pre-check runs only in {sorted(CHECKABLE)}, not {app.state!r}")
    if report.get("file_id") != app.application_id:
        raise ApplicationError("the report is for another file")
    pc = Precheck(at=at, status=report["status"], policy_version=report.get("policy_version"), report=report)
    return _with(app, by, at, "precheck_recorded",
                 {"from": app.state, "status": pc.status, "policy_version": pc.policy_version},
                 state="checked", precheck=pc, paused_run=None)

# ------------------------------------------------------------------ store
class Store:
    """SQLite, one JSON document per application (decision 12 Dec: SQLite until hosting in Week 17).
    save() refuses a record whose version is not the stored one + 1 (two officers editing at once)."""
    def __init__(self, path: str = ":memory:"):
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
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
