# Component inventory

Generated from [`governance/inventory.json`](../../governance/inventory.json) by `python -m precheck.governance` (as of 2026-12-18). Do not edit by hand: `tests/test_governance.py` fails if this page and the JSON differ.

Component inventory (Week 16 S1, ADR-014). RBI Guidance on Regulatory Principles for Model Risk Management, 2026 (final, 3 Dec 2026): no model may be used unless it is in the inventory (para 20); minimum fields para 21; decommissioned entries are kept (para 22). RBI RAAI Guidance, 2026 (10 Dec 2026, voluntary): AI inventory paras 106-107. tests/test_governance.py fails if the code uses a model, reader version or kill switch that is not here. Roles, tiers and dates are Demo Bank's (a fictional bank); in this portfolio one person builds and owns everything, so independence is stated as a finding, not claimed.

| Component | Model? | Tier / materiality | Source | Version | Autonomy | Kill switch | Fallback | Personal data out |
|---|---|---|---|---|---|---|---|---|
| **Salary-slip model reader** (`model_reader`) | yes | medium | third-party | slip-v1 | proposes only; the officer accepts or corrects every field (ADR-009) | `model_reader` | The slip is kept with the reason; the officer types the five fields | The whole image, name and PAN included, goes to the model provider; synthetic slips only |
| **ITR model reader** (`itr_reader`) | yes | medium | third-party | itr-v1 | proposes only; the officer accepts or corrects every field (ADR-013) | `model_reader` | The return is kept with the reason; the officer types the five fields | The whole image, name and PAN included, goes to the model provider; synthetic returns only |
| **Salary-slip OCR reader** (`ocr_reader`) | yes | low | open-source | ocr-v1 | proposes only; the officer accepts or corrects every field | `ocr_reader` | The officer types the five fields | None: runs on the machine |
| **Judgement checks through 1A /v1/answer** (`judgement_checks`) | yes | medium | other service (1A) | — | can fail or pass one check; doubt, refusal or no citation = officer to confirm (ADR-005) | Only 1A's own KILL_SWITCH (in 1A's folder) stops it today; this service has no switch of its own (S2) | needs_judgement: the file becomes Query with an officer-to-confirm item | Masked notes only (masking runs first and fails closed) |
| **Masking of the officer's notes through 1A /v1/mask** (`masking`) | yes | high | other service (1A) | — | automatic; fails closed (MaskUnavailable: the notes go nowhere) | Stopping it stops the notes going anywhere (fails closed); 1A's KILL_SWITCH covers 1A's models - not checked for /v1/mask | Fails closed: no judgement check runs; the officer confirms those rules | None itself; it is the control on what leaves |
| **Mock credit bureau** (`bureau`) | no | material | in-house | — | none: every open loan is decided by the officer (ADR-012) | `bureau` | The officer types the score and EMIs from the bureau report | None |
| **Pre-check engine (1B rules)** (`precheck_engine`) | no | material | in-house | — | reports only; the officer decides what to do | Not a model; switching it off means the officer checks by hand, as today | Manual check by the officer | None |
| **Options search** (`options_search`) | no | not material | in-house | — | suggests only | Not a model | No options shown | None |

## Roles, dates and links (para 21)

| Component | Owner | Developer | Validator | Approver | Commissioned | Next review | Upstream | Downstream |
|---|---|---|---|---|---|---|---|---|
| model_reader | Anurag | Anurag (with Claude) | — | — | 2026-12-17 | 2027-12-17 | — | precheck_engine |
| itr_reader | Anurag | Anurag (with Claude) | — | — | 2026-12-18 | 2027-12-18 | — | precheck_engine |
| ocr_reader | Anurag | Anurag (with Claude) | — | — | 2026-12-17 | 2027-12-17 | — | precheck_engine |
| judgement_checks | Anurag | Anurag (with Claude) | — | — | 2026-11-29 | 2027-11-29 | masking | precheck_engine |
| masking | Anurag | Anurag (with Claude) | — | — | 2026-11-29 | 2027-11-29 | — | judgement_checks |
| bureau | Anurag | Anurag (with Claude) | — | — | 2026-12-17 | 2027-12-17 | — | precheck_engine |
| precheck_engine | Anurag | Anurag (with Claude) | — | Anurag (golden files, reviewed_by) | 2026-11-28 | 2027-11-28 | model_reader, itr_reader, ocr_reader, bureau, judgement_checks | options_search |
| options_search | Anurag | Anurag (with Claude) | — | — | 2026-12-04 | 2027-12-04 | precheck_engine | — |

## Validation and findings

### Salary-slip model reader (`model_reader`)

Why a model: Generative AI turning an image into values (para 7(3)); chatbots and similar AI are models (Illustration 4).

Purpose: Propose five fields from a salary slip (employer, pay month, net pay, gross pay, date of joining) for the officer to confirm. Not for: Deciding income or eligibility; any value entering the loan file without the officer's confirmation.

