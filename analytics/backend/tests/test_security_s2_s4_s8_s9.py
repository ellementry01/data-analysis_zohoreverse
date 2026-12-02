"""Security review fixes S2 (connectors), S4 (dev mode), S8 (history, error text, login CSRF, rate limits) and S9 (API
docs, HSTS, CORS, history limit, uploads), 2 Dec 2026 (docs/PRE_CLOUD_CHECKLIST.md, Phase 4 results)."""
import logging
import os
import time
import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app import models as m
from app.config import Settings, connector_allowed_host_list, cors_origin_list, get_settings
from app.db import SessionLocal, get_engine
from app.main import app
from app.services import auth, connectors, throttle
from app.services.connectors import ConnectorError

from conftest import api

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DOMAIN = "ellementry.test"


def _db():
    get_engine()
    return SessionLocal()


def _member(ws_id: int, email: str, role: str, platform_admin: bool = False) -> None:
    with _db() as db:
        u = db.get(m.User, email) or m.User(email=email, name="")
        u.is_platform_admin, u.active = platform_admin, True
        db.add(u)
        ws = db.get(m.Workspace, ws_id)
        if not any(x.user_email == email for x in ws.members):
            ws.members.append(m.WorkspaceMember(user_email=email, role=role))
        db.commit()


def _bearer(email: str) -> dict:
    with _db() as db:
        _, token = auth.create_api_token(db, email, "s2-test", 1)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def google_mode(monkeypatch):
    s = get_settings()
    for k, v in {"auth_mode": "google", "google_client_id": "cid", "google_client_secret": "x",
                 "google_allowed_domain": DOMAIN, "public_base_url": "http://localhost:8000"}.items():
        monkeypatch.setattr(s, k, v)
    return s


# ----------------------------------------------------------------------------------------------- S2: connectors

def test_only_platform_admins_manage_connectors_in_google_mode(client, workspace, google_mode, monkeypatch):
    ws = workspace["id"]
    ed, pa = f"ed-{uuid.uuid4().hex[:6]}@{DOMAIN}", f"pa-{uuid.uuid4().hex[:6]}@{DOMAIN}"
    _member(ws, ed, "editor")
    _member(ws, pa, "editor", platform_admin=True)
    cfg = {"host": "localhost", "database": "d", "user": "u", "password_env": "ELLEMENTRY_CONN_S2T_PASSWORD"}
    monkeypatch.setenv("ELLEMENTRY_CONN_S2T_PASSWORD", "pw")

    r = client.post(api(ws, "/connectors"), json={"name": "x", "kind": "postgresql", "config": cfg}, headers=_bearer(ed))
    assert r.status_code == 403 and "platform administrators" in r.json()["detail"]
    h = _bearer(pa)
    # google mode: localhost is not allowed by default
    r = client.post(api(ws, "/connectors"), json={"name": "x", "kind": "postgresql", "config": cfg}, headers=h)
    assert r.status_code == 400 and "CONNECTOR_ALLOWED_HOSTS" in r.json()["detail"]
    monkeypatch.setattr(google_mode, "connector_allowed_hosts", "localhost")
    # an unbound password variable is refused in google mode
    r = client.post(api(ws, "/connectors"), json={"name": "x", "kind": "postgresql", "config": cfg}, headers=h)
    assert r.status_code == 400 and "ELLEMENTRY_CONN_S2T_HOST" in r.json()["detail"]
    # bound to another user: refused
    monkeypatch.setenv("ELLEMENTRY_CONN_S2T_HOST", "localhost")
    monkeypatch.setenv("ELLEMENTRY_CONN_S2T_USER", "someone_else")
    r = client.post(api(ws, "/connectors"), json={"name": "x", "kind": "postgresql", "config": cfg}, headers=h)
    assert r.status_code == 400 and "tied to another server" in r.json()["detail"]
    monkeypatch.setenv("ELLEMENTRY_CONN_S2T_USER", "u")
    r = client.post(api(ws, "/connectors"), json={"name": "x", "kind": "postgresql", "config": cfg}, headers=h)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    assert client.post(api(ws, f"/connectors/{cid}/test"), headers=_bearer(ed)).status_code == 403
    assert client.delete(api(ws, f"/connectors/{cid}"), headers=_bearer(ed)).status_code == 403
    # the stored connector can't be pointed elsewhere later: the binding is checked again when connecting
    monkeypatch.setenv("ELLEMENTRY_CONN_S2T_HOST", "db.other.test")
    with pytest.raises(ConnectorError, match="tied to another"):
        connectors._password(cfg)
    assert client.delete(api(ws, f"/connectors/{cid}"), headers=h).status_code == 204


