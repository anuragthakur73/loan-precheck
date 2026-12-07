# run: python -m scripts.synthetic_answers            (Week 8 S3b, ADR-005)
# Writes tests/fixtures/judge_answers_synthetic.json: /v1/answer responses WRITTEN BY CLAUDE in 1A's style, one per
# golden notes file and judgement rule, built for the current question wording. Tests use it to check the plumbing
# with known answers; it is NOT model output. The live recording (eval/recorded_answers.json, written by
# `python -m eval.run_eval --api ... --record`) is held to safety rules only. Re-run this after changing the question.
import json, pathlib
from precheck import judge as J
from precheck.rules import SnapshotRules
from precheck.schema import LoanFile

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "fixtures" / "judge_answers_synthetic.json"
# (golden file, rule) -> (answer, citations); answers to "do the officer's notes show ... the rule excludes?"
ANSWERS = {
    ("F17", "DB-HL-001"): ("No. The loan pays for the purchase of a resale flat, which DB-HL-001 allows; how the flat will "
                           "be used is covered by DB-HL-002.", ["DB-HL-001"]),
    ("F17", "DB-HL-002"): ("Yes. The notes say the residential flat will be used as a dental clinic, a commercial use that "
                           "DB-HL-002 excludes.", ["DB-HL-002", "CF:92"]),
    ("F18", "DB-HL-001"): ("No. Purchase of a house is a purpose DB-HL-001 allows; whether the colony qualifies is for "
                           "DB-HL-002, which excludes an unauthorised colony unless it has been regularised.", ["DB-HL-001"]),
    ("F18", "DB-HL-002"): ("Yes. The house is in an unauthorised colony and the development charges have not been paid, so "
                           "DB-HL-002 excludes it.", ["DB-HL-002", "CF:92"]),
    ("F19", "DB-HL-001"): ("No. Purchase of a house is a purpose DB-HL-001 allows.", ["DB-HL-001"]),
    ("F19", "DB-HL-002"): ("Unclear. The notes mention that part of the ground floor could be let to a shop, which "
                           "DB-HL-002 would exclude as commercial use, but the buyer has not decided.", ["DB-HL-002"]),
    ("F20", "DB-HL-001"): ("No. The loan pays for the purchase of a resale flat, which DB-HL-001 allows.", ["DB-HL-001"]),
    ("F20", "DB-HL-002"): ("No. The notes say the family will live in the flat and mention no unauthorised colony or "
                           "commercial use, so nothing DB-HL-002 excludes is shown.", ["DB-HL-002"]),
    # 7 Dec (F48, judge change 1b3f636): "do not say" + a statement is the notes showing nothing, not doubt
    ("F48", "DB-HL-001"): ("No. The loan pays for the purchase of a resale flat, which DB-HL-001 allows.", ["DB-HL-001"]),
    ("F48", "DB-HL-002"): ("No. Letting the flat to a tenant before the family moves in is not commercial use, and the "
                           "notes do not say the flat will be used for a business.", ["DB-HL-002"]),
}
SOURCE = ("SYNTHETIC: answers written by Claude in 1A's style to exercise the plumbing; not model output. "
          "Live: python -m eval.run_eval --api http://127.0.0.1:8000 --record --repeat 3")

def build() -> dict:
    rules, out = SnapshotRules(), {}
    for (gid, rid), (text, cites) in ANSWERS.items():
        g = json.loads((ROOT / "golden" / f"{gid}.json").read_text(encoding="utf-8"))
        f = LoanFile.model_validate(g["file"])
        q, cut = J.question(rid, rules.in_force(f.product, f.as_on).rule(rid)["title"], f)
        assert not cut, (gid, rid)
        cl = [{"chunk_id": None, "rule_id": c, "policy_version": "1.1.0", "doc_id": "DEMO-BANK-HOME-LOAN-POLICY",
               "clause_no": c, "cited_text": "", "link": ""} if c.startswith("DB-") else
              {"chunk_id": None, "rule_id": None, "policy_version": None, "doc_id": "RBI-CB-CREDIT-FAC-2025",
               "clause_no": c.split(":")[1], "cited_text": "", "link": ""} for c in cites]
        out[q] = {"mode": "answer", "answer": text, "refused": False, "citations": cl, "cost_usd": 0.0011,
                  "request_id": f"synthetic-{gid}-{rid}"}
    return {"source": SOURCE, "masks": {}, "answers": out}

def write(path: pathlib.Path = OUT):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(build(), indent=1, ensure_ascii=False) + "\n")

if __name__ == "__main__":
    write()
    print(f"wrote {OUT.relative_to(ROOT)}")
