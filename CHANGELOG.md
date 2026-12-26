# 模板更新记录

版本用于标记模板维护批次，不代表客户项目的业务版本。

## 2026.12.26 — 二轮自审（后端）：依赖瘦身与升级 / 镜像体积 / 500 响应的请求 ID / 死代码（#174）

- **去掉 `fastapi[standard]`**（`backend/pyproject.toml`、`backend/Dockerfile`、`compose.override.yml`、`uv.lock`）：这个 extra 带进 fastapi-cli、OpenTelemetry 导出器、requests、protobuf 等约 30 个应用用不到的包。改为显式声明 `uvicorn[standard]`，服务命令从 `fastapi run` 换成 `uvicorn`（生产 CMD 与本地 `--reload` 都是）。锁文件里的包从 92 个减到 66 个；`httpx` 从运行时依赖移除，Starlette `TestClient` 实际依赖的 `httpx2` 进 dev 组。
- **并入当日 Dependabot 的依赖升级**（#165–#169）：fastapi 0.165.0 → 0.168.5、python-multipart 0.0.37、psycopg 3.3.11、sentry-sdk 2.77 → 3.1.0、ty 0.0.107 → 1.5.0。ty 1.x 对动态属性更严格，测试里两处写法随之调整。
- **镜像不再存两份依赖**（`backend/Dockerfile`）：删掉末尾的 `chown -R /app`——它会把之前各层的文件全部复制进新层。业务代码用 `COPY --chown` 直接落到运行账号名下，venv 保持 root 所有（运行账号无法改写已安装的代码）。
- **500 响应带请求 ID 与安全头**（`backend/app/main.py`、`core/middleware.py`）：此前未捕获异常的 500 没有 `X-Request-ID` 和安全头，对应日志里的 `request_id` 也是空的；CORS 预检和 Origin 拒绝同样不进结构化访问日志。请求日志中间件改到最外层，异常路径补记一条 500 访问日志，处理器给 500 响应补同一份请求 ID 与安全头。
- **死代码清理**（`models/`、`api/routes/`）：`UserImportResult`、`RolesPublic`、`PermissionPublic` 全仓无引用；`Token.refresh_token` 恒为空却还在 API 契约里（移除后重新生成客户端）；`routes/login.py` 是只剩一个调用方的垫片，`api/main.py` 直接引用 `auth` 子包。
- **弱密码提示中文化**（`core/passwords.py`）：「Value error, Password is too common…」会原样出现在界面提示里，改为「密码过于常见，请换一个更难猜的密码」。用 `PydanticCustomError` 而不是 `ValueError`，后者会被 Pydantic 加上英文前缀。
- **测试库冲突给出可操作的报错**（`tests/conftest.py`、`scripts/init_project.py`、`CLAUDE.md`）：同一台机器上多个模板项目默认都用叫 `app_test` 的测试库，表会互相冲突——本机实测 `app_test` 里另一个项目的十几张表外键引用了同名的 `user` 表，删表重建失败，174 个用例全部在准备阶段各报一条数据库错误。现在直接说明原因和做法；`init-project` 新开的项目在 `.env` 里写入项目专属的 `POSTGRES_DB_TEST`。

数据库/API：`Token` 响应去掉恒为空的 `refresh_token` 字段（登录与刷新接口），同步后运行 `npm run generate-client`。兼容性：服务命令由 `fastapi run` 变为 `uvicorn`（`WORKERS` 仍然生效）；依赖集合变小，项目若隐式依赖 `fastapi[standard]` 带入的包（如 `httpx`、`requests`），同步后要在 `pyproject.toml` 里显式声明。

## 2026.12.26 — 二轮自审（前端）：请求超时 / 测试类型检查进 CI / 错误文案 / UI 契约对齐（#173）

