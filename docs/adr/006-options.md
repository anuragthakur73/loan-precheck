# ADR-006: Options in the officer's report: changes to the file, each re-checked

Date: 4 Dec 2026 · Status: accepted (Week 9 S1) · Builds on ADR-002 (checks, fixes), ADR-004 (report and eval)
Decisions (Anurag, 3 and 4 Dec 2026): the report should suggest options such as a change in tenure or closing an
existing EMI (3 Dec, after F12 and F28); existing loans are closed **one at a time**; an option may combine **up to two
changes**, and pairs are tried **only if no single change works**; at most **three** options; adding a co-applicant
is a **mention only**, with no figures (4 Dec).

## Context
Until now the fix step (ADR-002) tried one change per failing rule: LTV → the largest loan the band allows, a tenure
or age failure → the longest tenure allowed. That missed three kinds of file:
- **Two failures that one bigger change clears.** Banker file B03 (LTV 97.4%, FOIR 70.7%): the LTV fix (Rs 46 lakh)
  left FOIR failing, so the report said "No single change re-checked here makes this file eligible". That was
  untrue: **Rs 45.5 lakh clears both** (FOIR then needs a deviation) and Rs 41 lakh needs none. The fix step never
  looked below the LTV figure.
- **Failures with no per-rule fix**: FOIR far over (F24, F36), too many deviations (F28: the 3 Dec ADR-002 note worked
  out by hand that a 19-year tenure leaves two deviations; the fix step could not find it).
- **A deviation file** that could go without a deviation (F37): officers would rather change the figures than ask for
  approval (B03, "modification to parameters instead of deviation approval for every instance").

## Decision
1. **Every option is the file with the changes applied, run through the same engine** (`precheck/options.py` →
   `engine.run`). Nothing in the options code decides a check, so an option can never contradict section 2.
2. **Kept only if nothing fails** on the facts on the file (the deviation count included) **and it improves on the
   file**: a Not Eligible file → no failure; a deviation file → fewer deviations. So no option can re-check Not
   Eligible. Checks still waiting for a missing item or the officer stay open; the report says so ("anything still open
   in section 1 stays open") and names any check an option opens that the file had decided.
3. **Levers: what the customer can move**: the loan amount (down, Rs 50,000 steps, plus the exact figure a rule's own
   fix names), the tenure (12-month steps, up or down, within the product's tenure limit, plus the rule's exact
   figure), and each existing loan closed alone. Never the profile (age, income, score), never a co-applicant's
   figures, never a deviation the policy forbids (the engine fails those, so they cannot pass rule 2).
4. **Per lever (and per pair of levers), the smallest change** for the first outcome that improves on the file, and for
   the best outcome it reaches (F34: 15 years with an age deviation, or 13 years with none; F35, Anurag's review 4 Dec:
   22 years + Rs 64 lakh with an age deviation, as well as 20 years + Rs 64 lakh with none).
5. **Pairs only if no single change works**: closing a loan + tenure, closing a loan + amount, tenure + amount (the
   first tenure that works at all, and the one leaving fewest deviations). F35 is the case: LTV and age both fail.
6. **Order** (Anurag, 4 Dec review of F36, "1-3-2", and "keep" the lever order): fewer changes, then the lever that
   leaves the loan asked for most intact (close a loan, then tenure, then amount), then fewer deviations left, then the
   size of the change. At most three. So in F36 closing the car loan (FOIR deviation) comes before Rs 46 lakh (none).
7. **Existing loans loan by loan**: new optional field `existing_loans: [{kind, emi}]` on each applicant (ADR-001). The
   EMIs must add up to `existing_emis`; given alone, they set it. A file with only the total gets one option per
   applicant, worded "the file does not list them one by one".
8. **A judged failure stops the options**: if the officer's notes show an exclusion (DB-HL-001/002 failed by the model,
   ADR-005), no change of figures cures it and no option is shown. The graph computes options after the judge node.
9. **Report**: section 4 becomes "Options to discuss with the customer, each re-checked" (the per-rule fixes are shown
   only when there is no option); the Not Eligible box's next step names the first option; a deviation file's box adds
   "Or, with fewer deviations: see the options in section 4"; the co-applicant mention ("Adding an earning
   co-applicant may also help with FOIR…") appears when a FOIR, income or age check fails or needs a deviation, with no
   figure. Every option is something to confirm with the customer: the report never chooses for him.
10. **Eval**: metric 6, **options failing re-check**: the eval applies each option to the file again and runs the
    engine independently; any failing check counts. **Part of the CI gate (target 0).** "Options as expected" compares
    the golden files that carry expected options (F35–F37, worked by hand in `golden/build.py`).

## Evidence (4 Dec 2026)
- 637 tests (516 before), offline. Eval: 42 golden runs, missed 0, wrongly passed 0, checks 494/494, status 42/42,
  cited 494/494; **options failing re-check 0 of 28; options as expected 3/3 files.**
- Every golden run: each option re-checks with no failure, improves on the file, stays within the tenure limit and
  never relies on a deviation the policy forbids (tests/test_options.py). F12 keeps its 30-year option.
- Speed: ~0.2 ms per re-check. A file where no lever touches any failing or deviating rule (score, experience) skips
  the search; a test proves the shortcut never changes the result. Whole golden set: about 0.2 s.
- Planted faults: options not re-checked → metric 6 red; pairs tried before singles → "options as expected" 0 of 1;
  deviations ranked before the lever → F36 "options as expected" 0 of 1.
- B03 (banker file, not used in any test): 2 options, Rs 41 lakh (no deviation) and Rs 45.5 lakh (FOIR deviation).

## Alternatives considered
- **Keep per-rule fixes only**: cannot see that one change clears two rules (B03) or handle FOIR / deviation count.
- **Search everything (any number of changes, fine steps)**: more options, harder to act on and to explain; Anurag
  chose at most two changes and three options.
- **Compute the exact figure by algebra** (the largest loan for a FOIR cap): fast, but it duplicates each check's
  arithmetic outside the engine, and the duplicate can drift. Rejected: re-running the engine is the only judge.
- **Figures for an added co-applicant**: his income, age and score are unknown; any figure would be a guess.

## Consequences / open
- Step sizes (Rs 50,000; 12 months) and card outstanding not being a lever: Claude's defaults, confirmed by Anurag
  (4 Dec). Card outstanding (5% counted as EMI) could become a lever later.
- F35–F37 reviewed by Anurag (4 Dec): F37 agreed; F35 and F36 agreed with the two changes above (rules 4 and 6).
- LAP (Week 9 S2) gets options as soon as its tenure rule is in `TENURE_RULE` and its rules in `LEVER_RULES`.
