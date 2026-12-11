# Recorded 1A answers for the judgement checks (Week 8 S3, ADR-005), so CI and the offline eval can run the golden
# files that have officer's notes without API keys or a running 1A.
#   eval/recorded_answers.json: {"source": ..., "masks": {sha256(notes): [masked, entities]}, "answers": {question: response},
#                                "repeats": {question: {"file", "rule", "verdicts": [...], "responses": [...]}}}
# Week 9 S4 (8 Dec): with --repeat N, EVERY live answer is kept under "repeats" (with the verdict 1B read from it), not
# only the one saved under "answers" for replay. The replay still uses one answer per question (the majority verdict);
# the repeats are the evidence of how often the live model reads the same notes differently (agreement()).
# The masks are recorded too (S3b, 1 Dec): questions carry 1A's MASKED notes, so a replay must mask the way 1A did
# when the answers were recorded, or the questions no longer match (first live run: 1A turned "Buyer" into <PERSON>).
# Keyed by a SHA-256 of the raw notes, so the file never holds unmasked text.
# Written by `python -m eval.run_eval --api http://127.0.0.1:8000 --record` from a live 1A. Until Anurag records one,
# the file holds SYNTHETIC answers written by Claude in 1A's style to exercise the plumbing - the eval prints the
# source, and offline numbers for the judgement checks mean nothing until the source says "live".
import datetime, hashlib, json, pathlib, re
from precheck.onea import AnswerUnavailable

PATH = pathlib.Path(__file__).resolve().parent / "recorded_answers.json"

def key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

def load(path: pathlib.Path = PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"source": "none", "answers": {}}

class RecordedOneA:
    """Same methods as HttpOneA. mask(): 1A's recorded masking of this text; identity if none was recorded (golden notes
    hold no personal data, checked in tests). answer(): the recorded response for exactly this question, else
    AnswerUnavailable (-> officer to confirm)."""
    def __init__(self, path: pathlib.Path = PATH):
        d = load(path)
        self.source, self.answers, self.asked = d.get("source", "unknown"), d.get("answers", {}), []
        self.masks = d.get("masks", {})
        self.repeats = d.get("repeats", {})

    def mask(self, text):
        m = self.masks.get(key(text))
        return (m[0], list(m[1])) if m else (text, [])

    def answer(self, query, product, as_on):
        self.asked.append(query)
        if query not in self.answers:
            raise AnswerUnavailable("no recorded answer for this question (re-record with --api ... --record)",
                                    why="no recorded model answer for these notes")
        return self.answers[query]

    def label(self) -> str:
        """One line for a report built from these answers (Week 11 S3): a replay is never shown as a live model call."""
        m = re.match(r"live:.*?recorded (\d{4}-\d{2}-\d{2})", self.source or "")
        if m:
            d = datetime.date.fromisoformat(m.group(1))
            return (f"Recorded answers, replayed: 1A's live model read these notes on {d.day} {d:%b %Y}; "
                    "no model was called for this report.")
        return "Synthetic answers written for testing, not model output; no model was called for this report."

SAFE_FIRST = {"needs_judgement": 0, "fail": 1, "pass": 2}     # a tied vote goes to the officer, then to a fail

def majority(verdicts: list[tuple[str, str]]) -> str | None:
    """verdicts: (request_id, verdict) in the order asked. The request id of the LAST answer whose verdict is the most
    common one; on a tie the safer verdict wins (needs_judgement, then fail, then pass)."""
    if not verdicts:
        return None
    count = {}
    for _, v in verdicts:
        count[v] = count.get(v, 0) + 1
    best = min(count, key=lambda v: (-count[v], SAFE_FIRST.get(v, -1)))
    return [rid for rid, v in verdicts if v == best][-1]