- **请求超时**（`frontend/src/lib/session.ts`）：生成的客户端、会话刷新拦截器与重放请求共用同一个 axios 实例，超时 15 秒。axios 默认永不超时，连接被黑洞时查询一直 pending、按钮一直转圈，重试与错误提示都不会触发。两条错误文案管线都对超时给出「请求超时，请稍后重试」。
- **测试与 e2e 的类型检查进 CI**（`tsconfig*.json`、`package.json`、`deploy.yml`）：`npm run build` 用的 `tsconfig.build.json` 排除了 `tests/`，而包含 tests 与 e2e 的 `tsconfig.json` 此前没有任何脚本在用。新增 `npm run typecheck` 并加入前端 job；全量 `tsc` 当时就有 7 个类型错误（axios 测试桩缺字段、`ErrorComponentProps` 缺 `reset`、`.at()` 需要 ES2022 库），全部修掉，`target` / `lib` 升到 ES2022。
- **错误文案**（`src/utils.ts`、`src/lib/apiError.ts`）：422 的首条校验文案若未翻译、也不是后端给的中文，不再把 Pydantic 的英文技术描述原样透出，收敛为通用提示；补齐 12 条后端英文报错的翻译。此前「注册时邮箱已存在」「管理员停用自己」「角色名已存在」等场景会直接显示英文。
- **查询重试**（`src/lib/queryClient.ts`）：`retry: 1` 原来对任何错误都重试一次。现在 4xx（429 除外）与被取消的请求不重试——它们是确定性失败，重试只会让用户多等一轮、多发一次注定失败的请求。
- **缓存失效范围**（`Admin/DeleteUser.tsx`、`hooks/useRoles.ts`）：删除用户只失效账号列表与角色使用数，不再连带重取当前用户、访问权限、审计日志；删除角色不再对同一 key 失效两次。
- **UI 契约对齐**（`routes/`、`components/`、`index.css`）：模板自带的页面此前并不遵守 `scaffold-ui-contract`。工作台、审计日志、角色权限、账号设置、无权限页改用 `PageContainer` + `PageHeader`，页面的内边距统一由 `PageContainer` 负责（布局不再重复加一层）；业务组件里 5 处硬编码调色板色值改为语义令牌（状态点 `bg-success`、头像 `bg-primary/10`、认证页品牌面板新增 `brand-panel` 令牌）；审计日志空态改用 `EmptyState`。README 截图按新界面重新截取。
- **依赖**：移除从未使用的 `@testing-library/user-event`；`@types/node` 从 26 对齐到 Node 24（与 `engines`、CI、Docker 一致）。
- **文档**：`CLAUDE.md`、`README`、`docs/module-development.md`、`/new-feature`、UI 契约 SKILL 的验证命令补 `npm run typecheck`。

数据库/API：无变更。兼容性：接口超过 15 秒现在会以超时失败（此前会一直等待），确有长耗时接口的项目在该请求上单独覆盖 `timeout`；`_layout` 不再提供页面内边距，已有项目里自建的 `/_layout/` 页面需要包一层 `PageContainer`，否则内容会贴边。

## 2026.12.26 — 二轮自审（部署与脚本）：镜像名按项目派生 / 备份保留清理 / 部署校验补缺（#163）

对脚手架做了第二轮只读审计（基线 `master@359426a`），修掉其中能明确判定的部署链路问题；前端、后端部分见同日另外两条。

- **镜像名按 Compose 项目名派生**（`deploy.yml`、`compose.yml`、`scripts/init_project.py`、`.env.example`）：此前镜像仓库名写死为 `lili-full-stack-*`，部署尾步按这个前缀清理旧 tag——用模板开出的第二个项目一部署，就会删掉第一个项目的全部回滚镜像。现在生产镜像名为 `<COMPOSE_PROJECT_NAME>-backend|frontend:<commit sha>`，清理只动本项目前缀；`init-project` 新开的项目本地镜像名也按项目标识派生，同机开发多个项目不互相覆盖同名 tag。
- **备份保留策略**（`scripts/backup_restore.py`、`scripts/install-backup-timer.sh`）：`docs/deployment.md` 一直写着「超期由清理任务删除」，但没有任何清理实现，每日快照永不删除。新增 `prune` 动作：只删「manifest 完整、已过保留期、校验和仍然对得上」的快照；半成品和损坏的目录保留并打印，由人工确认；一份未过期的快照都没有时拒绝清理（备份链路坏了很久时，过期快照总比没有强）。定时备份的 runner 在每次备份成功后自动执行，保留天数由 `--keep-days`（默认 7）控制，支持 `--dry-run` 预览。
- **CI 校验补缺**（`deploy.yml`）：新增 Node 大版本一致性校验（CI `node-version` / `frontend/Dockerfile` / `engines` 三处），此前 Dependabot 的 Node 大版本 PR 只改 Dockerfile 也会绿着通过；四处 `uv sync` 改为 `--locked`，锁文件过期时在第一个 job 就明确报错，而不是留给别的 job 的 `docker build`。
- **部署环境变量校验补全**（`scripts/generate-deploy-env.sh`）：`WORKERS`、`SMTP_PORT` 加入非负整数校验。此前坏值会写进生产 `.env`，容器启动即进入崩溃循环。
- **nginx 显式请求体上限**（`frontend/nginx.conf`）：`client_max_body_size 10m`。默认的 1 MB 超限时 nginx 返回 HTML 的 413 页，前端只能看到一个含混的失败。
- **容器与备份 unit 最小加固**（`compose.yml`、`scripts/install-backup-timer.sh`）：三个服务加 `no-new-privileges`（官方 postgres / nginx 镜像兼容，已实际起栈验证）；备份 unit 加 `After=docker.service`（开机补跑等 docker 就绪）、`NoNewPrivileges`、`PrivateTmp`。
- **依赖升级策略**（`.github/dependabot.yml`）：忽略 `node` 的大版本更新——它与 CI、`engines` 三处绑定，单独的 PR 必然漂移；Node 25 是一年期非 LTS，下一次直接评估 LTS。
- **模板自检**（`scripts/check-template.sh`、`backend/.dockerignore`）：补扫已提交内容里的合并冲突标记（原有 `git diff --check` 在 CI 的全新 checkout 上恒为空）；删除 `backend/.dockerignore`——构建上下文是仓库根，这个文件从不被读取。
- **文档**：`docs/readme-template.md` 示例里的真实服务器地址换成文档专用地址（公开仓库）；`README` 两处与现状不符的描述（示例代码是否需要清理、权限白名单的实际范围）；`docs/deployment.md` 的备份保留、镜像命名与 staging 说明；`docs/module-development.md` 补上传类的请求体上限约定；UI 契约 SKILL 重复的小节编号。

