# Week 17 (ADR-017): API keys per named user, rate limits, names on every event, the daily retention job.
import asyncio, json, pathlib, threading
import pytest
from fastapi.testclient import TestClient
from precheck import application as A, auth
from precheck.api import _retention_daily, create_app

ROOT = pathlib.Path(__file__).parent.parent
F01 = json.loads((ROOT / "golden" / "F01.json").read_text(encoding="utf-8"))["file"]
KEY_A, USERS_A = auth.new_key("anurag", "admin")
KEY_P, USERS_P = auth.new_key("priya")
USERS = {**USERS_A, **USERS_P}

@pytest.fixture
def store():
    s = A.Store()
    yield s
    s.close()

def _c(store, users=USERS, **env):
    old = {k: auth.os.environ.get(k) for k in env}
    auth.os.environ.update(env)
    try:
        return TestClient(create_app(store, users=users))
    finally:
        for k, v in old.items():
            auth.os.environ.pop(k) if v is None else auth.os.environ.__setitem__(k, v)

def _h(key):
    return {"X-API-Key": key}

def _new(c, key):
    r = c.post("/applications", json={"product": "home_loan", "as_on": "2027-01-15"}, headers=_h(key))
    assert r.status_code == 201, r.text
    return r.json()

# ----------------------------------------------------------------- who may call
def test_no_key_wrong_key_401_and_nothing_changes(store):
    c = _c(store)
    assert c.post("/applications", json={"product": "home_loan"}).status_code == 401
    r = c.post("/applications", json={"product": "home_loan"}, headers=_h("not-a-key"))
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    assert c.get("/applications", headers=_h(KEY_P[:-1])).status_code == 401           # one character short
    assert store.list() == []

def test_every_data_route_needs_a_key(store):
    c = _c(store)
    open_ = {"/health", "/docs", "/openapi.json", "/docs/oauth2-redirect", "/redoc"}
    checked = []
    for route in c.app.routes:
        path = getattr(route, "path", "")
        if path in open_ or not getattr(route, "methods", None):
            continue
        url = path.replace("{aid}", "x").replace("{doc}", "d").replace("{applicant}", "0")
        for m in route.methods - {"HEAD", "OPTIONS"}:
            assert c.request(m, url).status_code in (401, 429), (m, path)   # 429 once 20 keyless calls are counted
            checked.append(path)
    assert len(checked) >= 23                                              # every data route and /me, 18 Dec

def test_health_and_docs_are_open(store):
    c = _c(store)
    assert c.get("/health").json() == {"ok": True, "auth": "on"}
    assert c.get("/openapi.json").status_code == 200

def test_bearer_works_and_me_names_the_user(store):
    c = _c(store)
    assert c.get("/me", headers={"Authorization": f"Bearer {KEY_A}"}).json() == {"user": "anurag", "role": "admin",
                                                                                 "auth": "on"}
    assert c.get("/me", headers=_h(KEY_P)).json()["user"] == "priya"

# ----------------------------------------------------------------- names on the record (Week 16 carry-over)
def test_every_event_and_fact_names_the_user_who_did_it(store):
    c = _c(store)
    a = _new(c, KEY_A)
    aid = a["application_id"]
    a = c.post(f"/applications/{aid}/state", json={"version": 1, "to": "documents_pending"}, headers=_h(KEY_P)).json()
    lf = {**F01, "file_id": aid}
    a = c.put(f"/applications/{aid}/file", json={"version": a["version"], "loan_file": lf}, headers=_h(KEY_A)).json()
    assert [(e["kind"], e["by"]) for e in a["events"]] == [("created", "anurag"), ("state_changed", "priya"),
                                                           ("file_updated", "anurag")]
    assert a["facts_source"]["loan.amount"]["by"] == "anurag"
    view = c.get(f"/applications/{aid}/audit", headers=_h(KEY_P)).json()
    assert "officer" not in json.dumps(view["events"])

