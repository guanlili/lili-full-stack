# 将模板改进同步到客户项目

## 记录模板基线

初始化项目时，在 `PROJECT_CONTEXT.md` 记录模板仓库、采用的 commit 和模板版本（见 `CHANGELOG.md`）。每次同步完成后更新基线。客户业务版本与模板版本分别维护。

## 同步流程

1. 确保客户项目已有可恢复的提交，建立升级分支，检查当前业务改动和模板更新记录。
2. 添加模板为只读参考 remote，fetch 后查看基线与目标版本之间的 diff。GitHub Template 创建的仓库不一定有共同祖先，不能假设可以直接 merge。
3. 按功能挑选 diff 并适配现有代码。只有确认提交范围完全适合客户项目时才 cherry-pick；不要整目录覆盖 `backend/`、`frontend/`、`docs/` 或部署配置。
4. 保留客户 `PROJECT_CONTEXT.md`、业务模型、权限规则、域名和部署差异。密钥与生产环境文件不参与同步。
5. 阅读每批更新的数据库/API兼容性说明；需要时生成迁移和客户端，并执行客户业务验收与模板回归。
6. 通过 PR 评审和 CI 后发布，记录采用版本及未采用的改进。

## 2026.12.26 批次（二轮自审：后端）

| 改进 | 主要文件 | 同步注意事项 |
|------|----------|--------------|
| 去掉 `fastapi[standard]` | `backend/pyproject.toml`、`backend/Dockerfile`、`compose.override.yml`、`uv.lock` | 依赖集合变小：项目若隐式用了 extra 带入的包（`httpx`、`requests`、`pydantic-extra-types` 等），同步后必须在 `pyproject.toml` 显式声明再 `uv lock`。服务命令改为 `uvicorn`，`WORKERS` 仍生效 |
| Dockerfile 去掉 `chown -R` | `backend/Dockerfile` | 依赖目录保持 root 所有、运行账号只读；镜像里的代码需要写权限的自定义项目要评估 |
| 500 响应的请求 ID 与安全头 | `backend/app/main.py`、`core/middleware.py` | 所有响应（含 CORS 预检、Origin 拒绝、500）都带 `X-Request-ID`。项目在 `main.py` 追加中间件时注意注册顺序（后注册的在外层） |
| `Token` 契约去掉 `refresh_token` | `backend/app/models/auth.py`、`frontend/src/client/` | 运行 `npm run generate-client`；前端不要再读 `tokens.refresh_token` |
| 死代码清理 | `backend/app/models/`、`api/routes/login.py`（删除） | 从 `app.api.routes.login` 导入的项目改为 `app.api.routes.auth` |
| 弱密码提示中文化 | `backend/app/core/passwords.py` | 断言英文文案 `too common` 的项目测试要跟着改 |
| 测试库冲突指引 | `backend/tests/conftest.py`、`scripts/init_project.py`、`CLAUDE.md` | 同一台机器上的多个项目各用自己的 `POSTGRES_DB_TEST`；`init-project` 之后创建的项目自动带，更早的项目在 `.env` 里手工加 |

## 2026.12.26 批次（二轮自审：前端）

| 改进 | 主要文件 | 同步注意事项 |
|------|----------|--------------|
| 请求超时 | `frontend/src/lib/session.ts` | 所有请求 15 秒超时；项目里的大文件导出、长耗时接口在该请求上单独覆盖 `timeout` |
| 类型检查进 CI | `frontend/package.json`、`tsconfig.json`、`tsconfig.build.json`、`.github/workflows/deploy.yml` | CI 多一步 `npm run typecheck`（全量，含 tests 与 e2e）；`npm run build` 只查 `src/`。同步后先本地跑一次 typecheck，修掉项目自己的测试类型错误 |
| 错误文案 | `frontend/src/utils.ts`、`src/lib/apiError.ts` | 未翻译的英文 422 文案收敛成通用提示；后端新增的面向用户的报错直接用中文，或在前端翻译表登记 |
| 查询重试与缓存失效 | `frontend/src/lib/queryClient.ts`、`src/components/Admin/DeleteUser.tsx`、`src/hooks/useRoles.ts` | 4xx（429 除外）不再重试；删除用户的失效范围收窄到账号列表与角色，项目若依赖全量失效要自己补 |
| UI 契约对齐 | `frontend/src/routes/_layout.tsx` 及其下页面、`src/components/Common/AuthLayout.tsx`、`src/components/Admin/AuditPanel.tsx`、`src/index.css` | **`_layout` 不再提供页面内边距**：项目自建的 `/_layout/` 页面必须包一层 `PageContainer`，否则内容贴边。品牌面板改用新增的 `brand-panel` 令牌（需同步 `index.css`）；README 截图需重截 |
| 依赖 | `frontend/package.json`、`package-lock.json` | 删除从未使用的 `@testing-library/user-event`；`@types/node` 对齐 Node 24 |

