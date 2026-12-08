# Banker set: results

Written by `python -m eval.banker --write` (Week 9 S3). Do not edit by hand: change `banker/expected.json` only to
correct a transcription Anurag has checked, never to match the engine.

How to read it: each file is scored against the result Anurag wrote **before any run** (`expected.json`, from his
forms). Where a later decision of his changed the policy, the old expectation stays and the decision is named as
the reason. B01–B04 are fully his; for B05–B08 Claude suggested the situation and Anurag gave the verdict.
"Notes left to the officer" means the model's reading of the officer's notes was not available in this run.

```
Banker set: 9 files written by Anurag, scored against his result written before any run
Rules from rules_snapshot/ (offline); judgement answers: recorded (live); live repeats (3 runs each): the same verdict every time on 4 of 7 questions; differed: B05 DB-HL-001: pass / needs_judgement / pass; B06 DB-HL-001: needs_judgement / pass / pass; B06 DB-HL-002: needs_judgement / pass / pass. Not a CI gate; never used for tuning.

  status agrees                     7 of 9   (files with nothing left to the officer: 6 of 8)
  missing items found               14 of 14   (extra pending items: 7)
  rules named and flagged           5 of 7   (flagged, not named: 4)
  passed where the banker did not   0
  stricter than the banker          0
  notes left to the officer         1  (B03)
```

| File | Written by | Banker expected | Engine | Missing found | Rules named / flagged | Why they differ |
|---|---|---|---|---|---|---|
| B01 | banker | Query – Pending Documents | Query – Pending Documents | 2/2 | 0/0 | - |
| B02 | banker | Query – Pending Documents | Query – Pending Documents | 2/2 | 0/0 | - |
| B03 | banker | Not Eligible | Not Eligible | 4/4 (+3 extra) | 2/3 (+DB-HL-011) | DB-HL-004: Decision 2 (3 Dec): self-employed maturity age stays 70; age 68.6 passes; DB-HL-009: LTV is RBI's cap for home loans: never deviable; the options revise the loan amount instead; DB-HL-011: FOIR 70.7% found by the engine; not in the expected result (decision 4: ITR income / 12, no add-backs); notes left to the officer (DB-HL-001): the notes are longer than 1A's question allows and were cut; a check on cut notes is never passed |
| B04 | banker | Eligible | Query – Pending Documents ✗ | 2/2 | 0/0 (+DB-VL-005) | Anurag's decision 2 (4 Dec): keep the 3 Dec status rule - items missing make the file Query; DB-VL-005: Anurag's decision 1 (4 Dec): keep the car minimum score of 700; 695 needs a deviation |
| B05 | situation by Claude, verdict by Anurag | Not Eligible | Not Eligible | 0/0 | 1/1 | - |
| B06 | situation by Claude, verdict by Anurag; judge changed after its live result (1b3f636) - not an independent test of the judge | Eligible | Eligible | 0/0 | 0/0 | - |
| B07 | situation by Claude, verdict by Anurag | Eligible – Deviation Approval Required | Eligible – Deviation Approval Required | 0/0 | 1/1 | - |
| B08 | situation by Claude, verdict by Anurag | Eligible – Deviation Approval Required | Eligible ✗ | 0/0 | 0/1 | Anurag's decision (4 Dec, option b): maturity age on the youngest earning family member - the son, 61 against 70 - so no deviation is needed; DB-HL-004: Same decision: passes on the son's age |
| B09 | banker | Not Eligible | Not Eligible | 4/4 (+4 extra) | 1/1 (+DB-LAP-005, DB-LAP-008) | DB-LAP-005: Not checked when the expected result was written (Anurag, 7 Dec): the agricultural property already rejects the proposal; it should have been in the expected result; DB-LAP-008: Not checked when the expected result was written (Anurag, 7 Dec): the agricultural property already rejects the proposal; it should have been in the expected result |
