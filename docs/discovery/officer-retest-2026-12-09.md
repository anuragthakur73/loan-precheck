# Officer re-test, 9 Dec 2026 (the same 3 officers, 9 reports)

The three officers interviewed on 28 Nov ([notes](branch-interviews-2026-11-28.md)) each read three reports at
`ff2e73d`: first the loan file's facts alone (their own verdict, blind), then 1B's report. Criteria were fixed before
the first session. No names, no bank, no customer data; notes were typed up from the sessions and keep the essence of
what was said. Small sample (3 officers, likely one bank): directional, not proof.

| Officer | Files |
|---|---|
| O1 | F13 (pending valuation), F36 (FOIR, options), F04 (score deviation) |
| O2 | F17 (notes: clinic), F39 (LAP LTV), F01 (Eligible) |
| O3 | F19 (notes: possible shop), F08 (car finance limit), F12 (tenure + two deviations) |

## Results against the criteria
| Measure | Target | Result |
|---|---|---|
| Statuses an officer called wrong | 0 of 9 | **0 of 9** |
| Officer's blind verdict = 1B's | counted | 9 of 9 (with a limits card in hand) |
| Next step clear enough to act on today | at least 8 of 9 | 6 of 9 (3 "mostly") |
| Would run it before submitting | at least 2 of 3 "yes" | 0 yes, 3 maybe, 0 no (28 Nov: 0, 2, 1) |
| Minutes saved per file (their estimate) | — | 5 to 8 |

## What they asked for, and what changed (commit e996df5, 10 Dec)
- The evidence behind a pass (experience, months in the job, entry age) → "Also checked:" under the row.
- The arithmetic (FOIR, LTV, the car's 90% of on-road price, 48 × income) → "Working:" under the row.
- The new EMI and FOIR for each option → shown on each option.
- The excluded use named (F17) → the reason quotes the masked notes.
- "Pending Documents" when nothing is missing (F19) → shown as "Query – Officer to Confirm".
- "Submit" on a deviation file → "Send the file … for deviation approval".
- The draft-policy warning → the policies were approved in 1A (10 Dec).

Next: a re-run with one officer without the limits card, then officers from other banks.
