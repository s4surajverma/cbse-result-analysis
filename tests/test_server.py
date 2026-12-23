"""
Server behaviour: no result processing on the server, authentication,
Superadmin approval, role-based authorisation and security headers.
"""
import itertools
import re

import pytest
from fastapi.testclient import TestClient

_counter = itertools.count(1)


def _sa_login(client):
    r = client.post("/superuser/login", data={"username": "admin", "password": "Sup3rAdmin!pw"},
                    follow_redirects=False)
    assert r.status_code == 303
    return client


def _region_id(app_module, name):
    from database import SessionLocal
    from models import Region
    db = SessionLocal()
    try:
        return db.query(Region).filter(Region.name == name).first().id
    finally:
        db.close()


def _import_kvs(client, rows):
    body = "kv_code,kv_name,region,cbse_school_code,state,is_active\n" + "\n".join(rows) + "\n"
    return client.post("/superuser/institutions/import", files={"file": ("kvs.csv", body.encode(), "text/csv")},
                       follow_redirects=False)


@pytest.fixture()
def kvs(client, app_module):
    """Two KVs in Patna and one in Ranchi (unique codes per test)."""
    n = next(_counter)
    sa = TestClient(app_module.app)
    _sa_login(sa)
    codes = [f"P{n}A", f"P{n}B", f"R{n}A"]
    r = _import_kvs(sa, [f"{codes[0]},KV Test Patna A {n},Patna,{900000 + n * 10},Bihar,1",
                         f"{codes[1]},KV Test Patna B {n},Patna,,Bihar,1",
                         f"{codes[2]},KV Test Ranchi A {n},Ranchi,{900000 + n * 10 + 1},Jharkhand,1"])
    assert r.status_code == 303 and r.headers["location"].endswith("err="), r.headers["location"]
    from database import SessionLocal
    from models import KendriyaVidyalaya
    db = SessionLocal()
    try:
        out = {c: db.query(KendriyaVidyalaya).filter(KendriyaVidyalaya.kv_code == c).first().id for c in codes}
    finally:
        db.close()
    out["n"] = n
    out["codes"] = codes
    return out


def _register_kv(client, email, kv_id, region_id, **extra):
    data = {"role": "KV", "name": "Test Principal", "designation": "Principal", "mobile": "9876543210",
            "email": email, "password": "Passw0rd123", "password_confirm": "Passw0rd123",
            "region_id": str(region_id), "kv_id": str(kv_id) if kv_id else ""}
    data.update(extra)
    return client.post("/register", data=data)


def _register_ro(client, email, region_id):
    return client.post("/register", data={
        "role": "RO", "name": "Test Officer", "designation": "Assistant Commissioner", "mobile": "+91 98765 43211",
        "email": email, "password": "Passw0rd123", "password_confirm": "Passw0rd123", "region_id": str(region_id)})


def _user_id(email):
    from database import SessionLocal
    from models import User
    db = SessionLocal()
    try:
        return db.query(User).filter(User.email == email).first().id
    finally:
        db.close()


def _approve(app_module, email, **form):
    sa = _sa_login(TestClient(app_module.app))
    data = {"action": "approve", "back_status": "PENDING"}
    data.update(form)
    r = sa.post(f"/superuser/accounts/{_user_id(email)}/action", data=data, follow_redirects=False)
    assert r.status_code == 303
    return r.headers["location"]


def _login(client, email, pw="Passw0rd123"):
    return client.post("/login", data={"email": email, "password": pw}, follow_redirects=False)


# ---------------------------------------------------------------------------
# Server never processes result data
# ---------------------------------------------------------------------------

def test_single_year_pages_are_local_shells(client):
    for p in ["/", "/upload", "/export", "/advanced-analysis", "/analysis/CLASS_X", "/analysis/CLASS_XII/subjects",
              "/analysis/CLASS_X/toppers/ninety", "/analysis/CLASS_XII/teachers"]:
        r = client.get(p)
        assert r.status_code == 200, p
        assert 'id="localPageRoot"' in r.text, p
        assert "processed locally on your device" in r.text
    assert client.get("/analysis/CLASS_IX").status_code == 404
    assert client.get("/analysis/CLASS_X/nonsense").status_code == 404