def test_two_users_at_once_never_swap_names(store):
    """The actor lives in a context variable; sync routes run in a thread pool. 40 interleaved creates, each must carry
    its own caller."""
    c = _c(store, LOANPRECHECK_RATE_PER_MIN="1000")
    got, errors = [], []
    def go(key, name):
        try:
            for _ in range(20):
                got.append((name, _new(c, key)["events"][0]["by"]))
        except Exception as e:                       # pragma: no cover - reported below
            errors.append(e)
    ts = [threading.Thread(target=go, args=(KEY_A, "anurag")), threading.Thread(target=go, args=(KEY_P, "priya"))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors and len(got) == 40 and all(want == by for want, by in got)

def test_without_users_auth_is_off_and_changes_are_by_officer(store):
    c = _c(store, users={})
    assert c.get("/health").json()["auth"] == "off"
    assert _new(c, "anything")["events"][0]["by"] == "officer"

# ----------------------------------------------------------------- configuration refused
def test_required_but_no_users_refuses_to_start(store, monkeypatch):
    monkeypatch.setenv("LOANPRECHECK_AUTH", "required")
    monkeypatch.delenv("LOANPRECHECK_USERS", raising=False)
    monkeypatch.delenv("LOANPRECHECK_USERS_FILE", raising=False)
    with pytest.raises(auth.ConfigError, match="refusing to start"):
        create_app(store)

@pytest.mark.parametrize("users, why", [
    ({"plain-key": {"user": "a", "role": "officer"}}, "SHA-256"),
    ({auth.key_hash("k").upper(): {"user": "a", "role": "officer"}}, "SHA-256"),
    ({auth.key_hash("k"): {"user": "officer", "role": "officer"}}, "reserved"),
    ({auth.key_hash("k"): {"user": "system", "role": "admin"}}, "reserved"),
    ({auth.key_hash("k"): {"user": "a b", "role": "officer"}}, "letters"),
    ({auth.key_hash("k"): {"user": "a", "role": "root"}}, "role"),
    ({auth.key_hash("k"): {"user": "a"}}, "exactly"),
    ({auth.key_hash("k"): {"user": "a", "role": "officer"}, auth.key_hash("j"): {"user": "a", "role": "admin"}}, "twice"),
])
def test_bad_users_list_refused(users, why):
    with pytest.raises(auth.ConfigError, match=why):
        auth.load_users({"LOANPRECHECK_USERS": json.dumps(users)})

def test_not_json_refused():
    with pytest.raises(auth.ConfigError, match="not JSON"):
        auth.load_users({"LOANPRECHECK_USERS": "{oops"})

def test_users_file_and_only_hashes_kept(tmp_path):
    key, line = auth.new_key("anurag", "admin")
    f = tmp_path / "users.json"
    f.write_text(json.dumps(line))
    users = auth.load_users({"LOANPRECHECK_USERS_FILE": str(f)})
    assert list(users) == [auth.key_hash(key)] and key not in f.read_text()

# ----------------------------------------------------------------- rate limits
def test_over_the_limit_429_per_user(store):
    c = _c(store, LOANPRECHECK_RATE_PER_MIN="3")
    assert [c.get("/me", headers=_h(KEY_A)).status_code for _ in range(4)] == [200, 200, 200, 429]
    r = c.get("/me", headers=_h(KEY_A))
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1 and "anurag" in r.json()["detail"]
    assert c.get("/me", headers=_h(KEY_P)).status_code == 200             # another user is not held back

def test_costly_limit_counts_only_costly_requests(store):
    c = _c(store, LOANPRECHECK_COSTLY_PER_MIN="2")
    aid = _new(c, KEY_A)["application_id"]
    for _ in range(5):                                                    # reads are not costly
        assert c.get(f"/applications/{aid}", headers=_h(KEY_A)).status_code == 200
    codes = [c.post(f"/applications/{aid}/precheck", json={"version": 1}, headers=_h(KEY_A)).status_code
             for _ in range(3)]
    assert codes[:2] == [409, 409] and codes[2] == 429                    # refused (draft) but counted; third stopped

def test_costly_routes():
    class R:
        def __init__(self, m, p):
            self.method, self.url = m, type("U", (), {"path": p})
    yes = [("POST", "/applications/x/documents"), ("POST", "/applications/x/precheck"),
           ("POST", "/applications/x/precheck/answers"), ("POST", "/applications/x/bureau/0")]
    no = [("GET", "/applications/x/documents/d/image"), ("POST", "/applications/x/bureau/0/confirm"),
          ("POST", "/applications"), ("GET", "/applications/x/bureau/0"), ("POST", "/applications/x/documents/d/confirm")]
    assert all(auth.costly(R(*x)) for x in yes) and not any(auth.costly(R(*x)) for x in no)

def test_failed_keys_slowed_per_address(store):
    c = _c(store)
    codes = [c.get("/me", headers=_h(f"guess{i}")).status_code for i in range(21)]
    assert codes[:20] == [401] * 20 and codes[20] == 429
    assert c.get("/me", headers=_h(KEY_A)).status_code == 200            # a right key still works

def test_window_slides():
    t = [0.0]
    w = auth.Window(2, 60, clock=lambda: t[0])
    assert w.take("a") is None and w.take("a") is None and w.take("a") == 60
    t[0] = 60.5
    assert w.take("a") is None

# ----------------------------------------------------------------- retention, daily (Week 16 carry-over)
def test_retention_runs_at_start_and_again_and_survives_a_failure(monkeypatch):
    from precheck import retention
    calls = []
    def fake(store, images, today):
        calls.append(today)
        if len(calls) == 1:
            raise RuntimeError("disk full")
        return []
    monkeypatch.setattr(retention, "run", fake)
    async def go():
        t = asyncio.create_task(_retention_daily(None, None, every=0.01))
        await asyncio.sleep(0.1)
        t.cancel()
    asyncio.run(go())
    assert len(calls) >= 3                                                # the first run failed; the loop went on

def test_retention_loop_starts_only_when_asked(store, monkeypatch):
    from precheck import retention
    calls = []
    monkeypatch.setattr(retention, "run", lambda *a: calls.append(1) or [])
    monkeypatch.delenv("LOANPRECHECK_RETENTION_DAILY", raising=False)
    with TestClient(create_app(store, users={})) as c:
        c.get("/health")
    assert calls == []
    monkeypatch.setenv("LOANPRECHECK_RETENTION_DAILY", "1")
    with TestClient(create_app(store, users={})) as c:
        c.get("/health")
    assert calls == [1]

def test_every_change_in_the_api_passes_the_user():
    """Read the code: every call that writes an event (any A.* function taking `by`) passes by=auth.by(). Covers routes
    the tests above don't walk (documents, bureau, pre-check)."""
    import ast, inspect
    writers = {n for n, f in vars(A).items() if inspect.isfunction(f) and f.__module__ == A.__name__
               and not n.startswith("_") and n != "delete_images" and "by" in inspect.signature(f).parameters}
    assert {"create", "move", "close", "confirm_bureau", "record_precheck", "add_document"} <= writers
    tree = ast.parse((ROOT / "precheck" / "api.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "A" and n.func.attr in writers]
    missing = [f"{c.func.attr} (line {c.lineno})" for c in calls
               if not any(k.arg == "by" and ast.unparse(k.value) == "auth.by()" for k in c.keywords)]
    assert len(calls) >= 16 and missing == []

# ----------------------------------------------------------------- 1A's service token (Week 17, ADR-017)
@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_1a_token_sent_on_every_call(monkeypatch):
    """A local server stands in for 1A and records the headers of each call: mask, answer and the rules GET."""
    import http.server, socketserver
    from precheck import onea, rules
    seen = []
    class H(http.server.BaseHTTPRequestHandler):
        def _reply(self, body):
            seen.append(self.headers.get("Authorization"))
            data = json.dumps(body).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(data)
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self._reply({"masked": "x", "entities": []} if self.path == "/v1/mask" else {"mode": "answer"})
        def do_GET(self):
            self._reply({"api": "v1", "rules": []})
        def log_message(self, *a):
            pass
    srv = socketserver.TCPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        monkeypatch.setenv("LOANPRECHECK_1A_TOKEN", "s" * 40)
        onea.HttpOneA(base).mask("Rahul")
        onea.HttpOneA(base).answer("q?", "home_loan", "2027-01-15")
        rules.LiveRules(base).in_force("home_loan", __import__("datetime").date(2027, 1, 15))
        monkeypatch.delenv("LOANPRECHECK_1A_TOKEN")
        onea.HttpOneA(base).mask("Rahul")                                 # local runs: no token, no header
    finally:
        srv.shutdown(); srv.server_close()
    assert seen == ["Bearer " + "s" * 40] * 3 + [None]

def test_hosted_without_1a_token_refuses_to_start(store, monkeypatch):
    monkeypatch.setenv("LOANPRECHECK_AUTH", "required")
    monkeypatch.setenv("LOANPRECHECK_1A", "http://bank-policy-qa.flycast")
    monkeypatch.delenv("LOANPRECHECK_1A_TOKEN", raising=False)
    with pytest.raises(auth.ConfigError, match="LOANPRECHECK_1A_TOKEN"):
        create_app(store, users=USERS)
    monkeypatch.setenv("LOANPRECHECK_1A_TOKEN", "s" * 40)
    assert create_app(store, users=USERS)                                  # with it, it starts

@pytest.mark.enable_socket
@pytest.mark.allow_hosts(["127.0.0.1"])
def test_1a_refusing_the_token_fails_closed(monkeypatch):
    """1A answers 401 (wrong or missing token): masking is unavailable and the notes are not processed (503 upstream)."""
    import http.server, socketserver
    from precheck import onea
    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(401); self.end_headers(); self.wfile.write(b'{"detail": "service token required"}')
        def log_message(self, *a):
            pass
    srv = socketserver.TCPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pytest.raises(onea.MaskUnavailable):
            onea.HttpOneA(f"http://127.0.0.1:{srv.server_address[1]}", token="wrong" * 8).mask("Rahul")
    finally:
        srv.shutdown(); srv.server_close()