## 2026.12.26 批次（二轮自审：部署与脚本）

| 改进 | 主要文件 | 同步注意事项 |
|------|----------|--------------|
| 镜像名按 Compose 项目名派生 | `.github/workflows/deploy.yml`、`compose.yml`、`scripts/init_project.py`、`.env.example` | 生产镜像名变为 `<COMPOSE_PROJECT_NAME>-backend:<sha>`，部署尾步只清理本项目前缀下的旧 tag。首次部署后旧命名 `lili-full-stack-*` 的镜像不会被自动清理：确认新版本稳定后 `docker image ls` 找出来手动删一次；同机多个项目各删各自的 |
| 备份保留清理 | `scripts/backup_restore.py`、`scripts/install-backup-timer.sh`、`scripts/test_backup_restore.py` | 已装过 timer 的服务器重新执行一次 `install-backup-timer.sh`（幂等覆盖）才会带上保留清理；默认保留 7 天，`--keep-days` 可调。先 `prune --dry-run` 预览。无 systemd、手写 cron 的项目把 `prune` 命令补进 cron |
| Node 版本一致性校验、`uv sync --locked` | `.github/workflows/deploy.yml` | Node 大版本三处一起改（Dockerfile / `engines` / CI `node-version`）；改 `pyproject.toml` 后必须 `uv lock`，否则 CI 直接失败 |
| `WORKERS` / `SMTP_PORT` 数值校验 | `scripts/generate-deploy-env.sh` | Secrets 里填了非数字的会部署失败（此前是写进 `.env` 后容器崩溃循环），属预期 |
| nginx 请求体上限 | `frontend/nginx.conf` | `client_max_body_size 10m`；有上传需求的项目按需调整，并同步宿主反向代理的上限 |
| 容器与 unit 加固 | `compose.yml`、`scripts/install-backup-timer.sh` | `no-new-privileges` 与官方 postgres / nginx 镜像兼容；项目自定义镜像若依赖 setuid 提权，合并前先在本地起栈验证 |
| 删除 `backend/.dockerignore` | — | 该文件从不被读取（构建上下文是仓库根），规则全部由根目录 `.dockerignore` 负责 |

## 2026.12.07 批次（自审修复：限流代理跳数 / 邮件失败 / e2e 独立库 / 首屏）

