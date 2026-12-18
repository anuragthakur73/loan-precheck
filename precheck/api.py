# The application service (Project 2, Week 14 S3; ADR-008). FastAPI over precheck/application.py.
#
# run:  uvicorn --factory precheck.api:create_app --port 8100      (applications in logs/applications.sqlite)
#
#   POST /applications                      {product, as_on?}                  -> 201, the new draft
#   GET  /applications?state=...            a short line per application
#   GET  /applications/{id}                 the whole record, events included
#   PUT  /applications/{id}/file            {version, loan_file}               -> the record; facts recorded as typed
#   POST /applications/{id}/state           {version, to, reason?}             -> the record
#   POST /applications/{id}/precheck        {version}                          -> report, or the officer's questions
#   POST /applications/{id}/precheck/answers {version, run, answers}           -> report, or more questions
#   POST   /applications/{id}/documents?version=&applicant=&kind=   the image as the body (PNG or JPEG) -> the record;
#          kind salary_slip (default) or itr (Week 15 S5: a self-employed applicant's return)
#   GET    /applications/{id}/documents/{doc}/image           the image, for the officer to read against
#   POST   /applications/{id}/documents/{doc}/confirm {version, fields}  -> the record; the officer's five values
#   POST   /applications/{id}/documents/{doc}/count {version, reason}    -> the record; count a month well above the rest
#   DELETE /applications/{id}/documents/{doc}?version=        -> the record; facts it had filled leave the file too
#   GET    /applications/{id}/income/{applicant}              what the confirmed slips would fill, and what stops them
#   POST   /applications/{id}/income/{applicant}/fill {version} -> the record; facts sourced to the slips
#   POST   /applications/{id}/bureau/{applicant} {version, case?}  -> the record; pulls a report from the MOCK bureau (S4)
#   GET    /applications/{id}/bureau/{applicant}              the report, the open loans to decide, what to look at
#   POST   /applications/{id}/bureau/{applicant}/confirm {version, decisions, also?} -> the record; facts sourced to the bureau
#   DELETE /applications/{id}/bureau/{applicant}?version=     -> the record; facts it had filled leave the file too
#
# Errors: 404 no such application; 409 the state or version doesn't allow it (Refused: reload, or move the
# application first); 422 the data is invalid (malformed file, identity field). A refused change changes nothing.
# Every write names the version it was read at, so two officers editing at once can't overwrite each other.
# Auth (Week 17, ADR-017): one API key per named user (precheck/auth.py); every change is recorded as by that user.
# Without users (local runs, tests) auth is off and changes are by "officer": bind it to 127.0.0.1 only. GET /health is
# open (the host's check); GET /me says who you are. LOANPRECHECK_RETENTION_DAILY=1 runs the retention job (ADR-016) at
# start and every 24 hours inside the service.
#
# Pre-check (S4): the LangGraph workflow of 1B, unchanged (precheck/graph.py). A missing fact pauses it; the run is
# kept in logs/precheck_runs.sqlite and the application remembers it (paused_run) until the officer answers (a value,
# or null = not available yet). Answered facts are written into the loan file as typed by the officer; the report is
# stored and the application moves to checked. Notes are masked by 1A first (LOANPRECHECK_1A=http://127.0.0.1:8000);
# without 1A a file with notes is refused with 503 and nothing is processed (fail closed, as the CLI).
#
# Documents (Week 15 S1, ADR-009): images are kept in logs/documents/, outside the record, and deleted when discarded.
# A document works with no reader at all: the officer types the five fields from the image. Synthetic slips only.
# LOANPRECHECK_READER=model (S2, ADR-010) has Claude read each slip on upload - THE IMAGE LEAVES THIS PC. =ocr (S3, ADR-011)
# reads it here with Tesseract; =model,ocr does both. LOANPRECHECK_ITR_READER=model reads ITRs (S5, ADR-013; no OCR for ITRs).
# Off by default.
import asyncio, contextlib, copy, datetime, hashlib, json, logging, os, pathlib, sqlite3
from typing import Any, Literal
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from precheck import application as A, audit, auth, bureau as B, documents as D, governance, graph as G, killswitch, readers as R
from precheck.flow import Rejected, _set
from precheck.onea import HttpOneA, MaskUnavailable
from precheck.rules import SnapshotRules
from precheck.schema import Product

