# 业务模块交付流程

适用于 Codex、Claude Code 及人工开发。Claude Code 的 `/new-feature` 使用同一清单；模板不自动生成未经设计的业务实体。

## 开始前

阅读 `PROJECT_CONTEXT.md`、`CLAUDE.md`、`AI_RULES.md`，检查 `git status` 和现有实现。把需求整理为以下最小规格，能从上下文确定的内容直接复用，只询问影响实现的缺失信息：

| 项目 | 必须说明 |
|------|----------|
| 角色和动作 | 谁能查看、创建、编辑、删除、导入、导出 |
| 数据范围 | 本人、所属组织、全局；管理员例外是否允许 |
| 模型约束 | 必填、唯一性、外键、删除规则、状态流转 |
| 页面交互 | 列表筛选、分页、表单、空状态、加载、错误反馈 |
| 验收场景 | 正常路径、越权、跨用户访问、重复提交及业务边界 |

## 固定交付顺序

1. 定义模型和请求/响应 schema。仅有数据库结构变化时生成并人工检查 Alembic 迁移，检查索引、约束、历史数据兼容性及回滚影响。
2. 实现 CRUD 和 API，并注册路由。在 `backend/app/core/permissions.py` 的 `PAGES` 登记页面路径、权限编码与名称；数据接口使用 `Depends(require_permission("模块.view"))`，账号/角色等管理接口保留 `get_current_active_superuser`。权限判断不能替代资源所属用户/组织的过滤。事务由同一业务操作统一提交，不让审计辅助函数决定核心业务是否落库。
3. 编写独立 `app_test` API 测试，覆盖未登录 401、无权限 403、用户 A 访问用户 B 的资源、管理员策略、无效输入和状态流转。具有一次性或幂等语义的动作补并发测试。
4. API 契约变化后运行 `cd frontend && npm run generate-client`，检查生成 diff，禁止手写 URL 或编辑生成文件。
5. 在 `frontend/src/hooks/` 封装请求，页面和组件复用 hooks；分页与筛选进入 query key，mutation 后使相关缓存失效。退出或切换用户不能复用上一个用户的缓存。
6. 实现页面与导航，提供加载、空状态、失败重试和操作结果反馈。后台任务完成/失败后停止轮询，导出结果提供可用的下载操作。前端可见性不能替代后端权限。
7. 运行后端 lint/测试、前端 lint/类型检查（`npm run typecheck`）/单测/build、CSP 哈希校验（`cd frontend && bash scripts/check-csp-hash.sh`）、e2e（`npx playwright test`，运行方式见 `CLAUDE.md`）和模板完整性检查；涉及部署或备份脚本时执行对应回归。更新 `PROJECT_CONTEXT.md` 的验收项。

## 交付记录

每个模块的 PR 描述写明：解决的问题、角色与数据范围、数据库迁移及兼容性、API 客户端生成结果、验证命令和未验证项。禁止携带测试账号密码、真实客户数据或生产配置。提交与 PR 按当前用户授权执行。

## 模板约定

以下约定在模板现有代码里已经落地，新模块照现有写法做，不要另起一套：

- **敏感操作写审计**：登录凭据、权限、账号和数据的删除/导出等操作，在业务 `commit()` 成功后调用 `record_audit`（`backend/app/core/audit.py`）。动作名用 `<资源>.<动作>`（如 `user.self_deleted`）；`details` 只放事后追溯需要的字段，不放密码和令牌，来自用户输入的字符串先截断。参考 `backend/app/api/routes/users.py`。
- **公开或高频端点必须限流**：未登录即可访问、或每次请求都会查数据库的接口，挂 `@limiter.limit(settings.RATE_LIMIT_XXX)`，限额在 `config.py` 里定义成命名常量。测试套件全局关闭了限流，限流行为在 `test_rate_limit.py` 单独验证，新增限额时同步补用例。参考 `backend/app/api/routes/auth/session.py`。
- **上传、导入类需求先确认请求体上限**：容器内 nginx 的 `client_max_body_size` 显式设为 10 MB（`frontend/nginx.conf`）。超过时 nginx 直接返回 HTML 的 413 页，前端只能看到一个含混的失败。需要更大时同步调整 nginx 配置，并在后端接口自行校验大小与类型；宿主上还有 Caddy 等反向代理时，那一层有各自的上限。
- **前端通知走 `@/lib/toast`**：直接用它，或用封装它的 `useCustomToast`；不要 `import "sonner"`。Toaster 是懒加载的，直接引入会让 sonner 重新进入静态打包。
- **改凭据、不可逆操作要密码复核**：修改邮箱、密码和注销账号这类操作必须校验 `current_password`，错误返回 400，仅凭 access token 不够。参考 `UserUpdateMe` 和 `UserDeleteMe`。
- **同前缀的页面用目录式路由**：TanStack Router 的文件名里点号表示嵌套，`admin.audit.tsx` 是 `/admin` 的子路由，父页面没有 `<Outlet />` 就渲染不出来。写成 `routes/_layout/admin/index.tsx` 加 `admin/audit.tsx`。新增路由文件后先运行 `npx vite build` 重新生成路由树，否则 `tsc` 会报新路由的路径不在类型里。`routeTree.gen.ts` 由路由树自动生成；除路由变更外，vite 重排的 import 顺序不要暂存。

## 新页面必须接入角色权限

1. 在 `PAGES` 注册完整页面路径及唯一权限编码；后台初始化补充权限记录，新权限默认不授予普通角色。管理员自动拥有已登记页面的访问权。
2. 页面通过统一布局守卫校验权限；未登记页面默认拒绝，包含管理员。`/forbidden` 仅用于无权限提示，不承载业务数据。当前注册表使用完整静态路径，新增带参数页面时需同时扩展并测试路径匹配规则，不能用宽泛前缀绕过守卫。
3. 后端每个业务数据接口通过 `require_permission()` 校验相应权限；敏感写操作需单独权限或管理员限制，不能因为能看列表就允许改账号。资源所属范围仍必须过滤。
4. 导航用 `useAccess()` 返回的页面访问结果筛选，禁止仅依据普通用户/管理员身份硬编码业务菜单。
5. 测试角色授权与撤销、直接请求接口、直接输入页面 URL、未登记页面和跨用户数据隔离。

管理员由 `is_superuser` 标识，完整管理权限不能通过普通角色授予。访客是已登录的普通账号默认角色，不是匿名访问。无显式角色时回退访客；有显式角色时取这些角色的权限并集，空权限角色可以禁止全部业务页面。权限变更即时影响后端请求，页面导航时重新校验；退出登录始终可用。

### 页面权限自动检查

`python3 scripts/check_page_permissions.py`（也由 `check-template.sh` 和 CI 自动执行）检查登录后页面是否登记在 `backend/app/core/permissions.py` 的 `PAGES`，并检查重复路径/权限码、失效的页面登记和 API 中未知的 `require_permission` 权限码。

新页面必须放在 `/_layout/` 下，并使用静态 `createFileRoute` 路径。默认公开路由仅允许现有登录、注册、密码恢复和密码重置入口；新增公开页面需明确评审并更新检查器白名单。唯一默认免登记的登录后页面是 `/forbidden`，它只显示无权限提示。检查器遇到不能解析的声明会失败，请同步维护规则，不要关闭检查。它检查权限接入完整性，具体数据隔离与 API 权限仍需测试覆盖。
