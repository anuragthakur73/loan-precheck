# loan-precheck

[![CI](https://github.com/anuragthakur73/loan-precheck/actions/workflows/ci.yml/badge.svg)](https://github.com/anuragthakur73/loan-precheck/actions/workflows/ci.yml)

**Before a branch officer submits a home-loan, car-loan or loan-against-property file, list what is still pending and which policy checks
fail or need deviation approval, each with the bank rule, its version and the RBI clause behind it.**

Status: Week 8 — the checks (Week 7, all 19 golden results pass offline) now run as a **LangGraph workflow**: a
missing fact pauses the file and asks the officer, and a paused file resumes later from a SQLite checkpoint. Live rules
from 1A give the same 19/19, and a drift check fails if the saved rules differ from 1A. Each check writes an **officer
report** (Markdown + HTML: [example](docs/reports/F12.md)), and an eval scores every golden file in CI. Officer's notes
are read against the two text-only rules (DB-HL-001 purpose, DB-HL-002 excluded property or use) by 1A's `/v1/answer`:
a clean, cited answer decides; anything else goes back to the officer ("officer to confirm").

Week 9: a Not Eligible or deviation file gets **up to three options** — changes to the loan amount, the tenure or an
existing loan, each run through the same checks again ([ADR-006](docs/adr/006-options.md), [example](docs/reports/F36.md));
and **loan against property** is checked end to end ([ADR-007](docs/adr/007-lap.md), [example](docs/reports/F39.md)).

## Why
Three branch officers (28 Nov 2026) check documents against the checklist first; two of three check policy from
memory; all three asked, unprompted, for "a list of pending checks". Of 93 files they submitted last month, 6
came back: 5 were deviations the officer knew about and credit refused on the profile, 1 was a missing ITR year.
So this tool is a **pre-submission completeness and policy check**, not an approval predictor. It never makes or
predicts the credit decision. Notes: [docs/discovery](docs/discovery/branch-interviews-2026-11-28.md).

## The four outcomes (the credit team's words)
| Status | Meaning |
|---|---|
| **Query – Pending Documents** | a document or fact is missing; listed first, with the rule that needs it |
| **Not Eligible** | a check fails that cannot be deviated; says what change would fix it |
| **Eligible – Deviation Approval Required** | fails only deviable checks, within limits, at most 2; names the approver |
| **Eligible** | every check passes and nothing is pending |

## How it fits
Rules, versions, RBI links and masking come from Project 1A, [`bank-policy-qa`](https://github.com/anuragthakur73/bank-policy-qa),
through its `/v1` API: `GET /v1/rules` (the version in force on the file's date, with machine-readable params),
`POST /v1/mask`, and `/v1/answer` for judgement checks. Demo Bank is a fictional bank; all files are synthetic.

## What is here
| Path | What |
|---|---|
| `precheck/schema.py` | Loan-file schema (Pydantic). **No identity fields**: a name, PAN, Aadhaar, address, phone or date of birth anywhere in a file is rejected |
| `precheck/graph.py` | The workflow (LangGraph): validate → completeness → **pause and ask the officer** for a missing fact → re-validate and re-check from the start → rules in force → checks → report. Notes are masked by 1A **before** the graph, so raw text never reaches the checkpoint file |
| `precheck/onea.py` | Client for 1A `POST /v1/mask`; fails closed (1A down or 503 → nothing processed) |
| `precheck/engine.py` | Code checks (DB-HL-003 … -021, DB-VL-002 … -009) reading only the params of the rules in force; deviations from DB-HL-030 / DB-VL-020; status; fixes that are re-checked before they are shown |
| `precheck/rules.py`, `rules_snapshot/` | Rules by product and date from 1A's `GET /v1/rules` — saved responses (offline) or the live API |
| `precheck/judge.py` | Judgement checks: one `/v1/answer` call per rule, only when the notes need reading; never a guess (the model is asked whether the notes show something the rule excludes; a pass needs the rule cited at the version in force and no condition) |
| `precheck/report.py`, `docs/reports/` | The officer's report, Markdown and a static HTML page from one view: 1. pending, 2. every check with rule, version, date in force and RBI paragraph, 3. deviations (approver, limit, no prediction), 4. options, each re-checked. Examples, one per status: [F01](docs/reports/F01.md) · [F04](docs/reports/F04.md) · [F12](docs/reports/F12.md) · [F13](docs/reports/F13.md) · [F08 car](docs/reports/F08.md) · [F17 notes: commercial use](docs/reports/F17.md) · [F19 officer to confirm](docs/reports/F19.md) · [F36 options](docs/reports/F36.md) · [F39 LAP](docs/reports/F39.md) |
| `eval/run_eval.py`, `eval/recorded_answers.json` | Scores every golden run (judgement checks: recorded 1A answers offline, live with `--api`, `--record`, `--repeat 3`): **missed pending items** and **wrongly passed files** (target 0, a CI gate), check and status accuracy, citation coverage; says how many golden files a banker has reviewed |
| `scripts/` | `snapshot_rules.py` saves the rules and, with `--check`, fails on any drift from live 1A; `live_golden.py` runs every golden file on live rules; `build_reports.py` rewrites `docs/reports/` |
| `precheck/completeness.py` | What is missing: 23 field groups (16 home loan, 3 car, 4 LAP), conditional ones only when they apply, and the documents in DB-HL-024 / DB-VL-017 / DB-LAP-021 |
| `golden/` | 48 golden files (13 car, 10 LAP), 53 expected results (F05, F11, F16, F30, F34 on two dates; F17–F20 with officer's notes) — written by hand in `golden/build.py`; reviews in `golden/reviews.csv` |
| `banker/` | The banker set: loan files written by Anurag with his expected result before any run, never used for tuning; each disagreement and decision recorded in [banker/README.md](banker/README.md) |
| `tests/` | Schema, completeness, golden-data, engine, workflow, live-rules, report and eval tests (offline, sockets blocked) |
| `docs/adr/` | [001](docs/adr/001-loan-file-schema.md) loan-file schema and golden files · [002](docs/adr/002-checks-deviations-status.md) checks, deviations, status · [003](docs/adr/003-langgraph-workflow.md) LangGraph workflow, pause and resume · [004](docs/adr/004-officer-report-and-eval.md) officer report and eval · [005](docs/adr/005-judgement-checks.md) judgement checks · [006](docs/adr/006-options.md) options, each re-checked · [007](docs/adr/007-lap.md) loan against property |

## Run (Windows, PowerShell)
```powershell
python -m venv .venv ; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m pytest -q
python -m golden.build        # rewrite golden/*.json after changing golden/build.py
python -m precheck golden/F12.json                 # the report an officer sees (pending, checks, deviations, fixes)
python -m precheck golden/F07.json                 # no credit score: asks for it (blank = not yet), then reports
$null | python -m precheck golden/F07.json     # not a terminal: prints the question and a resume command
python -m precheck --resume F07-1a2b3c4d --answer "applicants[0].credit_score=690"
python -m precheck golden/F12.json --engine        # the checks without the workflow (same report)
python -m precheck golden/F11.json --as-on 2026-12-15
python -m precheck golden/F13.json --report reports --no-ask   # officer report: reports\F13.md + reports\F13.html
python -m eval.run_eval                            # the five metrics on all golden files (recorded 1A answers)
python -m eval.run_eval --api http://127.0.0.1:8000 --record --repeat 3   # live rules + live judgement, 3 runs
python -m scripts.build_reports                    # rewrite docs/reports/ after changing the report
python -m scripts.snapshot_rules                   # refresh rules_snapshot/ from bank-policy-qa (uvicorn app.api:app)
python -m scripts.snapshot_rules --check           # drift check: saved snapshots == live 1A? exit 1 names each difference
python -m scripts.live_golden                      # all golden files on LIVE rules + 1A masking; must match offline
python -m eval.banker                              # banker set (Anurag's files): his expected result vs the engine; not a gate
python -m eval.banker --api http://127.0.0.1:8000 --record --repeat 3   # live answers for banker files with notes
```

## Example: F12 (tenure fails, two deviations)
The officer's report ([Markdown](docs/reports/F12.md), [HTML](docs/reports/F12.html)) opens with the status and what to
do next: **Not Eligible** — maximum tenure 31 years against at most 30, and no deviation is allowed on tenure (Demo
Bank's choice, 2 Dec 2026). The two deviations on the file are within what DB-HL-030 allows:

| Rule | Check | On the file | Policy limit | Deviation allowed | Approver |
|---|---|---|---|---|---|
| DB-HL-007 | Credit score | 690 | at least 700 | score down to 680 | Regional Credit Head |
| DB-HL-011 | Repayment capacity (FOIR) | 57.1% | at most 55% | up to 5 percentage points above the cap | Regional Credit Head |

Changes re-checked: a tenure of 30 years → Eligible – Deviation Approval Required (the score and FOIR deviations remain
for approval).

## Eval (offline, 53 golden runs)
| Metric | Result | Target |
|---|---|---|
| Missed pending items (incl. "officer to confirm") | 0 of 10 | 0 |
| Wrongly passed files | 0 of 53 | 0 |
| Check accuracy | 617/617 | – |
| Status accuracy | 53/53 | – |
| Results citing rule version | 617/617 | 100% |
| Options failing re-check (Week 9 S1) | 0 of 31 | 0 |
| Options as expected (F35–F47) | 13/13 | – |

**Golden files reviewed by a banker: 48 of 48** (Anurag, 2-4 Dec 2026, F48 on 8 Dec; F38–F47, the LAP files, on 4 Dec; F35–F37, the options files, on 4 Dec; F27 re-reviewed and F33, F34 reviewed on 4 Dec
after his decision on banker file B08). The expected results were written by Claude from the policy text; the review
changed the policy once (no tenure deviation in home-loan v1.1) and added one required fact (the officer confirms the
colony). The set still has only 8 pending items to miss. The judgement answers used offline were recorded live (1 Dec
2026); across three live runs the eval scored checks 281/283 and status 22/23, never wrongly passing a file. The banker
set (10 files written independently) is the independent test: 4 written so far (B01, B02 agree; B03 did not, and
changed the status order and the ITR rule; B04 found both missing items but differed on the credit score and the
status, and changed what a Query report says - [banker/README.md](banker/README.md)).

## Golden files
| File | Case | Expected |
|---|---|---|
| F01 | Home loan, salaried, all in order | Eligible |
| F02 / F02b | Rs 30,00,000 at LTV 90.0% / Rs 30,00,001 | Eligible / Not Eligible (band edge) |
| F03 | LTV 87.5% against 80% | Not Eligible; fix Rs 64 lakh |
| F04 | Credit score 690 | Eligible – Deviation Approval Required |
| F05 | HUF applicant, two dates | Not Eligible (v1.0.0 and v1.1.0) |
| F06 | Maturity at 70, limit 65 | Not Eligible; fix 15 years |
| F07 | No credit score | Query – Pending Documents |
| F08 | Car loan 95.8% of on-road | Not Eligible; fix Rs 10.8 lakh |
| F09 | Car, maturity exactly 65 | Eligible |
| F11 | Tenure 31 years, two dates | Not Eligible on both (tenure not deviable; v1.1 changed 2 Dec); fix 30 years |
| F12 | Tenure 31 years plus two deviations (score, FOIR) | Not Eligible; fix 30 years → Deviation Approval Required |
| F13 | Self-employed, valuation report missing | Query – Pending Documents |
| F14 | Car: TCS counted in the price | Not Eligible; recompute without TCS |
| F15 | Car, 96 months | Not Eligible; fix 84 months |
| F16 | Valuer's value Rs 70 lakh below the Rs 80 lakh price | Eligible on 15 Dec 2026 (v1.0, LTV on cost); Not Eligible on 15 Jan 2027 (v1.1, lower value); fix Rs 56 lakh |
| F17 | Notes: buyer will run a clinic from the residential flat | Not Eligible (DB-HL-002, judgement) |
| F18 | Notes: unauthorised colony, charges not paid | Not Eligible (DB-HL-002, judgement) |
| F19 | Notes: part of the ground floor may be let to a shop, not decided | Query – officer to confirm DB-HL-002 |
| F20 | Notes: buyer will live in the flat (control) | Eligible |
| F21 | Car: self-employed, 1.5 years in business (minimum 2) | Not Eligible (DB-VL-004; no re-checked fix) |
| F22 | Car: spouse's income counted (applicant alone below Rs 3 lakh a year) | Eligible |
| F23 | Car: credit score 685 | Eligible – Deviation Approval Required (Regional Credit Head) |
| F24 | Car: loan 12% above 48 x income; FOIR 87.9% | Not Eligible (DB-VL-006 and DB-VL-008) — the multiple cannot fail alone |
| F25 | Car: accessories, warranty, maintenance and TCS on the invoice; loan exactly 90% | Eligible |
| F26 | Car: electric, 84 months | Eligible |
| F27 | Car: spouse co-applicant 61, income counted; applicant 45 | Eligible: the spouse is family, so the youngest earner (the applicant, 50 at maturity) counts (changed 4 Dec) |
| F28 | Three deviations (score 690, FOIR 61.7%, age 66) | Not Eligible (max 2); no re-checked fix |
| F29 | LTV 87.5% fails, existing-loan statements missing | Not Eligible (a failure wins over missing items, 3 Dec); statements still listed; fix Rs 64 lakh |
| F30 | Self-employed, ITR for 1 year, customer cannot produce the second | 15 Jan 2027: Deviation Approval Required (v1.1, 3 Dec); 15 Dec 2026: Not Eligible (v1.0) |
| F31 | Self-employed, ITR for 1 year, not yet asked | Query: the officer asks whether the customer can produce the second year's ITR |
| F32 | Car: score 690, bank statements missing | Query; the status box adds that a credit-score deviation remains once the statements are in (4 Dec) |
| F33 | Car: brother co-applicant 61, income counted | Not Eligible: not a listed relative, so his age counts (66 > 65); fix 48 months |
| F34 | Home loan: father 57 (pension) and an earning son 29, 25 years | 15 Jan 2027: Eligible (the son, 54 at maturity); 15 Dec 2026: Not Eligible (v1.0: the applicant, 82); fix 156 months |
| F35 | Options: LTV 87.5% and age 70 at maturity both fail | Not Eligible; pairs: 20 years and Rs 64 lakh → Eligible; 22 years and Rs 64 lakh → age deviation |
| F36 | Options: FOIR 70.1% with a car loan and a personal loan | Not Eligible; close the personal loan → Eligible; close the car loan → FOIR deviation; Rs 46 lakh → Eligible |
| F37 | Options on a deviation file: FOIR 61.7% | Deviation; close the existing loans, 23 years, or Rs 57.5 lakh → each Eligible |
| F38 | LAP: salaried, residential flat, everything in order | Eligible |
| F39 | LAP: Rs 40 lakh on a Rs 55 lakh flat, LTV 72.7% against 65% | Not Eligible; option Rs 35,75,000 → Eligible |
| F40 | LAP: commercial shop, LTV 57.1% against 55% | Not Eligible; option Rs 38,50,000 → Eligible |
| F41 | LAP: FOIR 68.1% without rent, 57.4% with 75% of Rs 30,000 rent | Eligible |
| F42 | LAP: credit score 710 | Eligible (minimum 700, no deviation: Anurag's review, 4 Dec) |
| F43 | LAP: no credit history | Not Eligible (not eligible for LAP); no option |
| F44 | LAP: tenure 18 years | Not Eligible (3–15 years, not deviable); option 15 years → Eligible |
| F45 | LAP: self-employed, 1 year of ITR, second not obtainable | Deviation (ITR), Regional Credit Head |
| F46 | LAP: vacant plot | Not Eligible (excluded property); no option |
| F47 | LAP: colony and owners not yet confirmed | Query: officer to confirm both |
| F48 | Notes: flat let to a tenant for the first years, family moves in later | Eligible (not commercial use; judge change 1b3f636's own golden file) |

**Reviewing a golden file:** open `golden/reviews.csv` (Excel is fine), fill `reviewed_by`, `reviewed_on`
(YYYY-MM-DD) and an optional `comment` on its row, save as CSV, then run `python -m golden.build`. Do not edit
`golden/F*.json` by hand: they are rebuilt from `golden/build.py`, and the tests fail if they differ.
