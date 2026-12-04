# ADR-001: Loan-file schema: reject identifiers, list what is missing, golden files written by hand

Date: 29 Nov 2026 · Status: accepted (Week 7 S4) · Design: Project 1B design v0.3 (sections 3 and 7)

## Context
1B checks a loan file before the branch officer submits it. Three branch officers (28 Nov) check documents
against the checklist first, all asked for "a list of pending checks", and confirmed that all 23 field groups in
the interview kit (16 home loan, 3 car, 4 LAP) are available before submission. Anurag marked all 23 required,
the conditional ones only when they apply. 1A (`bank-policy-qa`) masks personal data; 1B should never hold it.

## Decision
1. **Pydantic v2 schema** (`precheck/schema.py`), `extra="forbid"` on every model: a field not in the schema is
   rejected. A recursive check also rejects identity keys anywhere in the file (name, PAN, Aadhaar, passport,
   address, PIN, phone, email, date of birth, account number, CKYC, GSTIN ...) with a plain message citing the
   DPDP Act 2023. Age is used instead of date of birth. Free text (`notes`) goes through 1A's `/v1/mask` before
   any model call.
2. **Two kinds of problem.** Malformed (wrong type, impossible value, two primary applicants, a car file with a
   property block, a home-loan purpose on a car loan) -> rejected. **Missing -> accepted**: every fact is optional
   in the type, and `precheck/completeness.py` lists what is missing as pending items (field path or `doc:<code>`,
   label, rule ID, stage). Officers build files in stages, so "missing" is a normal state, not an error.
3. **Conditional rules** (design section 3): ITR years, vintage and annual ITR income only for self-employed
   earners; salary fields only for salaried earners; pension-earning only when the maturity age passes 65 (it then
   decides 65 or 70, DB-HL-004), and pension proof when it is claimed; co-applicant relationship and co-owner, and
   income fields only if the income is counted; residual life only for resale (DB-HL-021); approved plan / OC
   only for a ready property; construction stage and builder's demand letter for under-construction property,
   with stage `before_disbursement` (listed, not a blocker); car price break-up with the TCS and extended-warranty
   lines stated, 0 if none (officers' note, DB-VL-007); LAP rental income only if counted.
4. **Documents** from the policy text: home loan DB-HL-024, car DB-VL-017 (pre-sanction list), following the
   applicant type and purpose. LAP documents: Week 9.
5. **Golden files** (`golden/F*.json`, 16 files, 19 expected results; F05, F11 and F16 are checked on two dates). Each
   holds the loan file, the computed numbers (EMI, LTV, FOIR, maturity age) and, per as-on date, the expected
   pending list, status of each check (pass / fail / deviation / pending), deviations, approver, overall status
   and fix. **Expected results are written by hand** in `golden/build.py` from the design table and the policy
   text, because the S5 engine (also written by Claude) will be graded against them. The facts come from one
   all-pass home-loan file and one all-pass car file; each golden file changes only what its case needs.
6. **The golden data is tested, not trusted** (`tests/test_golden.py`): JSON equals the builder's output; numbers
   equal the design table; every numeric expectation agrees with the caps written in the policy *text*
   (hard-coded in the test, independent of the params S5 reads through `/v1/rules`); the overall status follows
   the order of precedence. Three planted errors (a wrong check status, a deviation under v1.0, a wrong overall
   status) each failed the tests.
7. **LTV value basis (Anurag, 28 Nov):** from home loan v1.1, LTV is on the lower of the property cost and the
   valuer's market value (1A DB-HL-009 v1.1; v1.0 keeps cost). So a file without a valuation is "pending" on LTV,
   not "pass" (F13), and F16 shows the same file passing under v1.0 and failing under v1.1.
8. **Reviews** are recorded only in `golden/reviews.csv` (one row per file: reviewed_by, reviewed_on, comment);
   the builder copies them into the JSON. Hand edits to the JSON fail the tests.
9. **Self-employed ITR years (Anurag, 28 Nov):** Demo Bank keeps 2 years (DB-HL-005), although one officer's bank
   asks for 3.

## Alternatives considered
- Required fields as required in Pydantic: a file missing a credit score would be rejected, not reported as
  "Query – Pending Documents". Rejected: the pending list is the feature officers asked for.
- Expected results computed by the checking code: quicker, but the engine would grade itself. Rejected.
- Date of birth instead of age: more precise for maturity age, but it is an identifier. Rejected.

## Consequences
- The schema covers home loan and car fully, LAP fields only (LAP checks in Week 9).
- Rule IDs on pending items are for the report; S5 confirms each exists in the version in force via `/v1/rules`.
- The golden set is written by the builder. Anurag's banker set (10 files, design section 7) stays the independent
  test and is never used for tuning.

## 4 Dec 2026 (Week 9 S1, ADR-006): existing loans, loan by loan
New optional field on each applicant: `existing_loans: [{kind, emi}]` (kind: home, car, two_wheeler, personal,
education, gold, consumer, business, lap, other). It lets the options close one existing loan at a time (Anurag, 4
Dec). The EMIs must add up to `existing_emis` (else the file is rejected); given alone, they set it. Optional: a file
with only the total is checked exactly as before.

## 4 Dec 2026 (Week 9 S2, ADR-007): LAP
LAP purposes are now the policy's own list (DB-LAP-001): `personal`, `own_business`, `takeover` (Anurag, 4 Dec;
education, medical, a wedding and debt consolidation are personal). New fact `property.all_owners_on_loan`, confirmed
by the officer (DB-LAP-002); `property.colony_authorised` is confirmed for LAP too (DB-LAP-015). Document codes for
DB-LAP-021: `end_use_undertaking`, `takeover_loan_statement`, `registered_lease`, `rent_credits_6m`.
