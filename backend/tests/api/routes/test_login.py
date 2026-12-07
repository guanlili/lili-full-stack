import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from unittest.mock import patch

import jwt
import pytest
from fastapi.testclient import TestClient
from pwdlib.hashers.bcrypt import BcryptHasher
from sqlmodel import Session, col, select

from app.core import security
from app.core.config import settings
from app.core.security import get_password_hash, verify_password
from app.core.sessions import hash_refresh_token
from app.crud import create_user
from app.models import AuditLog, RefreshToken, User, UserCreate
from app.utils import generate_password_reset_token
from tests.utils.user import user_authentication_headers
from tests.utils.utils import random_email, random_lower_string


def test_get_access_token(client: TestClient, db: Session) -> None:
    login_data = {
        "username": settings.FIRST_SUPERUSER,
        "password": settings.FIRST_SUPERUSER_PASSWORD,
    }
    r = client.post(f"{settings.API_V1_STR}/login/access-token", data=login_data)
    tokens = r.json()
    assert r.status_code == 200
    assert "access_token" in tokens
    assert tokens["access_token"]

    superuser = db.exec(
        select(User).where(col(User.email) == settings.FIRST_SUPERUSER)
    ).one()
    audit = db.exec(
        select(AuditLog).where(
            (col(AuditLog.action) == "login.success")
            & (col(AuditLog.actor_user_id) == superuser.id)
        )
    ).first()
    assert audit is not None
    assert audit.details == {"email": settings.FIRST_SUPERUSER}


def test_get_access_token_incorrect_password(client: TestClient, db: Session) -> None:
    login_data = {
        "username": settings.FIRST_SUPERUSER,
        "password": "incorrect",
    }
    r = client.post(f"{settings.API_V1_STR}/login/access-token", data=login_data)
    assert r.status_code == 400

    audits = db.exec(
        select(AuditLog).where(col(AuditLog.action) == "login.failed")
    ).all()
    assert any(
        audit.actor_user_id is None
        and audit.details
        and audit.details.get("email") == settings.FIRST_SUPERUSER
        for audit in audits
    )


