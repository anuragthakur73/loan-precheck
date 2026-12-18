# Week 17 plan (from 18 Dec 2026) — Project 2: hosting, auth, cost, guide, video, rename

Status: **started 18 Dec.** S0 patch ready, not pushed.
Inputs: claude/project-2-design.md (section 10, row 17); claude/project-2-week-16-plan.md ("Carried to Week 17");
`loan-precheck` main **63123f3** (1,720 passed, 2 skipped on a fresh clone, 18 Dec, Claude's machine).
Way of working (unchanged): Claude builds + checks and hands over a patch; Claude Code in VS Code does the Windows steps;
push after Anurag's OK.
Done when (design section 10): **live URL with auth; cost per application measured.**

## S0 — ADR-015 accepted (Anurag, 18 Dec) — patch `week17-s0-adr015-accepted.patch` (commit a805be2 on 63123f3)
- One line: ADR-015 status "proposed" → "accepted (Anurag, 18 Dec 2026; Week 16 S2)". No other file named it as proposed
  (`docs/governance.md` links it without a status).
| Check (FACT, Claude's machine) | Result |
|---|---|
| Full suite on 63123f3 + patch | 1,720 passed, 2 skipped (same as main alone) |
| Fresh clone of main 63123f3 | patch applies |
- Still "proposed" in the repo: **ADR-011** (OCR reader; "the model has not been run on the held-out slips yet"). Not
  touched: it waits on that run, not on a sign-off.

## Sessions
| # | Task | Done when | Status |
|---|---|---|---|
| S0 | ADR-015 accepted | patch applies, suite unchanged | ✅ patch ready |
| S1 | **Hosting**: pick a host (research current options and prices first, sources cited), deploy 1A and `loan-precheck`, secrets outside the repo, health checks | both services answer at a public URL; 1A drift check passes against the hosted 1A | pending (decision A) |
| S2 | **`/v1` auth and rate limits** (decision 28 Nov) **+ the Week 16 carry-overs**: who turned a switch on is recorded; names instead of "officer" in the audit view; retention job runs daily | unauthenticated → 401; over the limit → 429; every switch change and confirmation carries a user; a planted fault per rule is caught | pending (decisions B, C) |
| S3 | **Cost per application** from the per-call log (per reader, bureau, 1A calls) + **deployment guide** | a report gives cost and time per application on the hosted service; a fresh reader can deploy from the guide alone | pending |
| S4 | **Demo video** (one application end to end, a kill switch drill, the audit view) + **repo rename** + Week 17 summary and case-study section | video linked from README; old repo URL redirects; links and tested anchors still pass | pending (decision D) |
If it overruns: S1, S2, S3, then S4 (MY INFERENCE: the live URL with auth is the "done when"; video and rename can follow).

## Decisions (Anurag, 18 Dec): A, B, C, E approved as suggested below; D open (names suggested, Anurag to pick)
- A: Claude researches hosts with sources, then recommends. B: API key per named user. C: authenticated switch endpoint
  that writes an event with the user; new ADR. E: model reader off by default in the hosted demo, synthetic slips only.
- **D: new repo name `origination-precheck`** (Anurag, 18 Dec; chosen from Claude's four suggestions). README must say it
  stops before sanction and disbursement. Rename in S4.

## S1 research (18 Dec) — what the host must give, and the options
**Needs (FACT, repos at 63123f3 / 82d3106, Claude's machine):**
- `loan-precheck`: SQLite (`logs/applications.sqlite`) and slip images on disk → **persistent disk**; Tesseract (system
  package) → **Docker**; daily retention job; ~93 MB RAM idle (uvicorn, no OCR run yet).
- 1A `bank-policy-qa`: spaCy `en_core_web_lg` for masking — **746 MB peak RAM for spaCy alone** (full app not measured);
  Qdrant and OpenAI embeddings are already external (keys as secrets), so no disk needed for 1A.
- So: **≥ 1.5–2 GB for 1A** (MY INFERENCE from the 746 MB); every 512 MB plan, free tiers included, is out.

| Host | Fits? | Monthly cost (MY ARITHMETIC from listed rates, always on) | India region | Notes (FACT, sources 18 Dec) |
|---|---|---|---|---|
| **Fly.io** | yes (Docker, volumes) | ~USD 16 at Ashburn rates (1A 2 GB, precheck 512 MB, 1 GB volume); less if machines stop when idle | **Mumbai (bom)**; its price multiplier not on the pricing page | RAM USD 6/GB-month; volumes USD 0.15/GB; usage-based, no plan fee |
| **Railway** | yes (Docker, volumes) | ~USD 11–15 (Hobby USD 5 incl. USD 5 usage; memory per GB-second) | Singapore only (secondary source) | Hobby volume 5 GB |
| **Render** | yes | ~USD 32 (1A on 2 GB at USD 25, precheck Starter USD 7, disk USD 0.25/GB) | Singapore nearest | free web services can't attach a disk; 512 MB free plan too small |
| **One VPS** (e.g. DigitalOcean Bangalore) | yes (docker compose, cron) | 2 GB price to confirm | Bangalore | most ops work for Anurag; fixed bill |
| Hugging Face Spaces | **no** | — | — | forum reports (Jul–Dec 2026): free CPU Basic now needs PRO; no free persistent disk |
| Google Cloud Run | no (MY INFERENCE) | — | — | no persistent local disk for SQLite |

**Claude's recommendation (MY INFERENCE): Fly.io, Mumbai.** Docker covers Tesseract; volume for SQLite and images; India
region (a data-residency talking point, though the data is synthetic); pay-per-second, so idle demo machines can stop.
Cost: 1A cold start after idle reloads spaCy (seconds; to measure). Mumbai multiplier and the card rule (pricing page is
inconsistent) to confirm at signup. Account creation and card: Anurag. Railway is the simpler fallback.

**Host chosen: Fly.io (Anurag, 18 Dec; account open, org `anurag-thakur-685`).**
**Correction (Claude, 18 Dec): Fly.io has no Mumbai region.** The live regions page (docs.fly.io/reference/regions, read
18 Dec) lists 17 regions; nearest is **Singapore (sin)**. The "Mumbai bom" claim came from a secondary site
(productgrowth.in) and Claude repeated it without checking Fly's own list. The data-residency point above no longer holds.
Account state (dashboard, 18 Dec): Free Plan, welcome credit active, **no payment method** (Anurag adds it himself).
Found while preparing S1 (FACT, code at 82d3106 / 63123f3): 1A's API has **no authentication**, and `/v1/answer` calls paid
models (Anthropic/OpenAI); loan-precheck reaches 1A at a hard-coded `http://127.0.0.1:8000` default (needs a setting).

## Decisions needed from Anurag (before S1/S2), as first asked
- **A. Host.** Claude researches current options (free tiers and paid) with sources before recommending; not chosen from memory.
- **B. Auth form.** E.g. API key per named user, or login with tokens. MY INFERENCE: API keys per user are enough for a demo
  and give the names S2 needs.
- **C. Kill switches when hosted.** Today a switch is an environment variable or a file; on a host, flipping one means a
  redeploy or shell access, and records no name. Option: an authenticated switch endpoint that writes an event with the user.
  Changes ADR-015's mechanism, so a new ADR.
- **D. New repo name.**
- **E. Model reader on in the hosted demo?** It sends whole slip images to the model provider (ADR-010). Safe with synthetic
  slips only; the hosted demo should refuse anything else or keep the model reader off by default (as today).

## Carried
- Later, not scheduled: OCR in-house → mask → model finds fields; held-out ITR layouts; red-team set; bias assessment;
  run the model on ADR-011's held-out slips.
- A1 sessions, A2 buyer calls, A4 sessions (Anurag). PDF slips.