LOGS = pathlib.Path(__file__).resolve().parent.parent / "logs"
DB, RUNS, IMAGES = LOGS / "applications.sqlite", LOGS / "precheck_runs.sqlite", LOGS / "documents"
MAX_IMAGE = 5 * 1024 * 1024
MAGIC = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}      # decided by content, not by what the caller says

class Images:
    """Document images, one file each; in memory when no folder is given (tests)."""
    def __init__(self, folder: pathlib.Path | None = None):
        self.folder, self._mem = folder, {}

    def _path(self, aid: str, sha: str) -> pathlib.Path:
        return self.folder / aid / sha                 # both are checked patterns, never caller text

    def put(self, aid: str, sha: str, data: bytes):
        if self.folder is None:
            self._mem[aid, sha] = data
        else:
            self._path(aid, sha).parent.mkdir(parents=True, exist_ok=True)
            self._path(aid, sha).write_bytes(data)

    def get(self, aid: str, sha: str) -> bytes | None:
        if self.folder is None:
            return self._mem.get((aid, sha))
        p = self._path(aid, sha)
        return p.read_bytes() if p.exists() else None

    def drop(self, aid: str, sha: str):
        if self.folder is None:
            self._mem.pop((aid, sha), None)
        else:
            self._path(aid, sha).unlink(missing_ok=True)

class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")

class NewApplication(_In):
    product: Product
    as_on: datetime.date | None = Field(None, description="Date the file is checked on; default today")

class FileUpdate(_In):
    version: int = Field(ge=1)
    loan_file: dict

class StateChange(_In):
    version: int = Field(ge=1)
    to: A.State
    reason: str | None = Field(None, max_length=200, description="Why it goes back; no names or identifiers")

class Close(_In):
    version: int = Field(ge=1)
    outcome: A.Outcome
    reason: str | None = Field(None, max_length=200, description="Needed for declined or withdrawn; no names or identifiers")

class PrecheckRun(_In):
    version: int = Field(ge=1)

class Answers(_In):
    version: int = Field(ge=1)
    run: str = Field(max_length=40)
    answers: dict[str, Any] = Field(description="question id -> value, or null if not available yet")

class Confirm(_In):
    version: int = Field(ge=1)
    fields: dict = Field(description="The five fields of a salary slip or a return, as the document's kind needs")

class Count(_In):
    version: int = Field(ge=1)
    reason: str | None = Field(description="Why this month is regular pay; null leaves it out again. No names")

class Pull(_In):
    version: int = Field(ge=1)
    case: str | None = Field(None, max_length=40, description="A case in precheck/mock_bureau.json; else one picked by id")

class Decide(_In):
    version: int = Field(ge=1)
    decisions: list[B.Decision] = Field(max_length=40, description="One for every open loan on the report")
    also: list[B.ExistingLoan] = Field([], max_length=10, description="Loans the report doesn't show")

class PrecheckOut(BaseModel):
    application: A.Application
    report: dict | None = None                         # when the pre-check finished
    questions: list[dict] | None = None                # when it is waiting for the officer
    run: str | None = None
    error: str | None = None                           # the last answers would have made an invalid file

class Line(BaseModel):
    application_id: str
    product: str
    state: str
    version: int
    updated_at: datetime.datetime
    last_status: str | None

def _plain(x):
    return json.loads(json.dumps(x, default=str))      # dates -> ISO strings, as the CLI's --json prints them

LOG = logging.getLogger("precheck")

