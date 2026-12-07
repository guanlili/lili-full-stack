import { defineConfig, devices } from "@playwright/test"

// e2e 走完整真实栈：uvicorn（含 prestart 迁移+种子）+ vite dev server。
// 后端连本机 db（POSTGRES_SERVER=localhost，独立于 docker compose 的 db 服务名），
// 并使用独立测试库 app_e2e（每次从空库重建，不碰开发库 app），见 backend/scripts/e2e-start.sh。
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: process.env.CI ? [["github"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: "http://localhost:5173",
    trace: "on-first-retry",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: [
    {
      // 浏览器会把 localhost 解析为 ::1（IPv6），而 uvicorn 默认只绑 127.0.0.1，
      // 因此 e2e 全链路统一用 127.0.0.1（不影响日常 dev 的 localhost 配置）。
      // 启动脚本负责：重建 app_e2e 库 → prestart 迁移 → uvicorn（关限流：全套件同 IP
      // 登录远超 10/分钟会触发 429 打挂登录流，限流行为由后端 test_rate_limit.py 覆盖）
      command: "bash ../backend/scripts/e2e-start.sh",
      url: "http://127.0.0.1:8000/api/v1/utils/ready-check/",
      reuseExistingServer: !process.env.CI,
      stdout: "ignore",
      stderr: "pipe",
      timeout: 120_000,
    },
    {
      command: "npm run dev",
      url: "http://localhost:5173",
      reuseExistingServer: !process.env.CI,
      env: { VITE_API_URL: "http://127.0.0.1:8000" },
      stdout: "ignore",
      stderr: "pipe",
      timeout: 60_000,
    },
  ],
})
