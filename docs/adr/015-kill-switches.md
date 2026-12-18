# ADR-015: A kill switch for each model, each with a tested fallback (Project 2)

Date: 18 Dec 2026 · Status: accepted (Anurag, 18 Dec 2026; Week 16 S2) · Builds on ADR-005, ADR-010 to ADR-014

## Context
ADR-014's inventory showed two models that couldn't be stopped on their own: the ITR reader shared the slip reader's switch, and
the judgement checks and masking (both through 1A) had no switch in this service at all. RBI's MRM guidance (final, 3 Dec 2026)
asks for kill-switch and suspension arrangements (para 56) and for override and deactivation to be tested (para 50). RAAI
Guidance (10 Dec 2026, voluntary) asks for a fallback to a manual process, tested periodically (paras 101-103, 162-164).

## Decision
1. **One switch per model, six in all**: `KILL_SWITCH_MODEL_READER` (salary slips only, no longer the ITR reader),
   `KILL_SWITCH_ITR_READER`, `KILL_SWITCH_OCR_READER`, `KILL_SWITCH_BUREAU`, `KILL_SWITCH_JUDGEMENT_CHECKS`,
   `KILL_SWITCH_MASKING`; `KILL_SWITCH` stops them all. Variable or file, read before every call, no restart (as ADR-010).
   The inventory check (ADR-014) now fails for any model without a switch of its own, 1A-backed ones included.
2. **Every switch falls back to the officer, never to a pass:**
   - readers: the document is kept with "switched off"; the officer types the fields (unchanged).
   - bureau: the officer types score and EMIs (unchanged).
   - judgement checks: no call to 1A `/v1/answer`; each notes check is "officer to confirm"; the file can't be Eligible on them.
   - masking: nothing is sent to 1A. **The notes are replaced by a notice, not removed**: with no notes, DB-HL-002 passes
     ("nothing on the file shows an exclusion"), so removing them would turn a switch into a pass. Every notes check goes to
     the officer. With the switch on, a file with notes runs even with no 1A client (before, it was refused, 503).
3. **Every refusal is on record:** `document_added` names the readers that were switched off; `precheck_recorded` names
   `masking` / `judgement_checks` if they were off during the run; a refused bureau pull is a new `switched_off` event.
   Recording the refusal raises the application's version by one, so the officer reloads (the 503 says so).
4. **`GET /governance/switches`**: each switch, whether it is on (own or global), and its fallback, from the inventory.
5. **The drill is a test** (`tests/test_killswitches.py`): each switch stops its own component and no other; the global switch
   stops all; a switch file works without a restart; F20 (whose notes the model passes) is not passed under either 1A switch;
   no golden file with notes passes a notes check with masking off.

## Consequences
- The browser demo now bundles `precheck/killswitch.py` (`flow.py` and `judge.py` read it). In the browser no switch file or
  variable exists, so nothing changes there.
- Switching masking off sends nothing out but still writes the officer's raw notes in the application record, as before;
  only the run's checkpoint holds the notice instead.
- Not done: alerting when a switch is turned on, or who turned it on (a file or a variable leaves no name). Week 17's hosting
  should put the switches behind authentication and log the operator.
