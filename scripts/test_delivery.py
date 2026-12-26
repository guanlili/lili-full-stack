"""Regression tests use temporary copies and a local HTTP server, never project secrets."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qsl

from check_page_permissions import ROOT, check
from init_project import initialize
from smoke_test import REFRESH_COOKIE, SmokeClient, SmokeFailure, run


class MainSmokeTests(unittest.TestCase):
    """走真实 main() 入口——历史上 NameError 级崩溃只在 main() 路径出现，单测 initialize() 拦不住。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in (
            ".env.example",
            "frontend/src/config.ts",
            "frontend/index.html",
            "PROJECT_CONTEXT.md",
            "scripts/init_project.py",
        ):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, target)

    def test_main_initializes_env_and_exits_clean(self):
        # cwd 指向临时目录（git remote 查不到 origin）；HOME 指向空目录强制走
        # "未安装 devledger"分支（pm_script=None）——CI 无 devledger 曾在此 TypeError
        empty_home = self.root / "home"
        empty_home.mkdir()
        result = subprocess.run(
            [
                sys.executable,
                str(self.root / "scripts/init_project.py"),
                "客户项目",
                "--port",
                "8086",
            ],
            cwd=self.root,
            env={**os.environ, "HOME": str(empty_home)},
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        env = self.root / ".env"
        self.assertEqual(env.stat().st_mode & 0o777, 0o600)
        self.assertIn("APP_PORT=8086", env.read_text())
        self.assertIn("初始化完成", result.stdout)
        self.assertIn("提示", result.stdout)


class InitializationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in (
            ".env.example",
            "frontend/src/config.ts",
            "frontend/index.html",
            "PROJECT_CONTEXT.md",
        ):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, target)

    def test_initialize_and_refuse_existing_secrets(self):
        initialize(self.root, '客户 "A" $订单', "A & B", "customer-a", 8085, False)
        env = self.root / ".env"
        self.assertEqual(env.stat().st_mode & 0o777, 0o600)
        self.assertIn("APP_PORT=8085", env.read_text())
        self.assertIn("USERS_OPEN_REGISTRATION=false", env.read_text())
        # 本地镜像名按项目标识派生，同机开发多个项目时不互相覆盖同名 tag
        self.assertIn("BACKEND_IMAGE=customer-a-backend", env.read_text())
        self.assertIn("FRONTEND_IMAGE=customer-a-frontend", env.read_text())
        # 测试库按项目命名，避免同机多个项目共用 app_test 互相冲突
        self.assertIn("POSTGRES_DB_TEST=customer_a_test", env.read_text())
        self.assertNotIn("=changethis", env.read_text())
        self.assertIn("$$订单", env.read_text())
        self.assertIn("A &amp; B", (self.root / "frontend/index.html").read_text())
        before = env.read_bytes()
        with self.assertRaises(ValueError):
            initialize(self.root, "Other", "Other", "other", 80, True)
        self.assertEqual(env.read_bytes(), before)

    def test_invalid_or_missing_source_never_creates_env(self):
        for slug, port, name in (
            ("bad/slug", 80, "name"),
            ("valid", 0, "name"),
            ("valid", 80, "bad\nname"),
        ):
            with self.assertRaises(ValueError):
                initialize(self.root, name, "Brand", slug, port, False)
            self.assertFalse((self.root / ".env").exists())
        (self.root / "frontend/src/config.ts").write_text("unrecognized template")
        with self.assertRaises(ValueError):
            initialize(self.root, "Name", "Brand", "valid", 80, False)
        self.assertFalse((self.root / ".env").exists())


class PermissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for path in (
            "frontend/src/routes",
            "backend/app/core",
            "backend/app/api/routes",
        ):
            shutil.copytree(ROOT / path, self.root / path)

    def test_missing_route_permission_and_stale_registry(self):
        self.assertEqual(check(self.root), [])
        route = self.root / "frontend/src/routes/_layout/reports.tsx"
        route.write_text('export const Route = createFileRoute("/_layout/reports")({})')
        self.assertTrue(
            any("页面未注册权限：/reports" in item for item in check(self.root))
        )
        route.unlink()
        (self.root / "frontend/src/routes/_layout/roles.tsx").unlink()
        self.assertTrue(
            any("缺少前端页面：/roles" in item for item in check(self.root))
        )

    def test_public_route_and_unknown_api_permission(self):
        (self.root / "frontend/src/routes/report.tsx").write_text(
            'createFileRoute("/reports")({})'
        )
        self.assertTrue(any("纳入权限" in item for item in check(self.root)))
        (self.root / "backend/app/api/routes/report.py").write_text(
            'guard = require_permission("unknown.view")'
        )
        self.assertTrue(any("未注册" in item for item in check(self.root)))


