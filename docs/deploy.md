# Deploying to Fly.io (Week 17, ADR-017)

Two apps in Singapore (Fly has no Indian region): **`origination-precheck`** (this service, public, API key per user) and
**`bank-policy-qa`** (1A, private: no public IP, reached only from inside the Fly organisation, and only with a service
token). Synthetic data only.
Commands are PowerShell (Windows). Fly app names are global: if one is taken, pick another and change `app =` in that
repo's `fly.toml` (and `LOANPRECHECK_1A` here if it is 1A's name).

**Secrets are typed by you in your own terminal**, never pasted into a chat or committed. The users list holds only key
hashes; the keys themselves go to the people they are for.

## 0. Once
1. Fly dashboard → Billing: add a card (a 2 GB machine needs one).
2. Install flyctl and log in (opens the browser):
   ```powershell
   pwsh -Command "iwr https://fly.io/install.ps1 -useb | iex"
   fly auth login
   ```

## 1. 1A, private (in the `bank-policy-qa` folder)
Make the service token once; it goes on both apps (1A checks it, this service sends it):
```powershell
$t = python -c "import secrets; print(secrets.token_urlsafe(32))"
```
```powershell
fly apps create bank-policy-qa
fly volumes create onea_logs -r sin -s 1 -a bank-policy-qa -y
fly secrets set ANTHROPIC_API_KEY=... OPENAI_API_KEY=... QDRANT_URL=... QDRANT_API_KEY=... -a bank-policy-qa --stage
fly secrets set "ONEA_SERVICE_TOKEN=$t" -a bank-policy-qa --stage
fly deploy --flycast --no-public-ips
fly ips list -a bank-policy-qa          # must show ONLY a private v6 address; release any other: fly ips release <ip>
```

## 2. This service (in the `loan-precheck` folder)
```powershell
fly apps create origination-precheck
fly volumes create precheck_data -r sin -s 1 -a origination-precheck -y
python -m precheck.auth new anurag --role admin       # prints the key ONCE: keep it in your password manager
```
Put every user's entry (the printed `"<hash>": {...}` lines, comma-separated) in one JSON object in a file
`users.secret`, on one line, in single quotes: `LOANPRECHECK_USERS='{"<hash>": {"user": "anurag", "role": "admin"}}'`.
Then:
```powershell
Get-Content users.secret | fly secrets import -a origination-precheck --stage
Remove-Item users.secret
fly secrets set "LOANPRECHECK_1A_TOKEN=$t" -a origination-precheck --stage      # same $t as 1A; then close the window
fly deploy
```
To add a user later: `python -m precheck.auth new <user>`, add the entry to the same JSON, import again (the machine
restarts with the new list). To remove one: import the list without them.

## 3. Check it (each must hold before the URL goes in the README)
```powershell
$u = "https://origination-precheck.fly.dev"; $k = @{ "X-API-Key" = "<your key>" }
Invoke-RestMethod "$u/health"                                   # ok: true, auth: on
Invoke-WebRequest "$u/applications" -SkipHttpErrorCheck | % StatusCode     # 401
Invoke-RestMethod "$u/me" -Headers $k                           # user: anurag
Invoke-WebRequest "https://bank-policy-qa.fly.dev/v1/health" -SkipHttpErrorCheck   # must FAIL: 1A is not public
fly ssh console -a origination-precheck -C "python3 -c \"import urllib.request as u; u.urlopen(u.Request('http://bank-policy-qa.flycast/v1/mask', data=b'{}', headers={'Content-Type': 'application/json'}))\""   # must fail with 401: no token
fly logs -a origination-precheck                                # "retention: 0 application(s) done on <today>"
```
Then one application end to end (F01 with notes, so 1A's masking runs over the private network): the pre-check report
must equal the local one.

## Operating
- **Kill switch:** `fly secrets set KILL_SWITCH_MODEL_READER=1 -a origination-precheck` (or `KILL_SWITCH=1` for all); the
  machine restarts with it. Off: `fly secrets unset ...`. `GET /governance/switches` shows the state. Fly's activity log
  shows who set it; this service does not yet (next patch, decision C).
- **Rotating the 1A token:** make a new `$t`, set it on 1A, then on this service (calls fail closed in between).
- **Logs:** `fly logs -a <app>`. 1A's audit logs are on its volume (`/data/logs`).
- **Cost:** `fly dashboard` → Billing → usage. 1A stops when idle; the first call after that waits a few seconds.
- **Limits:** 120 requests a minute per user, 10 costly a minute, 200 costly a day (`LOANPRECHECK_RATE_PER_MIN`,
  `LOANPRECHECK_COSTLY_PER_MIN`, `LOANPRECHECK_COSTLY_PER_DAY` in `fly.toml` `[env]` to change).
