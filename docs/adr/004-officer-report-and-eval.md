# ADR-004: The officer's report (Markdown + static HTML) and the eval script

Date: 29 Nov 2026 · Status: accepted (Week 8 S4) · Builds on ADR-002 (checks), ADR-003 (workflow)

## Context
Until now 1B printed a terminal summary in code-speak (`DEV DB-HL-011 v1.1.0 57.1 (limit 55.0) … (foir_pp 5)`). A
branch officer needs a page they can read in a minute and attach to the file. The three officers interviewed on
28 Nov asked, unprompted, for "a list of pending checks" first, and checked policy from memory. Separately, "19/19
golden results" says nothing about the two failures that hurt a branch: a file sent with something missing, and a
file shown as fine when it is not.

## Decision: the report (`precheck/report.py`)
1. **One view, two renderings.** `view(report, policy, answers)` turns the engine's report into plain data;
   `to_markdown()` and `to_html()` only lay it out, so they cannot disagree (tested on all 19 runs).
2. **The officers' order:** status and what to do next → **1. pending before submission** (item, rule that needs it;
   before-disbursement items listed apart) → **2. policy checks** (rule, title, result, value on the file, limit as
   "at least / at most", version and date in force, RBI paragraph) → **3. deviations: approval required** (value,
   limit, how far the rule allows, approver; "does not predict whether it will be approved") → **4. what would make
   it eligible**, each change re-checked → the officer's own answers during the check (audit trail).
3. **Words, not codes.** Approver `regional_credit_head` → "Regional Credit Head"; deviation keys → "up to 5 percentage
   points above the cap"; the engine's "home_loan policy v1.1.0 is a draft" → "Policy v1.1.0 is a draft: not yet
   approved by the bank…"; income shown "a month" or "a year (ITR)" according to which minimum the rule applied.
   A test fails if any snake_case code reaches the text an officer reads.
4. **Static HTML**, no scripts, no external files, prints on A4 (decision 3, 28 Nov: static before Streamlit).
   Deterministic (no timestamp), so `docs/reports/` (F01, F04, F12, F13, F08 car: one per status) is rebuilt in
   CI by `scripts/build_reports.py` and must match the committed files.
5. CLI: `python -m precheck FILE --report DIR` writes `DIR/<id>.md` and `.html`; `--no-ask` answers "not yet" to
   every question (batch use).

## Decision: the eval (`eval/run_eval.py`)
Runs every golden file through the workflow (officer: "not yet"), with snapshot rules or `--api` live, and reports:
1. **Missed pending items** — expected pending item not listed. Target 0.
2. **Wrongly passed files** — status more favourable than expected (Eligible or Deviation when it is Not Eligible or
   Query; Eligible when it needs a deviation). The other direction (too strict) counts against status accuracy
   only. Target 0.
3. Check accuracy, 4. status accuracy, 5. results citing version + date + rule link (target 100%).
Also: extra pending items (false alarms), deviations + approver, fixes, and **how many golden files a banker has
reviewed**, printed next to the numbers with "do not quote these numbers yet" while it is below 16 of 16.
Exit 1 if 1 or 2 is above 0 or 5 is below 100%: a CI step, with the table on the run's summary page.

## Results (29 Nov, Claude's sandbox)
- Eval, snapshot rules and live 1A (bd20854) alike: missed pending **0 of 3**, wrongly passed **0 of 19**, checks
  201/201, status 19/19, cited 201/201; extra pending 0; deviations + approver 19/19; fixes 19/19. Reviewed 0 of 16.
- Tests: 60 in `tests/test_report_eval.py` (244 in the repo, offline). Planted faults, each reverted: HTML drops the
  limit column → 20 red; approver lost from the deviation table → 5; eval counts only "Eligible" as passed → 1;
  residual life shown as a maximum → 3.
- HTML pages viewed in a headless browser (F12, F08, F13): fixed rule IDs and rupee amounts wrapping, `extended_warranty`
  style notes, and a long repeated "no RBI paragraph" label.

## Known limits
- **The eval grades the code against its own author's expectations.** All 19 expected results are Claude's; none is
  reviewed yet. And the metric that matters most has only **3** pending items to miss (F07: 1, F13: 2) — no golden
  file is missing a document. S5's car files and the banker set should add files with missing documents and facts.
- **RBI links are page-level.** `/v1/rules` gives `rbi_ref` (direction + para) but not the clause URL; the clause
  text-fragment links live in 1A's search index. The report links the RBI direction's page and names the paragraph.
  Better: 1A adds a clause link to `/v1/rules` (an additive `/v1` field; needs the parsed RBI text, which is not in
  1A's repo). The two RBI page URLs are copied from 1A's `data/sources.yaml`; a test compares them when 1A is next to
  this repo.
- Rule links open the policy YAML on GitHub `main`, not the exact rule or version.
- Approver titles are made from codes (`regional_credit_head`); a code naming an unusual role would need a mapping.
- Not yet read by an officer: Anurag's 10-minute test of the F12 and F13 reports is the S4 done-when.

## 1 Dec 2026: Anurag's 10-minute read (F12, F13, F17, F19)
All four statuses right; words, limits, deviations and fixes fine; nothing to cut. Three findings, fixed:
1. **Not Eligible did not say why or what next (F12, F17).** The box gave one generic sentence ("a check fails … or there
   are more deviations than allowed. Section 4 shows a change …"), and F17 has **no section 4** (no change of figures
   fixes an excluded use). The box now lists each reason in words (one per failing check, with the value and limit, or
   the model's reading of the notes for a judgement check, or "3 deviations; DB-HL-030 allows at most 2") and a bold
   **Next step**: the re-checked fix ("Bring the deviations down to 2: a tenure of 30 years leaves 2 … re-checked, this
   gives Eligible – Deviation Approval Required"), or "do not submit; no change to the loan figures makes this file
   eligible".
2. **The model's reason was cut off (F19).** The excerpt showed the start of the answer, which restates the rule; the
   reason came later. Reports now show the model's reasoning about the notes (sentences that mention the notes or the
   officer), in the check note, the "Notes read by the model" table and the confirm row.
3. **"Officer to confirm" did not say what to confirm.** The row showed the rule's title under "Question"; it now says
   what to confirm ("How the property will be used (any part for business or a shop?) and that it is not in an
   unauthorised colony"), why it is open, and the next step (confirm with the applicant, add it to the notes, run again).
Tests: one reason per failing check on every Not Eligible golden run; "section 4" named only when a fix exists.
Anurag re-read the three rebuilt reports: next step clear in all three; rule codes in the next step replaced by names
("leaves 2 (credit score and FOIR)"), his choice.

## 7 Dec 2026 (Week 9 S3): the banker set's own score
`python -m eval.banker` scores the banker files (written by Anurag, design section 7) against the result he wrote
**before any run** (`banker/expected.json`, transcribed from his forms; a later decision that changed the policy is
named as the reason for a disagreement, never folded into the expectation). Measures: status agreement (also counted
over the files with nothing left to the officer), missing items found and extra, rules named and flagged and rules
flagged but not named, **passed where the banker did not** (the costly direction), stricter than the banker, notes
left to the officer. **Not a gate**: always exit 0; CI only checks `banker/RESULTS.md` is current, so any change to a
banker result shows in the diff. Live answers for files with notes go to `banker/recorded_answers.json`, separate from
the golden recording. First result (offline, no recorded answers): status 4 of 8 (3 of 5 decided), missing items 10 of
10, passed where the banker did not 0.
