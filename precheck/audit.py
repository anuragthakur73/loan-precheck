# The audit view (Week 16 S3, ADR-016): for one application, where every fact on file came from, what each reader proposed and
# what the officer confirmed, which switches were off, what the pre-check said, when the images go, and the event log.
# Design v0.3 section 8; RBI MRM guidance (final, 3 Dec 2026) para 34 (decision records), 52 (traceability); para 57:
# automation bias, so each reader's proposals are counted as accepted or corrected by the officer.
# Built from the application record alone: nothing here calls a model, and nothing here changes the record.
import re
from precheck import application as A, retention

# Which document fields a filled fact rests on (precheck/documents.py summarise / summarise_itr)
RESTS_ON = {"net_monthly_income": ("net_pay",), "current_employer_months": ("date_of_joining",),
            "itr_years": ("assessment_year",), "annual_income_itr": ("total_income",)}
_LEAF = re.compile(r"^applicants\[(\d+)\]\.(\w+)")          # also existing_loans[0].emi under it

def _value(loan_file: dict, path: str):
    return A._leaves(loan_file).get(path)

def _document(d, fields: tuple[str, ...]) -> dict:
    confirmed = d.confirmed.model_dump(mode="json") if d.confirmed else {}
    return {"document": d.id, "type": d.type, "sha256": d.sha256,
            "image": f"deleted {d.image_deleted_at.date()}" if d.image_deleted_at else "kept",
            "confirmed_by": d.confirmed_by, "confirmed_at": d.confirmed_at.isoformat() if d.confirmed_at else None,
            "fields": {f: {"officer": confirmed.get(f),
                           "readers": {n: {"value": None if r.error else getattr(r, f, None), "by": r.by, "error": r.error}
                                       for n, r in sorted(d.readings.items())},
                           "officer_changed": sorted(n for n, c in d.corrected.items() if f in c)} for f in fields}}

def _bureau(app: A.Application, applicant: int) -> dict | None:
    rec = (app.bureau or {}).get(str(applicant))
    if rec is None:
        return None
    return {"case": rec.report.case, "pulled_on": rec.report.pulled_on.isoformat(), "score": rec.report.score,
            "decisions": [{"ref": x.ref, "counted": x.leave_out is None, "leave_out": x.leave_out} for x in rec.decisions],
            "confirmed_by": rec.confirmed_by, "confirmed_at": rec.confirmed_at.isoformat() if rec.confirmed_at else None}

def facts(app: A.Application) -> list[dict]:
    """Every fact with a recorded source: its value now, the source, who and when, and the evidence behind it."""
    docs = {d.id: d for d in app.documents}
    out = []
    for path, src in sorted(app.facts_source.items()):
        row = {"fact": path, "value": _value(app.loan_file, path), "source": src.source, "by": src.by, "at": src.at.isoformat()}
        m = _LEAF.match(path)
        if src.source.startswith("document:"):
            fields = RESTS_ON.get(m.group(2), ()) if m else ()
            row["evidence"] = [_document(docs[i], fields) if i in docs else {"document": i, "missing": True}
                               for i in src.source.removeprefix("document:").split("-")]
        elif src.source == "bureau" and m:
            row["evidence"] = [_bureau(app, int(m.group(1)))]
        out.append(row)
    return out

def reader_counts(apps: list[A.Application]) -> dict:
    """Per reader: fields it proposed, how many the officer kept or changed, blanks, failed reads. Only confirmed documents
    count towards kept and changed (an unconfirmed one has no officer's value yet). Once an image is deleted, the fields
    cleared with it (employer, date of joining) are no longer counted for that document."""
    out: dict[str, dict] = {}
    for app in apps:
        for d in app.documents:
            for name, r in d.readings.items():
                c = out.setdefault(name, {"documents": 0, "failed": 0, "switched_off": 0, "proposed": 0, "blank": 0,
                                          "kept": 0, "changed": 0, "changed_fields": {}})
                c["documents"] += 1
                if r.error:
                    c["switched_off" if r.error == "switched off" else "failed"] += 1
                    continue
                fields = [f for f in A.D.KINDS[d.type][0]          # after deletion the cleared fields are unknown: not counted
                          if not (d.image_deleted_at and f in A.D.CLEARED_WITH_IMAGE)]
                for f in fields:
                    if getattr(r, f) is None:
                        c["blank"] += 1
                        continue
                    c["proposed"] += 1
                    if d.confirmed is None:
                        continue
                    if f in d.corrected.get(name, []):
                        c["changed"] += 1
                        c["changed_fields"][f] = c["changed_fields"].get(f, 0) + 1
                    else:
                        c["kept"] += 1
    for c in out.values():
        judged = c["kept"] + c["changed"]
        c["changed_rate"] = round(c["changed"] / judged, 4) if judged else None
    return out

AUTOMATION_BIAS = ("A low changed rate can mean a good reader or an officer accepting without looking (RBI MRM guidance, "
                   "para 57). Read it beside the reader's measured accuracy (slips/RESULTS.md, eval/itr.py): if the officer "
                   "keeps values the reader is known to get wrong, the confirm step is not working.")

def view(app: A.Application) -> dict:
    pc = app.precheck
    return {
        "application_id": app.application_id, "product": app.product, "state": app.state, "outcome": app.outcome,
        "closed_at": app.closed_at.isoformat() if app.closed_at else None,
        "retention": {"images_kept": sum(d.image_deleted_at is None for d in app.documents),
                      "images_deleted": sum(d.image_deleted_at is not None for d in app.documents),
                      "images_due_for_deletion_on": (due.isoformat() if (due := retention.due_on(app)) else None),
                      "notes_kept": A.has_notes(app),
                      "notes_due_for_clearing_on": (nd.isoformat() if (nd := retention.notes_due_on(app)) else None),
                      "rule": "images deleted and notes cleared 30 days after the application is closed; untouched for "
                              "90 days counts as withdrawn"},
        "facts": facts(app),
        "readers": reader_counts([app]), "readers_note": AUTOMATION_BIAS,
        "precheck": None if pc is None else {
            "at": pc.at.isoformat(), "status": pc.status, "policy_version": pc.policy_version,
            "judgements": [{k: j.get(k) for k in ("rule_id", "verdict", "reason", "not_read", "request_id", "cited", "cost_usd")}
                           for j in pc.report.get("judgements", [])]},
        "switched_off": [{"at": e.at.isoformat(), "kind": e.kind, "detail": e.detail} for e in app.events
                         if e.kind == "switched_off" or e.detail.get("switched_off")],
        "events": [e.model_dump(mode="json") for e in app.events],
    }
