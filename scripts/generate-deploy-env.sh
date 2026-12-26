#!/usr/bin/env bash
set -euo pipefail

# 部署通道必填（缺失时给出明确错误，而不是让 ssh-action 报晦涩的连接失败）
for k in SERVER_HOST SERVER_USER SERVER_SSH_KEY DEPLOY_PATH; do
  v="${!k:-}"
  if [[ -z "${v//[[:space:]]/}" ]]; then
    echo "❌ Secret $k 缺失或为空白，无法部署"
    exit 1
  fi
done
# .env 必填键：缺失/空/纯空白一律失败（失败发生在触碰服务器之前）
for k in FRONTEND_HOST SECRET_KEY FIRST_SUPERUSER FIRST_SUPERUSER_PASSWORD POSTGRES_PASSWORD APP_PORT PROJECT_NAME COMPOSE_PROJECT_NAME BACKEND_IMAGE FRONTEND_IMAGE; do
  v="${!k:-}"
  if [[ -z "${v//[[:space:]]/}" ]]; then
    echo "❌ Secret $k 缺失或为空白（.env 必填项）"
    exit 1
  fi
done

if [[ ! "$APP_PORT" =~ ^[0-9]+$ ]] || (( 10#$APP_PORT < 1 || 10#$APP_PORT > 65535 )); then
  echo "APP_PORT must be an integer between 1 and 65535" >&2
  exit 1
fi

# 可选的数值配置：Secret 未设置时取默认值；设了就必须是非负整数（配置错的值不落到生产）。
# WORKERS 坏值会让容器启动即崩，SMTP_PORT 坏值会让 Settings 导入失败，都发生在服务被换成
# 新版本之后——所以和另外两个一样在生成 .env 之前拦下
TRUSTED_PROXY_HOPS="${TRUSTED_PROXY_HOPS:-1}"
AUDIT_LOG_RETENTION_DAYS="${AUDIT_LOG_RETENTION_DAYS:-0}"
WORKERS="${WORKERS:-1}"
SMTP_PORT="${SMTP_PORT:-587}"
for k in TRUSTED_PROXY_HOPS AUDIT_LOG_RETENTION_DAYS WORKERS SMTP_PORT; do
  if [[ ! "${!k}" =~ ^[0-9]+$ ]]; then
    echo "❌ Secret $k 必须是非负整数（当前值：${!k}）" >&2
    exit 1
  fi
done

# dotenv 序列化：双引号包裹，$ → $$（防 compose 插值）、" → \"、\ → \\。
# 换行值 .env 无法表达，直接报错（Secret 里出现换行基本是配错了）
serialize() {
  local key=$1 value
  value="${!key}"
  if [[ "$value" == *$'\n'* || "$value" == *$'\r'* ]]; then
    echo "❌ Secret $key 的值包含换行符，.env 不支持" >&2
    return 1
  fi
  value="${value//\\/\\\\}"
  value="${value//\"/\\\"}"
  value="${value//\$/\$\$}"
  printf '%s="%s"' "$key" "$value"
}

keys=(PROJECT_NAME COMPOSE_PROJECT_NAME SECRET_KEY FIRST_SUPERUSER FIRST_SUPERUSER_PASSWORD POSTGRES_PASSWORD FRONTEND_HOST ENVIRONMENT BACKEND_CORS_ORIGINS USERS_OPEN_REGISTRATION AUDIT_LOG_RETENTION_DAYS TRUSTED_PROXY_HOPS VITE_SENTRY_DSN GLITCHTIP_ORIGIN SMTP_HOST SMTP_USER SMTP_PASSWORD EMAILS_FROM_EMAIL SMTP_TLS SMTP_SSL SMTP_PORT POSTGRES_SERVER POSTGRES_PORT POSTGRES_DB POSTGRES_USER SENTRY_DSN UV_INDEX_URL NPM_REGISTRY BACKEND_IMAGE FRONTEND_IMAGE APP_PORT WORKERS)

# 固定值 / 派生值（不来自 Secrets 的键在此赋值）
ENVIRONMENT=production
POSTGRES_SERVER=db
POSTGRES_PORT=5432
POSTGRES_DB=app
POSTGRES_USER=postgres
# Sentry：Secret 未设置时回退为空（前后端上报同时禁用）
SENTRY_DSN="${SENTRY_DSN:-}"
# 前端 Sentry 与后端共用同一 DSN（未配置则为空，前端禁用上报）
VITE_SENTRY_DSN="${SENTRY_DSN:-}"
# GlitchTip 上报源 origin（注入 nginx CSP）；未配置则为空，connect-src 仅 self
GLITCHTIP_ORIGIN="${GLITCHTIP_ORIGIN:-}"
# 审计日志保留天数与可信代理层数：来自 Secrets，默认值与格式校验见上方
# 构建期依赖源：Secret 未设置时用官方源（大陆服务器建议在 Secrets 里设镜像源）
UV_INDEX_URL="${UV_INDEX_URL:-https://pypi.org/simple}"
NPM_REGISTRY="${NPM_REGISTRY:-https://registry.npmjs.org}"
# CORS 与前端同源（沿用原部署行为）
BACKEND_CORS_ORIGINS="$FRONTEND_HOST"

output=${1:?Output path required}
umask 077
tmp=$(mktemp "${output}.XXXXXX")
trap 'rm -f "$tmp"' EXIT
for k in "${keys[@]}"; do
  serialize "$k" >> "$tmp"
  printf '\n' >> "$tmp"
done
mv "$tmp" "$output"
