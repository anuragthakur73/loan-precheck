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
  *DB-HL-032 … 034 addressed in Week 9 S4, below.*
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

## Week 8 S5 addendum (1 Dec 2026): car age basis, car golden files to 11, a policy finding
1. **DB-VL-003 counts the oldest earning applicant.** The rule text: "fully repaid by age 65 for salaried applicants
   and by age 70 for self-employed applicants, counting the age of the oldest earning co-applicant whose income is
   used". The check read only the applicant's age. It now reads `params.age_basis` (`oldest_earning_co_applicant`):
   the oldest of the applicant and every co-applicant whose income is counted, with the limit for **that person's**
   type (MY INFERENCE where the text is silent: a self-employed co-applicant gets 70); the entry age (21) stays the
   applicant's. A missing age of an earning co-applicant → pending. The tenure fix is offered only if it leaves at
   least the 12-month minimum (DB-VL-009). Without `age_basis` in the rule, the applicant alone counts (tested).
2. **Seven car golden files (F21–F27), 11 in all**, by hand from the DB-VL text, numbers computed outside the engine:
   self-employed vintage 1.5 years (NE, no fix); spouse's income lifts the applicant over Rs 3 lakh (Eligible); score
   685 (deviation, Regional Credit Head); loan 12% over 48 x income (NE); accessories, extended warranty, maintenance
   package and TCS on the invoice, loan exactly 90% of on-road (Eligible); electric car 84 months (Eligible); spouse
   co-applicant 61 (NE on DB-VL-003; fix 48 months → Eligible — the applicant alone would be 50 and pass). The plan
   said six; F27 is the seventh, for the age basis. `golden/build.py` `numbers` (the tests' independent figures) now
   counts every earner's income and the oldest earner's age, as the rule text does.
3. **Finding for the Demo Bank car policy (for Anurag, as policy owner): DB-VL-006's income multiple never binds.**
   At 9.5% over 84 months, a loan of 48 x NMI has an EMI of about 78% of NMI (72% at 7%); DB-VL-008 caps FOIR at
   50-60% (+5 points by deviation). The most anyone can borrow at 60% FOIR is about 36.7 x NMI. So FOIR always fails
   first, and the 48x multiple (and its 10% deviation) can never be the only failure (F24 shows both failing).
   Options: lower the multiple to what FOIR allows (~30-36x), or drop it and rely on FOIR. MY INFERENCE; real banks
   often keep both for different income definitions — check with the head-office interviews.
4. **"No fix" wording no longer overclaims.** A Not Eligible file without a re-checked fix said "No change to the loan
   figures makes this file eligible" — true for an excluded use (F17), false for FOIR far over (F24), where a smaller
   loan may help. That sentence is now kept for judgement-rule failures only; otherwise "The pre-check has no
   re-checked change to suggest for this file". Loan-reduction fixes for FOIR and the income multiple: Week 9 candidate.
5. Schema: `vehicle.maintenance_package` (DB-VL-007 lists it as not financed; the file had no field for it).
Evidence: 408 tests (13 in `tests/test_car_s5.py`); eval 30 runs: 0 missed, 0 wrongly passed, 346/346, 30/30.
Planted faults: applicant's age only (the old behaviour) → 14 red; limit by the applicant's type → 1; fix below the
minimum tenure → 1; co-applicants whose income is not used counted → 1.

## 2 Dec 2026: Anurag's golden-file review (26 of 28 agreed) and what it changed
Recorded in `golden/reviews.csv`. Three judgement calls: F17 DB-HL-001 **pass** (buying a residential property
satisfies the purpose; the clinic is DB-HL-002's); DB-VL-003 for a co-applicant of another type: **that person's own
limit** (as built in S5); F20: DB-HL-002 **pass** on the notes, **but the officer should always confirm the colony**.
Two changes followed:
1. **No tenure deviation in home-loan v1.1** (F11). Anurag: tenure "is not deviable as per RBI". Claude found no RBI
   rule capping home-loan tenure for commercial banks (RBI's 20-year limit in the Master Circular on Housing Finance is
   for urban co-operative banks), so the change is recorded as **the bank's choice**, not as an RBI rule. In 1A,
   DB-HL-030 v1.1 loses `tenure_years` and lists DB-HL-012 as not deviable (circular and ADR-022 amended by hand);
   `rules_snapshot/home_loan_1.1.0.json` refreshed from the changed API (`--check` named the three differences first).
   Effects: F11 on 15 Jan 2027 Not Eligible (fix 30 years → Eligible); F12 Not Eligible with tenure as a fail and two
   deviations (fix 30 years → Deviation Approval Required). F12 no longer has three deviations, so **F28** (score 690,
   FOIR 61.7%, age 66: three deviations, none of them tenure) keeps "at most two" covered. The deviation-count fix
   only ever trimmed a tenure deviation, so no file gets one now. **LAP follows the same decision** (Anurag, 2 Dec):
   DB-LAP-019 loses `tenure_years`, DB-LAP-009 joins its no-deviation list; `lap_1.0.0.json` refreshed (1B has no LAP
   checks yet - Week 9). F12 re-reviewed and F28 reviewed on 3 Dec: both agreed (28 of 28).
2. **The colony is a required fact** (`property.colony_authorised`: authorised, or regularised with charges paid).
   Missing → listed as pending (rule DB-HL-002) and **asked by the workflow**, like the credit score; "no" → DB-HL-002
   fails **by code** with no model call (F18 now); "yes" → the check goes on (sanctioned plan, then the notes). Every
   home-loan golden file states it. The judgement question is unchanged, so the live recording still matches.
Report fixes found on the way: a non-deviable failure (tenure under v1.1) said "beyond the deviation DB-HL-030 allows" —
the report now asks the rule in force whether the check is deviable; F28 (only the deviation count fails) would have
said "No change to the loan figures makes this file eligible" — that sentence now needs a judgement failure.
Evidence: 426 tests; eval 31 runs: 0 missed, 0 wrongly passed, 359/359, 31/31; planted faults (officer's "no"
ignored / missing colony passes / colony not asked / "beyond the deviation" wording / F28 claim) → 4 / 1 / 2 / 3 / 1 red.

## 3 Dec 2026: F12 and F28 agreed; the report should suggest options (Week 9)
Anurag agreed F12 and F28 and asked that the report **suggest options such as a change in tenure or closing an
existing EMI**. Today the fix step tries one change per failing rule (DB-HL-012 → 30 years; LTV → a smaller loan), so a
file that fails only on the number of deviations (F28) gets "no re-checked change to suggest", although a 19-year
tenure (age 65 at maturity, FOIR 62.6%) leaves two deviations. Planned for Week 9: generate options on the loan
figures and the existing obligations, re-check each one through the same engine, and show only those that improve the
status; the report never chooses for the customer.

## 3 Dec 2026: banker file B03 and three decisions
B03 (Anurag's, `banker/README.md`): self-employed applicant with one year of ITR, salaried spouse new to credit,
under-construction flat, LTV 97.4%, FOIR 70.7%, several documents missing. Engine at 315ab37: **Query** (missing items
first). Anurag: **Not Eligible**. Recorded before any change; then Anurag decided:
1. **A failure makes the file Not Eligible even with items missing** (option b). Collecting documents cannot cure LTV
   97.4%; telling the officer to collect papers and re-run sent him after a file that cannot pass as filed. The missing
   items are still listed and the next step ends "Also collect the items in section 1". Invariant, so that no failure
   is curable by a missing item: **a check fails only on facts on the file**; a shortfall the customer can still cure
   is `pending` (DB-HL-005 below). `status_of`: fail → NE; pending → Query; confirm → Query; deviation → DEV.
2. **Self-employed maturity age stays 70** (DB-HL-004). B03 at 68.6 passes; no change.
3. **ITR for 1 year is deviable** (DB-HL-030 v1.1, `itr_years_short: 1`; 1A, not in v1.0): the officer first asks for
   the second year's ITR (new field `applicants[i].second_itr_obtainable`, asked by the workflow when the primary
   applicant has exactly 1 year); yes → the ITR is pending; no → deviation (Regional Credit Head), and the 2-year ITR
   document is no longer listed. Two years short, or ITR short with income below the minimum → failure.
4. FOIR for a self-employed applicant: annual ITR income ÷ 12, no add-backs (Anurag: "don't consider these options").
Also from B03: a re-checked fix that clears one failure but not the file now says what still fails ("re-checked, this
clears the LTV failure, but FOIR still fails"), and section 4 is "Changes to the file, each re-checked" (it was "What
would make it eligible", untrue when no change does). Golden files F29 (decision 1), F30 and F31 (decision 3); B03
itself is never used to tune or test the engine. Planted faults: old status order → 11 red; unasked ITR treated as
answered → 4; ITR never deviable → 12; no reminder to collect → 1; ITR document always required → 13; what still
fails dropped → 1.
F29–F31 reviewed by Anurag on 3 Dec: all three agreed (31 of 31). Preparing the review, Claude found DB-HL-005's
self-employed result printed as code ("vintage 5.0, itr 1"); it now reads "5 years in business and ITR for 1 year".
**LAP follows decision 3** (Anurag, 4 Dec): DB-LAP-019 allows ITR for 1 year instead of 2 for a self-employed
applicant who cannot produce the second year's (1A); `lap_1.0.0.json` refreshed (`--check` named the three
differences first). 1B has no LAP checks yet (Week 9): they will start from this rule and ask the same question.

## 4 Dec 2026: banker file B04 (car)
B04 (`banker/README.md`): car loan, score 695, bank statements (4 of 6 months) and income proof (2 of 3 salary slips)
missing. Engine: Query, both missing items found, score 695 a deviation (DB-VL-005: 680-699 need approval). Anurag
expected Eligible with no deviation. Decisions: (1) **keep the car score rule** (700; 680-699 by deviation); (2) **keep
Query** when items are missing and nothing fails (3 Dec rule); (3) **a Query file says what remains once the items
are in**: "Once they are in, the file still needs a deviation approval for credit score from the Regional Credit Head
(section 3)" - the B03 lesson applied to deviations. Golden F32. Planted fault (sentence dropped) -> 1 red.

## 4 Dec 2026: banker file B08 - whose age decides the maturity limit
B08 (`banker/README.md`): father 58, pension-earning, primary applicant (property in his name), with his son 31,
self-employed, as an earning co-applicant; Rs 35 lakh over 30 years. Engine at 3f635f4: **Not Eligible** (DB-HL-004:
the applicant, 88 at maturity, against 70; the deviation allows 72). Anurag expected **Deviation Approval Required**
(the son's income counted). Decision (option b, Anurag): **the age at maturity is tested on the youngest of the
applicant and the earning co-applicants who are a son, daughter, father, mother or spouse, against that person's own
limit**; same for car loans (replacing the 2 Dec "oldest earning co-applicant"). 1A: DB-HL-004 v1.1 and DB-VL-003
v1.0 get `age_basis: youngest_family_earner` and `family_relationships: [son, daughter, parent, spouse]` (the schema
has `parent` for father or mother and `spouse` for wife or husband - both count, Anurag 4 Dec); home loan v1.0
(approved) unchanged; **LAP follows** (Anurag, 4 Dec: DB-LAP-003, same params; 1B's LAP checks come in Week 9). Claude's defaults, open to overturn: **any other earning co-applicant** (brother,
grandchild, other) is still tested on his or her own age, for home loans too (before, home loans tested the applicant
only); a co-applicant whose pension is not stated gets the lower salaried limit (65), never the pension limit. B08 now:
Eligible (the son, 61 at maturity, against 70 self-employed). Anurag's income method (salary until retirement, then
the pension) is not built: worked by hand, FOIR after the father retires is about 26.7%, within 60% - a Week 9 item
with "check each earner against DB-HL-005". Golden: F27 changed (Not Eligible → Eligible, re-review), F33 (brother),
F34 (father and son, two dates). Planted faults: family ignored → 15 red; non-family not tested → 14; oldest instead
of youngest → 16; an unstated pension given the pension limit → 1.
F27 (re-review), F33 and F34 agreed by Anurag on 4 Dec (34 of 34); "sibling" stays as the report's word.

**Minimum income for the younger relative (Anurag, 4 Dec): the same as the applicant's.** A relative's age is used only
when his or her OWN income meets the minimum in the product's income rule (`age_basis_min_income_rule`: DB-HL-005,
DB-VL-004, DB-LAP-004). Claude's readings, confirmed by Anurag on 4 Dec: income only (not experience, years in business or ITR
years); no 10% income deviation for this purpose; not combined with another person's income (car too); a relative below
the minimum neither helps nor hurts; an income not yet known makes the check pending. The expected results of F27, F33,
F34 and B08 do not change (B08: the son's Rs 5,50,000 against Rs 3,60,000).

## Addendum (Week 9 S4, 8 Dec 2026): home loan v1.1 rules DB-HL-032 … 034
Built as Anurag decided on 8 Dec (all four of Claude's proposals accepted):
- **DB-HL-032, plot plus construction.** The cost is the plot price plus the bank valuer's construction estimate;
  stamp duty and registration on the plot are not asked and not counted (DB-HL-010 says so for the composite case).
  DB-HL-009's band applies to that combined cost (not the v1.1 "lower of cost and market value", since the estimate
  is already the valuer's). The plot part's cap is **worked out by 1B and shown, not asked** (the split is fixed at
  sanction): "at most Rs X against the plot (Y% of the plot price), disbursed first; the rest in stages (DB-HL-026)".
  DB-HL-032 is therefore never a failure on its own; the LTV result stays on DB-HL-009. Golden F49 (the rule's own
  example, Eligible) and F50 (87.3%, Not Eligible; option Rs 44 lakh).
- **DB-HL-033, one floor.** New property type `builder_floor`; two officer confirmations, asked when missing: the floor
  has its own registered sale deed with an undivided share in the land; it has independent access. Either "No" fails,
  not deviable; the sanctioned plan stays with DB-HL-020. Golden F51 (Eligible), F52 (no separate deed: Not Eligible,
  no option).
- **DB-HL-034, second house on the same land** (purpose `construction`; the officer confirms whether the land already
  has a house). **Another lender** holds the land: Not Eligible as submitted, with the takeover as the next step - a new
  `advice` on the check, shown in the Not Eligible box, because 1B cannot re-check a takeover. **Demo Bank** holds it:
  the officer enters the existing loan's outstanding and the valuer's value of the land and both buildings; both loans
  together must be within the DB-HL-009 band for their total; a failure offers a smaller new loan (re-checked; the
  amount lever now covers DB-HL-034). The existing EMI already counts in FOIR. Golden F53 (82.9%: Not Eligible; option
  Rs 26 lakh), F54 (other lender).
- Report: a failed check whose result is words, not a figure, now reads "X; Demo Bank requires Y" instead of
  "X on the file against Y".
- Claude's choices, open for Anurag: the three new rules ask their facts on any policy date (v1.0 has no such rules;
  the facts are about the file); under v1.0 a composite loan's LTV is also taken on plot plus estimate; a "construction"
  file with no answer on an existing house is pending; a second house elsewhere (not on the same land) needs nothing
  beyond DB-HL-001 purpose and FOIR.
