# ADR-017: Hosting on Fly.io, an API key per named user, rate limits, and 1A kept private (Project 2)

Date: 18 Dec 2026 · Status: proposed (Week 17 S1) · Builds on ADR-008, ADR-010, ADR-015, ADR-016

## Context
Design v0.3, section 10, Week 17: a live URL with authentication, and `/v1` auth and rate limits (decision 28 Nov). Week 16
carried three items to hosting: record who acts (the audit view showed "officer"), run the retention job daily, and record
who turns a kill switch on. Decisions (Anurag, 18 Dec): host Fly.io; one API key per named user (B); model reader off in the
hosted demo (E); region Singapore; 1A private, with login in place before anything is public.

Found while preparing (18 Dec): 1A's API has no login, and `/v1/answer` calls paid models, so a public 1A would let anyone
spend the API credit. Fly.io has no Indian region (docs.fly.io/reference/regions, read 18 Dec); Singapore is nearest.

## Decision
1. **Two Fly apps in Singapore.** `origination-precheck` (this service) is public over HTTPS. `bank-policy-qa` (1A) has **no
   public IP**: it is reached only as `bank-policy-qa.flycast` from apps in the same Fly organisation (Flycast), deployed with
   `--flycast --no-public-ips`. **And 1A needs a service token** (`ONEA_SERVICE_TOKEN` on 1A, the same value as
   `LOANPRECHECK_1A_TOKEN` here; Anurag, 18 Dec: "apply the suggested fixes"): every 1A route except `/v1/health` refuses
   a call without it, so a public address allocated by mistake, or another app in the organisation, gets only 401s and no
   paid model call. Hosted, neither service starts without it; a 401 from 1A fails closed here (notes not processed, 503).
2. **API key per named user** (`precheck/auth.py`). Keys are 256-bit random; only their SHA-256 is stored (Fly secret
   `LOANPRECHECK_USERS`). Sent as `X-API-Key` or `Authorization: Bearer`. Open without a key: `/health` and the OpenAPI
   pages (no data). The image sets `LOANPRECHECK_AUTH=required`: with no users the service does not start. Without that
   setting (local runs, tests) and with no users, auth is off and changes are by "officer", as before.
3. **Names on the record.** Every change passes `by=` the user id (a handle such as "anurag", never customer data); events,
   facts' sources and the audit view show it. "officer" and "system" are reserved. A test reads `api.py` and fails if any call
   that writes an event omits the user.
4. **Rate limits per user, in memory:** 120 requests a minute; costly requests (upload, pre-check, answers, bureau pull: they
   may call a model) 10 a minute and 200 a day; 20 failed keys a minute per client address. Over a limit: 429 with
   Retry-After. All configurable by environment variable.
5. **Retention daily, inside the service** (`LOANPRECHECK_RETENTION_DAILY=1`): at start and every 24 hours; a failed run is
   logged and retried the next day. So this machine stays up (`min_machines_running = 1`, auto stop off); a Fly volume can be
   attached to one machine only, so a separate scheduled machine could not reach the data.
6. **Same OCR engine as measured.** The image is Ubuntu 24.04, whose Tesseract is 5.3.4 (slips/RESULTS.md); the build fails
   if the version differs. OCR reader on (it runs on the machine); the model reader stays off (ADR-010: images would leave).
7. **Data on volumes, root dropped.** SQLite, runs and slip images on the `precheck_data` volume; 1A's audit logs on
   `onea_logs`. Each container starts as root only to take the volume, then runs as an unprivileged user.

## Consequences
- **Measured (Claude's machine, 18 Dec, not on Fly yet):** loan-precheck idle ~93 MB; 1A 887 MB with the NER model loaded,
  3.7 s from start to healthy and 2.6 s more on the first masking call. So 1A gets 2 GB and stops when idle; loan-precheck
  gets 512 MB and stays up. (1A's stop-when-idle was reversed the same day: see "Cold start" below.)
- **Cost (MY ARITHMETIC from Fly's listed Ashburn rates, 18 Dec; Singapore rates not on the pricing page):** ~USD 16 a month
  with both machines always on; 1A stopping when idle lowers it. To replace with the real bill (Week 17 S3).
- **Cold start, measured on Fly (18 Dec, Anurag's run):** 1A stopped when idle; a pre-check with notes woke it (machine up
  in 0.6 s, app reachable ~7 s after the wake), but the first `/v1/mask` never answered within this service's 30 s wait:
  503, notes not processed (fail closed, as designed). Likely the masking model loading on a shared CPU (the logs show no
  mask response at all, so not proven). **Decided (Claude, at Anurag's request): 1A always on** (auto stop off, one
  machine) **and the masking model loaded before 1A opens its port** (`ONEA_PRELOAD_MASKING=1`), with "masking ready in N s"
  logged. A longer wait was rejected: the load time on Fly is unknown and a slow or failing first pre-check is the wrong
  thing to demonstrate. Cost: the 2 GB machine runs all month (my estimate ~USD 12-13 at Ashburn rates; S3 replaces it with
  the bill).
- Limits are per machine and reset on restart; enough for one machine, not for several.
- 1A is protected twice: no public address, and the service token. It has no per-user login of its own: every call is
  on behalf of this service, which records the user. The token is one shared secret; rotating it means setting both apps.
- Not done yet: **who turns a kill switch on** (decision C, 18 Dec: an authenticated switch endpoint that writes an event;
  next patch, own ADR). Today a switch is a Fly secret (`fly secrets set KILL_SWITCH_...=1`, which restarts the machine) and
  Fly's own log, not this service, records who set it.
- Not tested here: the Docker build itself (Docker Hub is not reachable from Claude's workspace). The image's command was run
  on Ubuntu 24.04 with the same settings; Fly's remote builder does the real build.
