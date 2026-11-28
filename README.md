# loan-precheck

[![CI](https://github.com/anuragthakur73/loan-precheck/actions/workflows/ci.yml/badge.svg)](https://github.com/anuragthakur73/loan-precheck/actions/workflows/ci.yml)

**Before a branch officer submits a home-loan or car-loan file, list what is still pending and which policy checks
fail or need deviation approval, each with the bank rule, its version and the RBI clause behind it.**

Status: Week 7 — schema, completeness step and golden files. Policy checks, deviations and status: next (S5).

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
| `precheck/completeness.py` | What is missing: 23 field groups (16 home loan, 3 car, 4 LAP), conditional ones only when they apply, and the documents in DB-HL-024 / DB-VL-017 |
| `golden/` | 16 golden files, 19 expected results (F05, F11, F16 on two dates) — written by hand in `golden/build.py`; reviews in `golden/reviews.csv` |
| `tests/` | Schema, completeness and golden-data tests (offline) |
| `docs/adr/` | [001](docs/adr/001-loan-file-schema.md) loan-file schema and golden files |

## Run (Windows, PowerShell)
```powershell
python -m venv .venv ; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m pytest -q
python -m golden.build        # rewrite golden/*.json after changing golden/build.py
```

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
| F11 | Tenure 31 years, two dates | Not Eligible on 15 Dec 2026; deviation on 15 Jan 2027 |
| F12 | Three deviations | Not Eligible (max 2) |
| F13 | Self-employed, valuation report missing | Query – Pending Documents |
| F14 | Car: TCS counted in the price | Not Eligible; recompute without TCS |
| F15 | Car, 96 months | Not Eligible; fix 84 months |
| F16 | Valuer's value Rs 70 lakh below the Rs 80 lakh price | Eligible on 15 Dec 2026 (v1.0, LTV on cost); Not Eligible on 15 Jan 2027 (v1.1, lower value); fix Rs 56 lakh |

**Reviewing a golden file:** open `golden/reviews.csv` (Excel is fine), fill `reviewed_by`, `reviewed_on`
(YYYY-MM-DD) and an optional `comment` on its row, save as CSV, then run `python -m golden.build`. Do not edit
`golden/F*.json` by hand: they are rebuilt from `golden/build.py`, and the tests fail if they differ.
