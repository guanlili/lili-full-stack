#! /usr/bin/env bash
# e2e 后端启动：独立测试库（默认 app_e2e，每次从空库重建）→ 等待数据库 → Alembic 迁移 +
# 初始数据 → uvicorn。
#
# 不连接开发库 app：e2e 注册的随机账号只落在这张一次性库里（AI_RULES：测试只用独立测试库）。
# 由 frontend/playwright.config.ts 的 webServer 调用；本机需先 docker compose up -d db。
set -euo pipefail
cd "$(dirname "$0")/.."

export POSTGRES_SERVER="${POSTGRES_SERVER:-localhost}"
# 数据库名强制为 *_e2e：下面会 DROP DATABASE，绝不能指向开发库或其他有数据的库
export POSTGRES_DB="${POSTGRES_DB:-app_e2e}"
if [[ ! "$POSTGRES_DB" =~ ^[a-z0-9_]+_e2e$ ]]; then
  # 变量一律写成 ${...}：macOS 自带 bash 3.2 会把紧跟变量名的全角字符并进变量名
  echo "❌ e2e 数据库名必须是小写字母、数字、下划线且以 _e2e 结尾（当前：${POSTGRES_DB}）" >&2
  exit 1
fi
# 全套用例同 IP 登录远超 10/分钟会触发 429 打挂登录流；限流行为由后端 test_rate_limit.py 单独覆盖
export RATE_LIMIT_ENABLED=false

uv run python - <<'PY'
"""重建 e2e 库（DROP + CREATE）。名称已由外层脚本校验为 *_e2e。"""
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.core.config import settings

name = settings.POSTGRES_DB
if not name.endswith("_e2e"):
    raise SystemExit(f"拒绝重建：e2e 数据库名必须以 _e2e 结尾（当前 {name}）")
admin_uri = str(settings.SQLALCHEMY_DATABASE_URI).rsplit("/", 1)[0] + "/postgres"
engine = create_engine(admin_uri, isolation_level="AUTOCOMMIT", poolclass=NullPool)
with engine.connect() as conn:
    # WITH (FORCE)：上一轮 e2e 异常退出残留的连接会让 DROP 报 "being accessed by other users"
    conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    conn.execute(text(f'CREATE DATABASE "{name}"'))
engine.dispose()
print(f"e2e database recreated: {name}")
PY

# 迁移链 + 初始数据：与生产 prestart 同一路径，每次从空库跑完整迁移（等价于 CI 的全新部署）
uv run bash scripts/prestart.sh

exec uv run uvicorn app.main:app --host 127.0.0.1 --port "${E2E_BACKEND_PORT:-8000}"
