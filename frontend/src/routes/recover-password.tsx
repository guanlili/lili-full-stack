import { createFileRoute, redirect } from "@tanstack/react-router"
import { RecoverPasswordPage } from "@/components/Auth/RecoverPasswordPage"
import { APP_NAME } from "@/config"
import { isLoggedIn } from "@/hooks/useAuth"

// 页面组件放在 components/Auth/RecoverPasswordPage.tsx：本文件因 head / beforeLoad 被入口
// chunk 静态引入，页面代码（及其 zod、表单依赖）留在这里会全部进入首屏

export const Route = createFileRoute("/recover-password")({
  component: RecoverPasswordPage,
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
        title: `找回密码 - ${APP_NAME}`,
      },
    ],
  }),
})
