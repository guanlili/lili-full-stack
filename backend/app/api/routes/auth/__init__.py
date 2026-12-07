"""认证路由子包。

- session.py：登录 / 刷新 / 登出 / 演示凭据 / token 自检
- password.py：密码找回 / 重置；另有仅本地挂载的重置邮件 HTML 预览
两个子路由器共用 tags=["login"]，由本包聚合后挂到 api_router。
"""

from fastapi import APIRouter

from app.api.routes.auth import password, session
from app.core.config import settings


def create_auth_router() -> APIRouter:
    router = APIRouter()
    router.include_router(session.router)
    router.include_router(password.router)
    # 重置邮件预览会返回带有效重置令牌的邮件内容，只是开发工具：
    # 生产/预发不挂载，不进 OpenAPI，也不给超管签发他人重置链接的入口
    if settings.ENVIRONMENT == "local":
        router.include_router(password.local_router)
    return router


router = create_auth_router()