数据库/API：无变更。兼容性：生产镜像名从 `lili-full-stack-*` 变为 `<COMPOSE_PROJECT_NAME>-*`，旧命名的镜像不会被自动清理，已有项目首次部署后手动清理一次（见 `docs/template-upgrades.md`）；已安装的备份 timer 需要重新执行一次 `install-backup-timer.sh` 才会带上保留清理；Secrets 里 `WORKERS` / `SMTP_PORT` 若填了非数字，现在会在生成 `.env` 时失败（此前是带病上线）。

## 2026.12.07 — 依赖审计修复：override cross-spawn 到 7.1.2（#157）

- **前端依赖审计恢复通过**：`cross-spawn` 新披露 3 条告警（1 条 critical + 2 条 high，仅影响 Windows 下启动批处理文件）。前端唯一的 `cross-spawn@7.0.6` 来自开发期依赖 `@hey-api/openapi-ts` → `@hey-api/shared`（精确依赖，上游暂未更新），CI 的「依赖安全审计」job 因此对所有 PR 报红。在 `frontend/package.json` 的 `overrides` 加 `cross-spawn@^7.1.2`（与 `js-yaml` override 同一手法），锁文件只变 `node_modules/cross-spawn` 一条。

数据库/API：无变更。兼容性：仅开发期依赖链的传递依赖升级，不影响运行时与构建产物。已有项目同步时在 `overrides` 加同一行并重新生成锁文件；上游改用修复版本后可移除。

## 2026.12.07 — 自审修复：限流真实客户端 IP / 邮件失败显式化 / e2e 独立库 / 首屏瘦身（#155）

对脚手架做了一轮完整自审（后端、前端、脚本、CI、文档），修掉其中能明确判定的问题；需要设计取舍的项留作提议，不在本批改动。同步到已有项目的逐项注意事项见 `docs/template-upgrades.md`。

- **登录限流取真实客户端 IP**（`core/limiter.py`、`core/config.py`）：此前固定取 `X-Forwarded-For` 末跳——`http://IP:端口` 直连部署是对的，但宿主上多一层 Caddy 等 HTTPS 反向代理时，全站访客共用一个限流桶（任何人连错密码，其他人首次登录也被 429）。新增 `TRUSTED_PROXY_HOPS`（默认 `1`，行为与原来一致），按可信代理层数取倒数第 N 跳；跳数不足退回直连地址，不信任请求方自报的值。走 HTTPS 方案的项目必须在 Secrets 设为 `2`，`docs/deployment.md` 写明了原因和验证方法。
- **邮件发送失败不再静默**（`utils.py`、`routes/utils.py`、`routes/users.py`、`routes/auth/password.py`）：`emails` 库默认 `fail_silently`，SMTP 连不上或认证失败时只留一条 INFO 日志、接口照常报成功——「测试邮件」假成功，找回密码提示已发送但用户永远收不到。`send_email` 现在失败即抛 `EmailDeliveryError`，由调用方决定：测试邮件如实返回 502；找回密码保持统一响应（报错会泄露邮箱是否已注册）并记错误日志；管理员建号在欢迎邮件失败时仍然成功。
- **重置邮件预览接口仅本地挂载**（`routes/auth/__init__.py`）：`POST /api/v1/login/password-recovery-html-content/{email}` 返回的链接带有效重置令牌，等于给超管一个替他人签发重置链接的入口。改为只在 `ENVIRONMENT=local` 注册，生产不挂载、不进 OpenAPI。
- **后端测试基础设施**（`tests/conftest.py`）：每个测试会话先删表再建表（`create_all` 不会修改已存在的表，本机 `app_test` 的表结构漂移曾让级联用例假红）；测试期换用低成本 Argon2 参数，本机全量从约 4.5 分钟降到 10 秒内。152 → 167 passed，覆盖率 98%。
- **部署冒烟认证流程修复**（`scripts/smoke_test.py`、`scripts/test_delivery.py`）：刷新令牌改走 HttpOnly Cookie 后，冒烟的刷新步骤还在读响应体里已不存在的 `refresh_token`，而且标准 CookieJar 会拒收本机 http 下的 Secure Cookie——配了 `SMOKE_*` 账号，认证冒烟必然失败。改为带回服务端下发的 `Set-Cookie`，补了带状态假服务的回归测试（原有用例借 TestClient 的隐式 Cookie 通过，没测到脚本本身）。
- **e2e 改用一次性数据库 `app_e2e`**（`backend/scripts/e2e-start.sh`、`frontend/playwright.config.ts`）：此前 e2e 后端直连开发库 `app`，注册的随机测试账号不断堆积。现在每次删库重建并跑完整迁移链；库名强制 `*_e2e`（脚本与 Python 两层校验），有残留连接也能重建。已有项目开发库里的历史账号按 `docs/template-upgrades.md` 的说明清理。
- **在线备份**（`scripts/backup_restore.py`）：备份不再停 frontend/backend（`pg_dump` 基于多版本快照，应用并发读写不影响转储一致性），迁移进行中拒绝备份；恢复仍需停应用。
- **CI 构建生产镜像**（`.github/workflows/deploy.yml`）：前端 job 用 `.env.example` 的占位值把两个镜像完整构建一遍（不推送），Dockerfile、`.dockerignore` 和 Compose 构建配置的回归在合并前暴露，而不是到服务器部署才失败。
- **PR 的 CI 并发取消**（`.github/workflows/deploy.yml`）：同一 PR 推送新提交时取消还在运行的旧检查——原来按分支排队，被取代的旧提交也会完整跑完，最新提交要等它们结束才出结果。`master` 与手动触发保持排队、不打断，部署任务的生产并发锁不变。
- **第三方 Action 固定到 commit SHA**（`.github/workflows/deploy.yml`）：`appleboy/ssh-action`（持有生产 SSH 私钥）和 `astral-sh/setup-uv` 从版本标签改为 commit，行尾注释保留版本号，Dependabot 按 patch/minor 更新；GitHub 官方的 `actions/*` 仍用大版本标签。
- **部署配置透传**（`scripts/generate-deploy-env.sh`、`.env.example`、`deploy.yml`）：新增 `TRUSTED_PROXY_HOPS`；`AUDIT_LOG_RETENTION_DAYS` 从写死的 `0` 改为读 Secret（默认仍为 `0`）。两者都校验非负整数，配错的值不会落到生产。
- **前端认证页拆出路由文件**（`routes/{login,signup,recover-password,reset-password}.tsx` → `components/Auth/`）：TanStack Router 的自动代码分割只拆 `component`，路由文件里模块级的 zod schema 会随 `head` / `validateSearch` 一起进首屏。拆分后入口 chunk 137 kB → 55 kB（gzip 43 → 20 kB），首屏不再加载 zod。
- **前端错误提示**（`lib/queryClient.ts`、`lib/apiError.ts`）：mutation 自带 `onError` 时不再同时弹全局 toast（原来同一个错误弹两次）；429 补中文文案。前端 63 → 67 passed。
- **小修**：`custom_generate_unique_id` 对无 tag 路由兜底（原来在注册阶段 `IndexError`）；JSON 日志的 `extra` 含不可序列化对象时降级成字符串，不再丢整条日志；nginx `server_tokens off`；`.gitignore` 补 `scripts/run-backup.sh`。
- **文档漂移修正**：`/migration`、`/new-feature` 的模型路径；`/generate-client` 去掉不存在的 biome 格式化步骤；`README` 的斜杠命令数与 `docs/` 清单；`docs/deployment.md` 的备份说明（已不停机）、`/docs` 生产恒关、两个新 Secret 的说明；`CLAUDE.md` 补 e2e 独立库说明。