async def _retention_daily(store, images, every: float = 86400):
    """ADR-016's job, inside the service (one always-on machine, Week 17): at start, then every 24 hours."""
    from precheck import retention
    while True:
        try:
            done = await asyncio.to_thread(retention.run, store, images, datetime.date.today())
            LOG.warning("retention: %d application(s) done on %s", len(done), datetime.date.today())
        except Exception:                              # a failed run is logged and tried again tomorrow, never fatal
            LOG.exception("retention run failed")
        await asyncio.sleep(every)

def create_app(store: A.Store | None = None, rules=None, onea=None, checkpointer=None,
               images: Images | None = None, readers: dict | None = None, bureau=None,
               itr_readers: dict | None = None, users: dict | None = None) -> FastAPI:
    gate = auth.Gate(auth.load_users() if users is None else users)     # refuses to start if required and none are set
    if store is None:
        LOGS.mkdir(exist_ok=True)
        images = images or Images(pathlib.Path(os.environ.get("LOANPRECHECK_IMAGES", str(IMAGES))))
        store = A.Store(os.environ.get("LOANPRECHECK_DB", str(DB)))
        if checkpointer is None:
            from langgraph.checkpoint.sqlite import SqliteSaver
            conn = sqlite3.connect(os.environ.get("LOANPRECHECK_RUNS", str(RUNS)), check_same_thread=False)
            checkpointer = SqliteSaver(conn)
    if checkpointer is None:
        from langgraph.checkpoint.memory import InMemorySaver
        checkpointer = InMemorySaver()
    if os.environ.get("LOANPRECHECK_AUTH") == "required" and os.environ.get("LOANPRECHECK_1A") \
            and not os.environ.get("LOANPRECHECK_1A_TOKEN"):        # hosted: 1A refuses calls without it (ADR-017)
        raise auth.ConfigError("LOANPRECHECK_1A is set but LOANPRECHECK_1A_TOKEN is not; refusing to start")
    if onea is None and os.environ.get("LOANPRECHECK_1A"):
        onea = HttpOneA(os.environ["LOANPRECHECK_1A"])
    images = images or Images()
    readers = R.from_env() if readers is None else readers
    itr_readers = R.itr_from_env() if itr_readers is None else itr_readers
    bureau = bureau or B.MockBureau()
    rules = rules or SnapshotRules()
    graph = G.build(rules, checkpointer, onea)
    @contextlib.asynccontextmanager
    async def lifespan(_):
        task = asyncio.create_task(_retention_daily(store, images)) if os.environ.get("LOANPRECHECK_RETENTION_DAILY") == "1" \
            else None
        yield
        if task:
            task.cancel()

    api = FastAPI(title="loan-precheck applications", version="0.3 (Project 2, Week 17)", lifespan=lifespan,
                  dependencies=[Depends(gate)],
                  description="Demo Bank (fictional), synthetic files only. Never predicts the credit decision.")
    api.state.gate = gate

    @api.get("/health")
    def health():
        """For the host's health check: open, says nothing about any application."""
        return {"ok": True, "auth": "on" if gate.on else "off"}

    @api.get("/me")
    def me(request: Request):
        return {"user": auth.by(), "role": getattr(request.state, "role", None), "auth": "on" if gate.on else "off"}
    api.state.store, api.state.images = store, images

    def _get(aid: str) -> A.Application:
        app = store.get(aid)
        if app is None:
            raise HTTPException(404, f"no application {aid}")
        return app

    def _save(change, current: A.Application, version: int) -> A.Application:
        return _allowed(lambda: store.save(change(), current.version), current, version)

    def _allowed(change, current: A.Application, version: int) -> A.Application:
        if version != current.version:
            raise HTTPException(409, f"{current.application_id} is at version {current.version}, not {version}; "
                                     "reload and retry")
        try:
            return change()
        except A.Refused as e:
            raise HTTPException(409, str(e)) from None
        except A.ApplicationError as e:
            raise HTTPException(422, str(e)) from None

    @api.post("/applications", status_code=201, response_model=A.Application)
    def create(body: NewApplication):
        try:
            return store.save(A.create(body.product, body.as_on, by=auth.by()), 0)
        except A.ApplicationError as e:
            raise HTTPException(422, str(e)) from None

    @api.get("/applications", response_model=list[Line])
    def list_(state: A.State | None = Query(None)):
        return [Line(application_id=a.application_id, product=a.product, state=a.state, version=a.version,
                     updated_at=a.events[-1].at, last_status=a.precheck.status if a.precheck else None)
                for a in store.list(state)]

    @api.get("/applications/{aid}", response_model=A.Application)
    def read(aid: str):
        return _get(aid)

    @api.put("/applications/{aid}/file", response_model=A.Application)
    def update_file(aid: str, body: FileUpdate):
        cur = _get(aid)
        return _save(lambda: A.update_file(cur, body.loan_file, by=auth.by()), cur, body.version)

    @api.post("/applications/{aid}/state", response_model=A.Application)
    def change_state(aid: str, body: StateChange):
        cur = _get(aid)
        return _save(lambda: A.move(cur, body.to, reason=body.reason, by=auth.by()), cur, body.version)

    @api.post("/applications/{aid}/close", response_model=A.Application)
    def close(aid: str, body: Close):
        """Submitted, declined (the officer did not submit it; never a credit decision) or withdrawn. Starts the retention
        clock: the document images are deleted 30 days later (Week 16 S3, ADR-016)."""
        cur = _get(aid)
        return _save(lambda: A.close(cur, body.outcome, body.reason, by=auth.by()), cur, body.version)

    @api.get("/applications/{aid}/audit")
    def audit_view(aid: str):
        """Where every fact came from, readers vs officer, switches, pre-check, retention, events (Week 16 S3)."""
        return audit.view(_get(aid))

    # -------------------------------------------------------------- documents (Week 15 S1)
    def _document(cur: A.Application, doc: str) -> D.Document:
        found = next((d for d in cur.documents if d.id == doc), None)
        if found is None:
            raise HTTPException(404, f"no document {doc} on {cur.application_id}")
        return found

    def _applicant(cur: A.Application, i: int):
        if not 0 <= i < len(cur.loan_file["applicants"]):
            raise HTTPException(404, f"no applicant {i} on {cur.application_id}")

    @api.post("/applications/{aid}/documents", status_code=201, response_model=A.Application)
    async def add_document(aid: str, request: Request, version: int = Query(ge=1), applicant: int = Query(0, ge=0),
                           kind: Literal["salary_slip", "itr"] = Query("salary_slip")):
        cur = _get(aid)
        _applicant(cur, applicant)
        data = b""
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_IMAGE:
                raise HTTPException(413, f"the image is over {MAX_IMAGE // 1024 // 1024} MB")
        kind_of_image = next((k for m, k in MAGIC.items() if data.startswith(m)), None)
        if kind_of_image is None:
            raise HTTPException(415, "send a PNG or JPEG image")
        sha = hashlib.sha256(data).hexdigest()
        media, use = kind_of_image, (readers if kind == "salary_slip" else itr_readers)
        add = lambda readings=None: A.add_document(cur, applicant, sha, media, len(data), readings, kind=kind, by=auth.by())
        if use:                                        # refuse first: an upload that can't be kept is never sent to a model
            _allowed(add, cur, version)
        readings = {name: await run_in_threadpool(r.read, data, media) for name, r in use.items()}
        new = _save(lambda: add(readings), cur, version)
        images.put(aid, sha, data)                     # after the save: a refused upload leaves no image behind
        return new

    @api.get("/applications/{aid}/documents/{doc}/image")
    def image(aid: str, doc: str):
        d = _document(_get(aid), doc)
        if d.image_deleted_at:                         # retention (ADR-016): gone on purpose, not lost
            raise HTTPException(410, f"the image of {doc} was deleted on {d.image_deleted_at.date()} under the retention "
                                     "rule; its figures and SHA-256 are on record")
        data = images.get(aid, d.sha256)
        if data is None:
            raise HTTPException(404, f"the image of {doc} is no longer stored")
        return Response(data, media_type=d.media_type, headers={"X-Content-Type-Options": "nosniff",
                                                                "Cache-Control": "no-store"})

    @api.post("/applications/{aid}/documents/{doc}/confirm", response_model=A.Application)
    def confirm(aid: str, doc: str, body: Confirm):
        cur = _get(aid)
        _document(cur, doc)
        return _save(lambda: A.confirm_document(cur, doc, body.fields, by=auth.by()), cur, body.version)

    @api.post("/applications/{aid}/documents/{doc}/count", response_model=A.Application)
    def count(aid: str, doc: str, body: Count):
        cur = _get(aid)
        _document(cur, doc)
        return _save(lambda: A.count_month(cur, doc, body.reason, by=auth.by()), cur, body.version)

    @api.delete("/applications/{aid}/documents/{doc}", response_model=A.Application)
    def discard(aid: str, doc: str, version: int = Query(ge=1)):
        cur = _get(aid)
        d = _document(cur, doc)
        new = _save(lambda: A.discard_document(cur, doc, by=auth.by()), cur, version)
        images.drop(aid, d.sha256)
        return new

    @api.get("/applications/{aid}/income/{applicant}", response_model=D.Summary)
    def income(aid: str, applicant: int):
        cur = _get(aid)
        _applicant(cur, applicant)
        return A.income(cur, applicant)

    @api.post("/applications/{aid}/income/{applicant}/fill", response_model=A.Application)
    def fill(aid: str, applicant: int, body: PrecheckRun):
        cur = _get(aid)
        _applicant(cur, applicant)
        return _save(lambda: A.fill_income(cur, applicant, by=auth.by()), cur, body.version)

    # -------------------------------------------------------------- credit bureau, mock (Week 15 S4)
    def _reported(cur: A.Application, i: int):
        _applicant(cur, i)
        if str(i) not in (cur.bureau or {}):
            raise HTTPException(404, f"no bureau report for applicant {i} on {cur.application_id}")

    @api.post("/applications/{aid}/bureau/{applicant}", status_code=201, response_model=A.Application)
    def pull(aid: str, applicant: int, body: Pull):
        cur = _get(aid)
        _applicant(cur, applicant)
        def go():
            on = datetime.date.fromisoformat(cur.loan_file["as_on"])       # the mock's reports are dated as the file
            return A.add_bureau(cur, applicant, bureau.pull(aid, applicant, on, body.case), by=auth.by())
        try:
            return _save(go, cur, body.version)
        except B.Unavailable as e:                     # switched off: the refusal is an event (ADR-015), then 503
            _save(lambda: A.record_switched_off(cur, "bureau", f"bureau pull for applicant {applicant}", by=auth.by()), cur, body.version)
            raise HTTPException(503, f"{e} (recorded; reload: the application is now at version {body.version + 1})") from None
        except KeyError as e:
            raise HTTPException(422, f"the mock bureau has no case {e}; it has: {', '.join(sorted(bureau.cases))}") from None

    @api.get("/applications/{aid}/bureau/{applicant}", response_model=B.Summary)
    def bureau_report(aid: str, applicant: int):
        cur = _get(aid)
        _reported(cur, applicant)
        return A.bureau_summary(cur, applicant)

    @api.post("/applications/{aid}/bureau/{applicant}/confirm", response_model=A.Application)
    def decide(aid: str, applicant: int, body: Decide):
        cur = _get(aid)
        _reported(cur, applicant)
        return _save(lambda: A.confirm_bureau(cur, applicant, [d.model_dump() for d in body.decisions],
                                              [x.model_dump() for x in body.also], by=auth.by()), cur, body.version)

    @api.delete("/applications/{aid}/bureau/{applicant}", response_model=A.Application)
    def drop_report(aid: str, applicant: int, version: int = Query(ge=1)):
        cur = _get(aid)
        _reported(cur, applicant)
        return _save(lambda: A.discard_bureau(cur, applicant, by=auth.by()), cur, version)

    def _finish(cur: A.Application, run: str, out: dict) -> PrecheckOut:
        """The graph stopped: either it asks the officer again, or the report is ready."""
        q = G.paused(graph, run)
        if q:
            new = store.save(A.record_pause(cur, run, [x["id"] for x in q["questions"]], by=auth.by()), cur.version)
            return PrecheckOut(application=new, questions=q["questions"], run=run, error=q.get("error"))
        nxt = cur
        given = [a for a in out.get("answers", []) if a["value"] is not None]
        if given:                                      # the officer's answers become facts on record, typed
            lf = copy.deepcopy(cur.loan_file)
            for a in given:
                _set(lf, a["id"], a["value"])
            nxt = A.update_file(nxt, lf, by=auth.by())
        report = _plain(out["report"])
        off = (["masking"] if out.get("notes_withheld") else []) + \
              (["judgement_checks"] if any(j.get("not_read") == "switched off" for j in out.get("judgements") or []) else [])
        new = store.save(A.record_precheck(nxt, report, switched_off=off, by=auth.by()), cur.version)
        return PrecheckOut(application=new, report=report)

    def _guard(fn):
        try:
            return fn()
        except A.Refused as e:
            raise HTTPException(409, str(e)) from None
        except (A.ApplicationError, Rejected) as e:
            raise HTTPException(422, str(e)) from None
        except MaskUnavailable as e:
            raise HTTPException(503, str(e)) from None

    def _at(cur: A.Application, version: int):
        if version != cur.version:
            raise HTTPException(409, f"{cur.application_id} is at version {cur.version}, not {version}; "
                                     "reload and retry")
        if cur.state not in A.CHECKABLE:
            raise HTTPException(409, f"a pre-check runs only in {sorted(A.CHECKABLE)}, not {cur.state!r}")
        if wrong := A.bureau_open(cur):
            raise HTTPException(409, "; ".join(wrong))

    @api.post("/applications/{aid}/precheck", response_model=PrecheckOut)
    def precheck(aid: str, body: PrecheckRun):
        cur = _get(aid)
        _at(cur, body.version)
        def go():
            state = G.intake(cur.loan_file, onea)      # masks the notes before anything is kept
            run = G.new_thread(aid)
            return _finish(cur, run, G.start(graph, state, run))
        return _guard(go)

    @api.post("/applications/{aid}/precheck/answers", response_model=PrecheckOut)
    def answer(aid: str, body: Answers):
        cur = _get(aid)
        _at(cur, body.version)
        if cur.paused_run is None or body.run != cur.paused_run or not G.paused(graph, body.run):
            raise HTTPException(409, f"no pre-check of {aid} is waiting for run {body.run!r}; start one")
        return _guard(lambda: _finish(cur, body.run, G.resume(graph, body.run, body.answers)))

    @api.get("/governance/readers")
    def reader_counts():
        """Each reader across every application: fields proposed, kept or changed by the officer (MRM para 57)."""
        return {"readers": audit.reader_counts(store.list()), "note": audit.AUTOMATION_BIAS}

    @api.get("/governance/switches")
    def switches():
        """Every inventoried component with a kill switch, and whether it is off now (Week 16 S2, ADR-015)."""
        inv = governance.load()
        return {"all_off": killswitch.global_off(),
                "components": [{"id": c["id"], "name": c["name"], "switch": f"KILL_SWITCH_{c['switch'].upper()}",
                                "own_switch_on": killswitch.own_off(c["switch"]), "off": killswitch.off(c["switch"]),
                                "fallback": c["fallback"]}
                               for c in inv["components"] if c["switch"]]}

    return api
