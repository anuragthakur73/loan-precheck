# ADR-014: A component inventory, checked against the code (Project 2)

Date: 18 Dec 2026 · Status: accepted (Anurag, 18 Dec 2026; Week 16 S1) · Builds on ADR-005, ADR-009 to ADR-013

## Context
Design v0.3, section 8: in Week 16 every component gets an owner, a kill switch and an audit trail, mapped to RBI guidance
after a recheck. The recheck (18 Dec, rbi.org.in) found two changes since the design was written:
- RBI's **Guidance on Regulatory Principles for Model Risk Management, 2026 is final** (3 Dec 2026,
  DoR.ORG.REC.271/26-01-001/2026-27). The repo called it a draft; no effective date was found in the text or the press release.
- RBI issued the **Guidance on Responsible Adoption of AI in the Financial Sector (RAAI), 2026** on 10 Dec 2026, built on the
  FREE-AI report. It is voluntary (para 4).
The final MRM guidance narrows "model" (para 7(3)): deterministic rule systems are not models, though material ones still need
governance. Its Illustration 3 is a loan eligibility tool on fixed criteria - not a model; Illustration 4 puts chatbots in.

## Decision
1. **One inventory, `governance/inventory.json`**, with the fields of MRM para 21 (owner, developer, validator, approver, tier,
   intended use, commissioning and next review dates, upstream and downstream, validation results and findings) and of RAAI paras
   106-107 (autonomy, model and provider). `docs/governance/inventory.md` is generated from it.
2. **Model or not, with the reason written down.** The two model readers, the OCR reader (Tesseract's LSTM), 1A's answer and 1A's
   masking (spaCy NER) are models; 1B's engine and options search are not (Illustration 3), the engine is recorded as material.
   Calling OCR and masking models is this project's reading of para 7(3), confirmed by Anurag on 18 Dec 2026.
3. **Checked like code** (`precheck/governance.py`, `tests/test_governance.py`): the build fails if a module calls a model API,
   Tesseract or 1A without being listed (para 20: no model used unless inventoried), if a reader's prompt or rules version or its
   model differs from the entry, if a kill switch is read in code but not recorded (or the reverse), or if an entry breaks para 7,
   17 or 21 (no tier, next review more than a year out, validator = developer).
4. **Gaps are findings, not blanks.** One person builds and owns everything here, so no validator is independent and no approver
   exists (the MRMC approves generative AI, para 12). An empty validator or approver is allowed only with a finding that says so.
5. **1A's models are a dependency here, not re-inventoried**: 1A keeps its own; this entry records what this service relies on.

## Consequences
- The page shows four gaps Week 16 closes: the ITR reader shares the slip reader's switch; judgement checks have no switch in
  this service (both S2); no audit view (S3); no mapping of controls to paragraphs (S4).
- Gaps a portfolio can't close: independent validation, a board-approved MRM policy, an MRMC. They stay as findings.
- The code scan is a pattern match on calls (comments removed): a model reached another way (a new SDK, a raw HTTP call) would
  not be caught. A new `import` of a model SDK should add a pattern.