数据库：无迁移。API：请求/响应契约不变；同步后 `npm run generate-client` 只会更新一行注释（预览接口的描述），不重新生成的话 CI 的漂移检查会红。兼容性：行为变化三处——`POST /api/v1/utils/test-email/` 在 SMTP 失败时由 201「已发送」变为 502；重置邮件预览接口仅 `ENVIRONMENT=local` 可用；宿主上有反向代理的 HTTPS 部署要把 `TRUSTED_PROXY_HOPS` 设为 `2`，不设则限流仍像以前一样共用一桶。PR 上被新提交取代的旧 CI 运行会显示为 cancelled，以最新提交的结果为准。

## 2026.11.27 — 规范文档去重、租户隔离清单与 e2e 随机数加固（#142、#144、#146）

- **规范文档去重收敛**（#142）：确立规则单一真相源——`AI_RULES.md` 为编码/安全/权限/联动/部署规则唯一定义处；`CLAUDE.md` 保留项目结构、命令与流程；`docs/module-development.md` 为模块交付清单；`AGENTS.md` 收敛为入口导航 + 规则速查 + 指针，删除旧云端环境残留段。规则细节只在一处维护，其余文档以指针引用。
- **组织/租户隔离清单**（#144）：新增 `docs/tenant-isolation.md`（决策与实施清单：按需判断、设计决策、后端/前端实施、测试验收、禁止事项），`PROJECT_CONTEXT.md`、`README.md` 补指针；修正一处引用漂移——`FileAsset` 骨架早前已剥离，个人数据一条只保留现存的 `Job.owner_user_id`。
- **e2e 随机数加固**（#146）：测试账号随机段由 `Math.random()` 改为 `node:crypto` 的 `randomInt(10_000, 100_000)`，消除 CodeQL `insecure-randomness` 告警；复核后端覆盖率门槛（omit 启动/种子脚本 + `fail_under=90`）已在 CI 生效，本地 153 passed、omit 口径 98%，门槛维持不变。

数据库/API：无变更。兼容性：纯文档与 e2e 测试辅助改动，无模型、契约与配置默认值改动。

## 2026.11.26 — 依赖收口：后端 uv / 前端 npm patch-minor（#138、#139）