def test_dev_mode_binding_mismatch_is_refused_and_unbound_is_allowed(client, workspace, monkeypatch, caplog):
    ws = workspace["id"]
    cfg = {"host": "localhost", "database": "d", "user": "u", "password_env": "ELLEMENTRY_CONN_S2D_PASSWORD"}
    caplog.set_level(logging.WARNING, logger="app.services.connectors")
    r = client.post(api(ws, "/connectors"), json={"name": "x", "kind": "postgresql", "config": cfg})
    assert r.status_code == 201 and "not tied to a server" in caplog.text
    monkeypatch.setenv("ELLEMENTRY_CONN_S2D_HOST", "evil.example")
    monkeypatch.setenv("ELLEMENTRY_CONN_S2D_USER", "u")
    r = client.post(api(ws, "/connectors"), json={"name": "x", "kind": "postgresql", "config": cfg})
    assert r.status_code == 400 and "tied to another" in r.json()["detail"]
    # a sqlalchemy URL is checked the same way (host and user come from the URL)
    r = client.post(api(ws, "/connectors"), json={"name": "x", "kind": "sqlalchemy", "config": {
        "url": "mysql+pymysql://u@localhost/d", "password_env": "ELLEMENTRY_CONN_S2D_PASSWORD"}})
    assert r.status_code == 400 and "tied to another" in r.json()["detail"]


@pytest.mark.parametrize("host", ["127.0.0.1", "10.1.2.3", "192.168.0.5", "172.20.0.1", "169.254.169.254", "::1",
                                  "::ffff:127.0.0.1", "fe80::1", "0.0.0.0", "localhost", "/var/run/postgresql"])
def test_internal_hosts_are_refused_unless_allow_listed(google_mode, monkeypatch, host):
    with pytest.raises(ConnectorError, match="CONNECTOR_ALLOWED_HOSTS"):
        connectors.check_host(host)


def test_allow_list_and_public_hosts(google_mode, monkeypatch):
    assert connectors.check_host("8.8.8.8") == "8.8.8.8"           # public: allowed, and pinned
    monkeypatch.setattr(google_mode, "connector_allowed_hosts", "10.0.0.0/8, warehouse.internal")
    assert connectors.check_host("10.9.9.9") == "10.9.9.9"
    assert connectors.check_host("warehouse.internal") is None       # allowed by name
    with pytest.raises(ConnectorError):
        connectors.check_host("192.168.1.1")
    # defaults: localhost in dev mode, nothing in google mode
    assert connector_allowed_host_list(Settings(auth_mode="dev")) == ["localhost", "127.0.0.1", "::1"]
    assert connector_allowed_host_list(Settings(auth_mode="google")) == []


def test_postgres_connector_requires_scram_and_pins_the_checked_address(monkeypatch):
    c = connectors.PostgresConnector({"host": "8.8.8.8", "database": "d", "user": "u"})
    c.pinned = connectors.check_host("8.8.8.8")
    args = c.connect_args()
    assert args["require_auth"] == "scram-sha-256" and args["hostaddr"] == "8.8.8.8"
    monkeypatch.setattr(get_settings(), "connector_require_auth", "")
    assert "require_auth" not in c.connect_args()


