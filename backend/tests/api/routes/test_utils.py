import asyncio
import logging
import struct
import time
import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.utils import EmailDeliveryError
from tests.utils.utils import random_email


def test_health_check_lightweight(client: TestClient) -> None:
    """存活检查：不依赖数据库，恒 200"""
    r = client.get(f"{settings.API_V1_STR}/utils/health-check/")
    assert r.status_code == 200
    assert r.json() is True


def test_ready_check_with_database(client: TestClient) -> None:
    """就绪检查：数据库可用时返回 200"""
    r = client.get(f"{settings.API_V1_STR}/utils/ready-check/")
    assert r.status_code == 200
    assert r.json() == {"message": "Ready"}


def test_ready_check_fails_when_db_down(client: TestClient) -> None:
    """就绪检查：数据库查询失败时返回 503，且不泄露内部异常细节"""

    with patch(
        "app.api.routes.utils.probe_database", side_effect=RuntimeError("private host")
    ):
        r = client.get(f"{settings.API_V1_STR}/utils/ready-check/")
    assert r.status_code == 503
    assert r.json() == {"detail": "Service not ready"}
    assert "private host" not in r.text


def test_ready_check_timeout_and_recovery(client: TestClient) -> None:
    cancelled = False

    async def stalled_probe(_dsn: str) -> None:
        nonlocal cancelled
        try:
            await asyncio.sleep(60)
        finally:
            cancelled = True

    with (
        patch("app.api.routes.utils.probe_database", stalled_probe),
        patch("app.api.routes.utils.READINESS_TIMEOUT_SECONDS", 0.05),
    ):
        start = time.monotonic()
        r = client.get(f"{settings.API_V1_STR}/utils/ready-check/")
        assert time.monotonic() - start < 1
    assert r.status_code == 503
    assert cancelled
    assert client.get(f"{settings.API_V1_STR}/utils/ready-check/").status_code == 200


def test_recover_password_without_email_configured(client: TestClient) -> None:
    """找回密码：邮件未配置时不再 500，仍返回防枚举的成功文案，且不尝试发信"""
    with (
        patch("app.api.routes.auth.password.settings") as mock_settings,
        patch("app.api.routes.auth.password.send_email") as mock_send,
    ):
        mock_settings.emails_enabled = False
        r = client.post(
            f"{settings.API_V1_STR}/password-recovery/{settings.FIRST_SUPERUSER}"
        )
        assert r.status_code == 200
        assert r.json() == {
            "message": "If that email is registered, we sent a password recovery link"
        }
        mock_send.assert_not_called()


def test_recover_password_send_failure_keeps_generic_response(
    client: TestClient,
) -> None:
    """找回密码：SMTP 故障时仍返回与"已发送"相同的响应，避免报错泄露邮箱是否已注册。"""
    with (
        patch("app.api.routes.auth.password.settings") as mock_settings,
        patch("app.api.routes.auth.password.send_email") as mock_send,
    ):
        mock_settings.emails_enabled = True
        mock_send.side_effect = EmailDeliveryError("Email delivery failed: refused")
        r = client.post(
            f"{settings.API_V1_STR}/password-recovery/{settings.FIRST_SUPERUSER}"
        )
    assert r.status_code == 200
    assert r.json() == {
        "message": "If that email is registered, we sent a password recovery link"
    }
    mock_send.assert_called_once()


