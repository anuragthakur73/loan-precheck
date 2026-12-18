# loan-precheck

[![CI](https://github.com/anuragthakur73/loan-precheck/actions/workflows/ci.yml/badge.svg)](https://github.com/anuragthakur73/loan-precheck/actions/workflows/ci.yml)

**A pre-submission check for retail loan files at an Indian bank branch.** Before the officer sends a home-loan,
car-loan or loan-against-property (LAP) file to credit, it lists what is still pending, which policy checks fail or
need deviation approval, and what change to the loan would fix it. Every result names the bank rule, its version, the
date it came into force and the RBI paragraph behind it.

It does **not** approve loans or predict the credit decision. Demo Bank is a fictional bank and every loan file is
synthetic; no real customer data is used anywhere.

**[Try it in your browser](https://anuragthakur73.github.io/loan-precheck/demo/)** — pick an example file, change the
loan amount, income or score, and re-check it. It runs in the browser itself: no install, no key, nothing sent anywhere.

**Example reports:** [all examples](docs/reports/index.md) ([as a web page](https://anuragthakur73.github.io/loan-precheck/)) ·
[F36 options](docs/reports/F36.md) · [F39 LAP](docs/reports/F39.md) · [F17 officer's notes](docs/reports/F17.md)

![F36: Not Eligible on FOIR, the working behind each check, and three options re-checked through the same rules](docs/demo/loan-precheck-demo.gif)

**701 / 701** rule checks right on 54 hand-checked files · **0 of 59** files wrongly passed (a gate on every push) ·
**0 of 9** verdicts called wrong by 3 branch officers ([re-test notes](docs/discovery/officer-retest-2026-12-09.md))

**[Case study](docs/case-study.md)** (the problem, what changed it, results and what is still untested) · [90-second demo video](docs/demo/loan-precheck-demo.mp4) · [how it decides](#3-how-it-decides) · [how well it works](#4-how-well-it-works) · [run it](#5-run-it)

https://github.com/user-attachments/assets/870a312a-105b-460d-a617-9364de1fe629

---

## 1. Why this exists

Three branch officers were interviewed on 28 Nov 2026 ([notes](docs/discovery/branch-interviews-2026-11-28.md)).
Two of three check policy from memory. Of the 93 files they submitted the month before, credit returned 6: five were
deviations the officer already knew about, refused on the customer's profile, and one was a missing year of ITR.
All three asked, unprompted, for "a list of pending checks".

So the problem worth solving is not "will credit approve this?" but **"is this file complete and inside policy, and if
not, what exactly is missing or outside it?"** — answered the same way every time, from the policy version in force.
(Three officers is a small sample: directional, not proof.)

## 2. What the officer gets

One of four results, in the credit team's own words:

| Status | Meaning |
|---|---|
| **Query – Pending Documents** | A document or fact is missing; listed first, with the rule that needs it |
| *shown as* **Query – Officer to Confirm** | Nothing is missing, but the officer must settle a fact the notes leave open (e.g. a possible shop); same status, worded for what to do (officers' re-test, 10 Dec 2026) |
| **Not Eligible** | A check fails that cannot be deviated; says what change would fix it |
| **Eligible – Deviation Approval Required** | Fails only deviable checks, within limits, at most two; names the approver |
| **Eligible** | Every check passes and nothing is pending |

The report ([example](docs/reports/F36.md)) has four sections: **1** pending items; **2** every policy check with the
figure on the file, the working behind it, the limit, the rule version and the RBI paragraph the rule follows; **3** deviations with the approver; **4** up to three
**options** — changes to the loan amount, the tenure or an existing loan, each run through the same checks again
before it is shown. An option is never a guess.

Example — F36, a home loan with FOIR at 70.1% against a 60% cap:

| # | Option | Re-checked result |
|---|---|---|
| 1 | Close the personal loan (EMI Rs 20,000) before submission | Eligible |
| 2 | Close the car loan (EMI Rs 12,000) instead | Eligible – Deviation Approval Required (FOIR) |
| 3 | Reduce the loan to Rs 46 lakh | Eligible |

The order (what the customer keeps first, then what the bank must approve) came from the banker's review, not from
the first design.

## 3. How it decides

```mermaid
flowchart LR
  F[Loan file<br>no identity fields] --> M[Mask notes<br>1A /v1/mask]
  M --> V[Validate]
  V --> C{Anything<br>missing?}
  C -- yes --> Q[Ask the officer<br>pause, resume later] --> V
  C -- no --> R[Rules in force<br>1A /v1/rules]
  R --> K[Code checks<br>LTV, FOIR, age, score…]
  K --> J[Judgement checks<br>notes via 1A /v1/answer]
  J --> S[Status, deviations,<br>options re-checked]
  S --> O[Officer report<br>Markdown + HTML]
```

- **Rules come from Project 1A**, [`bank-policy-qa`](https://github.com/anuragthakur73/bank-policy-qa): four policy
  versions (home loan v1.0 and v1.1, car v1.0, LAP v1.0; 107 rules, 42 tied to an RBI paragraph), each with
  machine-readable limits. The checks read only those limits, so a policy change in 1A changes the result here without
  a code change. A **drift check** fails if this repo's saved copy of the rules differs from what 1A serves; 1A runs it
  on every push and daily.
- **Code decides anything a number can decide** — LTV, FOIR, age at maturity, credit score, tenure, documents —
  and the officer's own yes/no confirmations (colony, a floor's title and access, a mortgage on the land).
  Deviation limits and approvers come from the policy's deviation rule.
- **The model is used only where the policy is text and the file is free text**: does the officer's note show an
  excluded property or use (e.g. "the buyer will run her clinic from this flat")? 1A answers with citations; a clean,
  cited "No" passes, a cited "Yes" fails, and **anything uncertain goes back to the officer** as "officer to confirm".
  The model's doubt never passes a file.
- **Privacy:** the schema rejects a name, PAN, Aadhaar, phone, address or date of birth anywhere in a file. Officer's
  notes are masked by 1A before they are stored or sent to the model.
- **Workflow:** LangGraph with a SQLite checkpoint — a file paused for, say, a missing credit score resumes later
  where it stopped.

Design decisions are in [docs/adr](docs/adr/): [001](docs/adr/001-loan-file-schema.md) schema ·
[002](docs/adr/002-checks-deviations-status.md) checks and status · [003](docs/adr/003-langgraph-workflow.md) workflow ·
[004](docs/adr/004-officer-report-and-eval.md) report and eval · [005](docs/adr/005-judgement-checks.md) judgement checks ·
[006](docs/adr/006-options.md) options · [007](docs/adr/007-lap.md) LAP · [008](docs/adr/008-application-record.md) application record ·
[009](docs/adr/009-salary-slips.md) salary slips ·
[010](docs/adr/010-model-reader.md) model reader ·
[011](docs/adr/011-ocr-reader.md) OCR reader and the comparison ·
[012](docs/adr/012-mock-bureau.md) mock credit bureau ·
[013](docs/adr/013-itr.md) ITRs (Project 2).

## 4. How well it works

Two test sets, kept apart on purpose.

**Golden files** — 54 files and 59 expected results (13 car, 10 LAP; 5 files run on two policy dates), written by
hand from the policy and **reviewed one by one by a banker (54 of 54)**. They gate every push in CI.

| Metric (offline, CI) | Result | Target |
|---|---|---|
| Missed pending items (incl. "officer to confirm") | 0 of 10 | 0 |
| Wrongly passed files | 0 of 59 | 0 |
| Check accuracy | 701 / 701 | – |
| Status accuracy | 59 / 59 | – |
| Results citing the rule version | 701 / 701 | 100% |
| Options that fail when re-checked | 0 of 33 | 0 |

The gate is the two metrics that hurt a branch: a missed pending item and a wrongly passed file. Live, against the
running 1A and the model, 3 runs on 8 Dec 2026: 0 missed, 0 wrongly passed, status right on 59 of 59 in two runs and 58
of 59 in one (F48 went to the officer; see the limits).

**Banker set** — 9 files written by a banker with 14 years in retail lending, each with his expected result written
**before any run**, and never used for tuning ([results](banker/RESULTS.md), [notes](banker/README.md)):

| | Result |
|---|---|
| Status agrees | 7 of 9 |
| Missing items found | 14 of 14 |
| Passed where the banker did not | 0 |
| Stricter than the banker | 0 |

The two disagreements (B04, B08) come from policy decisions the banker made after writing those files; they are
recorded as reasons, and his expectation is left as he wrote it.

**What the banker set found that the golden set did not:**
- **A privacy leak.** "Raju has applied for a LAP…" reached the model unmasked. Officers write like that; test
  writers write "Customer Raju Sharma…". Fixed in 1A with its own rule, tests and a planted fault.
- **A wrong "no change works".** B03's report said no single change would make it eligible; a loan of Rs 45.5 lakh
  alone did. Options are now searched over the whole file and re-checked, not worked out rule by rule.
- **Two policy changes**: a failed check now outranks missing documents, and one year of ITR became a deviation for
  the self-employed (B03); age at maturity is taken on the youngest earning family member (B08).
- **The limit of its own independence.** B06 led to a change in how the model's answer is read, so B06 no longer
  tests that change. It is marked so, and the change has its own golden file (F48).

## 5. Run it

Windows PowerShell, Python 3.12. Everything below runs **offline**, from saved rules and recorded model answers.

```powershell
python -m venv .venv ; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m pytest -q                                   # ~1,100 tests, network blocked
python -m precheck golden/F36.json                    # an officer's report in the terminal (options)
python -m precheck golden/F07.json                    # no credit score: asks for it, then reports
python -m precheck golden/F13.json --report reports --no-ask   # reports\F13.md + reports\F13.html
python -m eval.run_eval                               # the golden metrics above
python -m eval.banker                                 # the banker set
```

Project 2 (started 12 Dec 2026, [ADR-008](docs/adr/008-application-record.md)): the application service, local only:

```powershell
uvicorn --factory precheck.api:create_app --host 127.0.0.1 --port 8100   # then http://127.0.0.1:8100/docs
# /applications: create, fill, move; /applications/{id}/precheck: the same workflow, pause and answers included
# /applications/{id}/documents: salary slips (synthetic only); the officer confirms each field, then fills the income
# /applications/{id}/bureau/{applicant}: a mock bureau report; the officer decides every open loan before its EMI counts
# /applications/{id}/audit: where every fact came from, readers vs officer; /applications/{id}/close: submitted, declined, withdrawn
# /governance/switches, /governance/readers: the kill switches, and how often the officer changes each reader's values
python -m precheck.retention --dry-run                # images due for deletion (30 days after closing; 90 days idle = withdrawn)
# $env:LOANPRECHECK_READER = "model" first (and --env-file <.env with ANTHROPIC_API_KEY>) has Claude read each slip: the image is sent out
# ?kind=itr uploads a self-employed applicant's return; $env:LOANPRECHECK_ITR_READER = "model" has Claude read it
python -m eval.itr                                    # the ITR reader's accuracy, once recorded live
# $env:LOANPRECHECK_READER = "ocr" reads it on this PC instead (needs Tesseract); "model,ocr" does both
python -m eval.slips                                  # both readers' accuracy, from the recordings (slips/RESULTS.md)
```

With 1A running (`uvicorn app.api:app` in `bank-policy-qa`), the same checks run live:

```powershell
python -m scripts.snapshot_rules --check              # drift: saved rules == live 1A?
python -m scripts.live_golden                         # every golden file on live rules + live masking
python -m eval.run_eval --api http://127.0.0.1:8000 --record --repeat 3   # live judgement, 3 runs, re-record
python -m eval.banker --api http://127.0.0.1:8000 --record --repeat 3
```

The browser demo, built and served locally (needs Node 22; downloads Pyodide and 5 pinned wheels once):

```powershell
npm ci --prefix web ; python -m scripts.fetch_demo_deps
python -m scripts.build_demo --pyodide web/node_modules/pyodide --wheels build/wheels
python -m http.server -d build/demo 8000              # then open http://127.0.0.1:8000
node tests/pyodide/run.mjs build/demo . build/pyodide.json ; python -m tests.pyodide.compare build/pyodide.json
```

Also: `python -m precheck --resume <thread> --answer "applicants[0].credit_score=690"` resumes a paused file;
`python -m scripts.build_reports` rewrites the example reports; `python -m golden.build` rebuilds the golden files
after a change to `golden/build.py` ([list of golden files and how to review one](golden/README.md)).

## 6. Limits — read before relying on it

- **Synthetic and fictional.** Demo Bank's policies were written for this project, with references to RBI directions;
  "approved" means approved within this project by the banker who reviews it (10 Dec 2026), not by any real bank.
  No real loan file has been through the tool.
- **The golden expectations are a reading of the policy written for this project**, checked by one banker. The banker
  set has 9 files; for 5 of them the situation was suggested to the banker and he gave the verdict.
- **The model's reading of notes varies.** In 3 live runs (8 Dec 2026), the model gave the same verdict every time
  on 11 of 16 questions about officer's notes. The "let the flat first, move in later" cases (golden F48, banker B06)
  went to the officer once in 3: both of their questions came back uncertain in the same run. For B05, the purpose
  question was uncertain once, but the file was Not Eligible every time (a commercial use the model found in every
  run). Going to the officer is the safe direction — nothing was wrongly passed — but an officer would see "officer to
  confirm" on such a file some of the time. Every live answer is kept in the recordings; offline runs replay the
  majority answer, so they are steadier than live use.
- **Masking has known blind spots:** a name in lowercase, or a name with no verb after it.
- **One property per LAP file.** Options mention a co-applicant but compute no figures for one; credit-card
  outstanding is not used as a lever.
- **The browser demo is not the live system.** It runs the same checks and rules, but calls no model: officer's notes
  in the examples replay answers recorded from the live model on 8 Dec 2026, and edited notes are not read (they go
  to the officer to confirm). Only the main applicant's figures and the notes can be changed. A change of figures
  replays the recorded answer because the question to the model carries the notes, purpose and property type, not
  the figures.
- **Hosting: ready, not live yet.** The service can be deployed to Fly.io (Singapore) with an API key per named user and
  rate limits; 1A stays private, with no login of its own ([deploy guide](docs/deploy.md), ADR-017). Until it is live,
  both projects run on one PC and the demo is static files on GitHub Pages.
- **Links to RBI pages.** Reports link to the RBI paragraph each rule follows. RBI's website terms (checked
  11 Dec 2026) ask for written notice before linking to its home page and for prior permission before linking to
  other pages; no permission has been sought. Decision (10 Dec 2026): keep the links on the public pages and record
  the risk here.

## 7. What is where

| Path | What |
|---|---|
| `precheck/schema.py` | Loan-file schema (Pydantic); identity fields rejected |
| `precheck/graph.py`, `flow.py` | LangGraph workflow: validate → completeness → ask the officer → rules → checks → judgement → report; its steps as plain functions, shared with the browser demo |
| `precheck/engine.py`, `options.py` | Code checks for the three products, deviations, status; options re-checked through the engine |
| `precheck/judge.py`, `onea.py` | Judgement checks via 1A `/v1/answer`; the 1A client (fails closed) |
| `precheck/rules.py`, `rules_snapshot/` | Rules by product and date: saved from 1A, or live |
| `precheck/report.py`, `docs/reports/` | The officer's report (Markdown + HTML); example reports, rebuilt and checked in CI |
| `precheck/application.py`, `documents.py`, `api.py` | Project 2: the application record, salary slips with the officer-confirm step, the API |
| `precheck/readers.py`, `slip_ocr.py`, `slip_text.py`, `killswitch.py` | Project 2: the model reader, the OCR reader, print to value, kill switches |
| `precheck/governance.py`, `governance/` | Project 2: the [component inventory](docs/governance/inventory.md), checked against the code; a kill switch per model, `GET /governance/switches`; [each control mapped to RBI's guidance](docs/governance.md) |
| `precheck/audit.py`, `retention.py` | Project 2: the audit view; deleting document images under the retention rules ([ADR-016](docs/adr/016-audit-and-retention.md)) |
| `precheck/bureau.py`, `mock_bureau.json` | Project 2: the mock credit bureau, 10 invented reports, the officer's decision on each loan |
| `itr/` | 15 synthetic income tax return documents with known values, built by `itr/build.py` |
| `slips/` | 30 synthetic salary slips with known values, 18 held-out ones, and [both readers compared](slips/RESULTS.md) |
| `golden/` | 54 golden files built from `golden/build.py`; [list and review guide](golden/README.md) |
| `banker/` | The banker set: files, expected results, live answers, results |
| `eval/` | Golden eval (CI gate), banker scoring, recorded model answers |
| `scripts/` | Rule snapshots and drift check, live golden run, report builder, demo builder |
| `web/`, `tests/pyodide/` | [Browser demo](https://anuragthakur73.github.io/loan-precheck/demo/) (Pyodide, pinned in `web/pins.json`); its CI check: every golden run in the browser build = CPython |
| `docs/` | [case study](docs/case-study.md), [ADRs](docs/adr/), [discovery notes](docs/discovery/branch-interviews-2026-11-28.md), example reports |