| 改进 | 主要文件 | 同步注意事项 |
|------|----------|--------------|
| 登录限流取真实客户端 IP | `backend/app/core/config.py`、`core/limiter.py`、`frontend/nginx.conf`、`.env.example`、`scripts/generate-deploy-env.sh`、`deploy.yml` | 默认 `TRUSTED_PROXY_HOPS=1`，`http://IP:端口` 直连部署行为不变；宿主上有 Caddy/Nginx 等 HTTPS 反向代理的项目必须在 Secrets 设 `2`，否则全站共用一个限流桶。新增键要同时进 `.env.example` 和 `generate-deploy-env.sh` 的 `keys`（CI 有一致性校验） |
| 邮件发送失败显式化 | `backend/app/utils.py`（`EmailDeliveryError`）、`api/routes/utils.py`、`users.py`、`auth/password.py` | `emails` 库默认吞掉 SMTP 错误；`send_email` 失败现在会抛异常，项目里其他调用 `send_email` 的业务代码要决定捕获策略（照常完成并记日志，还是如实报错）。测试邮件接口发送失败由「假成功」变为 502 |
| 重置邮件预览仅本地 | `backend/app/api/routes/auth/__init__.py`、`auth/password.py` | 预览接口返回带有效重置令牌的链接，只在 `ENVIRONMENT=local` 挂载；依赖它取重置链接的脚本只能在本地环境用 |
| 后端测试基础设施 | `backend/tests/conftest.py`、`tests/` | 纯测试代码：每个会话删表重建、测试期用低成本 Argon2 参数；项目自建的 fixture 如果依赖 `create_all` 保留旧表，需要一并调整 |
| 部署冒烟认证流程 | `scripts/smoke_test.py`、`scripts/test_delivery.py` | 刷新令牌改走 HttpOnly Cookie 后认证冒烟一直是坏的；只在配了 `SMOKE_*` 账号的项目生效，整文件替换 |
| e2e 独立数据库 | `backend/scripts/e2e-start.sh`、`frontend/playwright.config.ts` | e2e 后端改连 `app_e2e`（每次删库重建），不再往开发库写测试账号；开发库里历史残留的 `e2e-*` 账号不会自动清理，清理方法见本节末 |
| 在线备份 | `scripts/backup_restore.py`、`scripts/test_backup_restore.py` | 备份不再停 frontend/backend，迁移进行中拒绝备份；恢复流程不变 |
| CI 构建生产镜像 | `.github/workflows/deploy.yml` | 前端 job 末尾多一步 `docker compose build`（不推送）；无缓存构建本机实测约 1 分钟，CI runner 上会略长 |
| PR 的 CI 并发取消 | `.github/workflows/deploy.yml` | 只在 `pull_request` 事件取消进行中的旧运行，`master` 与手动触发保持排队；客户项目改过 workflow 级 `concurrency` 的话，合并时保留 `cancel-in-progress` 的条件表达式，不要写回 `false` |
| 第三方 Action 固定 SHA | `.github/workflows/deploy.yml` | `appleboy/ssh-action`、`astral-sh/setup-uv` 改为 commit + 行尾版本注释，由 Dependabot（`github-actions`，限 patch/minor）更新；没开 Dependabot 的项目手动升级时 SHA 与注释一起改 |
| 前端认证页拆分 | `frontend/src/routes/{login,signup,recover-password,reset-password}.tsx`、`src/components/Auth/` | 路由文件只留配置，页面组件放独立文件，zod 不再进首屏。项目已改过这几个页面的，按同样方式拆（`component` 引用独立文件里的组件），不要整文件覆盖；`routeTree.gen.ts` 由 `npm run build` 重新生成 |
| 前端错误提示 | `frontend/src/lib/queryClient.ts`、`lib/apiError.ts` | mutation 自带 `onError` 时不再重复弹全局 toast；项目里依赖「双弹」的页面无需处理 |
| 小修与文档 | `backend/app/main.py`、`core/logging.py`、`frontend/nginx.conf`、`docs/deployment.md`、`CLAUDE.md`、`.claude/commands/` | 直接替换或按条合并；`docs/deployment.md` 的 HTTPS 步骤多了设置 `TRUSTED_PROXY_HOPS=2` |

数据库：无迁移。API：契约不变；同步后 `npm run generate-client` 只会更新一行注释（预览接口的描述），不重新生成的话 CI 的漂移检查会红；`POST /api/v1/utils/test-email/` 在 SMTP 失败时返回 502（原为 201），重置邮件预览接口仅本地可用。

**清理开发库里历史的 e2e 账号**：改用 `app_e2e` 之前，e2e 每跑一次都会往开发库留一个随机测试账号。在项目的本地开发环境执行（先看数量，确认无误再删）：