- **后端 uv 升级**（#138、#139）：fastapi 0.162.2→0.165.0、sentry-sdk 2.74.0→2.77.0、psycopg 3.3.8→3.3.9、pwdlib 0.3.1→0.4.2、python-multipart 0.0.33→0.0.34、email-validator 2.3.0→2.4.0。pwdlib 仍走稳定公开 API，旧 argon2 哈希兼容。
- **前端 npm 升级**（#138）：@sentry/react 11.18.0、vite 8.4.0、lucide-react 1.81.0、@types/react 19.3.3、@types/node 26.6.11；TypeScript 维持 `~5.9.0`，不跨 7.0 大版本。
- **关闭镜像大版本 PR**：Node 24→26 与前端 `engines >=24 <25` 硬冲突；Python 3.14→3.15 属运行时跨次版本迁移，均留待专门版本窗口统一规划。
- 仅清单与锁文件，无业务代码、模型、路由与配置默认值改动；后端 153 passed、前端 63 passed，CI 与线上核对通过。

## 2026.11.26 — 安全加固、测试加厚与模板骨架收口（#116–#134）

- **后端安全加固**（#122）：写操作 Origin 校验中间件防 CSRF 跨站提交；CORS 收紧允许的方法与请求头；后端补安全头兜底，与 nginx 下发形成纵深。
- **会话外键级联**（#128）：`RefreshToken.user_id` 补外键 `ON DELETE CASCADE`，删除用户时连带吊销其全部刷新令牌，避免孤儿凭证。
- **剥离未接线上传骨架**（#126）：移除 FileAsset 模型/导出、上传目录与 body 大小配置，迁移 `0007` drop `file_asset` 表，compose 去掉附件卷与挂载；备份链路从「DB+附件联合快照」重构为纯 PostgreSQL 快照（校验/恢复同步精简）。
- **工程化收口**（#130）：新增 pre-commit 本地快检钩子（后端 ruff、前端 biome）；复核安全头后端/nginx 重复下发属刻意纵深、基础镜像维持 tag 策略（与 dependabot 月度升级不冲突）。
- **后端测试加厚**（#124、#132）：补权限判定、密码重置 token 纯函数；再补鉴权依赖、邮件 TLS/SSL/禁用分支、审计落库失败兜底、工具路由分支。153 passed，总覆盖率 97%，`deps`/`audit`/`routes/utils` 达 100%。
- **前端 RTL 加厚**（#120、#134）：首批表单组件单测；再补 patterns（EmptyState/PageContainer/PageHeader/StatCard/TableSkeleton）、通用组件（Footer/LoadingScreen/ErrorComponent 错误边界）、`useIsMobile` 响应式钩子与主题触发器渲染。63 passed，biome 与 build 全绿。
- **此前批次补记**（#116、#118）：全局 API 错误码中文映射、`init-project` 开新坑脚本；底座加固批次覆盖可观测性（GlitchTip/JSON 日志/500 兜底）、测试覆盖门槛、前端依赖与 sourcemap、后端模型/路由领域拆分、交付运维（镜像/备份/checklist/CSP 模板）。

数据库：迁移 `0007` 清理 `file_asset` 表、`0008` 为 refresh token 补外键级联，`0008` 为 head。API：请求/响应契约不变，无需重新生成客户端。兼容性：无破坏性变更；上传能力如需恢复，按带 MIME 白名单、大小校验与 owner 隔离的样板另行加回。

## 2026.11.23 — 指令层同步、合并门禁与供应链可见性（#104）

- **指令文档同步到代码**：`CLAUDE.md` 的邮件测试端口更正为 Mailpit 的 8025、项目结构补 `frontend/src/lib/`、后端测试补"宿主机运行需 `POSTGRES_SERVER=localhost`"；`CLAUDE.md`、`AGENTS.md`、`docs/module-development.md`、`/new-feature` 四处验证步骤补上 CSP 哈希校验与 e2e（含运行方式，以及"compose 的 backend/frontend 在运行时先停，否则复用的服务带登录限流会触发 429"）。`module-development.md` 新增「模板约定」五条：敏感操作写审计、公开或高频端点必须限流、前端通知走 `@/lib/toast`、改凭据与不可逆操作要密码复核、同前缀页面用目录式路由。
- **master 分支保护**（仓库设置）：必须经 PR 合并（不要求批准）、三个 CI job 为必需检查、对管理员同样生效。直接 push 到 master 会被拒绝。
- **依赖安全审计 job**：仅在 PR 上运行 `npm audit --package-lock-only --audit-level=high` 与 `pip-audit`。有意不进部署的依赖链、也不作为必需检查——审计服务故障或尚无修复版本的告警不应锁死部署；红了先升级依赖再合并。默认分支上新披露的 CVE 由 Dependabot alerts 通知。
- **Dependabot alerts、security updates、Code scanning 默认配置**（仓库设置）：已启用。
- **dependabot 分组**：docker、docker-compose、github-actions 三组限定 patch/minor（此前只有 uv、npm 限），postgres 等大版本升级改为单独 PR。
- **CI 新增校验**：`deploy.yml` 里的 service 数据库镜像必须与 `compose.yml` 一致，否则 CI 测的不是生产要跑的版本。

