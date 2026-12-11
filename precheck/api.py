# The application service (Project 2, Week 14 S3; ADR-008). FastAPI over precheck/application.py.
#
# run:  uvicorn --factory precheck.api:create_app --port 8100      (applications in logs/applications.sqlite)
#
#   POST /applications                      {product, as_on?}                  -> 201, the new draft
#   GET  /applications?state=...            a short line per application
#   GET  /applications/{id}                 the whole record, events included
#   PUT  /applications/{id}/file            {version, loan_file}               -> the record; facts recorded as typed
#   POST /applications/{id}/state           {version, to, reason?}             -> the record
#
# Errors: 404 no such application; 409 the state or version doesn't allow it (Refused: reload, or move the
# application first); 422 the data is invalid (malformed file, identity field). A refused change changes nothing.
# Every write names the version it was read at, so two officers editing at once can't overwrite each other.
# No authentication until hosting (decision 28 Nov / 12 Dec): every change is recorded as by "officer". Bind it to
# 127.0.0.1 only. The pre-check endpoint is S4.
import datetime, os, pathlib
from typing import Literal
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from precheck import application as A
from precheck.schema import Product

DB = pathlib.Path(__file__).resolve().parent.parent / "logs" / "applications.sqlite"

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

class Line(BaseModel):
    application_id: str
    product: str
    state: str
    version: int
    updated_at: datetime.datetime
    last_status: str | None

def create_app(store: A.Store | None = None) -> FastAPI:
    if store is None:
        DB.parent.mkdir(exist_ok=True)
        store = A.Store(os.environ.get("LOANPRECHECK_DB", str(DB)))
    api = FastAPI(title="loan-precheck applications", version="0.1 (Project 2, Week 14)",
                  description="Demo Bank (fictional), synthetic files only. Never predicts the credit decision.")
    api.state.store = store

    def _get(aid: str) -> A.Application:
        app = store.get(aid)
        if app is None:
            raise HTTPException(404, f"no application {aid}")
        return app

    def _save(change, current: A.Application, version: int) -> A.Application:
        if version != current.version:
            raise HTTPException(409, f"{current.application_id} is at version {current.version}, not {version}; "
                                     "reload and retry")
        try:
            return store.save(change(), current.version)
        except A.Refused as e:
            raise HTTPException(409, str(e)) from None
        except A.ApplicationError as e:
            raise HTTPException(422, str(e)) from None

    @api.post("/applications", status_code=201, response_model=A.Application)
    def create(body: NewApplication):
        try:
            return store.save(A.create(body.product, body.as_on), 0)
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
        return _save(lambda: A.update_file(cur, body.loan_file), cur, body.version)

    @api.post("/applications/{aid}/state", response_model=A.Application)
    def change_state(aid: str, body: StateChange):
        cur = _get(aid)
        return _save(lambda: A.move(cur, body.to, reason=body.reason), cur, body.version)

    return api
