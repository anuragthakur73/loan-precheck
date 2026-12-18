# ADR-012: The mock credit bureau and the officer's decision on each loan (Project 2)

Date: 17 Dec 2026 · Status: accepted (Week 15 S4; banker decisions 18 Dec 2026, S4b) · Builds on ADR-008, ADR-009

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

## Banker decisions (Anurag, 18 Dec 2026; S4b)
- **The five reasons and the 30 days are Demo Bank's**, as built.
- **A guarantee is not the customer's EMI while the borrower pays.** It is shown, not asked about and not counted. Once the bureau
  shows it overdue, it is a loan to decide like his own. (Mock case `guarantor_overdue` added.)
- **A co-applicant's score meets the same rule as the primary's**, in all three products (1B's engine, `_scores`): below the
  deviation floor declined, in the band a deviation (not for LAP), no credit history as the product allows. The worst score
  decides; a co-applicant's score is now a pending item when missing. No golden or banker result changed: every co-applicant in
  them already scores 700 or more.

## Limits and open questions
- The code can't see a closure letter or a dispute: those two reasons rest on the officer's word, and are in the event log.
- A real bureau pull needs the customer's consent and leaves an enquiry on his record; the mock models neither (Week 16).
- A figure the officer types over after confirming is recorded as typed, but nothing stops him. For the audit view (Week 16).
