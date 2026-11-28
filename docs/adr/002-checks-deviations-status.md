# ADR-002: Code checks, deviations and status, read from the rules in force (1A /v1/rules)

Date: 29 Nov 2026 · Status: accepted (Week 7 S5) · Design: Project 1B design v0.3 (sections 1, 4, 5)

## Context
After completeness (ADR-001), 1B must say, for each policy check, pass / fail / deviation / pending, decide the
file's status, and say what change would fix a Not Eligible file. Officers trust only "the latest circular", so
every limit must come from the Demo Bank rule version in force on the file's date, not from 1B's code. The golden
files' expected results were written by hand (ADR-001), so they can grade this engine.

## Decision
1. **Rules from 1A, by date.** `precheck/rules.py` reads 1A's `GET /v1/rules` (ADR-022 in 1A): `SnapshotRules`
   from `rules_snapshot/<product>_<version>.json` (default; tests and CI run offline) or `LiveRules(base_url)`.
   `scripts/snapshot_rules.py` refreshes the snapshots from a running 1A (`/v1/health` lists the versions).
2. **Checks read params only** (`precheck/engine.py`). Home loan: DB-HL-003, -004, -005, -007, -008, -009, -010,
   -011, -012, -021. Car: DB-VL-002 … -009. Each returns status, observed, limit, and for a failure the excess and
   the `allowed` key that could cover it (`dev_key`: age_years, foir_pp, score_floor, income_below_min_pct,
   amount_above_max_pct, tenure_years, residual_life_years, income_multiple_pct). A missing fact gives `pending`.
   DB-HL-009 uses `value_basis` when the version has it (v1.1: lower of cost and the valuer's value; F13 is
   pending without a valuation). DB-HL-010 decides what counts as cost. NTC score → `needs_judgement`.
3. **Deviations in one place**, from the governance rule in force (DB-HL-030 / DB-VL-020): a failure becomes a
   deviation only if the rule is not in `prohibited_rule_ids`, its `dev_key` is in `allowed`, and the excess is
   within the allowed amount. More than `max_deviations` → the governance check fails. The approver comes from params.
4. **Status** (design order): pre-submission pending → Query – Pending Documents; else any fail → Not Eligible;
   else any deviation → Eligible – Deviation Approval Required; else Eligible. 1B never predicts approval.
5. **Fixes are re-checked.** Each failing check proposes one change (LTV: largest loan that fits a band on the
   value; maturity: tenure; tenure: maximum; car 90%: 90% of the on-road price without TCS). The engine applies it to
   a copy of the file and runs again; the fix is reported only if that failure clears, with the new status. Too many
   deviations: try the maximum tenure (removes a tenure deviation without touching the customer's profile).
6. **Every check cites** the rule's version, effective date, RBI reference and link, from the snapshot.

## Evidence (tests/test_engine.py, 130 tests in the repo, offline)
- All 19 golden results match: status, version, pending list, every check status, deviations, approver, fix rule
  IDs; fix values for 9 runs (Rs 30,00,000; Rs 64 lakh; 180 months; Rs 10.8 lakh twice; 360 months twice; 84
  months; Rs 56 lakh); every fix re-checks to Eligible or Deviation Approval Required.
- **Params drive the result** (9 mutation tests): e.g. remove `tenure_years` from v1.1 `allowed` → F11 becomes Not
  Eligible; raise `score_floor` to 695 → F04 Not Eligible; `max_deviations_per_loan` 3 → F12 Deviation; drop
  `value_basis` → F16 Eligible; add `tcs` to the car's on-road items → F14 Eligible.
- No Demo Bank number in the engine: an AST test allows only unit and rounding constants (0, 1, 2, 3, 12, 100,
  1200, -1, tolerances).
- Edge cases beyond the golden set: income 8% below the minimum (deviation in v1.1, fail in v1.0; 20% below →
  fail); experience shortfall not deviable; residual life 1 year short; stamp duty in cost up to Rs 10 lakh;
  co-applicant income in FOIR; NTC; car maturity 66 (not deviable; fix 72 months); car income multiple +4.7%
  (deviation); no policy in force; draft policy notice.

## Known limits
- DB-HL-003 v1.0 params list applicant types but not excluded constitutions (v1.1 does); the engine reads
  "individuals" from the rule text for v1.0 (noted on the check). Better: add the list to v1.0's params when v1.0
  is next revised.
- Judgement checks (DB-HL-001 purpose wording, DB-HL-002 ineligible properties) are not run yet: Week 8–9 via
  `/v1/answer`. Car and home-loan composite / floor / second-house rules (DB-HL-032 … 034) not yet checked.
- `LiveRules` is not exercised in CI (needs 1A running); the snapshot script's assert checks each version matches.
  *Addressed in Week 8 S2, below.*
- Age at maturity uses the primary applicant; DB-VL-003's "oldest earning co-applicant" basis is not applied yet.
- The engine and the golden files have the same author (Claude); the banker set (Anurag, 10 files) is the
  independent test.

## Week 8 S2 addendum (29 Nov 2026): live rules and the drift check
Offline snapshots are only safe if they still equal what 1A serves. Two tools, both run on the PC with 1A up:
1. **`python -m scripts.snapshot_rules --check`** writes nothing; compares every saved version with live
   `/v1/health` + `/v1/rules` and exits 1 on any difference: a version added or gone; status or dates (approving a
   draft counts: the "draft" notice must go); a rule added or removed; any field of any rule, reported at the exact
   path (`params.foir_bands[1].max_foir 0.55 saved, 0.58 live`), `content_hash` (text) and `params` first. Exit 0
   prints "no drift: 4 policy versions, 106 rules".
2. **`python -m scripts.live_golden`** runs all golden files through the LangGraph workflow with `LiveRules` and
   1A's real `/v1/mask`, compares each with its hand-written expected result AND with the offline report (must be
   identical), plus one live masking check (F07 with a name and PAN in the notes). Also run by
   `tests/test_live_rules.py` when `PRECHECK_API` is set (skipped in CI).
3. `LiveRules` asks once per (product, date) per instance (a Not Eligible file's fix re-checks no longer call 1A
   again) and refuses any `api` other than `v1`.

Evidence (Claude's sandbox, 1A `bank-policy-qa` bd20854 run with its own lock file, 29 Nov): `--check` no drift;
live golden 19/19, identical to offline, 3 GETs, 0.2 s; live masking replaced the name and PAN. Drift both ways:
a snapshot param edited (DB-HL-007 min_score 705) -> `--check` exit 1 naming it; 1A's own policy file edited
(DB-HL-011 FOIR band 55% -> 58%, 1A restarted) -> `--check` exit 1, and live golden 18/19: **F12 would have shown
"Deviation Approval Required" instead of "Not Eligible"** - the failure the check exists to catch. Both restored ->
no drift. Offline tests: 16 in `tests/test_live_rules.py` (each drift kind, exit codes, writes nothing, LiveRules =
SnapshotRules, one call per product and date, v2 refused); planted faults (ignore params / ignore status and dates /
no cache) -> 6 / 2 / 1 tests red.

Limits: the check runs only when someone runs it - CI cannot start 1A. A policy change in 1A therefore needs the
habit "refresh snapshots in the same sitting" (MY INFERENCE: a CI job in 1A that runs this check against 1B's
committed snapshots would close the gap; not built). `content_hash` covers the text only, which is why every other
field is compared too.
