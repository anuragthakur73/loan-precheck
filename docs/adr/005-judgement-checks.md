# ADR-005: Judgement checks (DB-HL-001, DB-HL-002) through 1A /v1/answer — never a guess

Date: 29 Nov 2026 · Status: accepted (Week 8 S3) · Builds on ADR-002 (checks), ADR-003 (workflow), ADR-004 (report)
Decision 2 of the Week 8 plan (Anurag, 28 Nov): judgement checks reuse 1A's `/v1/answer` (one place for citations and
the answer validator), not a separate 1B prompt.

## Context
Two home-loan rules cannot be checked from numbers. DB-HL-001 lists eligible purposes; DB-HL-002 says Demo Bank does
not finance property in an unauthorised colony (unless regularised and charges paid), property without a sanctioned
plan, or a residential property the applicant intends to use commercially. The file's fields cover part of this
(purpose code, sanctioned plan); the rest is in the officer's free-text notes. A model can read notes; it can also
be wrong, and in Week 7 its labels drifted between runs. A check that passes a file wrongly is the worst outcome
(ADR-004 metric 2).

## Decision
1. **Code first, model only when needed** (`engine.hl_checks`). DB-HL-001: purpose missing → pending; not in the
   version's `purposes` → fail; else pass, or `needs_judgement` if there are notes. DB-HL-002: sanctioned plan not on
   file → pending; else pass, or `needs_judgement` if there are notes. No notes → no model call.
2. **One `/v1/answer` call per judgement check** (`precheck/judge.py`, graph node `judge` after `checks`). The question
   names the rule, gives the file's purpose and property type, quotes the **masked** notes (masked at intake, and
   1A masks every question again), asks the rule's yes/no question and says "Start your answer with Yes, No or
   Unclear. Answer Unclear if the notes do not say enough to decide." Notes are cut to fit 1A's 1,000-character limit
   and the cut is recorded.
3. **The verdict, asymmetric on purpose:**
   - **fail** — the answer starts "No" and cites the rule at the version in force (a "No" stops the file: safe side);
   - **pass** — starts "Yes", cites the rule at the version in force, and nowhere in the answer states a condition
     (if, unless, provided, subject to, depends, assuming, as long as) or doubt (unclear, not enough, does not say),
     and the notes were not cut;
   - **needs_judgement** — everything else: Unclear, a condition, a refusal, no citation of the rule or the wrong
     version, 1A in search-only or clarify mode, 1A down or erroring, no 1A client.
   The whole answer is scanned, not the first sentence: 1A often writes "Yes." alone and the condition next. "May" is
   not a condition: the rules themselves say "a home loan may be used to …".
4. **needs_judgement on a judgement rule = "officer to confirm"**, and the file is **Query**, never Eligible
   (`engine.confirm_of`, `status_of`). Order: missing item → Query; any failure → Not Eligible; officer to confirm →
   Query; deviation → approval required; else Eligible. (The NTC score's `needs_judgement` is credit's call and keeps
   its Week 7 meaning.) A failed DB-HL-001/002 has no "fix": no change of figures makes an excluded property eligible.
5. **Report:** "Officer to confirm before submission" in section 1, with the reason; a "Notes read by the model"
   table (result, start of the answer, citations, cost) and the file's model cost.
6. **Golden files F17–F20** (expected results written by hand from the rule text): F17 clinic in a residential flat →
   DB-HL-002 fail, Not Eligible; F18 unauthorised colony, charges unpaid → fail, Not Eligible; F19 "part of the
   ground floor could be let to a shop … not decided" → needs_judgement, Query (officer to confirm); F20 buyer will
   live there → pass, Eligible. All 16 earlier files now also expect DB-HL-001 and DB-HL-002 = pass (no notes).
   *Changed from the plan:* its example "renovation of a house financed elsewhere" is governed by **DB-HL-034**
   (a house mortgaged to another lender: takeover required), which 1B does not check yet; as a DB-HL-001/002 file it
   would have recorded a wrong "Eligible". F19 (undecided use) tests the officer-to-confirm path instead.
7. **Recorded answers for CI.** `eval/recorded_answers.json` holds `/v1/answer` responses by question, so CI and the
   offline eval run F17–F20 with no keys. `python -m eval.run_eval --api … --record` replaces it from a live 1A;
   `--repeat 3` reports whether verdicts agreed across runs. **The first recording is SYNTHETIC** (written by Claude
   in 1A's style; no API keys in Claude's sandbox): the eval prints the source, reports show "[synthetic example,
   not model output]", and a test fails if a question no longer matches the recording.

## Evidence (29 Nov, Claude's sandbox)
- Offline eval, 23 runs: missed pending 0 of 4, wrongly passed 0 of 23, checks 283/283, status 23/23, cited 283/283;
  8 model calls (synthetic answers, USD 0.0011 each as recorded). **The judgement numbers test the plumbing, not the
  model**, until a live recording exists.
- Against the real 1A (bd20854) with no API keys: `/v1/answer` → HTTP 500; all eight judgement checks became
  "officer to confirm", every notes file Query, nothing passed; the 19 runs without notes still matched.
- Tests: 36 in `tests/test_judge.py` (303 in the repo): the verdict table (11 answers), citation/version/mode cases,
  cut notes, question length, no notes → no call, one call per rule, notes reach `/v1/answer` only masked, 1A down /
  Unclear / no client → officer to confirm, confirm outranks a deviation, code decides without a call (no sanctioned
  plan; purpose removed from params), each notes golden file with the recording, recording matches the questions,
  golden notes hold no personal data. Planted faults: any rule version accepted → 2 red; hedge checked in the first
  sentence only → 1; judge step passes without asking → 21; deviation outranks confirm → 1; refusal counted as pass → 1.

## Known limits
- **No live model answers yet.** Run on the PC: `python -m eval.run_eval --api http://127.0.0.1:8000 --record
  --repeat 3`. Expect some needs_judgement where the synthetic recording says pass/fail: that is the safe direction,
  and the reason to read before changing a question.
- F17's DB-HL-001 is debatable (purchase of a flat is an eligible purpose; the commercial use is DB-HL-002's), so the
  model may say No for DB-HL-001 too: the status is Not Eligible either way; check accuracy would show it. Anurag's
  review decides the expected value.
- `/v1/answer` searches the index; a stale index can serve an older rule text. The version check catches a wrong
  version, not a same-version text change (1A's api_smoke freshness report does).
- 1A `/v1/answer` returns an unhandled 500 when keys or Qdrant are missing; 1B treats it as unavailable, but 1A
  should return 503 with a reason, as `/v1/mask` does (1A follow-up).
- DB-HL-034 (second house / existing charge), DB-HL-032 and DB-HL-033 are still not checked; car and LAP judgement
  rules not yet.
