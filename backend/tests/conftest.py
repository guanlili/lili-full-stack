from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from pwdlib.hashers.bcrypt import BcryptHasher
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool
from sqlmodel import Session, SQLModel, delete

from app.api.deps import get_db
from app.api.routes.utils import get_readiness_dsn
from app.core import security
from app.core.config import settings
from app.core.db import init_db
from app.core.limiter import limiter
from app.main import app
from app.models import User, UserRole
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import get_superuser_token_headers


def _create_test_database() -> Engine:
    """确保测试库存在（幂等）。连接同一实例的管理库 postgres 执行 CREATE DATABASE。

    本地与 CI 零配置一致：postgres 镜像只自动创建 POSTGRES_DB 一个库，
    测试库由这里按需创建，避免在 CI 或本地再手维护一个建库步骤。
    """
    admin_uri = (
        str(settings.SQLALCHEMY_DATABASE_TEST_URI).rsplit("/", 1)[0] + "/postgres"
    )
    admin_engine = create_engine(
        admin_uri, isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    with admin_engine.connect() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :name"),
            {"name": settings.POSTGRES_DB_TEST},
        ).scalar()
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{settings.POSTGRES_DB_TEST}"'))
    admin_engine.dispose()
    return create_engine(str(settings.SQLALCHEMY_DATABASE_TEST_URI))


# 测试期 Argon2 参数：算法路径不变（含 bcrypt 升级），单次哈希从约 200ms 降到毫秒级。
# 生产参数见 app/core/security.py，测试不依赖它
TEST_ARGON2_MEMORY_COST = 1024
TEST_ARGON2_TIME_COST = 1
TEST_ARGON2_PARALLELISM = 1


@pytest.fixture(scope="session", autouse=True)
def fast_password_hashing() -> Generator[None]:
    cheap_hash = PasswordHash(
        (
            Argon2Hasher(
                memory_cost=TEST_ARGON2_MEMORY_COST,
                time_cost=TEST_ARGON2_TIME_COST,
                parallelism=TEST_ARGON2_PARALLELISM,
            ),
            BcryptHasher(),
        )
    )
    production_hash = security.password_hash
    security.password_hash = cheap_hash
    yield
    security.password_hash = production_hash


@pytest.fixture(scope="session", autouse=True)
def db(
    # 显式依赖只为保证顺序：低成本的密码哈希器必须先于建库、播种生效
    fast_password_hashing: None,  # noqa: ARG001
) -> Generator[Session]:
    # 安全兜底 1：禁止在非 local 环境运行测试
    if settings.ENVIRONMENT != "local":
        raise RuntimeError(
            f"Refusing to run tests in ENVIRONMENT={settings.ENVIRONMENT}. "
            "Set ENVIRONMENT=local to run tests."
        )
    # 限流默认关闭：大量测试用例共享同一 TestClient（同 IP），会互相触发 429。
    # 限流行为由 tests/api/routes/test_rate_limit.py 单独开启验证。
    limiter.enabled = False
    # 安全兜底 2：测试库绝不能指向开发/生产库（会清空其数据）。
    # 必须发生在任何建库、建表或删除操作之前。
    test_uri = str(settings.SQLALCHEMY_DATABASE_TEST_URI)
    if test_uri == str(settings.SQLALCHEMY_DATABASE_URI):
        raise RuntimeError(
            f"Refusing to run tests: POSTGRES_DB_TEST ({settings.POSTGRES_DB_TEST}) "
            f"points at the application database ({settings.POSTGRES_DB}). "
            "Tests DELETE all rows — set POSTGRES_DB_TEST to a dedicated database."
        )

    engine = _create_test_database()
    # 测试库独立于 Alembic 迁移直接建表（模板测试不需要迁移链）。
    # 每次会话先 drop 再 create：create_all 只建缺失的表，不会同步已有表的列与约束变更，
    # 长期存在的 app_test 会落后于模型（0008 的外键就曾因此缺失，用例在本机假红而 CI 全绿）
    try:
        SQLModel.metadata.drop_all(engine)
    except DBAPIError as exc:
        # 典型场景：同一台机器上另一个项目也在用叫 app_test 的库，它的表外键引用了同名的
        # user 表。原来的表现是每个用例在准备阶段各报一条数据库错误，这里直接说清楚怎么办
        raise RuntimeError(
            f"无法重建测试库 {settings.POSTGRES_DB_TEST} 的表：库里有不属于本项目的表引用了它们，"
            "多半是同一台机器上的另一个项目也在用这个名字的测试库。请在本项目 .env 里把 "
            "POSTGRES_DB_TEST 设成项目专属的名字（如 项目名_test）后重试。数据库原错误："
            f"{exc.orig}"
        ) from exc
    SQLModel.metadata.create_all(engine)

    # 让应用请求（TestClient → get_db 依赖）与 fixture 使用同一个测试库
    def override_get_db() -> Generator[Session]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_readiness_dsn] = lambda: test_uri.replace(
        "postgresql+psycopg://", "postgresql://", 1
    )

    with Session(engine) as session:
        init_db(session)
        yield session
        # 清理测试库数据（独立库内，无开发数据风险）
        session.exec(delete(UserRole))
        session.exec(delete(User))  # type: ignore[call-overload]
        session.commit()

    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_readiness_dsn, None)
    engine.dispose()


# db 为 session 级 autouse fixture，pytest 保证它先于 module 级的 client 实例化
# （dependency_overrides 在 TestClient 发出任何请求前已注册）
@pytest.fixture(scope="module")
def client() -> Generator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture
def superuser_token_headers(client: TestClient) -> dict[str, str]:
    return get_superuser_token_headers(client)


@pytest.fixture(scope="module")
def normal_user_token_headers(client: TestClient, db: Session) -> dict[str, str]:
    return authentication_token_from_email(
        client=client, email=settings.EMAIL_TEST_USER, db=db
    )
