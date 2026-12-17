# ADR-009: Salary slips and the officer-confirm step (Project 2)

Date: 17 Dec 2026 · Status: accepted (Week 15 S1); the readers (S2 model, S3 OCR) will add to it · Builds on ADR-008

## Context
An officer types the customer's income today. Project 2 reads it from salary slips, with two readers to be compared
(a model, and open-source OCR with rules). Both will misread sometimes, and an income figure decides FOIR, so the
confirm step comes before the readers: it must hold whatever a reader says. It also works with no reader at all.

## Decision
1. **Two values per field, never mixed** (`precheck/documents.py`): what a reader read (`readings`) and what the
   officer confirmed (`confirmed`). The fill uses the confirmed values only.
2. **Two officer steps.** Confirm each slip's five fields (employer, pay month, net pay, gross pay, date of joining);
   then fill. Between them the officer sees what the fill would write, what stops it and what it would replace.
3. **What it fills:** net monthly income (average of the regular months, rounded down to the rupee; see 9) and months with the current
   employer (joining date to the file's date). Source on record: `document:D1-D2-D3`.
4. **How many slips:** the last 3 months for home loan and LAP (DB-HL-024, DB-LAP-021), the latest one for a car loan
   (DB-VL-017). "Salary slips, 3 months" is ticked only when every salaried earner's slips are in. A car loan's
   "income proof" also needs Form 16 or ITR, so it is never ticked here.
5. **Problems stop the fill:** too few or unconfirmed slips, the same month twice, a gap, a month after the file's date or
   more than 3 months before it, net above gross, different employers or joining dates. The officer can still type the
   fact; it is then recorded as typed. **Notices stop nothing:** a month left out or counted (9), a month more
   than 10% below the average of those counted, no joining date printed, a typed figure being replaced.
6. **A fact never outlives its document.** Discarding a slip, correcting it, or changing the file's date takes the filled
   facts out of the file. A figure the officer has typed over since is his and stays.
7. **Identity:** a real slip prints a name and PAN. A reader that returns any sixth field is refused; the officer has
   nowhere to enter one; a PAN or Aadhaar number in the employer box is refused. Images are kept outside the record
   (`logs/documents/`) and deleted on discard. **The image itself still shows the name and PAN**, so synthetic slips only.
8. **Corrections are recorded** per reader and field: how often the officer has to change a reader's value.
9. **Bonus and arrears don't count as income** (Anurag, 17 Dec 2026). A month more than 10% above the average of all the
   slips is left out, and the officer is told. He can count it by recording why it is regular pay (an increment, say);
   the reason stays on the record and in the event log. Changing it takes the filled facts back (6).

## Synthetic slips
`slips/build.py`: 10 sets, 30 slips, 3 layouts (clean, scanned, dim photo), all invented. They include a bonus month,
unpaid leave, a missing month, a job change, no joining date, and a year-to-date column beside the month's. Images are
committed and checked by SHA-256. What each set should fill is written by hand, not computed by the code under test.

## Consequences
- 1B's `LoanFile`, engine, workflow, CLI and browser demo are untouched.
- `tests/test_documents.py`; the planted faults each fail a test.
- Employer and joining date stay on the application (needed to compare slips). How long to keep them, and the images, is
  a Week 16 (governance) question.

## Limits
- The 10% and 3-month limits were approved by Anurag (17 Dec 2026); they are checks in the code, not rules in Demo
  Bank's policy, so a report can't cite a rule for them.
- The bonus check compares months. **A car loan with one slip has nothing to compare**, and a bonus within 10% of the
  average, or one paid in every month, is not seen: the officer has to spot it on the slip.
- After unpaid leave, the normal months can stand more than 10% above the average and be left out: the income is then
  understated until the officer records the reason.
- PNG and JPEG only; no PDF yet. The layouts are invented and tidier than real slips, so reader accuracy measured on
  them is accuracy on synthetic slips.
