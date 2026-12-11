# ADR-008: The application record (Project 2 starts)

Date: 12 Dec 2026 · Status: accepted for Week 14 S2; the API (S3) and `/precheck` (S4) will add to it · Builds on
ADR-001 (schema), ADR-003 (workflow). 1B as it stood is tagged `v1b-1.0` (7078414).

## Context
Project 2 grows the pre-check into a loan origination flow (design v0.3, project notes). It needs a case that moves a
loan file from intake to "ready to submit", records where each fact came from and keeps an event log, without changing
1B's `LoanFile`, so the golden files and the banker set keep testing the engine as they do today. Project 2 started on
12 Dec as a portfolio build, before the officer and buyer tests (A1, A2): they now decide only whether to pursue a pilot.

## Decision
1. **`precheck/application.py`**: an `Application` that wraps a `LoanFile` (JSON mode, validated on every change) with
   `state`, `facts_source`, `documents` and `bureau` (empty until Week 15), the last `precheck`, `events` and `version`.
2. **States**: `draft → documents_pending → ready_for_precheck → checked → ready_to_submit`, and back to
   `documents_pending` from `ready_for_precheck` or `checked`. `checked` is reached only by recording a pre-check.
   `ready_to_submit` only from `checked` and only when the last status is Eligible or Eligible – Deviation Approval
   Required. "Ready to submit" means complete and inside policy; **it never predicts the credit decision**.
3. **The file is frozen once checked.** To change it, the officer sends it back to `documents_pending`, which clears
   the last pre-check, so a stored report always describes the file on record.
4. **`facts_source`**: every leaf that changes is recorded as `typed`, `bureau` or `document:<id>`, with who and when;
   a removed fact loses its source. Week 15's readers write `document:<id>` only after the officer confirms the field.
5. **Every change is an event**; a refused change raises `ApplicationError` and changes nothing.
6. **No identity fields** anywhere in the record: `LoanFile`'s DPDP guard is applied to the whole application too.
   The actor is "officer" until authentication arrives with hosting (Week 17); never a person's name.
7. **Storage: SQLite**, one JSON document per application, with a version number: a save from a stale copy is refused
   (two officers editing at once). Postgres only if hosting needs it (Week 17). Decision: Anurag, 12 Dec.

## Consequences
- The engine, the workflow, the CLI and the browser demo are untouched; the live demo and A1 sessions are unaffected.
- `tests/test_application.py`: every state pair (25) against a table written in the test, not read from the code; the
  submit rule both ways; identity fields refused inside and outside the loan file; every golden file fits an
  application unchanged; the store's round trip, restart, stale write and duplicate. Planted faults (Not Eligible made
  submittable, the old report kept after sending back, an extra or a missing move, edits after checking, the identity
  guard off, the stale-write check off) each fail a test.
- Re-checking a checked file: decided in S4 (below), by sending it back first.

## Addendum, Week 14 S3 (12 Dec): the `/applications` API
- **`precheck/api.py`** (FastAPI, same pins as 1A): `POST /applications`, `GET /applications[?state=]`,
  `GET /applications/{id}`, `PUT /applications/{id}/file`, `POST /applications/{id}/state`. Run with
  `uvicorn --factory precheck.api:create_app --host 127.0.0.1 --port 8100`; applications in `logs/applications.sqlite`
  (or `LOANPRECHECK_DB`).
- **Every write names the version it was read at**; a different version is 409. **409** = the state or version doesn't
  allow it (`Refused`); **422** = the data is invalid (malformed file, identity field, unknown state); **404** = no such
  application. A refused change changes nothing (tested for each kind).
- No authentication until hosting; bind to 127.0.0.1. Every change is recorded as by "officer".
- `tests/test_api.py`: each route; each refusal; planted faults (refusals reported as 422, the state filter ignored,
  the version check off, an unknown id answered) each fail a test.

## Addendum, Week 14 S4 (12 Dec): `/precheck`
- **`POST /applications/{id}/precheck`** runs 1B's LangGraph workflow (`precheck/graph.py`) unchanged on the file on
  record. A missing fact pauses it: the answer lists the questions and a run id, the run is kept in
  `logs/precheck_runs.sqlite` (survives a restart), and the application remembers it (`paused_run`, event
  `precheck_paused`). **`POST …/precheck/answers`** resumes it; an invalid answer is asked again and not stored.
- When the report is ready, the officer's answers are written into the loan file as **typed** facts, the report is
  stored, and the application moves to `checked`. "Not yet" answers change no fact.
- **Any other change cancels a paused run** (editing the file, changing state), so answers always go to a run of the
  file on record. A pre-check runs only from `ready_for_precheck`; to re-check a checked file (for example on a later
  date), the officer sends it back first, so each stored report matches one version of the file.
- Notes are masked by 1A first (`LOANPRECHECK_1A`); without 1A, a file with notes is refused with **503** and nothing
  is processed, as the CLI refuses.
- `tests/test_api_precheck.py`: **on all 59 golden runs the endpoint's report equals the workflow's** (the CLI's
  `--json --no-ask`, same 1A stand-in) and the golden status; pause, answer, typed fact; re-ask on an invalid answer;
  cancel on edit; 409s; 503. Planted faults (answers not written to the file, a report field changed, the pause not
  cancelled by an edit, re-check from checked allowed, any run id accepted) each fail a test. Smoke test with uvicorn:
  F07 paused, server restarted, answered 760 → Eligible, checked.
