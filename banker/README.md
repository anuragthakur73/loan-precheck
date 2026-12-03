# Banker set

Loan files written by Anurag from his own experience (invented people and figures, no real customer), with the
expected result written **before any run**. They are the independent test of the pre-check (design section 7):
the golden files are Claude's reading of the policy; these are a banker's. **Never used for tuning:** if a banker
file and the engine disagree, the disagreement is recorded here first; any change to the engine is decided by
Anurag and gets its own golden file.

Claude transcribes the facts into the loan-file format; Anurag confirms the transcription before the run.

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
