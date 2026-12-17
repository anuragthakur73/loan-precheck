# ADR-011: The OCR reader, and how the two readers are compared (Project 2)

Date: 17 Dec 2026 · Status: proposed (Week 15 S3); the model has not been run on the held-out slips yet · Builds on ADR-009, ADR-010

## Context
The model reader sends the whole image, name and PAN included, to a provider. Open-source OCR does not: the image stays on the
machine. The question is what that costs in accuracy. On the 30 slips of S1 the model got every value right, so they
can't separate good readers; and the OCR rules are written by whoever drew the slips, so they fit them by construction.

## Decision
1. **Tesseract plus rules** (`precheck/slip_ocr.py`), run as a program on this machine. Rules find each field by the words
   beside it; `slip_text.py` makes the values, as for the model. Same interface, own kill switch (`KILL_SWITCH_OCR_READER`).
2. **When unsure, blank.** A figure or date under 50% confidence, a figure split by a space, or three figures that don't add
   up (gross less deductions is not net) are left for the officer.
3. **A held-out test.** The rules (`ocr-v1`) were committed first; then 18 slips in three new layouts were drawn
   (`slips/held_out.py`) and OCR was run on them once. No rule was changed afterwards. A test fails if the rules or
   the model's prompt change while these slips are still called held-out.
4. **Results come from recordings** into `slips/RESULTS.md`, which a test keeps current.

## What was found (synthetic slips)
| OCR | Right | Blank | Wrong |
|---|---|---|---|
| 30 slips the rules were written on | 143/150 = 95.3% | 7 | 0 |
| 18 held-out slips | 38/90 = 42.2% | 52 | 0 |

- **The first figure would have misled.** Rules look good on the layouts they were written for.
- **Reading was not the main problem, finding was:** in 39 of the 52 blanks Tesseract had the value; the rules did not know
  the label ("Date of Appointment", "Salary for", a company without "Ltd") or did not trust it.
- **Blank, not wrong.** If the officer accepted everything, no set would put a wrong figure in the file, but he would have
  to type something in all 6 held-out sets.
- Tesseract's confidence is a poor guide: 0% on a date it had right, 73% on "2,000" where 52,000 was printed. The
  adding-up check is the better guard.

## What follows (Claude's inference, to be decided after the model's held-out run)
- Rules need new work for every employer's layout; that is the running cost of keeping the image in-house this way.
- **A third way worth trying:** OCR on the bank's machine, 1A's masking on the *text*, then the model finds the fields in the
  masked text. It would use the part OCR did well and keep name and PAN in-house. Not built.

## Limits
- The held-out layouts were drawn by the same author as the rules, from general knowledge of Indian slips. They are fairer than the
  first 30, not independent. Real slips would be the real test.
- Times are from different machines (model: Anurag's PC and its network; OCR: Claude's Linux workspace).
- CI does not run Tesseract; it reruns the rules on the recorded words. Another Tesseract version may read differently.
- The OCR recordings hold every word read, including the specimen name and PAN. For real slips they must not be kept.
