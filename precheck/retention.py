# Retention of document images (Week 16 S3, ADR-016). Rules approved by Anurag, 18 Dec 2026 (Week 16 decision 3):
#   a. the clock starts when the application is closed: submitted, declined or withdrawn. An application nobody has touched
#      for 90 days, in any open state, counts as withdrawn: this job closes it (by "system"). Any open state: confirmed 18 Dec.
#   b. images are deleted 30 days after the clock starts.
#   c. a submitted file's images went with it to the bank's loan system, whose retention policy governs there; this service
#      deletes its own copy 30 days after submission. It is not the bank's record-keeping system.
#   d. kept: confirmed figures, each image's SHA-256, who confirmed what and when. Cleared with the image: employer name and
#      date of joining.
#   e. the officer's notes are cleared on the same day (Anurag, 19 Dec 2026), with or without documents: free text, stored
#      as typed. Kept: who wrote them and when, and the masked copy the pre-check used.
# Basis: DPDP Act 2023 s.8(7), erase once the purpose is served (erasure duties from 13 May 2027). Not known: whether a slip is
# a record the PMLA rules keep for 10 years, and the bank's own retention period for loan documents (ADR-016, gaps).
#
# run: python -m precheck.retention [--db logs/applications.sqlite] [--images logs/documents] [--today YYYY-MM-DD] [--dry-run]
# Meant to run once a day (Week 17's hosting schedules it). Safe to run again: each step happens once.
import argparse, datetime
from precheck import application as A

INACTIVE_DAYS = 90
KEEP_DAYS = 30
REASON = f"no activity for {INACTIVE_DAYS} days (retention rule, 18 Dec 2026)"

def last_activity(app: A.Application) -> datetime.date:
    return max(e.at for e in app.events).date()

def plan(app: A.Application, today: datetime.date) -> list[str]:
    """What is due for this application today: "withdraw", then "delete_images" once the clock has run."""
    steps, closed_on = [], app.closed_at.date() if app.closed_at else None
    if app.state != "closed" and today >= last_activity(app) + datetime.timedelta(days=INACTIVE_DAYS):
        steps.append("withdraw")
        closed_on = today
    left = any(d.image_deleted_at is None for d in app.documents)
    due = closed_on and today >= closed_on + datetime.timedelta(days=KEEP_DAYS)
    if due and left:
        steps.append("delete_images")
    if due and A.has_notes(app):
        steps.append("clear_notes")
    return steps

def due_on(app: A.Application) -> datetime.date | None:
    """When the images go (for the audit view); None if nothing is left to delete."""
    if not any(d.image_deleted_at is None for d in app.documents):
        return None
    start = app.closed_at.date() if app.closed_at else last_activity(app) + datetime.timedelta(days=INACTIVE_DAYS)
    return start + datetime.timedelta(days=KEEP_DAYS)

def notes_due_on(app: A.Application) -> datetime.date | None:
    """When the notes are cleared (for the audit view); None if there are none left."""
    if not A.has_notes(app):
        return None
    start = app.closed_at.date() if app.closed_at else last_activity(app) + datetime.timedelta(days=INACTIVE_DAYS)
    return start + datetime.timedelta(days=KEEP_DAYS)

def run(store: A.Store, images, today: datetime.date, dry_run: bool = False, now=None) -> list[dict]:
    """Apply what is due to every application. The image files are deleted first, then the record says so: if the save
    fails (someone changed the application meanwhile), the next run records it; deleting a file twice is harmless."""
    if now is None:                                    # a run "as of" another day (tests, --today) is stamped that day
        now = (datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0) if today == datetime.date.today()
               else datetime.datetime.combine(today, datetime.time(), datetime.timezone.utc))
    done = []
    for app in store.list():
        steps = plan(app, today)
        if not steps:
            continue
        done.append({"application_id": app.application_id, "steps": steps})
        if dry_run:
            continue
        new = app
        if "withdraw" in steps:
            new = A.close(new, "withdrawn", REASON, by="system", at=now)
        if "delete_images" in steps:
            for d in new.documents:
                if d.image_deleted_at is None:
                    images.drop(app.application_id, d.sha256)
            new = A.delete_images(new, by="system", at=now)
        if "clear_notes" in steps:
            new = A.clear_notes(new, by="system", at=now)
        store.save(new, app.version)
    return done

if __name__ == "__main__":
    import os, pathlib
    from precheck.api import DB, IMAGES, Images
    ap = argparse.ArgumentParser(description="Delete document images and clear notes under the retention rules (ADR-016).")
    ap.add_argument("--db", default=os.environ.get("LOANPRECHECK_DB", str(DB)))
    ap.add_argument("--images", default=os.environ.get("LOANPRECHECK_IMAGES", str(IMAGES)))
    ap.add_argument("--today", type=datetime.date.fromisoformat, default=datetime.date.today())
    ap.add_argument("--dry-run", action="store_true", help="say what is due, change nothing")
    a = ap.parse_args()
    store = A.Store(a.db)
    try:
        out = run(store, Images(pathlib.Path(a.images)), a.today, a.dry_run)
    finally:
        store.close()
    for x in out:
        print(f"{x['application_id']}: {', '.join(x['steps'])}{' (dry run)' if a.dry_run else ''}")
    print(f"{len(out)} application(s) {'due' if a.dry_run else 'done'} on {a.today}")