数据库/API：无变更。兼容性：**仓库设置不随模板复制**，客户仓库需按 `docs/template-upgrades.md` 手动开启；本仓库的变更从"可直接 push"变为"必须走 PR"。

## 2026.11.23 — 自审轮修复与上游同步：react-table 9 / Mailpit（#92–#94）

- 对 11 轮自研代码做三路无上下文审查（后端/前端/基建子代理 + 移动端暗色 DOM 度量），修复 26 项测试覆盖不到的缺陷。要点：**SENTRY_DSN 从未接入部署通道**（deploy.yml env 块缺失 + 生成脚本无条件清空，"自动复用"实为死配置）；强制 CSP `connect-src` 缺 Sentry ingest 域；懒 Toaster chunk 失败会卸载整棵 React 树白屏（补 .catch 降级 + ErrorBoundary + `vite:preloadError` 整页重载）；`PATCH {"email": null}` 撞 NOT NULL 500（me/admin 两路径）；审计保留期首次大删除改分批（20×5000）；审计/用户排序补 id tiebreaker；icontains 补 autoescape；注销审计移到删除 commit 后；signup 补审计；login.failed email 截断；注销对话框密码不清空；settings 加载失败永久骨架改错误态+重试；e2e 死开关 `E2E_SIGNUP_DISABLED` 换真实 `USERS_OPEN_REGISTRATION`；check-csp-hash 升级全量双向比对；backup-timer ExecStart 改生成 runner 脚本（空格路径安全）。
- **react-table 8→9**（上游 #2509 配方）：`tableFeatures({coreRowModelsFeature, coreRowModel: createCoreRowModel()})` + `useTable({features,...})`，`ColumnDef<Features, TData>` 泛形变化；`getVisibleCells` 挪进 column-visibility feature，不用列隐藏直接 `getAllCells()`。
- **mailcatcher→mailpit**（前者已停更）：本地邮件查看端口 **1080→8025**（SMTP 1025 不变），compose.override 与 CI 同步。
- 部署清理回退全局 `docker image prune`（服务器 compose 版本无项目级子命令，#93 部署尾步挂、#94 修复；本体部署与冒烟未受影响）。
- 上游 169 commits 评审，其余不抄项已记录（Sonner 主题修复与我们方案收敛、竞态修法弱于本仓、DATABASE_URL 大重构等设计分歧）。

数据库：无表结构变更。API：契约不变（email null 语义从 500 变为忽略）。兼容性：**前端依赖 major**（react-table 9 需按 template-upgrades 配方同步 columns/表格组件）；本地邮件端口变化。

## 2026.11.22 — 运维韧性：备份告警闭环 / 前端 Sentry / devledger 激活（#90/#91）

- `scripts/install-backup-timer.sh`：服务器一键安装 systemd timer（每日错峰 ≤30 分钟、`Persistent` 关机补跑），healthchecks 双向 ping（成功/失败 + timer 静默失效由对方超时告警兜底）；`--dry-run` 无 root 预览；deployment.md 以此替换手工 cron 示例。
- 备份恢复测试竞态根治：restore 空库计数改容器内 30 秒重试（此前 CI 偶发 psql 撞启动窗口需 rerun）。
- 前端 Sentry（可选）：`@sentry/react` 异步 init 不进首屏；`VITE_SENTRY_DSN` 经 compose build arg → Dockerfile ARG 注入，生产复用 `SENTRY_DSN`；ErrorComponent 懒上报。**启用需在 Secrets 配置 SENTRY_DSN**。
- devledger 激活本仓库：Project #25 建项，CLAUDE.md/issue 模板占位符替换，AI 会话记账闭环。
- 截图刷新工具：`CAPTURE_SCREENSHOTS=1 npx playwright test capture-screenshots`（CI 默认 skip），四张基线图刷新 + 新增审计页。

数据库/API：无变更。兼容性：无破坏性；Secrets 增加 `SENTRY_DSN`（可选）。

## 2026.11.22 — 前端依赖 major 批次与 e2e 竞态修复（#86）

- @types/node 25→26、@hookform/resolvers 5→7（zod 4.6 兼容）。
- **TypeScript 7 评估后回退 5.9**：`@hey-api/openapi-ts` 在 TS7 崩溃（`ts.SyntaxKind.AnyKeyword` 已移除）阻塞客户端生成链——本地 build 全绿、CI 漂移检查暴露。tsconfig 保留清理（移除已废弃 `baseUrl`、显式 `types:["node"]`）为 TS7 铺路。
- react-table 9 当时暂缓（后于 11.23 批次完成）；fastapi pyproject floor 提升（#73，lock 早已在位）。
- access.spec 冷启动竞态修复：注册跳转后表单重挂载吞掉 fill 值（单跑能过、全量必挂），fill+校验整体重试。

兼容性：无 API 变更。

## 2026.11.22 — 审计表时间索引与保留期（#85）