```bash
# 只读：待清理的账号数量
docker compose exec -T db psql -U postgres -d app -Atc \
  "SELECT count(*) FROM \"user\" WHERE email ~ '^e2e-[0-9]+-[0-9]+@example\.com$'"

# 删除账号及其会话（单事务）。开发库没跑到迁移 0008 时刷新令牌不会级联删除，所以显式删
docker compose exec -T db psql -U postgres -d app -v ON_ERROR_STOP=1 <<'SQL'
BEGIN;
DELETE FROM refresh_token WHERE user_id IN (SELECT id FROM "user" WHERE email ~ '^e2e-[0-9]+-[0-9]+@example\.com$');
DELETE FROM user_role WHERE user_id IN (SELECT id FROM "user" WHERE email ~ '^e2e-[0-9]+-[0-9]+@example\.com$');
DELETE FROM "user" WHERE email ~ '^e2e-[0-9]+-[0-9]+@example\.com$';
COMMIT;
SQL
```

## 2026.11.26 批次（安全加固 / 骨架收口 / 测试加厚）

| 改进 | 主要文件 | 同步注意事项 |
|------|----------|--------------|
| 上传骨架剥离 | 模型 `asset.py`、迁移 `0007`、`compose.yml`、`backup_restore.py` | 客户若已自行实现文件上传，保留自身实现，不要整段套用剥离 diff；`0007` drop `file_asset` 前确认无业务依赖；备份脚本已改为纯 PostgreSQL 快照，附件打包/校验/恢复逻辑需在客户侧自行保留 |
| RefreshToken 外键级联 | 模型 `auth.py`、迁移 `0008` | 跑迁移前先确认无 `user_id` 指向已删除用户的孤儿刷新令牌，否则加外键约束会失败；删号时刷新令牌随用户级联清理，作为应用层吊销的双保险 |
| pre-commit 本地快检 | `.pre-commit-config.yaml` | 本地 `pre-commit install` 启用；钩子复用项目既有 ruff / biome 工具链，不引入新的独立二进制 |
| 安全加固 | 中间件、CORS、安全头 | 写操作 Origin 校验、CORS 允许方法/请求头收紧、后端安全头兜底；客户自定义前端域名/Origin 需加入 `BACKEND_CORS_ORIGINS` 白名单 |
| 测试加厚 | `backend/tests/`、`frontend/tests/` | 纯测试代码，cherry-pick 即可，无运行时行为变化；前端 RTL 依赖既有 jsdom 装配 helper |

数据库：迁移 `0007` 清理 `file_asset`、`0008` 为 refresh token 补外键级联（head `0008`）。API 契约不变，无需重新生成客户端。

## 2026.11.23 批次（指令层同步 / 合并门禁 / 供应链）

**仓库设置不随模板复制，每个客户仓库都要手动开一次：**

| 设置 | 位置 | 建议值 |
|------|------|--------|
| master 分支保护 | Settings → Branches → master | Require a pull request before merging（不要求批准）；Require status checks 勾选三个 CI job；Include administrators |
| Dependabot alerts、Dependabot security updates | Settings → Code security | 开启 |
| Code scanning（默认配置） | Settings → Code security | 语言选 Actions、JavaScript/TypeScript、Python |

| 改进 | 主要文件 | 同步注意事项 |
|------|----------|--------------|
| 指令文档 | `CLAUDE.md`、`AGENTS.md`、`docs/module-development.md`、`.claude/commands/new-feature.md` | 客户项目改写过这些文件时，把「模板约定」一节和验证步骤逐条并进去，不要整文件覆盖 |
| 依赖安全审计 job | `.github/workflows/deploy.yml` | 仅 PR 运行、不进 deploy 的 needs；有意不设为必需检查（原因见 CHANGELOG） |
| dependabot 全组限 major | `.github/dependabot.yml` | postgres 等大版本升级改为单独 PR，合并前规划备份与 `pg_upgrade` |
| CI 数据库镜像一致性校验 | `.github/workflows/deploy.yml` | 改 `compose.yml` 的数据库版本时，必须同步 `deploy.yml` 里两处 `image: postgres:*` |

本批无数据库迁移；API 契约不变。

## 2026.11.22 – 2026.11.23 批次（索引保留期 / 依赖 major / 运维韧性 / 自审+上游同步）

