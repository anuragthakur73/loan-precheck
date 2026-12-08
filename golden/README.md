# Golden files

54 loan files and 59 expected results (F05, F11, F16, F30, F34 are run on two policy dates; F17–F20 and F48 carry
officer's notes, read by the model). The expected results were written by hand from the policy in [`build.py`](build.py), before
the engine ran on them, and **reviewed one by one by a banker (48 of 54 - F49-F54 await review; reviews in [`reviews.csv`](reviews.csv))**. The eval
(`python -m eval.run_eval`) scores every run in CI: 0 missed pending items and 0 wrongly passed files are the gate.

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
| F49 | Plot plus construction: plot Rs 20 lakh + valuer's estimate Rs 35 lakh, loan Rs 44 lakh (80%) | Eligible; report shows at most Rs 16 lakh against the plot (DB-HL-032) |
| F50 | Plot plus construction: Rs 48 lakh on Rs 55 lakh (87.3%; cap 80%) | Not Eligible (DB-HL-009 on the combined cost); option Rs 44 lakh |
| F51 | Builder floor: own sale deed with land share, independent access | Eligible (DB-HL-033) |
| F52 | Builder floor with no separate sale deed (an unpartitioned share of a family house) | Not Eligible (DB-HL-033; no deviation, no option) |
| F53 | Second house on land mortgaged to Demo Bank: both loans Rs 58 lakh on Rs 70 lakh (82.9%; cap 80%) | Not Eligible (DB-HL-034); option: new loan Rs 26 lakh |
| F54 | Second house on land mortgaged to another lender | Not Eligible (DB-HL-034); next step: take over that loan first |

**Reviewing a golden file:** open `golden/reviews.csv` (Excel is fine), fill `reviewed_by`, `reviewed_on`
(YYYY-MM-DD) and an optional `comment` on its row, save as CSV, then run `python -m golden.build`. Do not edit
`golden/F*.json` by hand: they are rebuilt from `golden/build.py`, and the tests fail if they differ.
