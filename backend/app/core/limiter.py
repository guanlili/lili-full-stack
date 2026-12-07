from fastapi import Request, status
from fastapi.responses import JSONResponse
from slowapi import Limiter

from app.core.config import settings

# 限流键过长时截断，避免异常请求头撑大进程内计数表
MAX_CLIENT_IP_LENGTH = 64


def get_client_ip(request: Request) -> str:
    """限流键：客户端真实 IP。

    每层可信反向代理都会把"它看到的对端地址"追加到 X-Forwarded-For 末尾，所以真实
    客户端是倒数第 TRUSTED_PROXY_HOPS 跳：只有模板自带的 nginx 时取末跳；宿主上还有
    Caddy 之类的代理时（见 docs/deployment.md 的 HTTPS 方案）末跳是宿主代理或网桥地址，
    必须取倒数第二跳，否则全站共用一个限流桶。更靠前的条目由请求方自报，一律不信任；
    跳数不足说明某层代理没有追加，退回直连地址（共用一桶）而不是去信自报值。
    """
    remote = request.client.host if request.client else "unknown"
    hops = max(settings.TRUSTED_PROXY_HOPS, 0)
    if hops == 0:
        return remote
    forwarded = request.headers.get("x-forwarded-for", "")
    entries = [entry.strip() for entry in forwarded.split(",") if entry.strip()]
    if not entries:
        return remote
    client_ip = entries[-hops] if len(entries) >= hops else remote
    return client_ip[:MAX_CLIENT_IP_LENGTH]


# 进程内内存计数：默认单 worker 部署下即全局限额；多 worker 时为每 worker 独立限额。
# 注意：slowapi 的 enabled 只认 bool（传 callable 恒为真值），运行期开关直接改属性。
limiter = Limiter(key_func=get_client_ip)
limiter.enabled = settings.RATE_LIMIT_ENABLED


async def rate_limit_exceeded_handler(
    # starlette 处理器接口要求两个参数，本处理器统一返回固定错误体
    request: Request,  # noqa: ARG001
    exc: Exception,  # noqa: ARG001
) -> JSONResponse:
    # 与 HTTPException 的 {"detail": ...} 错误体保持一致，前端可统一翻译
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content={"detail": "Too many requests"},
    )