| 改进 | 主要文件 | 同步注意事项 |
|------|----------|--------------|
| 审计索引 + 保留期 | 迁移 `32f63b6790af`、`audit.py`、`config.py` | 跑迁移；`AUDIT_LOG_RETENTION_DAYS` 按合规要求配置（0=永久） |
| **react-table 8→9（破坏性）** | `columns.tsx`、`UsersPanel.tsx`、package.json | `tableFeatures({coreRowModelsFeature, coreRowModel: createCoreRowModel()})` 导出供 columns 泛型引用；`useTable({features,...})` 替代 `useReactTable`；无列隐藏需求用 `row.getAllCells()` |
| mailcatcher→mailpit | `compose.override.yml`、CI、README | 本地邮件 UI 端口 **1080→8025**（SMTP 1025 不变）；本地脚本/书签同步 |
| 前端错误监控（可选，自建 GlitchTip） | `main.tsx`、`ErrorComponent`、`lib/reportError.ts`、Dockerfile/compose | `VITE_SENTRY_DSN` 构建链路三点接线；Secrets 配 `SENTRY_DSN` 后生效；CSP `connect-src` 放行 `GLITCHTIP_ORIGIN`（envsubst 注入），不用 Sentry 云 |
| 备份告警闭环 | `scripts/install-backup-timer.sh`、`backup_restore.py` | 服务器执行安装脚本（dry-run 先预览）；restore 计数重试为静默增强 |
| email-null 防御、审计分批/tiebreaker/autoescape、Toaster 白屏兜底等自审修复 | 后端 `users/crud/audit`、前端 `main/ErrorComponent/toast` | 按文件 cherry-pick 即可；`DELETE /users/me` 审计时序变化不影响契约 |
| e2e 守卫 | `e2e/*.spec.ts` | skip 开关从 `E2E_SIGNUP_DISABLED` 改为读根 `.env` 的 `USERS_OPEN_REGISTRATION` |

自审修复中记录不做的项：审计双连接池占用（高并发项目调大 `DB_POOL_SIZE`/`DB_MAX_OVERFLOW`）；email 大小写变体唯一性（存量行为，需要时单独做函数索引迁移）。

## 2026.11.22 批次（运维与安全收尾）

| 改进 | 主要文件 | 同步注意事项 |
|------|----------|--------------|
| CSP 强制 + 哈希漂移守卫 | `frontend/nginx.conf`、`frontend/scripts/check-csp-hash.sh`、`.github/workflows/deploy.yml` | hash 基于构建产物字节；客户项目改过 index.html 主题脚本须重算（运行守卫脚本即得），CI 接入同款步骤 |
| 审计独立事务 | `backend/app/core/audit.py` | 直接整文件替换即可；调用方签名不变 |
| 连接池可配 + 优雅关闭 | `backend/app/core/db.py`、`config.py`、`main.py` | 已自定义池参数的项目按新配置项核对；lifespan 与已有启动逻辑合并时注意保留 dispose |
| 日志统一 | `backend/app/core/logging.py`、`main.py`、prestart 系列脚本 | 客户项目自有 basicConfig 可保留（幂等），建议统一到 configure_logging |
| 审计查看界面 | `backend/app/api/routes/audit.py`、`core/permissions.py`、`frontend/src/routes/_layout/admin/`、`AuditPanel`、`useAuditLogs`、`lib/toast.ts` | API 新增需 `npm run generate-client`；同步 `routeTree.gen.ts`；sonner 懒加载要求 toast 调用统一走 `lib/toast`（直接 import "sonner" 的调用会绕过队列） |

本批无数据库迁移；审计查看为新增 API。

## 2026.11.14 – 2026.11.21 批次（e2e 回归 / Refresh Cookie / P0-P2 维护）

详见 `CHANGELOG.md` 对应日期条目。同步要点：

