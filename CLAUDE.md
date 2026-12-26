# CLAUDE.md — 模板开发规范

> 本文件维护模板级的项目结构和开发流程。客户项目的业务背景、数据模型、角色权限、第三方服务和特殊约定请写入 `PROJECT_CONTEXT.md`，不要直接把客户信息固化到本文件。

## 项目上下文

开始业务开发前，先阅读根目录的 `PROJECT_CONTEXT.md`（如果存在）。其中的内容只描述当前客户项目，不应反过来改变模板级的安全、权限和数据隔离要求。

新项目初始化时，优先填写 `PROJECT_CONTEXT.md`；只有项目的技术流程本身发生变化时，才修改本文件。

## 项目结构

```
backend/app/
├── api/routes/     # FastAPI 路由（每个业务模块一个文件）
├── core/           # 配置、安全、数据库连接
├── models/         # SQLModel 数据模型（按领域拆分：user/role/auth/audit 等）
├── crud.py         # 数据库增删改查操作
└── main.py         # 应用入口

frontend/src/
├── routes/         # TanStack Router 页面（_layout/ 下是需要登录的页面）
├── components/     # 可复用组件
├── hooks/          # 自定义 hooks（封装 useQuery/useMutation）
├── lib/            # toast 队列与错误上报、会话刷新拦截器、queryClient、通用工具
└── client/         # 自动生成的 API 客户端（不要手动修改）
```

## 本地开发

```bash
docker compose up --build   # 首次启动
docker compose watch        # 启用热更新（后端 --reload，前端 vite HMR）
docker compose down         # 停止
```

| 服务 | 地址 |
|------|------|
| 前端（vite dev server） | http://localhost:5173 |
| API 文档 | http://localhost:8000/docs |
| 邮件测试（Mailpit） | http://localhost:8025 |

查看数据库：`docker compose exec db psql -U postgres -d app`

运行后端测试（需要数据库在运行；测试自动创建并使用独立测试库 `app_test`，不碰开发库 `app`）：

```bash
cd backend
uv run bash scripts/tests-start.sh
```

在宿主机直接运行（不在 backend 容器里）时加 `POSTGRES_SERVER=localhost` 前缀，否则会去连 compose 网络里的主机名 `db`。

测试库指向应用库时（`POSTGRES_DB_TEST` 与 `POSTGRES_DB` 相同），测试会在任何建表或删数据操作之前直接拒绝运行。

同一台机器上开发多个模板项目时，它们默认都使用名为 `app_test` 的测试库，表会互相冲突（报「无法重建测试库 … 的表」就是这个原因）。`init-project` 新开的项目会在 `.env` 里写入项目专属的 `POSTGRES_DB_TEST`；手工配置的项目请自行设置。

## 开发新功能的标准流程

根据变更类型执行必要步骤，不要为无关变更创建空迁移：

1. **数据库变化**：修改 `models/` 领域模型，补充 CRUD、路由和测试。
2. **数据库迁移**：运行 `docker compose exec backend alembic revision --autogenerate -m "add xxx"`，检查迁移内容后再 `alembic upgrade head`。
3. **API 契约变化**：后端接口稳定后运行 `cd frontend && npm run generate-client`。
4. **前端页面**：在 `routes/_layout/` 添加页面，在 `frontend/src/components/Sidebar/AppSidebar.tsx` 的导航项中按需添加链接。
5. **仅业务逻辑变化**：补充或更新后端 API/CRUD 测试；不需要生成迁移时不要生成迁移。

完整的模块交付顺序与验收场景见 [docs/module-development.md](docs/module-development.md)；联动规则以 `AI_RULES.md` 为准。

### 全栈联动铁律

前后端联动规则（契约变更后 `generate-client`、禁止手写 API URL、禁止手改 `src/client/` 生成产物、模型变更走迁移、测试用独立 `app_test` 库）统一以 `AI_RULES.md`「前后端联动」为准，此处不再复述。

### 分支命名与提交前自检

- 功能开发分支命名 `feat/<简述>`，修复分支命名 `fix/<简述>`；`master` 为受保护分支，禁止直推，一律走 PR + CI。
- 提交前本地必须跑通前端 `npm run lint`、`npm run typecheck` 与 `npm run build`（涉及后端时另跑后端 lint + 测试），避免线上 CI 跑红重来。`build` 的类型检查只覆盖 `src/`，单测与 e2e 的类型错误由 `typecheck` 拦。

### 前端页面组装约定

- 新写业务页面优先组合 `frontend/src/components/patterns/` 业务模式组件（`PageContainer` / `PageHeader` / `EmptyState` / `TableSkeleton` / `StatCardGrid` / `StatCard`），再在其上叠加业务区块；禁止手写裸标题、纯文本空状态或塌陷占位。
- 详细 UI 契约见 `.claude/skills/scaffold-ui-contract/SKILL.md`。

## 验证与交付

