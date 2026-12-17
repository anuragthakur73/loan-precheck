# ADR-012: The mock credit bureau and the officer's decision on each loan (Project 2)

Date: 17 Dec 2026 · Status: proposed (Week 15 S4) · Builds on ADR-008, ADR-009

## Context
Score and existing EMIs are typed today. Project 2 takes them from a bureau report. The risk is not reading the report but
**what happens to each loan on it**: every EMI that does not reach the file makes FOIR look better.

## Decision
1. **A mock, and only a mock** (`precheck/bureau.py`, `mock_bureau.json`): 10 invented reports, the same every time, chosen by
   name or by application id. No name, PAN or account number; `ref` is an invented id.
2. **Pulling changes nothing in the file.** The officer decides **every open loan**: counted, or left out for one of five reasons
   (closed since, taken over by this loan, reported twice, joint and counted with the other applicant, not the customer's).
   No default and no free text. Where code can check a reason, it does: "taken over" needs a takeover
   purpose, "reported twice" needs another loan of that kind counted, "other applicant" needs it counted there.
3. **Then four facts go in**, sourced `bureau`: score, total EMIs, the loans one by one (so 1B's options can close them one
   at a time), card outstanding. The officer can enter an EMI from the loan statement and add loans the report lacks.
4. **A joint loan is counted once per application.** The engine adds EMIs over all applicants, so a husband and wife's loan on
   both reports would count twice. If the report that counted it goes, the other applicant's "counted there" no longer holds.
5. **A pulled report can't be ignored.** No pre-check while a report is undecided, out of date, or leaves a joint loan counted
   nowhere. To go without it, discard it; that is an event.
6. **A typed loan never drops out quietly.** If the file has one the report lacks, confirming is refused until it is added or
   the officer clears it himself.
7. **Report age:** at most 30 days before the file's date. Changing that date means confirming again.
8. Discard, new pull, date change: the facts leave the file, as for slips. Kill switch: `KILL_SWITCH_BUREAU`.

## What the officer is told, with no rule behind it
Late payments, guarantor loans, two loans that look like one, a missing EMI, a typed EMI total that differs, and **a
co-applicant's score: the pre-check tests the primary applicant's score only.**

## Consequences
- 1B's engine, `LoanFile`, CLI and browser demo are untouched. Golden F36 filled from the bureau gives the same report as typed.
- `tests/test_bureau.py`; 40 planted faults each fail a test. Two design gaps were found that way: a typed loan
  could be dropped when the report did not show it, first by total, then by kind.

## Limits and open questions
- The 30 days and the five reasons are Claude's, not Demo Bank policy. To be reviewed by the banker, with: does a guarantor's EMI
  count, and must a co-applicant's score meet the minimum?
- The code can't see a closure letter or a dispute: those two reasons rest on the officer's word, and are in the event log.
- A real bureau pull needs the customer's consent and leaves an enquiry on his record; the mock models neither (Week 16).
- A figure the officer types over after confirming is recorded as typed, but nothing stops him. For the audit view (Week 16).