- **Refresh Token HttpOnly Cookie（11.19，破坏性）**：后端 `login.py`、`core/sessions.py`、迁移与前端 `lib/session*`、`hooks/useAuth.ts` 必须同一批同步；只同步一侧会导致登录后无法刷新。
- **P1 安全语义（11.21）**：改邮箱/注销的密码复核是 API 契约变更，需 `npm run generate-client` 并同步前端表单；`UserDeleteMe` 经 DELETE body 传输。
- **P2 清债（11.21）**：播种对齐后，已有项目数据库中的旧"安慰剂"权限行可保留不动（不影响运行）；限流与分页边界为纯后端替换。
- e2e 扩到 14 用例且 webServer 需 `RATE_LIMIT_ENABLED=false`（全量套件同 IP 会触发 429），同步 `playwright.config.ts`。

## 2026.10.16 批次

| 改进 | 主要文件 | 同步注意事项 |
|------|----------|--------------|
| JWT 类型与重置链接一次性 | `backend/app/core/security.py`、`api/deps.py`、`utils.py`、`api/routes/login.py`、`models.py` | 三处签发/校验需一起同步；项目自建的其他 JWT 也应带上独立的 `typ` |
| 请求日志与 Request ID | `backend/app/main.py` | 依赖日志中原始路径的排查脚本改为匹配路由模板 |
| 管理员自我保护、Token 清理 | `backend/app/api/routes/users.py`、`core/sessions.py` | 项目若有其他删除用户的入口，同样调用 `delete_user_refresh_tokens` |
| 连接池、GlitchTip 采样 | `backend/app/core/db.py`、`main.py` | 需要全量追踪的项目调整 `SENTRY_TRACES_SAMPLE_RATE` |

本批无数据库迁移和 API 契约变更。升级后旧 Access Token 由前端自动刷新替换，旧重置密码链接需要重新申请。

## 2026.10.10 批次

| 改进 | 主要文件 | 同步注意事项 |
|------|----------|--------------|
| 会话事务/并发 | `backend/app/crud.py`、`api/routes/login.py`、`api/routes/users.py`、`models.py` | 密码更新统一撤销 Refresh Token；保留业务事务扩展 |
| 前端刷新 | `frontend/src/lib/session*.ts`、`hooks/useAuth.ts`、`main.tsx` | 配套同步，避免只有短 Token 而没有自动刷新；保留项目自己的错误反馈 |
| Access Token 默认值 | `backend/app/core/config.py` | 新签发 Token 默认 15 分钟；已签发 Token 保持原到期时间；已有环境配置可能覆盖默认值 |
| 数据库备份 | `scripts/backup_restore.py`、`scripts/test_backup_restore.py` | 纯 PostgreSQL 快照；接入其他文件存储需自行扩展 |
| CI/维护互斥 | `.github/workflows/deploy.yml`、`.gitignore` | 服务器需要 `flock`；备份与部署必须使用同一部署目录 |
| 开发规范 | `docs/module-development.md`、`.claude/commands/new-feature.md` | 保留客户额外规范 |

本批无新增数据库迁移和 API 契约变更。`models.py` 的角色名、权限编码唯一性声明与既有 `0002` 唯一索引对齐；历史上绕过 Alembic 建库的项目需要先检查重复值与索引，再生成适用的修复迁移。刷新采用锁机制，不改变表结构。支持 Web Locks 的浏览器可跨标签页协调；不支持时退回单标签页共享刷新。Token 仍存储在 localStorage，这批更新没有改成 Cookie 会话。

最低验证：后端 lint/独立库测试、前端 `npm run lint` / `npm run typecheck` / `npm test` / `npm run build`、`bash scripts/check-template.sh`、`python3 scripts/test_deploy.py`、`python3 scripts/test_backup_restore.py --integration`。恢复演练只使用临时 `app_test` 数据库。

## 最小模板功能收敛

当前版本移除了通用配置、文件、CSV 导入导出和后台任务接口，以及对应默认界面与客户端。已有客户项目若使用这些能力，应保留自身实现，不直接删除。遗留的文件表由迁移 `0007` 清理，模板不再挂载附件 volume；认证、可配置角色权限和内部审计继续保留。

角色权限复用既有 role/permission 关联表，无表结构变更。部署前置初始化会补充缺失的权限项和默认访客角色，不覆盖已配置的权限。未分配角色的普通账号使用访客策略，显式分配的多个角色取权限并集。
