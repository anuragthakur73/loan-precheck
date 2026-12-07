# Banker set

Loan files written by Anurag from his own experience (invented people and figures, no real customer), with the
expected result written **before any run**. They are the independent test of the pre-check (design section 7):
the golden files are Claude's reading of the policy; these are a banker's. **Never used for tuning:** if a banker
file and the engine disagree, the disagreement is recorded here first; any change to the engine is decided by
Anurag and gets its own golden file.

Claude transcribes the facts into the loan-file format; Anurag confirms the transcription before the run.

**Score (Week 9 S3):** [RESULTS.md](RESULTS.md), written by `python -m eval.banker --write` from the expected results in
[expected.json](expected.json) (Anurag's words, as written before any run, with Claude's mapping to item and rule ids).
Not a CI gate; CI only checks RESULTS.md is current. Files with officer's notes need the model: run
`python -m eval.banker --api http://127.0.0.1:8000 --record --repeat 3` with 1A running (answers saved in
`recorded_answers.json`, separate from the golden recording), then `python -m eval.banker --write`.

**Adding a file:** copy `forms/template.md` (home loan, car or LAP), fill part 1 and part 2 before any run; Claude
transcribes part 1 into `B__.json` and part 2 into `expected.json`; Anurag confirms both; then record and write.

