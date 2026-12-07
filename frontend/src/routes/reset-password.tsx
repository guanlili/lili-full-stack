import { createFileRoute, redirect } from "@tanstack/react-router"
import { ResetPasswordPage } from "@/components/Auth/ResetPasswordPage"
import { APP_NAME } from "@/config"
import { isLoggedIn } from "@/hooks/useAuth"

// 页面组件放在 components/Auth/ResetPasswordPage.tsx：本文件因 head / beforeLoad /
// validateSearch 被入口 chunk 静态引入，页面代码（及其 zod、表单依赖）留在这里会全部
// 进入首屏。搜索参数只有一个 token，用普通函数校验即可，不必为此引入 zod

export const Route = createFileRoute("/reset-password")({
  component: ResetPasswordPage,
  // token 缺失或类型不符时按空串处理，由 beforeLoad 跳回登录页
  validateSearch: (search: Record<string, unknown>): { token: string } => ({
    token: typeof search.token === "string" ? search.token : "",
  }),
  beforeLoad: async ({ search }) => {
    if (isLoggedIn()) {
      throw redirect({ to: "/" })
    }
    if (!search.token) {
      throw redirect({ to: "/login" })
    }
  },
  head: () => ({
    meta: [
      {
        title: `重置密码 - ${APP_NAME}`,
      },
    ],
  }),
})