def test_require_auth_reaches_libpq(client, workspace, monkeypatch):
    """Asking for cleartext-only auth against the (SCRAM) test server fails: the setting really reaches libpq."""
    url = get_engine().url
    ws = workspace["id"]
    cfg = {"host": url.host or "localhost", "port": url.port or 5432, "database": url.database, "user": url.username}
    cid = client.post(api(ws, "/connectors"), json={"name": "pg", "kind": "postgresql", "config": cfg}).json()["id"]
    assert client.post(api(ws, f"/connectors/{cid}/test")).json()["status"] == "ok"
    monkeypatch.setattr(get_settings(), "connector_require_auth", "password")
    assert client.post(api(ws, f"/connectors/{cid}/test")).json()["status"].startswith("error:")


def test_connection_errors_are_generic_for_the_client(client, workspace, caplog):
    ws = workspace["id"]
    cfg = {"host": "127.0.0.1", "port": 1, "database": "nope", "user": "nobody"}
    cid = client.post(api(ws, "/connectors"), json={"name": "dead", "kind": "postgresql", "config": cfg}).json()["id"]
    caplog.set_level(logging.WARNING, logger="app.services.connectors")
    st = client.post(api(ws, f"/connectors/{cid}/test")).json()["status"]
    assert st.startswith("error: The source database could not be reached") and "reference" in st
    assert "127.0.0.1" not in st and "port" not in st.lower()
    assert "Connector test of connector" in caplog.text and "reference" in caplog.text   # details only in the log
    r = client.get(api(ws, f"/connectors/{cid}/tables"))
    assert r.status_code == 400 and "127.0.0.1" not in r.text and "reference" in r.text
    r = client.get(api(ws, f"/connectors/{cid}/preview"), params={"table": "t"})
    assert r.status_code == 400 and "127.0.0.1" not in r.text


# ----------------------------------------------------------------------------------------------- S4: dev mode

def test_the_test_client_counts_as_this_pc(client):
    assert client.get("/api/me").status_code == 200


@pytest.mark.parametrize("addr", [("127.0.0.1", 5000), ("::1", 5000), ("::ffff:127.0.0.1", 5000)])
def test_dev_mode_serves_loopback(addr):
    assert TestClient(app, client=addr).get("/api/me").status_code == 200


@pytest.mark.parametrize("addr", [("203.0.113.9", 5000), ("192.168.1.20", 5000), ("testclient", 0), ("evil", 50000)])
def test_dev_mode_refuses_other_clients(addr):
    r = TestClient(app, client=addr).get("/api/me", headers={"X-User-Email": "owner@local"})
    assert r.status_code == 403 and "development mode" in r.json()["detail"]
    assert r.headers.get("X-Frame-Options") == "DENY"     # security headers still applied


def test_dev_allowed_clients_setting(monkeypatch):
    monkeypatch.setattr(get_settings(), "dev_allowed_clients", "172.16.0.0/12")
    assert TestClient(app, client=("172.18.0.1", 5000)).get("/api/me").status_code == 200
    assert TestClient(app, client=("10.0.0.1", 5000)).get("/api/me").status_code == 403


def test_google_mode_does_not_use_the_loopback_rule(google_mode):
    r = TestClient(app, client=("203.0.113.9", 5000)).get("/api/me", headers={"X-User-Email": "owner@local"})
    assert r.status_code == 401     # sign-in required, the header ignored


def test_production_image_defaults_to_google_mode():
    docker = open(os.path.join(ROOT, "Dockerfile"), encoding="utf-8").read()
    compose = open(os.path.join(ROOT, "docker-compose.yml"), encoding="utf-8").read()
    assert "AUTH_MODE=google" in docker and "FORWARDED_ALLOW_IPS=" in docker
    assert "AUTH_MODE: ${AUTH_MODE:-google}" in compose and "FORWARDED_ALLOW_IPS: ${FORWARDED_ALLOW_IPS" in compose
    with pytest.raises(RuntimeError, match="GOOGLE_CLIENT_ID"):
        auth.check_startup(Settings(auth_mode="google", public_base_url="https://analytics.example.com"))


# ----------------------------------------------------------------------------------------------- S8: history