## B01 and B02 (written 3 Dec 2026, run 3 Dec 2026)
One applicant, two files: B01 home loan, B02 car loan. Each file stands alone (B02's existing EMIs do not include
B01's loan). Checked as on 15 Jan 2027.

**What it tests (Anurag):** "There should be filled up application and a valid quotation; branch submits with
incomplete application and not verified quotation."

| | B01 home loan | B02 car loan |
|---|---|---|
| Loan | Rs 50,00,000 · 300 months · 8.5% · resale flat | Rs 7,00,000 · 84 months · 9.0% · new car, petrol |
| Applicant | Salaried, individual, 32, no pension, take-home Rs 1,10,000, 6 years' experience, 24 months with the employer, score 766, existing EMIs Rs 19,500, card outstanding Rs 6,500 | same |
| Asset | Flat: cost Rs 75,00,000, stamp duty Rs 4,00,000, valuer Rs 77,00,000, 7 years old, residual life 63 years, legal and valuation reports, approved plan and OC, not under construction, colony authorised | On-road Rs 9,20,000 including TCS Rs 9,000 and maintenance package Rs 50,000 |
| Not on file | Application form; statements of existing loans | Application form; dealer quotation (the price is on the file but the quotation is not verified) |
| **Expected (Anurag)** | Query – Pending Documents: application form, existing loan statements; no failures or deviations | Query – Pending Documents: application form, quotation; no failures or deviations |
| **Engine (3 Dec, dcef7e1 + report wording fix)** | Query – Pending Documents: the same two items; 13 checks pass (FOIR 54.6% of 60%, LTV 66.7% of 80%) | Query – Pending Documents: the same two items; 9 checks pass (FOIR 28.3% of 60%, loan within 90% of Rs 8,61,000 = Rs 7,74,900) |
| Agreement | **Agrees** | **Agrees** |

**Transcription choices (Claude's, confirmed by Anurag unless marked):**
- "Property files are in file" → title chain, sale agreement, sanctioned plan, encumbrance certificate, OC and payment
  receipts all on file.
- "Salary slip and ITR are sufficient" for the car's income proof → `income_proof` on file.
- **Not confirmed:** the on-road price was given as one figure, Rs 9,20,000. The format wants the break-up; the file
  puts the financed part (Rs 9,20,000 − TCS − maintenance package = Rs 8,61,000) in `ex_showroom` with registration,
  road tax and insurance at 0. The engine adds those four lines, so the split does not change any check; the figures
  per line are not Anurag's.

**Found by B02:** the officer's report printed the items not financed as a code dictionary
(`{'maintenance package': 50000, 'tcs': 9000}`); it now reads "maintenance package Rs 50,000, TCS Rs 9,000".

## B03 (written 3 Dec 2026, run 3 Dec 2026)
**What it tests (Anurag):** "modification to parameters instead of deviation approval for every instance".
Home loan Rs 56,00,000 · 235 months · 8.40% · under-construction flat (construction just started), checked as on
15 Jan 2027. Applicant self-employed (business, 20 years), 49, ITR income Rs 4,35,000, **1 year of ITR**, score 742,
EMIs Rs 8,500, card Rs 28,000. Spouse co-applicant, co-owner, salaried, 43, take-home Rs 46,580, new to credit.
Flat cost Rs 58,00,000, valuer Rs 57,50,000, stamp duty Rs 3,00,000; approved plan, no OC (under construction);
builder's demand letter not on file; colony not confirmed. Missing: application form with photograph, existing-loan
statements, second year's ITR, CA-certified financials, business proof. Officer's notes in Anurag's words (one edit:
"two co-applicants" → "two applicants").

| | Expected (Anurag) | Engine at 315ab37 (before the decisions) | Engine after the 3 Dec decisions |
|---|---|---|---|
| Status | **Not Eligible** | **Query – Pending Documents** (missing items took precedence) | **Not Eligible** |
| Missing | 2nd year ITR, existing-loan statements, photograph, builder's demand letter | All 4, plus colony (officer to confirm), CA financials, business proof | The same, plus the question "can the customer produce the second year's ITR?" |
| Exit age | Deviation | Pass: 68.6 against 70 for self-employed (DB-HL-004) | Pass (decision 2: keep 70) |
| 1 year of ITR | Deviation | Fail (not deviable then) | Pending: the officer asks; if the customer cannot produce it, deviation (decision 3) |
| LTV | Deviation, or revise the loan | Fail: 97.4% against 80%, not deviable (RBI) | Fail; change re-checked: Rs 46,00,000 clears LTV, FOIR still fails |
| FOIR | Not mentioned | Fail: 70.7% against 55% (+5 allowed) | Fail (decision 4: ITR income ÷ 12, no add-backs) |
| Approver | Regional Credit Head | none | none (no deviation decided yet) |
| Next step | Revise the parameters; else two deviation approvals; else reject | "Collect the items in section 1, then run the check again" | "Do not submit as it is. No single change re-checked here makes this file eligible. Reduce the loan to Rs 46,00,000 … clears the LTV failure, but FOIR still fails. Also collect the items in section 1." |

**Agreement:** missing items 4 of 4 found (3 extra, all following from the facts given); status **disagreed** at
315ab37, agrees after decision 1; rules: exit age and LTV/ITR deviability differ from the written policy (decisions 2
and 3; LTV is an RBI cap); FOIR found by the engine, not in the expected result. Judgement check DB-HL-001 on the
notes not run (no model key in Claude's workspace): officer to confirm.

**What B03 changed:** the status order and the ITR rule (ADR-002, 3 Dec), and what a re-checked change says when
other failures remain. Each decision has its own golden file (F29–F31); B03 is not used in any test.

**Week 9 S1 (4 Dec, ADR-006, options):** the 3 Dec next step ("No single change re-checked here makes this file
eligible") was wrong: the fix step only tried the LTV figure. With options, the report shows **Rs 41,00,000 (no
deviation)** and **Rs 45,50,000 (FOIR deviation, Regional Credit Head)**, each re-checked; the second year's ITR, the
colony and the notes stay open. Closer to Anurag's "revise the parameters" than before. Not used in any test.

## B04 (written and run 4 Dec 2026)
**What it tests (Anurag):** "pending documents check". Car loan Rs 15,00,000 · 60 months · 9.0% · new electric car,
checked as on 15 Jan 2027. Salaried, 42, take-home Rs 80,000, 17 years' experience, 48 months with the employer, score
695, EMIs Rs 2,800. Price: ex-showroom Rs 15,50,000, registration Rs 50,000, road tax Rs 50,000, insurance Rs 36,000;
not financed: accessories Rs 29,000, extended warranty Rs 24,000, maintenance package Rs 15,000, TCS Rs 15,000.
On file: application form, KYC, dealer quotation. Not on file (Anurag's answers): bank statements (4 months of 6),
income proof (2 salary slips of 3; ITR for 2 years present). Officer's notes: "the file is eligible but lacks documents
which is to be submitted" (a car file has no checks that read notes: not sent to the model).

| | Expected (Anurag) | Engine at 0469337 + LAP patch (before the decisions) | After the 4 Dec decision |
|---|---|---|---|
| Status | **Eligible** | **Query – Pending Documents** | Query (decision 2: keep) |
| Missing | Salary slips 3 months, bank statements 6 months | Income proof, bank statements 6 months (same two; no extra) | Same |
| Credit score 695 | No deviation | Deviation, Regional Credit Head (DB-VL-005) | Same (decision 1: keep 700) |
| Other checks | Pass | Pass: FOIR 42.4% of 55%; loan within 90% of Rs 16,86,000 = Rs 15,17,400; age 47 at maturity | Same |
| Next step | Collect the pending documents and proceed | "Collect the items in section 1, then run the check again" (deviation only in section 3) | Adds: "Once they are in, the file still needs a deviation approval for credit score from the Regional Credit Head" (decision 3) |

**Agreement:** missing items 2 of 2, no extra; status and the credit score differ from the expected result, both by
the written policy and the 3 Dec status rule, which Anurag kept. **What B04 changed:** a Query report now names the
deviations that remain once the missing items are in (golden F32). B04 is not used in any test.

## B05-B08 (4 Dec 2026): situations suggested by Claude, verdicts by Anurag (option B)
For these four, Claude suggested a one-line situation and, for B05-B07, ordinary figures well inside the limits
(confirmed by Anurag) so that each result turns on one thing; the verdict was Anurag's, written before any run. Less
independent than B01-B04 (Claude chose the situation), still scored as written.

| | Situation | Anurag's expected result | Engine |
|---|---|---|---|
| B05 | Home loan Rs 50 lakh, resale flat, salaried doctor; notes: "Customer is a doctor. He plans to run a small clinic from one room of the flat. The end use is commercial, so it cannot be funded under the home loan scheme." | **Not Eligible**: commercial end use ("stop the file") | **Agrees, 3 of 3 live runs** (4 Dec, ec98508, 1A 527ac5c): Not Eligible, DB-HL-002. The notes themselves say the loan cannot be funded, so this is an easy test |
| B06 | Same loan and flat, salaried; notes: "Customer will let out the flat to tenants for the first few years after buying it and live in it later." | **Eligible**: renting out after purchase is all right | **Agrees, 1 of 3 live runs** (4 Dec, ec98508, 1A 527ac5c): Eligible once, Query twice. Both times the model said nothing is excluded, but the engine found a condition in its answer and asked the officer to confirm DB-HL-002. Never wrongly passed or failed |
| B07 | Same loan and flat; self-employed, 1 year of ITR, the customer cannot produce the second; everything else in order | **Eligible - Deviation Approval Required**: ITR deviation | **Agrees** (4 Dec, 3f635f4): Deviation Approval Required, DB-HL-005, Regional Credit Head; FOIR 35.6%, LTV 66.7% |
| B08 | Father (primary, property in his name) close to retirement, pension after, and an earning self-employed son | **Eligible - Deviation Approval Required**: exit-age deviation, accepted because the son's income is counted (Regional Credit Head) | **Disagreed** at 3f635f4: **Not Eligible** (the father, 88 at maturity, against 70; deviation to 72). After Anurag's decision (4 Dec): **Eligible**, no deviation (the son, 61, against 70). See below |

B07 is the same situation as golden file F30 (agreed 3 Dec): it confirms the verdict but adds little new.

**B06 is no longer an independent test of the judge (7 Dec, Anurag: option a).** B06 went to the officer again on the
7 Dec live run; the judge was then changed for it (1b3f636: "do not say" + a statement, and "provided" the verb, are
not doubt). Its "agrees 3 of 3" since then is the change working on the file that motivated it. The change has its own
golden file, **F48** (the same situation in Claude's words), and B06 stays in the set as a record.

### B08 in detail (written and run 4 Dec 2026)
Figures: father's from Anurag (58, take-home Rs 1,10,000, retires at 60, pension Rs 55,000 a month = half), son's
from Anurag (31, ITR income Rs 5,50,000, 3 years in business, 2 years of ITR), loan Rs 35 lakh over 30 years at 8.5%,
property cost Rs 45 lakh; the rest Claude's ordinary figures, confirmed by Anurag (father 35 years' experience, 30
with the employer, score 780; son score 740; no EMIs; valuer Rs 46 lakh; all documents including pension proof; son
not a co-owner). No notes. Retirement age and pension are not in the file format; recorded here.

| | Expected (Anurag) | Engine at 3f635f4 | After the 4 Dec decision |
|---|---|---|---|
| Status | Eligible - Deviation Approval Required | **Not Eligible** | **Eligible** |
| Age at maturity | Exit-age deviation, acceptable with the son | Fail: the father, 88 against 70 (pension-earning), deviation only to 72 | Pass: the son, 61 against 70 (self-employed) |
| Next step | Send for deviation approval | Tenure of 144 months (12 years) or less; re-checked Eligible | none needed |
| Everything else | Pass | Pass: FOIR 17.3% of 60%, LTV 77.8% of 80% | Same |

Anurag's income method, by hand (not built): after the father retires, income becomes Rs 55,000 + Rs 45,833 =
Rs 1,00,833 a month and FOIR about 26.7%, still within 60%. **Decision (option b):** the maturity age is tested on the
youngest of the applicant and the earning co-applicants who are a son, daughter, father, mother or spouse; the same for
car loans. The result differs from Anurag's written expectation in one way: option b passes the file **without** a
deviation, where he expected one. **What B08 changed:** the age rule for home loans (v1.1) and car loans (ADR-002, 4
Dec); golden F27 (changed), F33, F34. B08 is not used in any test.

## B09 (written 7 Dec 2026): the first LAP banker file, notes read by the model
**What it tests (Anurag):** "whether all necessary documents related to property are present". LAP Rs 60,00,000 ·
180 months · 12.05% · personal, checked as on 15 Jan 2027. Applicant self-employed non-professional, 42, ITR income
Rs 10,50,000, 12 years in business, 2 years of ITR, new to credit, no EMIs; spouse co-applicant, 39, not a co-owner,
income not counted, new to credit. Independent house, residential, completed, colony confirmed, all owners on the
loan, legal report yes, **no valuation report yet**. Missing: sanctioned plan, end-use undertaking, occupancy
certificate, encumbrance certificate, property tax receipt. Officer's notes (Anurag's words, unedited): the house is
on agricultural land. Written in a Claude Doc (form, part 2 before any run); transcribed by Claude, confirmed by
Anurag (7 Dec). Three transcription answers from Anurag: no valuation report yet; non-professional; sanctioned plan
missing. Recorded as written: the spouse's occupation "n/a" (the pre-check asks for it: every applicant's type).

**Expected (Anurag):** Not Eligible; missing sanction plan, occupancy, encumbrance, tax document; DB-LAP-015
(agricultural land, land documents missing); no approver; next: ask for conversion of the land and the documents,
else reject. Scored in [RESULTS.md](RESULTS.md); the notes need the live run (`--api … --record`).

**Where things are:** loan files `banker/B*.json`; Anurag's filled-in forms `banker/forms/` (B01-B02, B03, B04 and a blank
template); live-run officer reports `banker/reports/` (B05, B06, run on Anurag's machine with 1A live, 4 Dec).
