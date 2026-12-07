import { createFileRoute, redirect } from "@tanstack/react-router"
import { LoginPage } from "@/components/Auth/LoginPage"
import { APP_NAME } from "@/config"
import { isLoggedIn } from "@/hooks/useAuth"

// 页面组件放在 components/Auth/LoginPage.tsx：本文件因 head / beforeLoad 被入口 chunk
// 静态引入，页面代码（及其 zod、表单依赖）留在这里会全部进入首屏

// 401 过期登出时带上的回跳地址（仅接受站内相对路径，防开放重定向）
function safeRedirectTarget(raw: unknown): string {
  if (typeof raw !== "string") return "/"
  if (!raw.startsWith("/") || raw.startsWith("//")) return "/"
  return raw
}

export const Route = createFileRoute("/login")({
  component: LoginPage,
  validateSearch: (search: Record<string, unknown>): { redirect?: string } => {
    const target = safeRedirectTarget(search.redirect)
    return target === "/" ? {} : { redirect: target }
  },
  beforeLoad: async () => {
    if (isLoggedIn()) {
      throw redirect({
        to: "/",
      })
    }
  },
  head: () => ({
    meta: [
      {
        title: `登录 - ${APP_NAME}`,
      },
    ],
  }),
})
