import logging
import uuid

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app

LOGIN_URL = f"{settings.API_V1_STR}/login/access-token"
READY_URL = f"{settings.API_V1_STR}/utils/ready-check/"
EVIL_ORIGIN = "https://evil.example.com"


def test_security_headers_present_on_response(client: TestClient) -> None:
    """后端自身补基础安全头，不依赖前置 nginx。"""
    r = client.get(READY_URL)
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_origin_check_allows_whitelisted_origin(client: TestClient) -> None:
    """白名单 Origin 的写请求放行到业务层（不被 Origin 中间件 403）。"""
    r = client.post(
        LOGIN_URL,
        headers={"Origin": settings.FRONTEND_HOST},
        data={"username": "x", "password": "y"},
    )
    assert r.json().get("detail") != "跨站来源不被允许"
    assert r.status_code != 403


def test_origin_check_blocks_foreign_origin(client: TestClient) -> None:
    """不在白名单的 Origin 发起写请求，直接 403。"""
    r = client.post(
        LOGIN_URL,
        headers={"Origin": EVIL_ORIGIN},
        data={"username": "x", "password": "y"},
    )
    assert r.status_code == 403
    assert r.json()["detail"] == "跨站来源不被允许"


def test_origin_check_allows_missing_origin(client: TestClient) -> None:
    """非浏览器客户端（curl/服务端/健康检查）不带 Origin，予以放行。"""
    r = client.post(LOGIN_URL, data={"username": "x", "password": "y"})
    assert r.json().get("detail") != "跨站来源不被允许"
    assert r.status_code != 403


def test_cors_preflight_methods_not_wildcard(client: TestClient) -> None:
    """预检返回的方法/头已收敛，不再用通配符。"""
    r = client.options(
        LOGIN_URL,
        headers={
            "Origin": settings.FRONTEND_HOST,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    allow_methods = r.headers.get("Access-Control-Allow-Methods", "")
    allow_headers = r.headers.get("Access-Control-Allow-Headers", "")
    assert "*" not in allow_methods
    assert "*" not in allow_headers
    assert "POST" in allow_methods
    assert "Content-Type" in allow_headers or "content-type" in allow_headers.lower()


def test_short_circuited_responses_carry_request_id(client: TestClient) -> None:
    """CORS 预检与 Origin 拒绝在中间件层就被短路：请求日志中间件在最外层，它们也要带请求 ID。"""
    preflight = client.options(
        LOGIN_URL,
        headers={
            "Origin": settings.FRONTEND_HOST,
            "Access-Control-Request-Method": "POST",
        },
    )
    # 没有传入时服务端生成一个合法 UUID
    uuid.UUID(preflight.headers["X-Request-ID"])
    blocked = client.post(
        LOGIN_URL,
        headers={"Origin": EVIL_ORIGIN, "X-Request-ID": "blocked-req-1"},
        data={"username": "x", "password": "y"},
    )
    assert blocked.status_code == 403
    assert blocked.headers["X-Request-ID"] == "blocked-req-1"


def _boom() -> None:
    raise RuntimeError("probe for unhandled exception")


def test_unhandled_exception_keeps_request_id_and_security_headers() -> None:
    """500 响应带同一个请求 ID 与安全头，并留下一条可对照的 500 访问日志。"""
    records: list[logging.LogRecord] = []

    class Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    collector = Collector()
    logger = logging.getLogger("app.main")
    logger.addHandler(collector)
    route = app.add_api_route("/_probe-boom", _boom)
    try:
        with TestClient(app, raise_server_exceptions=False) as raw_client:
            r = raw_client.get("/_probe-boom", headers={"X-Request-ID": "boom-req-1"})
    finally:
        # 测试路由用完即摘，避免影响其他用例与 OpenAPI
        app.router.routes = [item for item in app.router.routes if item is not route]
        logger.removeHandler(collector)
    assert r.status_code == 500
    assert r.json() == {"detail": "服务器开了小差，请稍后重试"}
    assert r.headers["X-Request-ID"] == "boom-req-1"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"

    def extra(record: logging.LogRecord, name: str) -> object:
        # extra 字段是运行期挂在 record 上的动态属性
        return getattr(record, name, None)

    logged = [rec for rec in records if rec.getMessage() == "request"]
    assert [
        tuple(extra(rec, n) for n in ("status", "request_id", "path")) for rec in logged
    ] == [(500, "boom-req-1", "/_probe-boom")]
    assert any(
        rec.getMessage() == "unhandled exception"
        and extra(rec, "request_id") == "boom-req-1"
        for rec in records
    )