- 迁移 `32f63b6790af`：`ix_audit_log_created_at`（审计查看按时间倒序分页的排序键，表增长后不再全表排序）。
- `AUDIT_LOG_RETENTION_DAYS`（默认 0=永久）：配置后超管查看审计时读路径顺带清理过期行（分批删除，不占写路径、无需调度器）；env 键同步 `.env.example` 与 `generate-deploy-env.sh`。

数据库：**新增迁移**（索引 only，upgrade/downgrade 对称）。API：不变。

## 2026.11.22 — 审计日志查看界面与前端打磨（#82/#83）

- 新增超管专用审计查看：`GET /api/v1/audit-logs`（分页 + 动作模糊/操作者/资源类型过滤，时间倒序，附操作者邮箱——账号删除后显示"已删除用户"）；前端 `/admin/audit` 页面（防抖过滤、分页、加载/错误态），注册进 PAGES（`audit.view`，admin_only）后侧边栏自动可见。内部审计从"只写不读"补齐为可运营。
- sonner 懒加载：Toaster 由 main.tsx lazy 挂载，41KB 运行时移出首屏 modulepreload；`lib/toast` 队列兜底保证挂载前的 toast 不丢（含单测），`useCustomToast`/queryClient 全部改走队列。
- AddUser/EditUser 密码框统一换 `PasswordInput`（明文切换）；settings 加载骨架屏；roles 页 `key` hack 改 useEffect 同步。
- 路由结构：`routes/_layout/admin/` 改目录式布局（index + audit 平级），修复点号命名下 `/admin/audit` 被嵌为 `/admin` 子路由而无处渲染的问题。

数据库：无表结构变更。API：**新增** `GET /api/v1/audit-logs`（超管），需重新生成客户端。兼容性：无破坏性变更。

## 2026.11.22 — 运维与安全收尾

- CSP 从 Report-Only 转强制：唯一放行的内联脚本是 index.html 主题防闪白脚本，以构建产物字节计算 sha256 写入 nginx；新增 `frontend/scripts/check-csp-hash.sh` 并接入 CI，改主题脚本未同步 hash 时构建拦截。
- 审计写入改独立事务：`record_audit` 用调用方 Session 的同一 bind 新开连接提交，审计失败不再回滚业务写入（也修复了失败路径误 rollback 调用方事务的隐患）。
- 数据库连接池参数可配（`DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_RECYCLE`，默认 5/10/1800）；FastAPI lifespan 关停时 `engine.dispose()` 归还连接。
- 日志统一入口 `configure_logging()`（时间戳/级别/logger 名格式），移除 5 处散落的 `logging.basicConfig`；独立脚本（prestart 系列）调用同一入口。

数据库：无表结构变更，无需迁移。API：请求/响应契约不变，无需重新生成客户端。兼容性：自定义过连接池的项目按新配置项核对；审计行为变化仅在异常路径。

## 2026.11.21 — 模板三批维护：初始化修复 / P1 安全语义 / P2 清债

- 初始化修复（#74/#75）：`init_project.py` 补 `subprocess` import；未装 devledger 的机器上 `pm_script=None` 直接 isfile 会 TypeError，均已修复；`main()` 增加真实入口冒烟回归堵住 CI 只测 `initialize()` 的盲区。
- P1 安全语义（#76/#77）：
  - refresh cookie 的 `Path` 放宽到 `/login` 前缀（原来限定 `/login/refresh` 时 logout 收不到 cookie）；logout 按哈希吊销服务端 refresh token 并写 `session.logout` 审计；
  - 改绑邮箱（`UserUpdateMe.current_password`）与自助注销（`UserDeleteMe` body）强制密码复核，补 `user.self_updated` / `user.self_deleted` 审计（注销审计先于删行落库）；
  - 非 local 环境不挂载 `/docs` `/redoc` `/openapi.json`；nginx 增加 CSP（先 Report-Only）；
  - e2e 从 6 用例扩到 14（新增 admin-users / roles / 密码找回 / settings 四主线）；playwright 后端 webServer 关限流防全量套件触发 429。
- P2 清债（#78/#79）：`/login/refresh`（30/min）与 `/users/signup`（5/min）补限流；`read_roles` 聚合查询消 N+1；播种对齐 PAGES 注册表（移除 `users.read` 等"安慰剂"权限与装饰性 admin 角色）；`read_users` 分页边界（skip≥0、1≤limit≤200）；CI 加固（GITHUB_TOKEN 最小权限、job 超时、Chromium 缓存、e2e 失败 artifact、服务器镜像按 sha 清理旧 tag）；README/deployment.md 文档漂移 6 处修正；删除零引用死代码（前端 6 文件约 640 行 + `AuditLogPublic` 死 schema）；`logoutAll` 兜底、错误页翻译文案。

数据库：无表结构变更。API：**有契约变更**——`UserUpdateMe` 新增可选 `current_password`、`DELETE /users/me` 新增必填 body、`GET /users` 分页参数加边界校验，需重新生成客户端并同步前端调用。兼容性：旧前端调用改邮箱/注销接口会收到 400/422；生产环境 `/docs` 不再可访问。

## 2026.11.19 — Refresh Token 改 HttpOnly Cookie（#68）

