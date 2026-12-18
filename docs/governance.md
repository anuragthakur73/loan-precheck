# Governance: what RBI asks, what this repo does, and what it doesn't

Week 16 of Project 2 (18 Dec 2026). Demo Bank is fictional and every document is synthetic: this page shows how the controls an
Indian bank would need map to RBI's guidance, built and tested, and says plainly where a one-person portfolio project stops.

## The two RBI documents (checked on rbi.org.in, 18 Dec 2026)
| | Status | What it is |
|---|---|---|
| [Guidance on Regulatory Principles for Model Risk Management, 2026](https://www.rbi.org.in/scripts/bs_viewcontent.aspx?Id=5240) ("MRM") | **Final**, 3 Dec 2026 (DoR.ORG.REC.271/26-01-001/2026-27), after a draft of 24 Jun 2026. No effective date found in the text or the press release | Expectations for every model a regulated entity uses, its own, third-party and AI |
| [Guidance on Responsible Adoption of AI in the Financial Sector, 2026](https://www.rbi.org.in/scripts/NotificationUser.aspx?Id=13782&Mode=0) ("RAAI") | 10 Dec 2026, built on the FREE-AI committee report (Aug 2025). **Voluntary** (para 4) | Principles and practices for AI in financial services |
Paragraph numbers below were checked against both texts on 18 Dec 2026. "Para" means MRM unless marked RAAI.

## What counts as a model here
The final MRM guidance excludes deterministic rule systems from "model" but still expects governance for material ones (para
7(3)); its Illustration 3 is a loan eligibility tool on fixed criteria: not a model. So the **pre-check engine and options search
are not models**, and the **two model readers, the OCR reader and 1A's answer and masking are**. Calling OCR (Tesseract's LSTM)
and masking (spaCy NER) models is this project's reading, confirmed by Anurag (18 Dec 2026). The full list, with tiers, owners, switches and findings:
[component inventory](governance/inventory.md) (`model_reader`, `itr_reader`, `ocr_reader`, `judgement_checks`, `masking`,
`bureau`, `precheck_engine`, `options_search`).

## Control by control
Status: **met** (built and tested here), **partial** (built, with a stated limit), **gap** (not done; why).

| Control | MRM | RAAI | In this repo | Evidence | Status |
|---|---|---|---|---|---|
| Inventory; no model used unless listed | 20, 21 | 106–107 | `governance/inventory.json`; the build fails if code calls a model, reader version or switch not listed ([ADR-014](adr/014-governance-inventory.md)) | `tests/test_governance.py` | met |
| Decommissioned models kept | 22 | — | `status: decommissioned` allowed; none yet | — | partial (unused) |
| Model or not, and why | 7(3), Illus. 3–4 | — | `model_basis` per entry | inventory page | met |
| Risk tiering | 17–19 | 35–39 | High / medium / low per model, materiality for non-models; next review within a year | `tests/test_governance.py` | partial: set by the owner, no annual review run yet |
| Owner, developer, validator, approver | 7(4)–(8), 15 | — | Owner and developer named; validator and approver empty, each with a finding | inventory page | **gap**: one person builds everything; no independent validator |
| Board policy; MRMC approves generative AI | 8, 10, 12 | 18–21 | — | — | **gap**: needs a bank |
| Validation before use, out-of-sample | 28–30, 49(4) | — | Golden gate (54 files, 59 expected results), banker set, 18 held-out slip layouts drawn after the OCR rules were frozen | `slips/RESULTS.md`, CI | partial: not independent; no held-out ITR layouts |
| Third-party model (Anthropic) | 43–47 | 111–129 (117: accountability stays) | Model fixed in code; a new model or prompt fails the inventory test; recorded runs replayed offline | `tests/test_governance.py`, recordings | partial: no contract, audit rights or exit plan (para 45) |
| Change log and versions | 40 | 100, 109 | Prompt and rules versions tied to the inventory; git history; ADRs | `tests/test_governance.py` | met |
| Decision and exception records | 34 | — | Banker decisions with dates in ADRs; golden files signed `reviewed_by`; officer reasons on record (bonus month, closing) | ADRs, `golden/` | met |
| Documentation, traceability | 23, 52 | 100 | ADR-001 to ADR-016; the audit view traces every figure to its document or bureau line and the officer ([ADR-016](adr/016-audit-and-retention.md)) | `tests/test_audit_retention.py` | met |
| Explainability | 49(1) | 150 | Every check cites its rule and policy version; a judgement shows the model's answer and citation | golden gate | met for the pre-check |
| Hallucination control | 49(2) | — | Readers copy, code converts; unsure = blank; judgement checks: anything but a cited, unhedged answer goes to the officer | `tests/test_readers.py`, `tests/test_judge.py` | met |
| Output variation | 49(5) | — | Each reader run 3 times on the same images | recordings: same values every run | met (measured) |
| Bias and fairness | 49(3) | Sutra: fairness | — | — | **gap**: synthetic data has no real population to test |
| Data and concept drift | 49(6) | — | Officer's changes counted per reader (`/governance/readers`) | `tests/test_audit_retention.py` | partial: counted, no threshold or alert |
| Stress, adversarial, red-teaming | 50(i) | — | Scanned and dim-photo slip images; prompts say text in an image is content, not instructions | slip sets | partial: no red-team or injection test set |
| Override, suspension, deactivation tested | 50(ii) | 162–164 | Six kill switches, each falling back to the officer; a drill test per switch ([ADR-015](adr/015-kill-switches.md)) | `tests/test_killswitches.py` | met |
| Generative / agentic safeguards | 54 | 137–145, 157 | Readers have no tools and a fixed output schema; the LangGraph workflow can only ask the officer | code | partial: no prompt-injection tests |
| Human oversight, override, kill switch | 56 | 40–43, 101–103 | The officer confirms every field and decides every bureau loan; nothing a reader says reaches the file unconfirmed | `tests/test_documents.py`, `tests/test_bureau.py` | met |
| Automation bias | 57 | — | Kept / changed per reader, read beside measured accuracy | `/governance/readers` | partial: measured, no action threshold |
| Reviewer expertise | 58 | — | — | — | **gap**: officer training is the bank's |
| Consumer harm, grievance, disclosure | 24, 55 | 149–152 | An officer's tool, not customer-facing; never predicts the credit decision | design section 11 | not applicable as built |
| Personal data | — | 77, 154, 157 | Notes masked before any model (fails closed); identity fields refused; images deleted and notes cleared 30 days after closing (stored notes overwritten on disk); model readers off by default | `tests/test_audit_retention.py`, `tests/test_graph.py` | partial: slip and ITR images go whole to the model provider when its reader is on |
| Incident response | — | 168–170 | Switches stop a component; refusals are events | — | **gap**: no detection, escalation or root-cause process |

## The gaps, in one place
1. **No independent validation, no approver, no board policy, no MRMC.** A portfolio can't supply them; the inventory records
   each as a finding instead of leaving the field blank.
2. **No bias assessment.** Synthetic files have no real population; a pilot would need one before use.
3. **Images go to a third-party model.** The OCR reader keeps them in-house but finds only 42% of fields on new layouts. A
   later option (not built): OCR in-house, mask the text, then a model finds the fields.
4. **No red-team or prompt-injection test set**, and no incident process.
5. **Who turned a switch on is not recorded** by this service (a switch is a Fly secret; Fly's own log shows who set it),
   and nothing alerts. Every other change now names its user (ADR-017, Week 17); the switch endpoint is next (decision C).
6. **Retention**: whether a salary slip is a record the PMLA rules keep for 10 years, and the bank's own period for loan
   documents, are for a bank's compliance team ([ADR-016](adr/016-audit-and-retention.md)).
