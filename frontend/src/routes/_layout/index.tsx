import { createFileRoute } from "@tanstack/react-router"
import { PageContainer, PageHeader } from "@/components/patterns"
import { APP_NAME } from "@/config"

import useAuth from "@/hooks/useAuth"

export const Route = createFileRoute("/_layout/")({
  component: Dashboard,
  head: () => ({
    meta: [
      {
        title: `工作台 - ${APP_NAME}`,
      },
    ],
  }),
})

function Dashboard() {
  const { user: currentUser } = useAuth()

  return (
    <PageContainer>
      <PageHeader
        title={
          // 过长的姓名或邮箱截断，不把页头撑开；宽度给足，常规邮箱在标题字号下不被截断
          <span className="block max-w-2xl truncate">
            {currentUser?.full_name || currentUser?.email}，你好 👋
          </span>
        }
        description="欢迎回来，很高兴再次见到你！"
      />
    </PageContainer>
  )
}