后端：

```bash
cd backend
uv run bash scripts/lint.sh
uv run bash scripts/tests-start.sh
```

前端：

```bash
cd frontend
npm run lint
npm run typecheck   # 全量类型检查（含 tests/ 与 e2e/）
npm test
npm run build
```

可选：安装 pre-commit 后 `pre-commit install`，提交前自动跑后端 ruff 与前端 biome 快检；ty 类型检查与测试仍由 CI 与上述命令兜底。

```bash
brew install pre-commit
pre-commit install
```

构建之后校验 CSP 内联脚本哈希（改过 `frontend/index.html` 的主题脚本就要重算，否则 CI 拦下），再跑 e2e：

```bash
cd frontend
bash scripts/check-csp-hash.sh
npx playwright test
```

e2e 会自己拉起 uvicorn 和 vite，需要本机数据库在跑（`docker compose up -d db`；首次运行先 `npx playwright install chromium`——`@playwright/test` 升级后浏览器版本跟着变，报 `chromium vNNNN` 找不到就重跑这条命令）。e2e 后端用一次性的独立数据库 `app_e2e`（`backend/scripts/e2e-start.sh` 每次删掉重建、跑完整迁移链），不连接开发库 `app`。如果 compose 的 backend、frontend 也在运行，e2e 会改为复用它们——复用的后端连的是开发库且带登录限流，测试账号会写进 `app`、全量用例会触发 429，所以先 `docker compose stop backend frontend`。

需要自动修复格式时使用 `npm run lint:fix`；`npm run lint` 只检查，不修改工作区。

交付前还要检查：

- 数据库迁移只包含本次需求的变化。
- `frontend/src/client/` 与后端 OpenAPI 契约一致。
- 401/403 语义、角色权限和未登录行为有对应测试或手工验证。
- 模板不预置业务 CRUD 示例；交付前确认没有临时调试代码和测试数据。
- 交付前运行 `bash scripts/check-template.sh`，确认模板文件、脚本语法和 Compose 配置完整。
- CSP 哈希校验与 e2e 全量通过（CI 会拦，本地先跑省一轮往返）。
- PR 上「依赖安全审计」job 不是必需检查，但红了要先升级依赖再合并。
- 同一 PR 再推新提交会取消还在跑的旧 CI（显示 cancelled 属正常），以最新提交的检查结果为准；`master` 上的运行只排队、不取消。

## 模块开发说明

模板默认只提供认证与会话、密码找回、可配置角色与页面权限、用户管理、个人设置和内部审计。文件、通用配置、导入导出和后台任务按具体项目需求添加；历史扩展表仅保留用于升级兼容，不自动删除数据。业务模块交付统一遵循 [docs/module-development.md](docs/module-development.md)。新业务模块应根据 `PROJECT_CONTEXT.md` 从数据模型、API、测试、生成客户端和页面导航开始实现。

## 技术规范

详见 `AI_RULES.md`。客户项目的业务约定详见 `PROJECT_CONTEXT.md`。

## UI 工程规范（强制挂载）

任何前端页面开发、视觉重构、参考截图精装修，必须先遵循 `.claude/skills/scaffold-ui-contract/SKILL.md`（脚手架 UI 总控契约）：审美底线（4/8px 网格、克制中性灰、多层柔和阴影、完整 Hover/Active/Focus 态）、看图精装修工作流、令牌纪律与工程禁区（业务组件禁止硬编码色值、优先复用 `components/ui/` 原子组件；严禁改动 TanStack Query、`src/client/` 生成客户端与表单校验逻辑）。互补设计指南见 `.claude/skills/frontend-design/`。

## 项目管理（devledger，记账硬性规范）

本仓库由人类 + 多个 AI 协作开发，项目管理主账本是 GitHub Project `#25`（devledger skill，工具与方法论在本机 ~/.agents/skills/devledger）。

**硬性纪律：任何 AI 会话完成了一个可交付单元（需求/缺陷/修复/交付线/文档），结束会话前必须完成记账三步——没记账的工作等于没做。**

1. 当轮 commits 聚类成可交付单元；commit 末尾尽量带 issue 号 `(#N)` 自动关联
2. 按模板建 issue（来源[含原话]/描述[为什么·否决方案·做了什么]/交付物/验证/工时，决策上下文记录时写全），关闭之，`gh project item-add 25 --owner "@me" --url <issue url>`
3. 设 6 字段：类型 / 来源（甲方/内部）/ 需求人/ 工时(h)（AI 评估，从宽，依据进 issue）/ 开始 / 结束；Status=已完成

**issue 是唯一工作真相源**。已知坑与扩展工具（验收导出/对账）见 ~/.agents/skills/devledger/SKILL.md。
（运行 `bash scripts/init-project.sh` 时若本机装有 devledger，会自动执行 `~/.agents/skills/devledger/scripts/new-project.sh --local .` 替换本节占位符）
