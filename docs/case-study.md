# Case study: a pre-submission loan-file check built with a banker

*Updated 12 Dec 2026. The officer test (A1), the buyer conversations (A2) and the "explain it back" test (A4) have
not been run yet; their results will be added to [section 8](#8-tests-still-to-run) when they are, whatever they show.*

## 1. Summary

Branch officers don't need a tool that tells them a loan file needs a deviation; they already know. They need a list of
what they forgot before the file goes to credit. Interviews with three officers turned a planned loan classifier into a
**pre-submission check**: it lists what is still pending, checks the file against the bank's policy rule by rule, names
who must approve each deviation, and proposes up to three changes that would make the file go, each one re-checked.

It was built over five weeks of about 10 hours each, over a fictional bank's home-loan, car-loan and
loan-against-property (LAP) policies, by a banker with 14 years in retail lending working with Claude as engineer.
Anyone can try it in the browser: **[live demo](https://anuragthakur73.github.io/loan-precheck/demo/)**.

| Result | Figure |
|---|---|
| Expected results written by hand and reviewed by the banker | 54 loan files, 59 checks by date, 701 / 701 rule checks agree |
| Files passed that should not have been | 0 of 59 (a gate on every push) |
| Officers who read nine real reports and called a status wrong | 0 of 9 |

What it has not shown yet: that officers outside one bank would use it every week. That is the next test
([section 8](#8-tests-still-to-run)).

## 2. The problem, and why the first idea was wrong

The plan was an agent that classifies a loan file as eligible or not. Three branch officers (9, 2 and 5 years in the
job; likely one bank) were interviewed on 28 Nov 2026 before any of it was built
([notes](discovery/branch-interviews-2026-11-28.md)).

| What they said | Count |
|---|---|
| Files submitted last month | 93 |
| Returned by credit | 6 (6.5%) |
| Returns that were deviations the officer knew about, requested, and credit refused on the applicant's profile | 5 of 6 |
| Returns from a missed check (2 years of ITR given, 3 required) | 1 of 6 |
| Would use a classifier | 0 yes, 2 maybe, 1 no |
| Asked, unprompted, for a list of pending or missed checks | 3 of 3 |
| Check policy from memory rather than a checklist | 2 of 3 |
| Trust a rule only if it comes from the latest circular | 3 of 3 |

A classifier would have said "deviation approval required" on the five refused files, which the officers already knew,
so it would have prevented none of them. The pre-written go/no-go rule ("2 of 3 officers see policy returns") said go;
reading *why* the files came back said the planned product would have prevented at most 1 of 93 returns. The product
changed the same day: pending items first, policy checks second, deviations shown as "approval required", every result
citing the rule, its version and the date it took effect.

Two earlier findings shaped it too: in a first round of 7 discovery interviews, all 7 said outside AI tools are not
allowed at work, and all 7 learn of policy changes only through internal circulars. So the tool checks against a bank's
own policy, does every calculation in code, and sends a model only the officer's free-text notes, with names and
identifiers masked first.

## 3. What it does

The officer gives it a loan file before submission; it returns a report with one of four statuses: Eligible,
Eligible – Deviation Approval Required, Not Eligible, or Query (something is pending or the officer must confirm a
fact). An [example report](reports/F36.md) and the [workflow diagram](../README.md#3-how-it-decides) are in the repo.

Every limit and every figure (LTV, FOIR, age at maturity, tenure, score) is computed in code against the rule in force
on the file's date, fetched from the policy service built in Project 1A
([`bank-policy-qa`](https://github.com/anuragthakur73/bank-policy-qa)). A model reads only the officer's free-text
notes, for rules that need judgement (for example, whether a flat will also be a clinic), and must cite the rule;
anything it can't decide goes back to the officer. When a fact is missing, the workflow pauses, asks the officer, and
resumes where it stopped.

## 4. How it was tested: three sets, three kinds of doubt

Each set answers a different doubt; only the first was written by the engine's author, and the banker reviewed every
file in it.

| Set | Written by | What it guards against | How it is used |
|---|---|---|---|
| **Golden files** (54 files, 59 checks by date) | Expected results worked out by hand from the policy by the engineer; every file reviewed and signed off by the banker (54 of 54) | The engine getting a rule, a limit or a version wrong | A gate in every build: a file wrongly passed, or a pending item missed, fails the build |
| **Banker set** (9 files, B01–B09) | The banker, from the banker's own experience and in the banker's own words, expected results frozen before the first run | A test set shaped by the engine's author | Scored, never tuned on; later decisions appear as named reasons, not edits |
| **Officers' re-test** (9 reports, 3 officers) | Officers judging real reports, blind first on the facts, then with the report | A report that is right but not usable | Scored against criteria fixed before the sessions |

The model reads only the officer's notes. Those answers vary between runs, so every live answer is recorded with its
verdict, the rate is reported rather than one answer, and anything not clearly decided goes to the officer to confirm.
Each test that drove a fix stops counting as a test of that fix; the fix gets its own golden file instead.

Every change was also tested by planting a fault on purpose (for example, ranking options by deviations instead of by
what the customer keeps) and checking that a test failed.

## 5. Results

The engine is right on every file written so far, and officers agree with its verdicts; what it has not yet earned is a
clear "I would use this".

| Measure | Result | What it shows | What it doesn't |
|---|---|---|---|
| Golden files, offline (build gate) | 59 of 59 statuses, 701 of 701 rule checks; 0 of 10 pending items missed; 0 of 59 files wrongly passed; 0 of 33 options failing their re-check | The rules, limits and dates are coded as the banker reads them | Files the engineer did not think of |
| Golden files, live model (8 Dec, 3 runs) | 0 missed, 0 wrongly passed; statuses 59 of 59 in two runs, 58 of 59 in one | The model's variation sends a file to the officer, never through | That the variation is gone: on two borderline notes (a flat let first, the family moving in later), about 1 run in 3 goes to the officer |
| Banker set, live (B01–B09, 3 runs) | Status agrees on 7 of 9; 14 of 14 missing items found; 0 files passed where the banker did not; 0 stricter | It holds on files written without looking at the engine | Two disagreements came from the banker's later decisions, recorded as named reasons |
| Officers' re-test (9 Dec, 3 officers, 9 reports) | Statuses called wrong: 0 of 9. Officer's blind verdict = 1B's on 9 of 9. Next step clear enough to act on: 6 of 9 (target 8). Would use it: 0 yes, 3 maybe, 0 no (28 Nov: 0, 2, 1) | Officers trust the verdicts | That they would use it: two targets missed |
| Time saved (officers' own estimates) | 5–8 minutes a file | A rough size of the gain | A measured time |

The officers' "maybe" came with reasons ([re-test notes](discovery/officer-retest-2026-12-09.md)): the report gave
verdicts without the evidence (work history, the arithmetic behind FOIR and LTV, the new EMI for each option), and the
policies were still marked draft. All of it was fixed the next day and the policies were approved.

The figures in this table's first and third rows, and in the summary, are computed by the same code as the eval and
checked in every build (`tests/test_docs.py`), so this page can't drift from the results.

## 6. Weeks 11–12: a demo anyone can open, and a blank file for the officer test

The next test needs officers at other banks to try it on files from memory, opening a link cold. Two things had to be
true first: it opens with no install and no key, and it gives the same answer as the tested engine.

- **The demo runs in the visitor's browser** (Python in the browser via Pyodide, on GitHub Pages). It is free, never
  asleep, has no server and no key, and no loan data leaves the browser. A hosted app that sleeps when idle was ruled
  out: a cold, slow first load is the wrong first impression for an officer opening a link. On an iPhone 13 over 4G it
  was ready in 4.37 s (11 Dec).
- **The browser is tested like the engine.** On every push, CI runs every golden file through the browser build and
  compares each report with normal Python; Pages publishes only if that passes. The demo also says what it is: Demo
  Bank is fictional, the files are synthetic, it is not a credit decision, and the example files use recorded model
  answers, so an edited note goes to "officer to confirm" rather than being judged.
- **A blank file** (Week 12) lets an officer enter a file from memory for any of the three products: choices and
  figures only, no notes box and no identity fields, and the schema refuses a name. Missing facts are asked in rounds,
  as the workflow does. Before release, each of the 49 golden files without notes was typed in through the page in a
  real browser: 49 of 49 reports were identical to normal Python, and 49 of 49 statuses matched the golden file.
- **A live check found what tests didn't.** Opening an empty car-loan file on the live page showed the purpose question
  offering every product's purposes, with a wrong choice silently dropped and the question asked again. It could not
  produce a wrong report, but it could cost an officer minutes in a 15-minute session. It was fixed in the engine, so
  the command line, the workflow and the demo all got it, with tests that fail without the fix.

Lesson: an untimed form is not a usable form. An empty home-loan file asks about 20 facts in its first round, so the
officer test has officers fill the main facts first and lets the questions catch only what they skipped.

## 7. What changed the product, and the lessons

Every large change came from a user or a test, not from the plan.

| What happened | What changed | Lesson |
|---|---|---|
| Officers' returns were refused deviations they already knew about | Classifier → pre-submission check | Ask *why* files come back, not only how many |
| A banker file said "no single change works"; a smaller loan alone did | Options search the whole file and re-check every option through the engine | A per-rule fix answers "what clears this rule"; the officer asks "what makes this file go" |
| The banker reordered the options | Ranked by what the customer keeps (close a loan, then tenure, then amount) before what the bank must approve | Domain order beats engineering order |
| The banker's first LAP file, written in the banker's own words, opened the notes with a bare first name | A masking rule for a name opening the notes | Real phrasing finds what 117 hand-made name examples and 47 golden files missed |
| A judge change was tuned on a banker file | That file stopped counting as a test of it; the change got its own golden file, and a later loosening was caught by a deliberately adversarial sentence | Every loosening of a safety rule needs a test in the dangerous direction |
| Officers trusted every verdict but answered "maybe" | Each figure now shows its working and the sub-checks behind a pass | Trust in the outcome is not adoption: people want the evidence, not the verdict |
| With a limits card in hand, officers matched the engine on 9 of 9 | The re-run will go without the card | A test aid can measure agreement instead of value |
| The live page offered a car loan "Construction" as a purpose | Questions offer only the file's own product's choices | Check the live page as a user would, after the tests pass |

## 8. Tests still to run

The evidence so far is directional: three officers and one banker, likely from one bank, on a fictional bank's policies
that are "approved" only within this project. Three tests were fixed before any session, and their results go here,
pass or fail.

| Test | What it tests | Pass if | Stop or rethink if | Status |
|---|---|---|---|---|
| **A1** | 5 officers from at least 2 other banks, 2 files each from memory on the live demo | 3 of 5 would use it weekly, and it finds at least 1 item they had not listed | Fewer than 2 of 5 would use it, or no misses found | Not yet run |
| **A2** | 8–10 conversations with possible buyers | 2 people in one segment ask for a pilot or name a price | No pilot or price request in any segment | Not yet run |
| **A4** | The README's first screen and the video, shown to 3 people in target roles | 3 of 3 name the user, the problem and one result | Anyone calls it "a chatbot", or can't name the user | Not yet run |

**Project 2 started before these results (12 Dec 2026).** It grows this into a loan origination flow: an application
with states, salary slips and ITRs read into the file with the officer confirming every field, a mock credit bureau,
and governance mapped to RBI's model-risk guidance (final since 3 Dec 2026) and its AI guidance (RAAI, 10 Dec 2026):
[control by control, with the gaps a one-person project can't close](governance.md). It was first planned to start only after A1 and A2; it
started earlier as a portfolio build, because the skills it needs are worth building whatever the officers say. A1 and
A2 now decide only whether this becomes a pilot. If A1 fails, Project 2 rests on a premise officers did not back, and
this page will say so. The pre-check as it stood before Project 2 is tagged
[`v1b-1.0`](https://github.com/anuragthakur73/loan-precheck/tree/v1b-1.0).

## 9. Limits

- **Not proven:** that officers at other banks have the same problem and would use it weekly; that it catches what an
  officer working from memory misses; that any bank would pay for it.
- **Not in scope:** the credit decision or any prediction of approval; real customer data; reading documents.
- **Known weak spots:** name masking misses lowercase names and a name with no person verb; the model sends about 1 run
  in 3 of some borderline notes to the officer. The demo's example files use recorded model answers, not a live model.