- refresh token 只经 HttpOnly Cookie 下发（`Path` 限定刷新端点、`SameSite=Lax`），响应体不再携带；access token 保留 15 分钟短命走 Authorization header，前端拦截器防回放机制零改动。
- 新增 `/login/logout` 清 cookie、`/login/logout-all` 吊销全部会话；XSS 无法窃取长命凭据。

数据库：`refresh_token` 表增加哈希列与吊销时间（随迁移交付）。API：登录响应体不再返回 `refresh_token` 字段。兼容性：**破坏性变更**，前端必须同步升级（配套的会话刷新拦截器一并发布）。

## 2026.11.14 — Playwright e2e 回归（#67）

- 恢复 Playwright e2e：登录/注册/权限重定向/登出 6 用例，webServer 起 uvicorn+vite 全真栈；CI e2e job 纳入部署门槛。浏览器把 localhost 解析为 ::1，e2e 全链路统一 127.0.0.1。

数据库/API：无变更。

## 2026.11.11 — README 项目化标准与 devledger 路径修复

- 修复 `init_project.py` 检测 devledger 只认 `~/devledger` 旧路径的问题：改为 `~/.agents/skills/devledger`（标准安装路径）优先、旧路径兜底，安装提示同步更新；此前走标准安装的机器上自动接入静默失效。
- `CLAUDE.md` 中三处 `~/devledger` 引用统一为 `~/.agents/skills/devledger`。
- 新增 `docs/readme-template.md`：项目 README 骨架（一句定位 / 📌 项目信息表必填：对接人可多行 / 截图 / 双路径本地开发 / 阶段叙事版本史），「开启新项目」第三步引用。
- 新增 Claude 命令 `/init-project`：AI 一轮提问收集项目名/对接人/端口等 → 一次成参执行初始化 → 自动完成 PROJECT_CONTEXT 填写、README 项目化、AGENTS.md 对接人行与冒烟验证，用户主动输入降到「回答一轮问题」。
- `check-template.sh` 新增 README 项目化检查：新项目 README 仍是模板原文（含「本仓库是模板仓库」标记）则交付检查失败，模板本体按 remote 豁免。
- README 补强：项目信息表（维护/定位/基座/项目管理 devledger/许可）、开箱基线小节、界面截图、冒烟检查、与 CI 同口径的测试命令、交付三件套；修复重复段落。

兼容性：已有项目无需动作；若本机 devledger 装在 `~/devledger` 继续可用，建议逐步迁移到标准路径。

## 2026.10.16 — 认证加固

- JWT 增加 `typ` 类型声明：密码重置链接不能当 Access Token 使用，Access Token 也不能用于重置密码。缺少 `typ`/`ver` 或 `sub` 不是 UUID 的令牌统一返回 401（此前部分情况返回 500）。
- 密码重置链接绑定 `token_version`，成功重置、修改密码或“退出所有设备”后旧链接立即失效；同一链接并发提交只会成功一次。
- 修复默认中文项目名下 `password-recovery-html-content` 接口必定 500 的问题（非法响应头）。
- 请求日志记录路由模板（如 `/password-recovery/{email}`），邮箱等路径参数不再写入应用日志；客户端传入的 `X-Request-ID` 只接受 64 位以内的安全字符，否则重新生成。
- 管理员不能通过用户编辑接口取消自己的管理员身份或停用自己，避免误操作锁死后台。
- 登录/刷新时清理该用户已过期的 Refresh Token；删除用户时一并删除其 Refresh Token。
- 数据库连接池启用 `pool_pre_ping`，数据库重启后不再让第一个复用旧连接的请求失败。
- Sentry 改用 `traces_sample_rate`（10% 采样），替换已弃用的 `enable_tracing`（原为 100% 采样）。

数据库：无表结构变更，无需迁移。API：请求/响应契约不变，无需重新生成客户端。兼容性：升级前签发的 Access Token 因缺少 `typ` 会被拒绝，前端会用 Refresh Token 自动换新，用户无感；升级前发出的重置密码邮件链接失效，需要重新申请。

## 2026.10.10 — 会话与交付完善

- 密码更新与 Refresh Token 撤销在同一事务提交；刷新时按用户、Token 顺序加锁，阻止并发重复消费。
- 前端共享刷新、原请求重试和会话切换保护；支持 Web Locks 的浏览器在标签页间串行刷新。刷新凭证失效时清理会话，临时网络/服务端错误保留会话。
- 默认 Access Token 从 8 天调整为 15 分钟，Refresh Token 保持 30 天。自定义过期时间的客户项目应核对实际配置。
- 用户导出提供 CSV 下载、终态停止轮询和失败提示。
- 数据库与附件联合备份、校验、空环境恢复，以及部署/维护共用文件锁。CI 运行隔离恢复演练、迁移漂移检查与前端会话测试。
- 新增业务模块交付清单和模板同步说明。

数据库：角色名、权限编码的 ORM 唯一性声明与既有 `0002` 迁移对齐；自动生成迁移检查无数据库操作，不提交空迁移。API：请求/响应契约不变，无需重新生成客户端。

同步步骤与验证见 [模板升级说明](docs/template-upgrades.md)。