@pytest.mark.parametrize("after_handshake", [False, True])
def test_ready_check_silent_tcp_peer(after_handshake: bool) -> None:
    """An accepted TCP connection that never speaks PostgreSQL must time out."""
    from fastapi import HTTPException

    from app.api.routes.utils import ready_check

    async def scenario() -> None:
        peers: list[asyncio.StreamWriter] = []
        query_received = asyncio.Event()

        async def accept(
            _reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            peers.append(writer)
            if after_handshake:
                # Minimal PostgreSQL startup exchange; then never answer SELECT 1.
                size = struct.unpack("!I", await _reader.readexactly(4))[0]
                await _reader.readexactly(size - 4)

                def packet(kind: bytes, body: bytes) -> bytes:
                    return kind + struct.pack("!I", len(body) + 4) + body

                writer.write(
                    packet(b"R", struct.pack("!I", 0))
                    + packet(b"S", b"server_version\x0018.0\x00")
                    + packet(b"S", b"client_encoding\x00UTF8\x00")
                    + packet(b"Z", b"I")
                )
                await writer.drain()
                if await _reader.read(1024):
                    query_received.set()

        server = await asyncio.start_server(accept, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            with patch("app.api.routes.utils.READINESS_TIMEOUT_SECONDS", 0.1):
                start = time.monotonic()
                try:
                    await ready_check(
                        f"postgresql://review:fake@127.0.0.1:{port}/review?sslmode=disable"
                    )
                except HTTPException as exc:
                    assert exc.status_code == 503
                else:
                    raise AssertionError("Silent peer unexpectedly passed readiness")
                assert time.monotonic() - start < 1
                assert peers
                if after_handshake:
                    assert query_received.is_set()
        finally:
            server.close()
            for peer in peers:
                peer.close()
                await peer.wait_closed()
            await server.wait_closed()

    asyncio.run(scenario())


def test_test_email_not_configured_returns_400(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """超管测试邮件：邮件未配置时返回 400，不尝试发信。"""
    with patch("app.api.routes.utils.settings") as mock_settings:
        mock_settings.emails_enabled = False
        r = client.post(
            f"{settings.API_V1_STR}/utils/test-email/",
            headers=superuser_token_headers,
            params={"email_to": random_email()},
        )
    assert r.status_code == 400
    assert "Email is not configured" in r.json()["detail"]


def test_test_email_sends_when_configured(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    with (
        patch("app.api.routes.utils.settings") as mock_settings,
        patch("app.api.routes.utils.send_email") as mock_send,
    ):
        mock_settings.emails_enabled = True
        r = client.post(
            f"{settings.API_V1_STR}/utils/test-email/",
            headers=superuser_token_headers,
            params={"email_to": random_email()},
        )
    assert r.status_code == 201
    assert r.json() == {"message": "Test email sent"}
    mock_send.assert_called_once()


def test_test_email_reports_delivery_failure(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """超管用它验证 SMTP 配置：发送失败必须如实报 502，固定回"已发送"就失去了诊断意义。"""
    with (
        patch("app.api.routes.utils.settings") as mock_settings,
        patch("app.api.routes.utils.send_email") as mock_send,
    ):
        mock_settings.emails_enabled = True
        mock_send.side_effect = EmailDeliveryError("Email delivery failed: refused")
        r = client.post(
            f"{settings.API_V1_STR}/utils/test-email/",
            headers=superuser_token_headers,
            params={"email_to": random_email()},
        )
    assert r.status_code == 502
    assert r.json() == {"detail": "邮件发送失败，请检查 SMTP 配置"}


def test_readiness_dsn_strips_driver() -> None:
    from app.api.routes.utils import get_readiness_dsn

    dsn = get_readiness_dsn()
    assert dsn.startswith("postgresql://")
    assert "postgresql+psycopg" not in dsn


def test_request_id_echoes_safe_client_value(client: TestClient) -> None:
    r = client.get(
        f"{settings.API_V1_STR}/utils/health-check/",
        headers={"X-Request-ID": "trace-123_abc.def"},
    )
    assert r.headers["X-Request-ID"] == "trace-123_abc.def"


def test_request_id_replaces_unsafe_client_value(client: TestClient) -> None:
    for unsafe in ("a" * 65, "bad id\twith spaces"):
        r = client.get(
            f"{settings.API_V1_STR}/utils/health-check/",
            headers={"X-Request-ID": unsafe},
        )
        assert r.headers["X-Request-ID"] != unsafe
        uuid.UUID(r.headers["X-Request-ID"])


def test_request_log_omits_email_path_parameter(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    email = random_email()
    with caplog.at_level(logging.INFO, logger="app.main"):
        client.post(f"{settings.API_V1_STR}/password-recovery/{email}")
    request_records = [r for r in caplog.records if r.name == "app.main"]
    logged_paths = [getattr(r, "path", "") for r in request_records]
    assert any("/password-recovery/{email}" in path for path in logged_paths)
    # 消息体与结构化字段都不得带出邮箱；记录完整序列化后再次校验
    serialized = [r.getMessage() + str(getattr(r, "path", "")) for r in request_records]
    assert all(email not in line for line in serialized)


def test_unhandled_exception_returns_generic_500() -> None:
    """未捕获异常走全局兜底处理器：统一中文 500 体，不透出内部异常细节。"""
    from fastapi import APIRouter

    from app.main import app

    crash_router = APIRouter(tags=["utils"])

    @crash_router.get("/_crash/")
    def crash() -> None:
        raise RuntimeError("internal secret detail must not leak")

    app.include_router(crash_router, prefix=settings.API_V1_STR)
    # 独立 client：关闭 raise_server_exceptions，才能拿到兜底处理器写出的 500 响应体
    with TestClient(app, raise_server_exceptions=False) as c:
        try:
            r = c.get(f"{settings.API_V1_STR}/_crash/")
            assert r.status_code == 500
            assert r.json() == {"detail": "服务器开了小差，请稍后重试"}
            assert "internal secret detail" not in r.text
        finally:
            app.router.routes = [
                route
                for route in app.router.routes
                if getattr(route, "path", "") != f"{settings.API_V1_STR}/_crash/"
            ]
