# Recorded 1A answers for the judgement checks (Week 8 S3, ADR-005), so CI and the offline eval can run the golden
# files that have officer's notes without API keys or a running 1A.
#   eval/recorded_answers.json: {"source": ..., "answers": {question: /v1/answer response}}
# Written by `python -m eval.run_eval --api http://127.0.0.1:8000 --record` from a live 1A. Until Anurag records one,
# the file holds SYNTHETIC answers written by Claude in 1A's style to exercise the plumbing - the eval prints the
# source, and offline numbers for the judgement checks mean nothing until the source says "live".
import json, pathlib
from precheck.onea import AnswerUnavailable

PATH = pathlib.Path(__file__).resolve().parent / "recorded_answers.json"

def load(path: pathlib.Path = PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"source": "none", "answers": {}}

class RecordedOneA:
    """Same methods as HttpOneA. mask(): identity - only for golden notes, which hold no personal data (checked in
    tests). answer(): the recorded response for exactly this question, else AnswerUnavailable (-> officer to confirm)."""
    def __init__(self, path: pathlib.Path = PATH):
        d = load(path)
        self.source, self.answers, self.asked = d.get("source", "unknown"), d.get("answers", {}), []

    def mask(self, text):
        return text, []

    def answer(self, query, product, as_on):
        self.asked.append(query)
        if query not in self.answers:
            raise AnswerUnavailable("no recorded answer for this question (re-record with --api ... --record)")
        return self.answers[query]

class Recorder:
    """Wraps a live client; keeps every /v1/answer response by question (masked question, model's answer, cost)."""
    def __init__(self, live):
        self.live, self.answers = live, {}

    def mask(self, text):
        return self.live.mask(text)

    def answer(self, query, product, as_on):
        r = self.live.answer(query, product, as_on)
        self.answers[query] = {k: r.get(k) for k in ("mode", "answer", "refused", "citations", "cost_usd", "request_id")}
        return r

    def save(self, source: str, path: pathlib.Path = PATH):
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({"source": source, "answers": self.answers}, indent=1, ensure_ascii=False) + "\n")
