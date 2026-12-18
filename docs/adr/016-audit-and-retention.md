# ADR-016: The audit view, closing an application, and deleting document images (Project 2)

Date: 18 Dec 2026 · Status: accepted (Anurag, 18 Dec 2026; Week 16 S3) · Builds on ADR-008, ADR-009, ADR-012, ADR-014, ADR-015

## Context
Design v0.3 section 8: every component gets an audit trail. The event log has held every change since Week 14, but nothing
answered "where did this figure come from?" in one place. Slip and ITR images were kept for ever; the application had no end
state, so no clock could start. RBI's MRM guidance (final, 3 Dec 2026) asks for recorded decisions (para 34) and traceable AI (para 52)
and names automation bias (para 57); change logs and versions are para 40. The DPDP Act 2023, s.8(7), asks for personal data to be erased once its purpose is served,
unless a law requires keeping it (erasure duties from 13 May 2027).

## Decision
1. **`GET /applications/{id}/audit`** (`precheck/audit.py`), built from the record alone: each fact with its value, source, who
   and when; for a fact filled from documents, each document's SHA-256, whether its image is kept, the officer's value and each
   reader's value for the fields the fact rests on, and which readers the officer changed; for a bureau fact, the report and the
   officer's decision on every loan. Also the pre-check (status, policy version, each judgement and why), the kill-switch
   refusals, when the images go, and the full event log.
2. **The officer's changes per reader**, on each audit view and across all applications (`GET /governance/readers`): fields
   proposed, kept, changed, blank, failed, switched off. The page says what the number can't show: a low change rate means a good
   reader or an officer who isn't looking; read it beside the reader's measured accuracy.
3. **Closing** (`POST /applications/{id}/close`), a final state: `submitted` (only from ready_to_submit), `declined` (the
   officer is not submitting it; never a credit decision) or `withdrawn`, the last two with a reason (5-200 characters, no PAN or
   Aadhaar). A closed application can't change.
4. **Retention, as Anurag approved on 18 Dec 2026** (`precheck/retention.py`, a daily job, `--dry-run` to preview):
   a. the clock starts when the application closes; untouched for 90 days counts as withdrawn and the job closes it ("system");
   b. images are deleted 30 days after the clock starts;
   c. a submitted file's images went with it to the bank's loan system, whose policy governs there; this copy goes after 30 days;
   d. kept: every figure, each image's SHA-256, who confirmed what and when. Cleared: employer name and date of joining, in the
      officer's values (employer becomes a fixed marker only the deletion can write) and every reader's. An ITR keeps all five.
   A deleted image answers 410 with the date, not 404: gone on purpose, not lost.
5. **Files first, then the record**: if the save fails, the next run records it; deleting a file twice is harmless.

## Consequences
- **Gaps, stated rather than guessed:** whether a salary slip in a loan file is a record the PMLA rules keep for 10 years (RBI's
  2009 circulars: 10 years from the end of the relationship), and the bank's own retention period for loan documents. A real
  bank's compliance team sets both; the 30 days here assume the bank's loan system holds the record copy.
- "Untouched for 90 days" applies to every open state, not only draft (a file left at ready_to_submit is abandoned too):
  confirmed by Anurag, 18 Dec 2026.
- A run stamps the closing at the day it runs; with a daily job, at most a day after the 90 days.
- After deletion the reader counts no longer include employer and joining date for that document (the readers' values are gone).
- The audit view shows the officer as "officer": names come with authentication in Week 17. **Done (ADR-017):** with auth
  on, every event names its user; the retention job runs daily inside the hosted service.
- Nothing here deletes the event log, the bureau report or the application itself; that is the bank's record-keeping policy.

## Addendum, 19 Dec 2026: notes cleared with the images (Anurag)
Found on the hosted service (Week 17): the officer's notes are stored in the application exactly as typed, a name or an
address included. Masking (1A `/v1/mask`) applies only to what is sent to a model. **Decision (Anurag, 19 Dec): clear the
notes on the same day as the images** (rule e in `precheck/retention.py`): 30 days after the application is closed, with
or without documents. The notes become "(cleared by the retention rule)" and a `notes_cleared` event records the length
only, never the text. Kept: who wrote them and when (the fact's source), and the masked copy the pre-check worked from
(in its report and run record: what the model was shown). The store sets SQLite `secure_delete`, so the old text is
overwritten in the database file, not left in a free page (tested: the bytes are gone). The audit view gives
`notes_kept` and `notes_due_for_clearing_on`.
Limits: before the 30 days the notes are stored as typed; masking can miss a name, so the masked copy may still hold one;
image files are removed but the disk's blocks are not overwritten.
