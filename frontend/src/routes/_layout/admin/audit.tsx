import { createFileRoute } from "@tanstack/react-router"

import AuditPanel from "@/components/Admin/AuditPanel"
import { PageContainer, PageHeader } from "@/components/patterns"
import { APP_NAME } from "@/config"

export const Route = createFileRoute("/_layout/admin/audit")({
  component: Audit,
  head: () => ({ meta: [{ title: `审计日志 - ${APP_NAME}` }] }),
})

function Audit() {
  return (
    <PageContainer>
      <PageHeader
        eyebrow="系统管理"
        title="审计日志"
        description="追溯关键操作的执行者与时间，满足内部审计与安全排查需要。"
      />
      <AuditPanel />
    </PageContainer>
  )
}
