import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.limiter import MAX_CLIENT_IP_LENGTH, get_client_ip, limiter

# 限流限额与 config.py 默认值联动；修改配置时同步这里
LOGIN_LIMIT = 10
RECOVERY_LIMIT = 5
REFRESH_LIMIT = 30
SIGNUP_LIMIT = 5


@pytest.fixture(autouse=True)
def enable_rate_limit():
    """conftest 全局关闭限流，本文件单独打开并隔离计数器。"""
    limiter.reset()
    limiter.enabled = True
    yield
    limiter.enabled = False
    limiter.reset()


def _login(client: TestClient, headers: dict[str, str] | None = None) -> None:
    client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={"username": "nobody@example.com", "password": "wrong"},
        headers=headers,
    )


def test_login_rate_limited(client: TestClient) -> None:
    for _ in range(LOGIN_LIMIT):
        _login(client)
    r = client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={"username": "nobody@example.com", "password": "wrong"},
    )
    assert r.status_code == 429
    assert r.json() == {"detail": "Too many requests"}


def test_rate_limit_keyed_by_forwarded_ip(client: TestClient) -> None:
    """不同 X-Forwarded-For 各自计数（直连部署时反代追加的最后一跳就是真实客户端）。"""
    for _ in range(LOGIN_LIMIT):
        _login(client, headers={"X-Forwarded-For": "203.0.113.1"})
    r = client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={"username": "nobody@example.com", "password": "wrong"},
        headers={"X-Forwarded-For": "203.0.113.1"},
    )
    assert r.status_code == 429

    # 另一个 IP 不受影响
    r = client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={"username": "nobody@example.com", "password": "wrong"},
        headers={"X-Forwarded-For": "203.0.113.2"},
    )
    assert r.status_code == 400


def _request(forwarded: str | None = None, client_host: str = "203.0.113.9") -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "query_string": b"",
        "headers": [],
        "client": (client_host, 50000),
        "scheme": "http",
        "server": ("test", 80),
    }
    if forwarded is not None:
        scope["headers"].append((b"x-forwarded-for", forwarded.encode()))
    return Request(scope)


def test_client_ip_single_proxy_takes_last_hop(monkeypatch: pytest.MonkeyPatch) -> None:
    """直连部署：末跳由模板 nginx 追加，是真实客户端；更靠前的自报值不信任。"""
    monkeypatch.setattr(settings, "TRUSTED_PROXY_HOPS", 1)
    assert get_client_ip(_request("198.51.100.7, 10.0.0.1")) == "10.0.0.1"
    assert get_client_ip(_request("198.51.100.7")) == "198.51.100.7"
    assert get_client_ip(_request()) == "203.0.113.9"


def test_client_ip_two_proxy_layers_take_second_to_last_hop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """HTTPS 方案（宿主 Caddy → 容器 nginx）：末跳是宿主侧地址，所有人相同。"""
    monkeypatch.setattr(settings, "TRUSTED_PROXY_HOPS", 2)
    assert get_client_ip(_request("203.0.113.5, 172.18.0.1")) == "203.0.113.5"
    # 请求方自报的前缀不影响取值
    assert get_client_ip(_request("9.9.9.9, 203.0.113.5, 172.18.0.1")) == "203.0.113.5"


def test_client_ip_falls_back_to_peer_when_hops_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """跳数不足（某层代理没追加）时不信任自报值，退回直连地址。"""
    monkeypatch.setattr(settings, "TRUSTED_PROXY_HOPS", 2)
    assert get_client_ip(_request("198.51.100.7")) == "203.0.113.9"
    # 配 0 表示后端直接面向客户端，完全不看请求头
    monkeypatch.setattr(settings, "TRUSTED_PROXY_HOPS", 0)
    assert get_client_ip(_request("198.51.100.7, 10.0.0.1")) == "203.0.113.9"
    # 超长条目截断，避免异常请求头撑大进程内计数表
    monkeypatch.setattr(settings, "TRUSTED_PROXY_HOPS", 1)
    assert len(get_client_ip(_request("x" * 500))) == MAX_CLIENT_IP_LENGTH


def test_rate_limit_behind_host_proxy_uses_second_to_last_hop(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """宿主 Caddy → 容器 nginx：末跳是宿主代理/网桥地址，必须取倒数第二跳分桶。"""
    monkeypatch.setattr(settings, "TRUSTED_PROXY_HOPS", 2)
    for _ in range(LOGIN_LIMIT):
        _login(client, headers={"X-Forwarded-For": "203.0.113.1, 172.18.0.1"})
    r = client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={"username": "nobody@example.com", "password": "wrong"},
        headers={"X-Forwarded-For": "203.0.113.1, 172.18.0.1"},
    )
    assert r.status_code == 429

    # 换一个自报前缀仍命中同一桶：限流键取的是倒数第二跳
    r = client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={"username": "nobody@example.com", "password": "wrong"},
        headers={"X-Forwarded-For": "9.9.9.9, 203.0.113.1, 172.18.0.1"},
    )
    assert r.status_code == 429

    # 另一个客户端不受影响（末跳相同也不共用限额）
    r = client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={"username": "nobody@example.com", "password": "wrong"},
        headers={"X-Forwarded-For": "203.0.113.2, 172.18.0.1"},
    )
    assert r.status_code == 400


def test_password_recovery_rate_limited(client: TestClient) -> None:
    for _ in range(RECOVERY_LIMIT):
        r = client.post(f"{settings.API_V1_STR}/password-recovery/nobody@example.com")
        assert r.status_code == 200
    r = client.post(f"{settings.API_V1_STR}/password-recovery/nobody@example.com")
    assert r.status_code == 429


def test_refresh_rate_limited(client: TestClient) -> None:
    # 无有效 cookie 也计次（限流在业务校验之前）；防无凭据刷库
    for _ in range(REFRESH_LIMIT):
        assert client.post(f"{settings.API_V1_STR}/login/refresh").status_code == 401
    assert client.post(f"{settings.API_V1_STR}/login/refresh").status_code == 429


def test_signup_rate_limited(client: TestClient) -> None:
    # 密码须过弱口令黑名单：422 校验发生在限流装饰器之前，无效请求不计次
    body = {"email": "nobody@example.com", "password": "N0body-s3cret-pass"}
    # 注册开关开或关都计次（开关关闭返回 403，同样消耗限额）
    for _ in range(SIGNUP_LIMIT):
        client.post(f"{settings.API_V1_STR}/users/signup", json=body)
    r = client.post(f"{settings.API_V1_STR}/users/signup", json=body)
    assert r.status_code == 429


def test_rate_limit_disabled_by_flag(client: TestClient) -> None:
    limiter.enabled = False
    for _ in range(LOGIN_LIMIT + 1):
        _login(client)
    # 未触发 429（均到达业务层并因凭据错误返回 400）
    r = client.post(
        f"{settings.API_V1_STR}/login/access-token",
        data={"username": "nobody@example.com", "password": "wrong"},
    )
    assert r.status_code == 400
