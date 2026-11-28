# ADR-003: The pre-check as a LangGraph workflow, with a human-in-the-loop pause and a checkpointer

Date: 28 Nov 2026 · Status: accepted (Week 8 S1) · Design: Project 1B design v0.3 · Builds on ADR-001, ADR-002

## Context
ADR-002 gives a tested engine: one call, one report. A branch officer works differently: files arrive in stages,
and the commonest gap is one fact the officer can supply on the spot (a bureau score, the stamp-duty amount). Asking
for it, waiting, and carrying on is the "agent" part of 1B, and interviewers will ask how it pauses, where the state
lives, and how a resumed file is kept honest. Officers' notes are free text and can hold a customer's name or PAN.

## Decision
1. **Graph** (`precheck/graph.py`, LangGraph 1.2.24, same pins as 1A):
   `validate → completeness → [ask_officer → validate → completeness]* → rules → checks → report`.
   `rules` picks the version in force on the file's date (no policy → straight to `report`, as the engine does).
   `checks` and `report` call the ADR-002 engine functions unchanged (`hl_checks` / `car_checks`, `deviations`,
   `status_of`, `_fixes`); the graph adds no checking logic of its own.
2. **Pause only for a missing pre-submission fact** (a field, not a document, not a before-disbursement item). One
   `interrupt` carries every such question, with the rule that needs it and the kind of answer from the schema
   (whole number, yes/no, a choice). F07 asks one question: the credit score (DB-HL-007).
3. **The officer may say "not yet"** (`null`): the field stays pending and is not asked again in that run, so the
   file ends **Query – Pending Documents**, exactly as the engine would report it.
4. **Re-validate and re-check from the start; never patch.** Answers are applied to a copy of the file and validated
   by the schema; an invalid answer (score 950) is not stored and the question is asked again with the reason. A
   valid answer goes back to `validate` and `completeness`, so every check runs on the whole updated file.
5. **Checkpointer: SQLite** in `logs/checkpoints.sqlite` from the CLI (decision, Anurag, 28 Nov). `logs/` is
   git-ignored. A paused run has an ID (`F07-1a2b3c4d`); `python -m precheck --resume <id> --answer <field>=<value>`
   continues it in a later process. Tests use LangGraph's in-memory saver or a temporary SQLite file.
6. **Masking happens before the graph, not as a node.** (Changed from the Week 8 plan, which drew it as a node.)
   LangGraph saves the graph's *input* in the first checkpoint, so a mask node would leave the raw notes on disk.
   `graph.intake()` validates the file (identity fields → rejected, nothing sent anywhere), then sends the notes to
   1A `POST /v1/mask` and puts the masked text in the file; only then does the graph start. Fails closed: 1A down,
   503, or a reply without text → `MaskUnavailable`, nothing saved; notes with no 1A client given → refused, not
   skipped. The graph's first node refuses any state that did not come through `intake`.
7. **State is plain JSON** (dicts, lists, strings, numbers), so the checkpoint file can be inspected and searched,
   and the serializer never needs pickle. It keeps the officer's answers (`answers`: field, value, round) for the
   report's audit trail and the node trace.
8. **One rules read per run.** Every node of a run uses the same `in_force` result, so `LiveRules` is called once
   and two nodes cannot see two versions.
9. `python -m precheck` runs the graph by default; `--engine` keeps the Week 7 direct path. For a complete file the
   two print the same report (tested).

## Evidence (tests/test_graph.py, 39 tests; 169 in the repo, offline, sockets blocked)
- **Graph = engine on all 19 golden runs**: officer says "not yet" to every question; the report dict is identical
  to `engine.run()` (status, every check, citations, deviations, approver, fixes, notices).
- Only missing facts pause: for every golden file, the questions asked are exactly its expected pending fields;
  files missing only documents run straight through.
- F07: one question; **760 → Eligible**; **690 → Eligible – Deviation Approval Required** (DB-HL-007, approver
  `regional_credit_head` from DB-HL-030 params); "not yet" → Query – Pending Documents. Resuming with 760 gives the
  same report as checking F07 with the score already on it.
- Re-check from the start: the trace after an answer is validate, completeness, ask_officer, validate,
  completeness, rules, checks, report.
- Invalid answer (950) re-asked with the schema's reason and not stored; "760" typed at a prompt is stored as 760.
- Resume in a later run: pause with one SQLite connection, close it, open a new one, answer 690 → Deviation.
- **Notes with a name and a PAN**: the fake 1A is the only thing that ever sees them; the masked text is in the state
  and the checkpoint file; the raw name and PAN are **not anywhere in the SQLite file's bytes** (and the masked text
  is, so the search is real). Mask failure, or notes with no 1A, → refused and nothing written.
- The HTTP client fails closed on a 503 and on a reply with no text. Identity field → rejected before 1A is called.
- CLI: not a terminal → prints the question and the resume command, exit 3; `--resume … --answer …` finishes it;
  resuming a finished run → exit 2. Rules read once per run.
- Fault planting (each reverted): not applying the mask → 1 test fails; resume going straight to the checks → 7
  fail; dropping the deviation step → 8 fail. Asking for documents too → 0 fail, because the second guard (a
  `doc:` path has no schema field to answer) already excludes them: redundant, not untested.
- Lock file complete: a fresh Python 3.12 venv from `requirements.txt` equals `pip freeze`; `pip check` clean; all
  46 packages shared with 1A have 1A's versions.

## Known limits
- No model is called yet, so "never reaches a model unmasked" is shown through the checkpoint file and the fake 1A's
  log; S3's judgement checks will read `file.notes` only after `intake` and must add their own test.
- The checkpoint file keeps loan facts (income, amounts, ages) and masked notes, never identity fields. Paused runs
  are never deleted; a retention rule (e.g. delete finished runs after N days) is for deployment.
- Engine fixes re-run `engine.run` with the rules object directly, so a Not Eligible file makes extra `LiveRules`
  calls (one per fix tried). Harmless; noted for S2.
- One officer, one process: no locking for two people resuming the same run at once.
- Questions are asked in one batch per round; a later round only happens if an answer makes a new field required
  (tested: age 50 given, 50 + 20 years passes 65, so pension status is asked in round 2).
