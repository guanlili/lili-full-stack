import logging
import re
import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

import sentry_sdk
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from slowapi.errors import RateLimitExceeded
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.cors import CORSMiddleware

from app.api.main import api_router
from app.core.config import settings
from app.core.db import engine
from app.core.limiter import limiter, rate_limit_exceeded_handler
from app.core.logging import configure_logging
from app.core.middleware import (
    ALLOWED_CORS_HEADERS,
    ALLOWED_CORS_METHODS,
    SECURITY_HEADERS,
    OriginCheckMiddleware,
    SecurityHeadersMiddleware,
)

# 应用日志统一格式（幂等）；独立运行的脚本（prestart 等）各自调用同一入口
configure_logging()

# Fraction of requests traced by Sentry; full tracing quickly exhausts quotas.
SENTRY_TRACES_SAMPLE_RATE = 0.1
# 超过该耗时（毫秒）的请求记慢请求日志；普通请求只记一条访问日志
SLOW_REQUEST_MS = 1000
# Client-supplied IDs are echoed and logged, so only accept short, safe tokens.
REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,64}")

logger = logging.getLogger(__name__)


def custom_generate_unique_id(route: APIRoute) -> str:
    # 未打 tags 的路由没有 tags[0]：退化成只用路由名，而不是在注册阶段 IndexError
    return f"{route.tags[0]}-{route.name}" if route.tags else route.name


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    yield
    # 优雅关停：归还连接池中的数据库连接
    engine.dispose()


if settings.SENTRY_DSN and settings.ENVIRONMENT != "local":
    # GlitchTip 与 Sentry 协议兼容；DSN 指向自建实例即可直连上报
    sentry_sdk.init(
        dsn=str(settings.SENTRY_DSN), traces_sample_rate=SENTRY_TRACES_SAMPLE_RATE
    )

# 交互式文档只在本地方便调试；预发/生产直接不挂载（含 openapi.json，不暴露 API 面）
docs_enabled = settings.ENVIRONMENT == "local"

app = FastAPI(
    title=settings.PROJECT_NAME,
    lifespan=lifespan,
    openapi_url=f"{settings.API_V1_STR}/openapi.json" if docs_enabled else None,
    docs_url="/docs" if docs_enabled else None,
    redoc_url="/redoc" if docs_enabled else None,
    generate_unique_id_function=custom_generate_unique_id,
)
# 认证敏感接口限流（见 app/core/limiter.py 与 login 路由）
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)


def _request_id(request: Request) -> str:
    """中间件生成的请求 ID；没有经过中间件（直调处理器）时退回请求头里的值。"""
    return getattr(request.state, "request_id", None) or request.headers.get(
        "X-Request-ID", ""
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """未捕获异常统一兜底：记录堆栈 + 上报监控，返回与前端中文映射对齐的通用 500 体。

    不再向客户端透出原始英文报错或堆栈；HTTPException 由 FastAPI 自身处理器处理，
    不会走到这里。
    """
    request_id = _request_id(request)
    logger.exception(
        "unhandled exception",
        extra={
            "path": request.url.path,
            "method": request.method,
            "request_id": request_id,
        },
    )
    sentry_sdk.capture_exception(exc)
    # 这份响应在所有用户中间件之外生成：安全头和请求 ID 要在这里自己补，
    # 否则 500 是唯一一种不带安全头、也无法按请求 ID 对照日志的响应
    headers = dict(SECURITY_HEADERS)
    if request_id:
        headers["X-Request-ID"] = request_id
    return JSONResponse(
        status_code=500,
        content={"detail": "服务器开了小差，请稍后重试"},
        headers=headers,
    )


def _log_request(
    request_id: str, request: Request, status_code: int, start: float
) -> None:
    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
    # Log the route template (e.g. /password-recovery/{email}) so path
    # parameters such as email addresses stay out of application logs.
    route = request.scope.get("route")
    path = route.path if isinstance(route, APIRoute) else request.url.path
    extra = {
        "request_id": request_id,
        "method": request.method,
        "path": path,
        "status": status_code,
        "latency_ms": elapsed_ms,
    }
    logger.info("request", extra=extra)
    if elapsed_ms >= SLOW_REQUEST_MS:
        logger.warning("slow request", extra=extra)


async def request_id_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    incoming_id = request.headers.get("X-Request-ID", "")
    request_id = (
        incoming_id if REQUEST_ID_PATTERN.fullmatch(incoming_id) else str(uuid.uuid4())
    )
    # 写进 scope：异常处理器据此给 500 响应补同一个请求 ID
    request.state.request_id = request_id
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        # 未捕获异常会绕过本函数的后半段、直接冒到 Starlette 的兜底处理器：
        # 这里先补记一条 500 访问日志再原样抛出，排查时才有请求 ID 和耗时可对
        _log_request(request_id, request, 500, start)
        raise
    response.headers["X-Request-ID"] = request_id
    _log_request(request_id, request, response.status_code, start)
    return response


# Set all CORS enabled origins
if settings.all_cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.all_cors_origins,
        allow_credentials=True,
        allow_methods=list(ALLOWED_CORS_METHODS),
        allow_headers=list(ALLOWED_CORS_HEADERS),
    )

# 安全头兜底（后端被直连时仍带基础头）；写操作 Origin 白名单校验补 CSRF 纵深。
# add_middleware 后注册的位于外层：Origin 校验先于业务，安全头贴近响应补默认值。
app.add_middleware(OriginCheckMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
# 请求日志最后注册 = 位于最外层：CORS 预检、Origin 拒绝这些在外层就被短路掉的响应也带
# X-Request-ID 并进结构化访问日志；未捕获异常在冒出去之前被记成一条 500
app.add_middleware(BaseHTTPMiddleware, dispatch=request_id_middleware)

app.include_router(api_router, prefix=settings.API_V1_STR)