class BackupTimerInstallerTests(unittest.TestCase):
    """dry-run 走真实安装脚本：生成的 unit 内容与校验逻辑有回归覆盖。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        target = self.root / "scripts/install-backup-timer.sh"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "scripts/install-backup-timer.sh", target)

    def test_dry_run_renders_units_and_rejects_bad_args(self):
        run = lambda *args: subprocess.run(
            ["bash", str(self.root / "scripts/install-backup-timer.sh"), *args],
            cwd=self.root, text=True, capture_output=True, check=False,
        )
        ok = run(
            "--backups-dir", str(self.root / "backups"),
            "--healthchecks-url", "https://hc-ping.com/test-uuid",
            "--schedule", "03:30",
            "--dry-run",
        )
        self.assertEqual(ok.returncode, 0, ok.stderr)
        # unit 名、排期、双向 ping 与启用命令都必须出现在渲染结果里
        self.assertIn("backup-", ok.stdout)
        self.assertIn("OnCalendar=*-*-* 03:30:00", ok.stdout)
        self.assertIn("Persistent=true", ok.stdout)
        self.assertIn("https://hc-ping.com/test-uuid/fail", ok.stdout)
        self.assertIn("systemctl enable --now", ok.stdout)
        self.assertEqual((self.root / "backups").stat().st_mode & 0o777, 0o700)
        # 保留策略：备份成功后才清理，默认 7 天；失败分支不清理
        self.assertIn("&& python3", ok.stdout)
        self.assertIn("prune", ok.stdout)
        self.assertIn("--keep-days 7; then", ok.stdout)
        # unit 最小加固与开机补跑的依赖
        self.assertIn("After=docker.service", ok.stdout)
        self.assertIn("NoNewPrivileges=true", ok.stdout)
        self.assertIn("PrivateTmp=true", ok.stdout)
        custom = run("--backups-dir", str(self.root / "backups"), "--keep-days", "14", "--dry-run")
        self.assertEqual(custom.returncode, 0, custom.stderr)
        self.assertIn("--keep-days 14; then", custom.stdout)

        # 参数校验：非法时间、非法 URL、非法保留天数都必须拒绝且退出非零
        self.assertNotEqual(run("--schedule", "25:00", "--dry-run").returncode, 0)
        self.assertNotEqual(run("--keep-days", "0", "--dry-run").returncode, 0)
        self.assertNotEqual(run("--keep-days", "week", "--dry-run").returncode, 0)
        self.assertNotEqual(
            run("--healthchecks-url", "ftp://x", "--dry-run").returncode, 0
        )


class SmokeTransportTests(unittest.TestCase):
    def test_required_credentials_fail_without_network_or_secret_output(self):
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts/smoke_test.py"),
                "http://127.0.0.1:1",
                "--credentials-stdin",
                "--require-auth",
            ],
            input='{"SMOKE_ADMIN_PASSWORD":"test-secret-never-log"}',
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("test-secret-never-log", result.stdout + result.stderr)
        self.assertIn("冒烟检查失败", result.stderr)

    def test_baseline_and_redirects(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                if self.path == "/login":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(b'<div id="root"></div>')
                elif self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "/login")
                    self.end_headers()
                else:
                    self.send_response(200 if "ready-check" in self.path else 401)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"message":"Ready"}')

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = SmokeClient(f"http://127.0.0.1:{server.server_port}")
            with redirect_stdout(io.StringIO()):
                run(client, {})
            with self.assertRaises(SmokeFailure):
                client.request("/redirect", 200)
            with redirect_stdout(io.StringIO()), self.assertRaises(SmokeFailure):
                run(client, {"SMOKE_ADMIN_EMAIL": "test@example.invalid"})
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_authenticated_flow_carries_refresh_cookie(self):
        """刷新令牌是 HttpOnly Cookie（生产还带 Secure），刷新请求必须带回。

        部署冒烟经服务器本机 http://localhost:<端口> 访问，标准 CookieJar 会拒收带
        Secure 的 Cookie，所以这里的响应固定带 Secure，复现生产形态。
        """
        accounts = {
            "admin@example.invalid": "ADMIN",
            "visitor@example.invalid": "VISITOR",
        }
        issued: dict[str, str] = {}  # refresh cookie 值 -> 角色
        refresh_cookies_seen: list[str] = []
        cookie_path = "/api/v1/login"

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def _send(self, status, payload, set_cookie=None):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                if set_cookie:
                    self.send_header("Set-Cookie", set_cookie)
                self.end_headers()
                self.wfile.write(body)

            def _form(self):
                length = int(self.headers.get("Content-Length") or 0)
                return dict(parse_qsl(self.rfile.read(length).decode()))

            def _role(self):
                # 访问令牌形如 access-<角色>[-refreshed]
                token = self.headers.get("Authorization", "").removeprefix(
                    "Bearer access-"
                )
                return token.split("-")[0] if token.startswith(("ADMIN", "VISITOR")) else None

            def do_GET(self):
                path = self.path
                if path == "/login":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(b'<div id="root"></div>')
                    return
                if path == "/api/v1/utils/ready-check/":
                    return self._send(200, {"message": "Ready"})
                role = self._role()
                if role is None:
                    return self._send(401, {"detail": "Not authenticated"})
                if path == "/api/v1/users/me":
                    return self._send(200, {"email": f"{role}@example.invalid"})
                if path == "/api/v1/access/me":
                    return self._send(
                        200,
                        {
                            "is_admin": role == "ADMIN",
                            "permissions": ["users.view"] if role == "ADMIN" else [],
                            "pages": [],
                        },
                    )
                allowed = role == "ADMIN"
                if path in ("/api/v1/roles/", "/api/v1/users/"):
                    return self._send(200 if allowed else 403, {})
                return self._send(404, {"detail": "Not Found"})

            def do_POST(self):
                path = self.path
                if path == "/api/v1/login/access-token":
                    form = self._form()
                    role = accounts.get(form.get("username", ""))
                    if role is None or form.get("password") != "secret":
                        return self._send(400, {"detail": "Incorrect email or password"})
                    issued[f"refresh-{role}"] = role
                    return self._send(
                        200,
                        {"access_token": f"access-{role}", "token_type": "bearer"},
                        set_cookie=(
                            f"{REFRESH_COOKIE}=refresh-{role}; HttpOnly; Path={cookie_path}; "
                            "Max-Age=2592000; SameSite=lax; Secure"
                        ),
                    )
                if path == "/api/v1/login/refresh":
                    cookie = self.headers.get("Cookie", "")
                    refresh_cookies_seen.append(cookie)
                    value = ""
                    for part in cookie.split(";"):
                        name, _, part_value = part.strip().partition("=")
                        if name == REFRESH_COOKIE:
                            value = part_value
                    role = issued.pop(value, None)
                    if role is None:
                        return self._send(401, {"detail": "Invalid refresh token"})
                    # 轮换：下发新的 refresh Cookie
                    return self._send(
                        200,
                        {"access_token": f"access-{role}-refreshed"},
                        set_cookie=(
                            f"{REFRESH_COOKIE}=refresh-{role}-2; HttpOnly; "
                            f"Path={cookie_path}; Max-Age=2592000; SameSite=lax; Secure"
                        ),
                    )
                if path == "/api/v1/login/logout-all":
                    return self._send(
                        200,
                        {"message": "All sessions have been revoked"},
                        # 与后端 clear_refresh_cookie 的删除指令同形
                        set_cookie=(
                            f'{REFRESH_COOKIE}=""; Max-Age=0; '
                            "Expires=Thu, 01 Jan 1970 00:00:00 GMT; "
                            f"Path={cookie_path}; Secure; HttpOnly; SameSite=lax"
                        ),
                    )
                return self._send(404, {"detail": "Not Found"})

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = SmokeClient(f"http://127.0.0.1:{server.server_port}")
            credentials = {
                "SMOKE_ADMIN_EMAIL": "admin@example.invalid",
                "SMOKE_ADMIN_PASSWORD": "secret",
                "SMOKE_VISITOR_EMAIL": "visitor@example.invalid",
                "SMOKE_VISITOR_PASSWORD": "secret",
            }
            with redirect_stdout(io.StringIO()):
                run(client, credentials)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

        # 两组账号的刷新请求都带上了各自的 refresh Cookie
        self.assertEqual(
            refresh_cookies_seen,
            [f"{REFRESH_COOKIE}=refresh-ADMIN", f"{REFRESH_COOKIE}=refresh-VISITOR"],
        )
        # 末尾的 logout-all 下发了删除指令：Cookie 已清空
        self.assertEqual(client.cookies.header_for(f"{cookie_path}/refresh"), "")


if __name__ == "__main__":
    unittest.main()