def test_result_upload_and_student_apis_refused(client):
    r = client.post("/api/upload/result", files={"file": ("x.txt", b"SCHOOL : - 1 KV\n22100000 M QZXA B 101 PASS\n")})
    assert r.status_code == 415
    assert client.post("/api/upload/result", content=b"raw", headers={"content-type": "text/plain"}).status_code == 410
    for url in ["/api/export/CLASS_X", "/api/export_combined", "/api/analysis/CLASS_X",
                "/api/analysis/CLASS_X/subjects/041/students", "/api/advanced-analysis/students/template"]:
        assert client.get(url).status_code == 410, url
    assert client.post("/api/advanced-analysis/students/upload", files={"file": ("s.xlsx", b"x")}).status_code == 415
    assert client.post("/api/delete/results/CLASS_X").status_code == 410


def test_oversized_and_cross_site_requests_rejected(client):
    r = client.post("/contact", content=b"a" * (300 * 1024), headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 413
    r = client.post("/login", data={"email": "a@b.cd", "password": "x"}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403


def test_security_headers(client):
    r = client.get("/")
    csp = r.headers["content-security-policy"]
    assert "connect-src 'self' https://cdn.jsdelivr.net" in csp
    assert "'unsafe-eval'" not in csp
    assert r.headers["x-frame-options"] == "DENY"
    w = client.get("/static/js/engine.worker.js")
    assert w.status_code == 200 and "'unsafe-eval'" in w.headers["content-security-policy"]


def test_engine_bundle_contains_only_engine_code(client, app_module):
    r = client.get(f"/engine/bundle.json?v={app_module.ENGINE_VERSION}")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
    files = r.json()["files"]
    assert "core/parser.py" in files and "core/local_engine.py" in files and "templates/analysis.html" in files
    assert "templates/local/ro_analysis.html" in files
    assert not any(k.startswith(("main", "models", "auth", "database", "config")) for k in files)


def test_usage_log_accepts_metadata_only(client):
    ok = client.post("/api/usage/upload-log", json={"school_name": "KV X", "exam_year": "2025", "class_level": "CLASS_X"})
    assert ok.status_code == 200
    bad = client.post("/api/usage/upload-log", json={"school_name": "KV X", "exam_year": "2025",
                                                       "class_level": "CLASS_X", "students": [{"name": "A"}]})
    assert bad.status_code == 400
    assert client.post("/api/usage/upload-log", json={"exam_year": "20x5", "class_level": "CLASS_X"}).status_code == 400


# ---------------------------------------------------------------------------
# Guest restrictions
# ---------------------------------------------------------------------------

def test_guest_cannot_access_protected_features(client):
    for p, reason in [("/kv/library", "kv"), ("/kv/compare", "kv"), ("/ro", "ro"), ("/ro/data", "ro")]:
        r = client.get(p, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/login?next=") and f"reason={reason}" in r.headers["location"]
    for api in ["/api/kv/profile", "/api/ro/institutions", "/api/ro/school-code-directory"]:
        assert client.get(api).status_code == 403
    assert client.get("/superuser/accounts", follow_redirects=False).headers["location"] == "/superuser/login"
    page = client.get("/features")
    assert page.status_code == 200 and "Login required" in page.text
    nav = client.get("/").text
    assert "bi-lock-fill" in nav and 'href="/login"' in nav


def test_login_reason_and_safe_next(client):
    r = client.get("/login?next=/kv/library&reason=kv")
    assert "approved Kendriya Vidyalaya accounts" in r.text
    r = client.get("/login?next=//evil.example/x")
    assert 'value="//evil.example/x"' not in r.text


# ---------------------------------------------------------------------------
# Registration, approval, roles
# ---------------------------------------------------------------------------

def test_registration_validation(client, kvs, app_module):
    pid = _region_id(app_module, "Patna")
    r = client.post("/register", data={"role": "KV", "name": "", "designation": "", "mobile": "123", "email": "bad",
                                       "password": "short", "password_confirm": "x", "region_id": str(pid)})
    assert r.status_code == 400
    for msg in ("valid 10-digit mobile", "valid work e-mail", "at least 8 characters", "Select your Kendriya Vidyalaya"):
        assert msg in r.text
    email = f"dup{kvs['n']}@kvs.gov.in"
    assert _register_kv(client, email, kvs[kvs["codes"][0]], pid).status_code == 200
    r = _register_kv(client, email, kvs[kvs["codes"][0]], pid)
    assert r.status_code == 400 and "already exists" in r.text


def test_kv_account_lifecycle_and_isolation(client, kvs, app_module):
    pid = _region_id(app_module, "Patna")
    email = f"kv{kvs['n']}@kvs.gov.in"
    r = _register_kv(client, email, kvs[kvs["codes"][0]], pid)
    assert r.status_code == 200 and "pending approval" in r.text
    r = _login(client, email)
    assert r.status_code == 403 and "awaiting approval" in r.text
    assert client.get("/kv/library", follow_redirects=False).status_code == 303

    _approve(app_module, email)
    r = _login(client, email)
    assert r.status_code == 303 and r.headers["location"] == "/kv/library"
    assert client.get("/kv/library").status_code == 200
    assert client.get("/kv/compare").status_code == 200
    prof = client.get("/api/kv/profile").json()
    assert prof["kv"]["kv_code"] == kvs["codes"][0]
    assert prof["kv"]["cbse_school_code"] and prof["kv"]["cbse_school_code"] != prof["kv"]["kv_code"]
    me = client.get("/api/me").json()
    assert me["role"] == "KV" and me["scope"] == f"kv:{_user_id(email)}"
    # KV users keep single-year analysis but cannot use RO features
    assert client.get("/upload").status_code == 200
    r = client.get("/ro")
    assert r.status_code == 403 and "Regional Office accounts" in r.text
    assert client.get("/api/ro/institutions").status_code == 403
    page = client.get("/upload").text
    assert '"scope": "kv:' in page and "Results Library" in page


def test_kv_registration_for_unlisted_kv_creates_master(client, kvs, app_module):
    pid = _region_id(app_module, "Patna")
    email = f"newkv{kvs['n']}@kvs.gov.in"
    code = f"N{kvs['n']}X"
    r = _register_kv(client, email, None, pid, claimed_kv_name="KV Newly Opened", claimed_kv_code=code)
    assert r.status_code == 200
    loc = _approve(app_module, email)          # no KV selected → refused
    assert "err=Select" in loc
    loc = _approve(app_module, email, create_kv="1")
    assert "err=&" in loc or loc.endswith("err=")
    assert _login(client, email).status_code == 303
    assert client.get("/api/kv/profile").json()["kv"]["kv_code"] == code


def test_ro_account_lifecycle_and_regional_scope(client, kvs, app_module):
    pid = _region_id(app_module, "Patna")
    e1, e2 = f"ro{kvs['n']}a@kvs.gov.in", f"ro{kvs['n']}b@kvs.gov.in"
    assert _register_ro(client, e1, pid).status_code == 200
    assert _register_ro(client, e2, pid).status_code == 200   # multiple RO users per Regional Office
    assert _login(client, e1).status_code == 403
    _approve(app_module, e1)
    _approve(app_module, e2)
    assert _login(client, e1).headers["location"] == "/ro"
    for p in ("/ro", "/ro/data"):
        assert client.get(p).status_code == 200
    inst = client.get("/api/ro/institutions").json()
    codes = {k["kv_code"] for k in inst["kvs"]}
    assert kvs["codes"][0] in codes and kvs["codes"][1] in codes and kvs["codes"][2] not in codes
    assert all(k["region_id"] == pid for k in inst["kvs"])
    directory = client.get("/api/ro/school-code-directory").json()
    assert str(900000 + kvs["n"] * 10 + 1) in directory and directory[str(900000 + kvs["n"] * 10 + 1)] == "Ranchi"
    # RO users get no student-level pages
    r = client.get("/analysis/CLASS_X", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/ro")
    assert client.get("/upload", follow_redirects=False).status_code == 303
    assert client.get("/kv/library").status_code == 403
    other = TestClient(app_module.app)
    assert _login(other, e2).status_code == 303
    assert {k["kv_code"] for k in other.get("/api/ro/institutions").json()["kvs"]} == codes


def test_suspension_and_password_reset_end_sessions(client, kvs, app_module):
    pid = _region_id(app_module, "Patna")
    email = f"susp{kvs['n']}@kvs.gov.in"
    _register_kv(client, email, kvs[kvs["codes"][1]], pid)
    _approve(app_module, email)
    assert _login(client, email).status_code == 303
    assert client.get("/kv/library").status_code == 200
    sa = _sa_login(TestClient(app_module.app))
    sa.post(f"/superuser/accounts/{_user_id(email)}/action", data={"action": "suspend"})
    assert client.get("/kv/library", follow_redirects=False).status_code == 303
    r = _login(client, email)
    assert r.status_code == 403 and "suspended" in r.text
    sa.post(f"/superuser/accounts/{_user_id(email)}/action", data={"action": "reactivate"})
    assert _login(client, email).status_code == 303
    temporary = sa.post(f"/superuser/accounts/{_user_id(email)}/temporary-password").json()["password"]
    assert client.get("/kv/library", follow_redirects=False).status_code == 303
    assert _login(client, email).status_code == 401
    assert _login(client, email, temporary).status_code == 303


def test_rejected_user_sees_reason(client, kvs, app_module):
    pid = _region_id(app_module, "Patna")
    email = f"rej{kvs['n']}@kvs.gov.in"
    _register_ro(client, email, pid)
    sa = _sa_login(TestClient(app_module.app))
    sa.post(f"/superuser/accounts/{_user_id(email)}/action", data={"action": "reject", "reason": "Not a Regional Office user"})
    r = _login(client, email)
    assert r.status_code == 403 and "Not a Regional Office user" in r.text


def test_login_rate_limited(client):
    for _ in range(10):
        client.post("/login", data={"email": "nobody@kvs.gov.in", "password": "wrong"})
    assert client.post("/login", data={"email": "nobody@kvs.gov.in", "password": "wrong"}).status_code == 429


def test_superadmin_pages_and_csv_validation(client, kvs, app_module):
    sa = _sa_login(TestClient(app_module.app))
    for p in ("/superuser", "/superuser/accounts", "/superuser/accounts?status=ALL", "/superuser/institutions",
              "/superuser/contact_submissions", "/superuser/maintenance"):
        assert sa.get(p).status_code == 200, p
    r = _import_kvs(sa, [f"Z{kvs['n']}1,KV Bad Region,Atlantis,,X,1"])
    assert "Unknown+region" in r.headers["location"] or "Unknown%20region" in r.headers["location"]
    r = _import_kvs(sa, [f"Z{kvs['n']}2,KV Dup Code,Patna,{900000 + kvs['n'] * 10},Bihar,1"])
    assert "already" in r.headers["location"]
    csv = sa.get("/superuser/institutions/export.csv")
    assert csv.status_code == 200 and kvs["codes"][0] in csv.text
    # non-superadmin cannot import
    assert client.post("/superuser/institutions/import", files={"file": ("k.csv", b"kv_code\n")},
                       follow_redirects=False).headers["location"] == "/superuser/login"


def test_public_kv_list_hides_cbse_codes(client, kvs, app_module):
    pid = _region_id(app_module, "Patna")
    rows = client.get(f"/api/public/kvs?region_id={pid}").json()
    assert rows and all(set(r) == {"id", "kv_code", "name", "region_id"} for r in rows)


def test_successful_logins_are_not_rate_limited(client, app_module):
    for _ in range(15):
        c = TestClient(app_module.app)
        assert c.post("/superuser/login", data={"username": "admin", "password": "Sup3rAdmin!pw"},
                      follow_redirects=False).status_code == 303
    for _ in range(10):
        client.post("/superuser/login", data={"username": "admin", "password": "wrong"})
    assert client.post("/superuser/login", data={"username": "admin", "password": "wrong"}).status_code == 429


# ---------------------------------------------------------------------------
# Password change and password help
# ---------------------------------------------------------------------------

@pytest.fixture()
def account(client, kvs, app_module):
    """An approved KV account; returns its e-mail address."""
    email = f"pw{kvs['n']}@kvs.gov.in"
    _register_kv(client, email, kvs[kvs["codes"][0]], _region_id(app_module, "Patna"))
    _approve(app_module, email)
    return email


def test_login_leaves_the_database_free(client, account, app_module, monkeypatch):
    """Nothing stays locked once the reply is ready, or a second login at the same moment would fail."""
    import sqlite3
    from database import engine
    home, free = app_module._home_for, []

    def check(role):
        other = sqlite3.connect(engine.url.database, timeout=0)
        try:
            other.execute("BEGIN IMMEDIATE")
            free.append(True)
        except sqlite3.OperationalError:
            free.append(False)
        finally:
            other.close()
        return home(role)
    monkeypatch.setattr(app_module, "_home_for", check)
    assert _login(client, account).status_code == 303 and free == [True]


def _change(client, current, new, confirm=None):
    return client.post("/account/password", data={"current_password": current, "password": new,
                                                  "password_confirm": new if confirm is None else confirm}, follow_redirects=False)


def _temporary(sa, email):
    r = sa.post(f"/superuser/accounts/{_user_id(email)}/temporary-password")
    assert r.status_code == 200, r.text
    return r.json()["password"]


def test_user_changes_own_password(client, account, app_module):
    assert _change(client, "Passw0rd123", "Better1pass").headers["location"].startswith("/login")   # not logged in
    other = TestClient(app_module.app)
    assert _login(client, account).status_code == _login(other, account).status_code == 303
    for args, text in [(("wrong", "Better1pass"), "Current password is not correct"),
                       (("Passw0rd123", "short1"), "at least 8 characters"),
                       (("Passw0rd123", "Better1pass", "Better2pass"), "do not match"),
                       (("Passw0rd123", "Passw0rd123"), "different from the current")]:
        r = _change(client, *args)
        assert r.status_code == 400 and text in r.text
    assert _change(client, "Passw0rd123", "Better1pass").headers["location"] == "/account?changed=1"
    assert "Your password is changed" in client.get("/account?changed=1").text      # still logged in here
    assert other.get("/account", follow_redirects=False).status_code == 303          # logged out elsewhere
    fresh = TestClient(app_module.app)
    assert _login(fresh, account).status_code == 401
    assert _login(fresh, account, "Better1pass").status_code == 303


def test_wrong_current_password_is_limited(client, account):
    _login(client, account)
    for _ in range(10):
        _change(client, "wrong", "Better1pass")
    assert _change(client, "Passw0rd123", "Better1pass").status_code == 429


def test_forgotten_password(client, account, app_module):
    """User asks, Superadmin gives a temporary password, user chooses an own one."""
    known, unknown = (client.post("/forgot-password", data={"email": e}) for e in (account.upper(), "nobody@kvs.gov.in"))
    assert known.status_code == unknown.status_code == 200 and known.text == unknown.text      # reveals nothing
    client.post("/forgot-password", data={"email": account})
    sa, asked = _sa_login(TestClient(app_module.app)), f"{account} · 9876543210 · asked"
    html = sa.get("/superuser/accounts").text
    assert "Password help requested" in html and html.count(asked) == 1
    assert _login(client, account).status_code == 303                        # asking alone changes nothing
    assert asked not in sa.get("/superuser/accounts").text                   # and is settled by a normal login

    client.post("/forgot-password", data={"email": account})
    first, password = _temporary(sa, account), _temporary(sa, account)
    assert asked not in sa.get("/superuser/accounts").text
    assert client.get("/kv/library", follow_redirects=False).status_code == 303     # old session ended
    assert _login(client, account).status_code == _login(client, account, first).status_code == 401
    assert _login(client, account, password).headers["location"] == "/account"
    assert client.get("/kv/library", follow_redirects=False).headers["location"] == "/account"
    page = client.get("/account").text
    assert "temporary password" in page and "currentPassword" not in page    # not asked for it a second time
    for new, text in [("abc", "at least 8 characters"), (password, "different from the current")]:
        r = _change(client, "", new)
        assert r.status_code == 400 and text in r.text and "currentPassword" not in r.text
    assert _change(client, "", "Mine1pass").status_code == 303
    assert client.get("/kv/library").status_code == 200
    assert _change(client, "", "Other1pass").status_code == 400              # from now on the current password is needed
    assert _login(TestClient(app_module.app), account, "Mine1pass").headers["location"] == "/kv/library"


def test_password_request_can_be_ignored(client, account, app_module):
    client.post("/forgot-password", data={"email": account})
    sa = _sa_login(TestClient(app_module.app))
    sa.post(f"/superuser/accounts/{_user_id(account)}/action", data={"action": "ignore_request"})
    assert f"{account} · 9876543210 · asked" not in sa.get("/superuser/accounts").text
    assert _login(client, account).status_code == 303


def test_temporary_password_is_for_approved_accounts_and_the_superadmin_only(client, account, app_module):
    import auth
    url = f"/superuser/accounts/{_user_id(account)}/temporary-password"
    assert client.post(url).status_code == 403
    _login(client, account)
    assert client.post(url).status_code == 403
    sa = _sa_login(TestClient(app_module.app))
    sa.post(f"/superuser/accounts/{_user_id(account)}/action", data={"action": "suspend"})
    assert sa.post(url).status_code == 404
    made = {auth.temporary_password() for _ in range(300)}
    assert len(made) > 290 and not [p for p in made if auth.password_error(p) or not p.isalnum() or p != p.lower()]

