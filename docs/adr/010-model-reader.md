# ADR-010: The model reader for salary slips (Project 2)

Date: 17 Dec 2026 · Status: accepted (Week 15 S2); first live run 17 Dec 2026: 450 of 450 values right (30 slips,
3 runs), USD 0.00025 a slip. Those slips turned out too easy to tell good from very good: see ADR-011 · Builds on ADR-009

## Context
ADR-009 keeps a reader's values apart from the officer's. This adds the first reader: a model that looks at the image. The
second (open-source OCR with rules, S3) will be compared with it on the same 30 slips.

## Decision
1. **Claude Haiku 5.5 with structured output** (`precheck/readers.py`): the schema has exactly five text fields, each of
   which can be null. A reply with any other shape, a refusal or a cut-off reply counts as a failed read. The model is fixed in the
   code, not a setting: another model needs its own accuracy run and prices.
2. **The model copies, code converts** (`precheck/slip_text.py`). It gives each field as printed ("Rs. 1,18,000.00",
   "11/07/2022") and code makes the value: Indian commas, day-first dates, month names. The OCR reader will use the same
   code, so the comparison is about reading. What is not clearly one value (misplaced commas, two figures, an impossible
   date) becomes a blank: a blank makes the officer look, a wrong figure may be waved through.
3. **A failed read never blocks the officer.** The slip is kept with the reason (no key, switched off, timeout) and he
   types the fields. It is not counted as a misread.
4. **Off by default.** `LOANPRECHECK_READER=model` turns it on. **The whole image goes to the model provider, name and PAN
   included**: 1A masks text, not pictures. Synthetic slips only. A real bank would need a model in its own environment, OCR on its
   own servers, or redaction first; the S3 comparison is meant to show what that costs in accuracy.
5. **Kill switch per component** (`precheck/killswitch.py`): `KILL_SWITCH_MODEL_READER`, or `KILL_SWITCH` for all, as a
   variable or a file in the repo folder; read before each call, no restart. *Since Week 16 S2 (ADR-015) it stops the slip
   reader only; the ITR reader has `KILL_SWITCH_ITR_READER`.*
6. **An upload that would be refused is never sent** (stale version, same image twice, too many slips, not an image).
7. **Each read records** model and prompt version, time, tokens and cost, on the application.

## Measuring it
`python -m eval.slips --record --repeat 3` reads the 30 slips three times and keeps every reply; `python -m eval.slips` scores
it offline. It counts right, wrong, blank and made-up values per field; by clean, scanned and dim image; whether repeats
agree; cost and time. It also asks what would happen **if the officer accepted everything**: how many sets would put a
wrong figure in the file. No accuracy is claimed until a live run is recorded.

## Consequences
- `tests/test_readers.py` uses a stand-in model, no network; 22 planted faults each fail a test.
- `anthropic` joins the requirements, at 1A's version. The browser demo and 1B are untouched.

## Limits
- Invented layouts are tidier than real slips: the result will be accuracy on synthetic slips, nothing more.
- If the model gives the wrong line as the employer (the employee's name, say), code can't tell. A PAN or Aadhaar number is
  dropped; a name is not. The officer sees it at the confirm step.