def tally(runs) -> dict:
    """runs: one list per repeat of (file_id, report). -> {question: {"file", "rule", "verdicts", "request_ids"}} in the
    order asked, for every judgement check that reached the model."""
    out = {}
    for res in runs:
        for fid, r in res:
            for j in r.get("judgements", []):
                if j.get("question"):
                    t = out.setdefault(j["question"], {"file": fid, "rule": j["rule_id"], "verdicts": [], "request_ids": []})
                    t["verdicts"].append(j.get("verdict")); t["request_ids"].append(j.get("request_id"))
    return out

def agreement(repeats: dict) -> dict:
    """From a recording's repeats: how many questions got the same verdict every time, and the ones that did not."""
    multi = {q: t for q, t in repeats.items() if len(t.get("verdicts", [])) > 1}
    differed = sorted(f'{t["file"]} {t["rule"]}: {" / ".join(t["verdicts"])}' for t in multi.values()
                      if len(set(t["verdicts"])) > 1)
    runs = sorted({len(t["verdicts"]) for t in multi.values()})
    return {"questions": len(multi), "same": len(multi) - len(differed), "differed": differed, "runs": runs}

def agreement_line(repeats: dict) -> str:
    a = agreement(repeats)
    if not a["questions"]:
        return "live repeats: none recorded (record with --api ... --record --repeat 3)"
    n = "/".join(str(x) for x in a["runs"])
    return (f"live repeats ({n} runs each): the same verdict every time on {a['same']} of {a['questions']} questions"
            + (f"; differed: {'; '.join(a['differed'])}" if a["differed"] else ""))

class Recorder:
    """Wraps a live client; keeps every /v1/answer response by question (masked question, model's answer, cost).
    8 Dec (F48, F18): with --repeat the same question is asked several times. Every response is kept; choose() picks the
    one to save (run_eval: an answer with the majority verdict, so one odd run does not become the recording). save()
    merges with the file already there: answers to questions NOT asked this time are kept (F18's DB-HL-002 is decided by
    code and never asked, but the recording must still answer it), and the source line says how many were kept."""
    def __init__(self, live):
        self.live, self.answers, self.masks, self.history, self.kept = live, {}, {}, {}, 0

    def mask(self, text):
        masked, ents = self.live.mask(text)
        self.masks[key(text)] = [masked, list(ents)]
        return masked, ents

    def answer(self, query, product, as_on):
        r = self.live.answer(query, product, as_on)
        rec = {k: r.get(k) for k in ("mode", "answer", "refused", "citations", "cost_usd", "request_id")}
        self.answers[query] = rec                                     # default: the last answer
        self.history.setdefault(query, []).append(rec)
        return r

    def choose(self, query: str, request_id: str | None) -> None:
        """Save the response with this request id for this question (if it was recorded)."""
        for rec in self.history.get(query, []):
            if request_id is not None and rec.get("request_id") == request_id:
                self.answers[query] = rec

    def save(self, source: str, path: pathlib.Path = PATH, tallied: dict | None = None):
        """tallied: tally() of this run. Every response is saved under "repeats" with its verdict (S4, 8 Dec); repeats
        of questions not asked this time are kept, like their answers."""
        old = load(path)
        answers = {q: a for q, a in old.get("answers", {}).items() if q not in self.answers}
        self.kept = len(answers)
        answers.update(self.answers)
        masks = {**old.get("masks", {}), **self.masks}
        repeats = {q: t for q, t in old.get("repeats", {}).items() if q not in self.answers}
        for q, t in (tallied or {}).items():
            by_id = {rec.get("request_id"): rec for rec in self.history.get(q, [])}
            repeats[q] = {"file": t["file"], "rule": t["rule"], "verdicts": t["verdicts"],
                          "responses": [by_id.get(i) for i in t["request_ids"]]}
        if self.kept:
            source += f"; {self.kept} earlier answer(s) kept for questions not asked this time"
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({"source": source, "masks": masks, "answers": answers,
                                 **({"repeats": repeats} if repeats else {})}, indent=1, ensure_ascii=False) + "\n")