- Validation: 30 synthetic slips x 3 runs: 450/450 values right, same every run (slips/RESULTS.md)
- Validation: 18 held-out slips, 3 new layouts x 3 runs: 270/270 values right (slips/RESULTS.md)
- Finding: No independent validation: tested by its developer (para 7(8), 28)
- Finding: No approver: generative AI is approved by the MRMC (para 12); none exists for Demo Bank
- Finding: Synthetic slips only; accuracy on real slips unknown
- Finding: Personal data in the image reaches a third party; no redaction before the model (RAAI 154, 157)

### ITR model reader (`itr_reader`)

Why a model: Generative AI turning an image into values (para 7(3)).

Purpose: Propose five fields from an ITR (assessment year, form, gross total income, total income, filing date) for the officer to confirm. Not for: Deciding income or eligibility; reading anything but synthetic returns.

- Validation: 15 synthetic returns x 3 runs: 225/225 values right, same every run (itr/recorded_model.json)
- Finding: No independent validation: tested by its developer (para 7(8), 28)
- Finding: No approver: generative AI is approved by the MRMC (para 12)
- Finding: Cannot be stopped without also stopping the slip reader
- Finding: No held-out layouts yet, unlike the slip reader (para 49(4))
- Finding: Personal data in the image reaches a third party; no redaction before the model

### Salary-slip OCR reader (`ocr_reader`)

Why a model: Tesseract's recogniser is an LSTM network (ML) under fixed layout rules; the ML part makes it a model (para 7(3)) - Claude's reading, to confirm.

Purpose: Propose the same five slip fields without sending the image outside the bank. Not for: ITRs (design decision, 10 Dec); any value entering the file unconfirmed.

- Validation: 30 slips the rules were written on: 143/150 = 95.3%, 0 wrong, 7 blank (slips/RESULTS.md)
- Validation: 18 held-out slips, rules frozen first: 38/90 = 42.2%, 0 wrong, 52 blank (slips/RESULTS.md)
- Finding: No independent validation: the same author drew the held-out slips and wrote the rules
- Finding: Generalises poorly to new layouts (42.2% on held-out, para 49(4)); safe only because unsure means blank
- Finding: No approver: medium- and low-risk approvals are delegated by the MRMC (para 12); none named for Demo Bank

### Judgement checks through 1A /v1/answer (`judgement_checks`)

Why a model: Generative AI answering a question about the officer's notes (para 7(3)).

Purpose: Say whether the masked officer's notes show a use or property a rule excludes (DB-HL-001/002, DB-LAP-001/015). Not for: Passing a check on doubt: anything but a clear, cited 'No' goes back to the officer.

- Validation: Golden gate (recorded answers): 59/59 files; missed 0, wrongly passed 0 (README.md)
- Finding: No switch in this service (RAAI 162-164)
- Finding: No independent validation (para 7(8), 28)
- Finding: No approver: generative AI is approved by the MRMC (para 12)

### Masking of the officer's notes through 1A /v1/mask (`masking`)

Why a model: Presidio patterns plus spaCy NER (a statistical model) for names (para 7(3)) - Claude's reading, to confirm.

Purpose: Remove personal data from the officer's notes before they reach a model or the checkpoint file. Not for: Images (slip and ITR images are not masked).

- Validation: 1A's masking tests: kept in 1A, not re-run here (https://github.com/anuragthakur73/bank-policy-qa)
- Finding: Recall on real officer notes never measured (para 49(6))
- Finding: No independent validation (para 7(8), 28)
- Finding: Whether 1A's KILL_SWITCH stops /v1/mask is not checked
- Finding: No approver: high-risk models are approved by the MRMC (para 12)

### Mock credit bureau (`bureau`)

Why not a model: Returns fixed synthetic reports; no estimation. A real bureau score is a credit information company's model, used here only as an input.

Purpose: Give the officer a score and open loans to decide one by one. Not for: Real bureau pulls or real identifiers.

- Validation: Golden F36 filled from the bureau vs typed: same report (tests/test_bureau.py)
- Findings: none

### Pre-check engine (1B rules) (`precheck_engine`)

Why not a model: Fixed criteria (age, income, FOIR, score); RBI Illustration 3: a loan eligibility tool on fixed criteria is not a model. Material, so governed (para 7(3)).

Purpose: Say what is missing or outside policy before the file is submitted. Not for: A credit decision, sanction recommendation or approval prediction (design section 11).

- Validation: Golden gate: 59/59; missed 0, wrongly passed 0 (README.md)
- Validation: Banker set: 701/701 (banker/README.md)
- Validation: Officer re-test (3 officers): see discovery notes (docs/discovery/officer-retest-2026-12-09.md)
- Finding: Golden files reviewed by the same person who wrote the rules

### Options search (`options_search`)

Why not a model: Searches fixed changes (tenure, amount, closing a loan) and re-runs the rules; no estimation.

Purpose: Show at most three changes that would make the file pass. Not for: Advice to the customer; any change made without the officer.

- Validation: Golden gate: options that fail when re-checked: see README (README.md)
- Findings: none
