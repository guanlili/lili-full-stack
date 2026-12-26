#!/usr/bin/env bash
# 检查模板的结构性约束，避免复制到新项目后带入样例、坏脚本或不可解析的 Compose 配置。

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

required_files=(
  ".env.example"
  ".dockerignore"
  ".github/workflows/deploy.yml"
  "AGENTS.md"
  "AI_RULES.md"
  "CLAUDE.md"
  "PROJECT_CONTEXT.md"
  "compose.yml"
  "compose.override.yml"
  "docs/deployment.md"
  "docs/module-development.md"
  "docs/readme-template.md"
  "docs/template-upgrades.md"
  "CHANGELOG.md"
  "backend/Dockerfile"
  "frontend/Dockerfile"
  "frontend/nginx.conf"
  "scripts/init_project.py"
  "scripts/check_page_permissions.py"
  "scripts/generate-deploy-env.sh"
  "scripts/smoke_test.py"
  "scripts/test_delivery.py"
  "scripts/backup_restore.py"
  "scripts/test_backup_restore.py"
  "scripts/test_deploy.py"
  "frontend/package.json"
  "frontend/package-lock.json"
)

for file in "${required_files[@]}"; do
  if [ ! -f "$file" ]; then
    echo "❌ 缺少必需文件：$file" >&2
    exit 1
  fi
done

if ! git check-ignore -q .env; then
  echo "❌ .env 未被 .gitignore 忽略，禁止把本地配置带入提交。" >&2
  exit 1
fi

# README 项目化检查：新项目交付前必须改写 README（模板本体按 remote 豁免）
ORIGIN_URL="$(git remote get-url origin 2>/dev/null || echo "")"
if ! echo "${ORIGIN_URL}" | grep -q "lili-full-stack"; then
  if grep -q "本仓库是模板仓库" README.md 2>/dev/null; then
    echo "❌ README 仍是模板原文。请按 docs/readme-template.md 改写（项目信息表必填：对接人/账本/在线平台）。" >&2
    exit 1
  fi
fi

for script in scripts/*.sh backend/scripts/*.sh frontend/scripts/*.sh; do
  bash -n "$script"
done

if git grep -n -E 'backend/app/api/routes/items\.py|frontend/src/routes/_layout/items\.tsx|ItemsService|class Item(Base|Create|Public|Update)|test_items' -- . ':!scripts/check-template.sh'; then
  echo "❌ 检测到模板业务示例残留，请删除后再交付。" >&2
  exit 1
fi

COMPOSE_ENV_FILE=.env.example docker compose --env-file .env.example -f compose.yml config --quiet
# OpenAPI 生成器会在 src/client/ 的空行保留缩进空格；该目录由生成器管理，
# 其契约一致性由 CI 的 openapi-ts 漂移检查负责。手写源码仍全部检查。
git diff --check -- ':!frontend/src/client/'
# 上一条只看未提交的改动，CI 的全新 checkout 上恒为空；已提交内容里的冲突标记单独扫一遍
if git grep -n -E '^(<{7}|={7}|>{7})( |$)' -- . ':!frontend/src/client/'; then
  echo "❌ 存在未解决的合并冲突标记。" >&2
  exit 1
fi

python3 scripts/check_page_permissions.py

echo "✅ 模板完整性检查通过"