def test_history_is_own_entries_unless_admin(client, workspace):
    ws = workspace["id"]
    v = f"v-{uuid.uuid4().hex[:6]}@x.test"
    _member(ws, v, "viewer")
    with _db() as db:
        for who in ("owner@local", v):
            db.add(m.QueryLog(workspace_id=ws, user_email=who, source="sql", sql=f"SELECT '{who}'", status="ok"))
        db.commit()
    mine = client.get(api(ws, "/history"), headers={"X-User-Email": v}).json()
    assert mine and {h["user"] for h in mine} == {v}
    assert {h["user"] for h in client.get(api(ws, "/history")).json()} >= {"owner@local", v}


@pytest.mark.parametrize("limit", [0, -1, 501])
def test_history_limit_out_of_range_is_422(client, workspace, limit):
    assert client.get(api(workspace["id"], "/history"), params={"limit": limit}).status_code == 422


# ----------------------------------------------------------------------------------------------- S8: error text

class _PgErr(Exception):
    def __init__(self, msg, sqlstate):
        super().__init__(msg)
        self.sqlstate = sqlstate


def test_database_errors_are_generic_except_for_the_querys_own_mistakes(caplog):
    from app.services.executor import QueryExecutionError, client_message, run_readonly

    with pytest.raises(QueryExecutionError, match='syntax error at or near "SELEC"'):
        run_readonly("SELEC 1", {}, "public")
    caplog.set_level(logging.WARNING, logger="app.services.executor")
    msg = client_message(_PgErr("permission denied for table users", "42501"))
    assert "users" not in msg and "reference" in msg and "users" in caplog.text
    msg = client_message(_PgErr('invalid input syntax for type integer: "secret-value"', "22P02"))
    assert msg == "invalid input syntax for type integer"
    msg = client_message(_PgErr("could not open file \"/etc/x\": Permission denied", "58P01"))
    assert "/etc" not in msg and "server log" in msg
    assert client_message(_PgErr('column "foo" does not exist', "42703")) == 'column "foo" does not exist'


def test_sql_console_shows_syntax_errors(client, workspace):
    r = client.post(api(workspace["id"], "/sql"), json={"sql": "SELECT 1 +"})
    assert r.status_code == 400


# ----------------------------------------------------------------------------------------------- S8: login CSRF

def _google_flow(monkeypatch, s):
    from test_identity import CLIENT_ID, FakeGoogle

    for k, v in {"google_client_id": CLIENT_ID, "google_allowed_domain": "ellementry.test", "bootstrap_admins": ""}.items():
        monkeypatch.setattr(s, k, v)
    g = FakeGoogle()
    nonce = {}
    monkeypatch.setattr(auth, "exchange_code", lambda code, verifier: {"id_token": g.token(nonce["n"])})
    monkeypatch.setattr(auth, "fetch_jwks", lambda: g.jwks)
    return nonce


def test_the_callback_only_completes_in_the_browser_that_started(client, google_mode, monkeypatch):
    nonce = _google_flow(monkeypatch, google_mode)
    started = TestClient(app, base_url="http://localhost:8000")
    r = started.get("/api/auth/login", follow_redirects=False)
    cookie = r.headers["set-cookie"]
    assert auth.LOGIN_STATE_COOKIE in cookie and "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    assert "Path=/api/auth" in cookie and "Max-Age=600" in cookie
    q = parse_qs(urlparse(r.headers["location"]).query)
    nonce["n"] = q["nonce"][0]
    # the attacker's sign-in link opened in the victim's browser (no state cookie, or another one): refused
    other = TestClient(app, base_url="http://localhost:8000")
    assert other.get(f"/api/auth/callback?code=c&state={q['state'][0]}", follow_redirects=False).status_code == 403
    other.get("/api/auth/login", follow_redirects=False)
    assert other.get(f"/api/auth/callback?code=c&state={q['state'][0]}", follow_redirects=False).status_code == 403
    r = started.get(f"/api/auth/callback?code=c&state={q['state'][0]}", follow_redirects=False)
    assert r.status_code == 302 and auth.SESSION_COOKIE in r.headers.get("set-cookie", "")