def test_logout_all_records_audit(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    r = client.post(
        f"{settings.API_V1_STR}/login/logout-all",
        headers=superuser_token_headers,
    )
    assert r.status_code == 200

    superuser = db.exec(
        select(User).where(col(User.email) == settings.FIRST_SUPERUSER)
    ).one()
    audit = db.exec(
        select(AuditLog).where(
            (col(AuditLog.action) == "session.revoked_all")
            & (col(AuditLog.actor_user_id) == superuser.id)
        )
    ).first()
    assert audit is not None


def test_refresh_token_rotation(client: TestClient) -> None:
    login = client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={
            "username": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
    )
    assert login.status_code == 200
    # refresh token 只经 HttpOnly Cookie 下发，响应体不得携带
    set_cookie = login.headers["set-cookie"]
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie
    assert f"Path={settings.API_V1_STR}/login" in set_cookie
    assert login.json().get("refresh_token") is None
    first_refresh_cookie = client.cookies.get("refresh_token")
    assert first_refresh_cookie

    refreshed = client.post(f"{settings.API_V1_STR}/login/refresh")
    assert refreshed.status_code == 200
    assert refreshed.json().get("refresh_token") is None
    second_refresh_cookie = client.cookies.get("refresh_token")
    assert second_refresh_cookie
    assert second_refresh_cookie != first_refresh_cookie

    # 旧 cookie 已被轮换消费，重放必须 401
    client.cookies.clear()
    client.cookies.set(
        "refresh_token",
        first_refresh_cookie,
        domain="testserver",
        path=f"{settings.API_V1_STR}/login",
    )
    reused = client.post(f"{settings.API_V1_STR}/login/refresh")
    assert reused.status_code == 401


def test_refresh_without_cookie_is_401(client: TestClient) -> None:
    client.cookies.clear()
    r = client.post(f"{settings.API_V1_STR}/login/refresh")
    assert r.status_code == 401


def test_logout_clears_refresh_cookie(client: TestClient) -> None:
    login = client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={
            "username": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
    )
    assert login.status_code == 200
    assert client.cookies.get("refresh_token")

    r = client.post(f"{settings.API_V1_STR}/login/logout")
    assert r.status_code == 200
    assert client.cookies.get("refresh_token") is None
    assert client.post(f"{settings.API_V1_STR}/login/refresh").status_code == 401


def test_logout_revokes_server_side_refresh_token(
    client: TestClient, db: Session
) -> None:
    login = client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={
            "username": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
    )
    assert login.status_code == 200
    refresh_cookie = client.cookies.get("refresh_token")
    assert refresh_cookie

    r = client.post(f"{settings.API_V1_STR}/login/logout")
    assert r.status_code == 200

    # 清掉 cookie 后手动放回旧值重放：服务端必须已吊销，而非仅靠浏览器删 cookie
    client.cookies.clear()
    client.cookies.set(
        "refresh_token",
        refresh_cookie,
        domain="testserver",
        path=f"{settings.API_V1_STR}/login",
    )
    assert client.post(f"{settings.API_V1_STR}/login/refresh").status_code == 401

    token_row = db.exec(
        select(RefreshToken).where(
            col(RefreshToken.token_hash) == hash_refresh_token(refresh_cookie)
        )
    ).first()
    assert token_row is not None
    assert token_row.revoked_at is not None
    # 手动放回的 cookie（domain 与服务端下发的不完全同键）会残留在共享 jar 里
    # 干扰后续用例的 cookies.get()，结束前清理干净
    client.cookies.clear()

    superuser = db.exec(
        select(User).where(col(User.email) == settings.FIRST_SUPERUSER)
    ).one()
    audit = db.exec(
        select(AuditLog).where(
            (col(AuditLog.action) == "session.logout")
            & (col(AuditLog.actor_user_id) == superuser.id)
        )
    ).first()
    assert audit is not None


def test_use_access_token(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    r = client.post(
        f"{settings.API_V1_STR}/login/test-token",
        headers=superuser_token_headers,
    )
    result = r.json()
    assert r.status_code == 200
    assert "email" in result


def test_logout_all_revokes_current_token(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    response = client.post(
        f"{settings.API_V1_STR}/login/logout-all",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    revoked = client.post(
        f"{settings.API_V1_STR}/login/test-token",
        headers=superuser_token_headers,
    )
    assert revoked.status_code == 401


def test_recovery_password(
    client: TestClient, normal_user_token_headers: dict[str, str]
) -> None:
    with (
        patch("app.core.config.settings.SMTP_HOST", "smtp.example.com"),
        patch("app.core.config.settings.SMTP_USER", "admin@example.com"),
    ):
        email = "test@example.com"
        r = client.post(
            f"{settings.API_V1_STR}/password-recovery/{email}",
            headers=normal_user_token_headers,
        )
        assert r.status_code == 200
        assert r.json() == {
            "message": "If that email is registered, we sent a password recovery link"
        }


def test_recovery_password_user_not_exits(
    client: TestClient, normal_user_token_headers: dict[str, str]
) -> None:
    email = "jVgQr@example.com"
    r = client.post(
        f"{settings.API_V1_STR}/password-recovery/{email}",
        headers=normal_user_token_headers,
    )
    # Should return 200 with generic message to prevent email enumeration attacks
    assert r.status_code == 200
    assert r.json() == {
        "message": "If that email is registered, we sent a password recovery link"
    }


def test_reset_password(client: TestClient, db: Session) -> None:
    email = random_email()
    password = random_lower_string()
    new_password = random_lower_string()

    user_create = UserCreate(
        email=email,
        full_name="Test User",
        password=password,
        is_active=True,
        is_superuser=False,
    )
    user = create_user(session=db, user_create=user_create)
    token = generate_password_reset_token(email=email, token_version=user.token_version)
    headers = user_authentication_headers(client=client, email=email, password=password)
    data = {"new_password": new_password, "token": token}

    r = client.post(
        f"{settings.API_V1_STR}/reset-password/",
        headers=headers,
        json=data,
    )

    assert r.status_code == 200
    assert r.json() == {"message": "Password updated successfully"}

    db.refresh(user)
    verified, _ = verify_password(new_password, user.hashed_password)
    assert verified

    audit = db.exec(
        select(AuditLog).where(
            (col(AuditLog.action) == "user.password_reset")
            & (col(AuditLog.resource_id) == str(user.id))
        )
    ).first()
    assert audit is not None


def test_reset_password_invalid_token(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    # 被测行为是"无效 token 返回 400"；密码取随机值，避免先撞弱密码黑名单（422）
    data = {"new_password": random_lower_string(), "token": "invalid"}
    r = client.post(
        f"{settings.API_V1_STR}/reset-password/",
        headers=superuser_token_headers,
        json=data,
    )
    response = r.json()

    assert "detail" in response
    assert r.status_code == 400
    assert response["detail"] == "Invalid token"


def test_login_with_bcrypt_password_upgrades_to_argon2(
    client: TestClient, db: Session
) -> None:
    """Test that logging in with a bcrypt password hash upgrades it to argon2."""
    email = random_email()
    password = random_lower_string()

    # Create a bcrypt hash directly (simulating legacy password)
    bcrypt_hasher = BcryptHasher()
    bcrypt_hash = bcrypt_hasher.hash(password)
    assert bcrypt_hash.startswith("$2")  # bcrypt hashes start with $2

    user = User(email=email, hashed_password=bcrypt_hash, is_active=True)
    db.add(user)
    db.commit()
    db.refresh(user)

    assert user.hashed_password.startswith("$2")

    login_data = {"username": email, "password": password}
    r = client.post(f"{settings.API_V1_STR}/login/access-token", data=login_data)
    assert r.status_code == 200
    tokens = r.json()
    assert "access_token" in tokens

    db.refresh(user)

    # Verify the hash was upgraded to argon2
    assert user.hashed_password.startswith("$argon2")

    verified, updated_hash = verify_password(password, user.hashed_password)
    assert verified
    # Should not need another update since it's already argon2
    assert updated_hash is None


def test_login_with_argon2_password_keeps_hash(client: TestClient, db: Session) -> None:
    """Test that logging in with an argon2 password hash does not update it."""
    email = random_email()
    password = random_lower_string()

    # Create an argon2 hash (current default)
    argon2_hash = get_password_hash(password)
    assert argon2_hash.startswith("$argon2")

    # Create user with argon2 hash
    user = User(email=email, hashed_password=argon2_hash, is_active=True)
    db.add(user)
    db.commit()
    db.refresh(user)

    original_hash = user.hashed_password

    login_data = {"username": email, "password": password}
    r = client.post(f"{settings.API_V1_STR}/login/access-token", data=login_data)
    assert r.status_code == 200
    tokens = r.json()
    assert "access_token" in tokens

    db.refresh(user)

    assert user.hashed_password == original_hash
    assert user.hashed_password.startswith("$argon2")


def test_use_invalid_token_returns_401(client: TestClient) -> None:
    r = client.post(
        f"{settings.API_V1_STR}/login/test-token",
        headers={"Authorization": "Bearer invalid-token"},
    )
    assert r.status_code == 401
    # 401 必须带 WWW-Authenticate；403 留给"已登录但权限不足"（不触发前端登出）
    assert r.headers["WWW-Authenticate"] == "Bearer"


def test_concurrent_refresh_consumes_token_once(client: TestClient) -> None:
    login = client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={
            "username": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
    )
    assert login.status_code == 200
    assert client.cookies.get("refresh_token")
    barrier = Barrier(2)

    # 两个线程共用同一 client（同一 cookie jar），并发携带同一 refresh cookie
    def refresh() -> int:
        barrier.wait(timeout=10)
        return client.post(f"{settings.API_V1_STR}/login/refresh").status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(refresh) for _ in range(2)]
        assert sorted(f.result(timeout=20) for f in futures) == [200, 401]


def test_password_reset_revokes_persisted_sessions(
    client: TestClient, db: Session
) -> None:
    email, password = random_email(), random_lower_string()
    user = create_user(
        session=db, user_create=UserCreate(email=email, password=password)
    )
    login = client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={"username": email, "password": password},
    ).json()
    response = client.post(
        f"{settings.API_V1_STR}/reset-password/",
        json={
            "token": generate_password_reset_token(
                email=email, token_version=user.token_version
            ),
            "new_password": random_lower_string(),
        },
    )
    assert response.status_code == 200
    assert client.post(f"{settings.API_V1_STR}/login/refresh").status_code == 401
    assert (
        client.get(
            f"{settings.API_V1_STR}/users/me",
            headers={
                "Authorization": f"Bearer {login['access_token']}",
            },
        ).status_code
        == 401
    )


def test_admin_password_change_revokes_refresh_token(
    client: TestClient, db: Session, superuser_token_headers: dict[str, str]
) -> None:
    email, password = random_email(), random_lower_string()
    user = create_user(
        session=db, user_create=UserCreate(email=email, password=password)
    )
    # 登录以获得 refresh cookie（cookie jar 存于共享的 client 上）
    assert (
        client.post(
            f"{settings.API_V1_STR}/login/access-token",
            data={"username": email, "password": password},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"{settings.API_V1_STR}/users/{user.id}",
            headers=superuser_token_headers,
            json={"password": random_lower_string()},
        ).status_code
        == 200
    )
    assert client.post(f"{settings.API_V1_STR}/login/refresh").status_code == 401


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_password_reset_token_is_not_an_access_token(
    client: TestClient, db: Session
) -> None:
    user = create_user(
        session=db,
        user_create=UserCreate(email=random_email(), password=random_lower_string()),
    )
    reset_token = generate_password_reset_token(
        email=user.email, token_version=user.token_version
    )
    r = client.post(
        f"{settings.API_V1_STR}/login/test-token", headers=_bearer(reset_token)
    )
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == "Bearer"


def test_access_token_with_malformed_claims_returns_401(
    client: TestClient, db: Session
) -> None:
    user = create_user(
        session=db,
        user_create=UserCreate(email=random_email(), password=random_lower_string()),
    )
    expires = datetime.now(UTC) + timedelta(minutes=5)
    claim_sets = [
        {"sub": "not-a-uuid", "ver": 0, "typ": security.ACCESS_TOKEN_TYPE},
        {"sub": str(user.id), "ver": user.token_version},
        {"sub": str(user.id), "typ": security.ACCESS_TOKEN_TYPE},
    ]
    for claims in claim_sets:
        token = jwt.encode(
            {"exp": expires, **claims},
            settings.SECRET_KEY,
            algorithm=security.ALGORITHM,
        )
        r = client.post(
            f"{settings.API_V1_STR}/login/test-token", headers=_bearer(token)
        )
        assert r.status_code == 401, claims


def test_access_token_cannot_reset_password(client: TestClient, db: Session) -> None:
    user = create_user(
        session=db,
        user_create=UserCreate(email=random_email(), password=random_lower_string()),
    )
    access_token = security.create_access_token(
        user.id, timedelta(minutes=5), token_version=user.token_version
    )
    r = client.post(
        f"{settings.API_V1_STR}/reset-password/",
        json={"token": access_token, "new_password": random_lower_string()},
    )
    assert r.status_code == 400
    assert r.json()["detail"] == "Invalid token"


def test_password_reset_link_is_single_use(client: TestClient, db: Session) -> None:
    user = create_user(
        session=db,
        user_create=UserCreate(email=random_email(), password=random_lower_string()),
    )
    token = generate_password_reset_token(
        email=user.email, token_version=user.token_version
    )
    first = client.post(
        f"{settings.API_V1_STR}/reset-password/",
        json={"token": token, "new_password": random_lower_string()},
    )
    assert first.status_code == 200
    reused = client.post(
        f"{settings.API_V1_STR}/reset-password/",
        json={"token": token, "new_password": random_lower_string()},
    )
    assert reused.status_code == 400
    assert reused.json()["detail"] == "Invalid token"


def test_password_reset_link_invalidated_by_password_change(
    client: TestClient, db: Session
) -> None:
    email, password = random_email(), random_lower_string()
    user = create_user(
        session=db, user_create=UserCreate(email=email, password=password)
    )
    token = generate_password_reset_token(email=email, token_version=user.token_version)
    headers = user_authentication_headers(client=client, email=email, password=password)
    changed = client.patch(
        f"{settings.API_V1_STR}/users/me/password",
        headers=headers,
        json={"current_password": password, "new_password": random_lower_string()},
    )
    assert changed.status_code == 200
    r = client.post(
        f"{settings.API_V1_STR}/reset-password/",
        json={"token": token, "new_password": random_lower_string()},
    )
    assert r.status_code == 400


def test_password_recovery_html_content_supports_non_ascii_project_name(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    with patch("app.core.config.settings.PROJECT_NAME", "测试项目"):
        r = client.post(
            f"{settings.API_V1_STR}/password-recovery-html-content/{settings.FIRST_SUPERUSER}",
            headers=superuser_token_headers,
        )
    assert r.status_code == 200
    assert "测试项目" in r.text


def test_reset_email_preview_route_is_local_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """重置邮件预览会返回带有效重置令牌的链接：只在 local 挂载，生产/预发不进 OpenAPI。"""
    from fastapi import FastAPI

    from app.api.routes.auth import create_auth_router

    preview_path = "/password-recovery-html-content/{email}"

    def published_paths(environment: str) -> set[str]:
        monkeypatch.setattr(settings, "ENVIRONMENT", environment)
        app = FastAPI()
        app.include_router(create_auth_router(), prefix=settings.API_V1_STR)
        return {
            path.removeprefix(settings.API_V1_STR) for path in app.openapi()["paths"]
        }

    assert preview_path in published_paths("local")
    paths = published_paths("production")
    assert preview_path not in paths
    # 常规认证端点不受影响
    assert "/login/access-token" in paths
    assert "/reset-password/" in paths


def test_login_prunes_expired_refresh_tokens(client: TestClient, db: Session) -> None:
    email, password = random_email(), random_lower_string()
    user = create_user(
        session=db, user_create=UserCreate(email=email, password=password)
    )
    expired_id = uuid.uuid4()
    db.add(
        RefreshToken(
            id=expired_id,
            token_hash=uuid.uuid4().hex,
            user_id=user.id,
            expires_at=datetime.now(UTC) - timedelta(days=1),
        )
    )
    db.commit()
    r = client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={"username": email, "password": password},
    )
    assert r.status_code == 200
    db.expire_all()
    remaining = db.exec(
        select(RefreshToken).where(col(RefreshToken.user_id) == user.id)
    ).all()
    assert [token.id for token in remaining if token.id == expired_id] == []
    assert len(remaining) == 1


def test_refresh_tokens_cascade_delete_with_user(db: Session) -> None:
    # DB 外键 ON DELETE CASCADE：绕过应用层清理直接删用户，其刷新令牌应被数据库一并删除
    user = create_user(
        session=db,
        user_create=UserCreate(email=random_email(), password=random_lower_string()),
    )
    db.add(
        RefreshToken(
            token_hash=uuid.uuid4().hex,
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
    )
    db.commit()
    db.delete(user)
    db.commit()
    remaining = db.exec(
        select(RefreshToken).where(col(RefreshToken.user_id) == user.id)
    ).all()
    assert remaining == []
