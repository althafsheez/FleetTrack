from app.core.security import is_hashed
from app.db.models import User


def test_login_sets_httponly_session_cookie(anon):
    r = anon.post("/api/v1/auth/login", json={"username": "ADMIN", "password": "admin"})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    assert "balance_session=" in cookie and "HttpOnly" in cookie
    assert r.json()["user"]["isAdmin"] is True
    assert anon.get("/api/v1/auth/me").json()["userName"] == "admin"


def test_protected_routes_need_session(anon):
    r = anon.get("/api/v1/ledgers")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_wrong_password_rejected(anon):
    assert anon.post("/api/v1/auth/login", json={"username": "admin", "password": "x"}).status_code == 401


def test_logout_clears_cookie(client):
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_legacy_plaintext_password_is_upgraded_on_login(anon, db):
    db.add(User(userId=5, userName="clerk", password="secret1", active=True, roleId=1))
    db.commit()
    assert anon.post("/api/v1/auth/login", json={"username": "clerk", "password": "secret1"}).status_code == 200
    db.expire_all()
    assert is_hashed(db.get(User, 5).password)


def test_password_change_ends_other_sessions(app, client):
    from fastapi.testclient import TestClient
    other = TestClient(app)
    assert other.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
    r = client.post("/api/v1/auth/change-password", json={"currentPassword": "admin", "newPassword": "n3w-pass"})
    assert r.status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 200   # renewed
    assert other.get("/api/v1/auth/me").status_code == 401    # ended


def test_privileges_enforced_for_non_admin(app, db, anon):
    from app.core.security import hash_password
    from app.db.models import Privilege, Role
    db.add(Role(roleId=2, role="Clerk"))
    db.add(User(userId=6, userName="viewer", password=hash_password("pw1234"), active=True, roleId=2))
    db.add(Privilege(roleId=2, formName="frmUnit", action="View"))
    db.commit()
    anon.post("/api/v1/auth/login", json={"username": "viewer", "password": "pw1234"})
    assert anon.get("/api/v1/units").status_code == 200
    r = anon.post("/api/v1/units", json={"unitName": "Box"})
    assert r.status_code == 403


def test_cross_site_write_blocked(client):
    r = client.post("/api/v1/units", json={"unitName": "Box"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_cors_origins_accept_comma_separated_env(monkeypatch):
    from app.core.config import Settings
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:3000, https://app.example.com")
    assert Settings().cors_origins == ["http://localhost:3000", "https://app.example.com"]


def test_sql_server_numeric_user_id_in_session():
    from decimal import Decimal

    from fastapi import Response

    from app.core.security import decode_session_token
    from app.modules.auth.router import _set_session

    response = Response()
    _set_session(response, User(userId=Decimal("123456789012345678")))
    token = response.headers["set-cookie"].split(";", 1)[0].split("=", 1)[1]
    assert decode_session_token(token)["sub"] == 123456789012345678


def test_legacy_ids_come_back_as_int_even_when_the_driver_returns_decimal():
    from decimal import Decimal
    from app.db.base import LegacyId
    assert LegacyId.process_result_value(Decimal("42"), None) == 42
    assert type(LegacyId.process_result_value(Decimal("42"), None)) is int
    assert LegacyId.process_bind_param(Decimal("7"), None) == 7
    assert LegacyId.process_result_value(None, None) is None