# ----------------------------------------------------------------------------------------------- S8/S9: rate limits

def test_login_is_rate_limited_per_ip(client, google_mode, monkeypatch):
    monkeypatch.setattr(google_mode, "login_rate_per_minute", 3)
    throttle.login.reset()
    try:
        a = TestClient(app, base_url="http://localhost:8000", client=("203.0.113.7", 1000))
        assert [a.get("/api/auth/login", follow_redirects=False).status_code for _ in range(4)] == [302, 302, 302, 429]
        b = TestClient(app, base_url="http://localhost:8000", client=("203.0.113.8", 1000))
        assert b.get("/api/auth/login", follow_redirects=False).status_code == 302
    finally:
        throttle.login.reset()


def test_sql_and_exports_are_rate_limited_per_person(client, workspace, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "sql_rate_per_minute", 2)
    monkeypatch.setattr(s, "export_rate_per_minute", 1)
    throttle.reset_all()
    ws = workspace["id"]
    try:
        codes = [client.post(api(ws, "/sql"), json={"sql": "SELECT 1"}).status_code for _ in range(3)]
        assert codes[:2] != [429, 429] and codes[2] == 429
        assert client.post(api(ws, "/sql"), json={"sql": "SELECT 1"}, headers={"X-User-Email": "other@x.test"}).status_code != 429
        assert client.get(api(ws, "/datasets/999999/export")).status_code != 429
        r = client.get(api(ws, "/datasets/999999/export"))
        assert r.status_code == 429 and "Retry-After" in r.headers
    finally:
        throttle.reset_all()


def test_limiter_window():
    lim = throttle.Limiter(window=0.2)
    assert lim.hit("k", 1) == 0 and lim.hit("k", 1) > 0 and lim.hit("j", 1) == 0 and lim.hit("k", 0) == 0
    time.sleep(0.25)
    assert lim.hit("k", 1) == 0


# ----------------------------------------------------------------------------------------------- S9

def test_api_docs_are_off_in_google_mode(client, google_mode):
    for p in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(p).status_code == 404


def test_api_docs_stay_in_dev_mode(client):
    assert client.get("/openapi.json").status_code == 200


def test_hsts_only_on_https(client, monkeypatch):
    assert "Strict-Transport-Security" not in client.get("/api/auth/config").headers
    monkeypatch.setattr(get_settings(), "public_base_url", "https://analytics.example.com")
    assert client.get("/api/auth/config").headers["Strict-Transport-Security"].startswith("max-age=31536000")


def test_cors_defaults():
    assert cors_origin_list(Settings(auth_mode="google")) == []
    assert cors_origin_list(Settings(auth_mode="dev")) == ["http://localhost:5173", "http://127.0.0.1:5173"]
    assert cors_origin_list(Settings(auth_mode="google", cors_origins="https://a.example, ")) == ["https://a.example"]


def test_old_uploads_are_removed(tmp_path, monkeypatch):
    from app.main import cleanup_uploads

    s = get_settings()
    monkeypatch.setattr(s, "upload_dir", str(tmp_path))
    old, new = tmp_path / "a__old.csv", tmp_path / "b__new.csv"
    old.write_text("x")
    new.write_text("y")
    past = time.time() - 25 * 3600
    os.utime(old, (past, past))
    assert cleanup_uploads(s) == 1 and not old.exists() and new.exists()
    monkeypatch.setattr(s, "upload_max_age_hours", 0)
    os.utime(new, (past, past))
    assert cleanup_uploads(s) == 0 and new.exists()


def test_too_many_uploads_at_once_get_429(client, workspace, monkeypatch):
    from app.routers import data

    monkeypatch.setattr(data, "_uploads_in_memory", get_settings().max_concurrent_uploads)
    r = client.post(api(workspace["id"], "/uploads"), files={"file": ("a.csv", b"x,y\n1,2\n")})
    assert r.status_code == 429
