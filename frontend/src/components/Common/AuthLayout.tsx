import { ShieldCheck } from "lucide-react"
import { Appearance } from "@/components/Common/Appearance"
import { Logo } from "@/components/Common/Logo"
import { Footer } from "./Footer"

interface AuthLayoutProps {
  children: React.ReactNode
}

export function AuthLayout({ children }: AuthLayoutProps) {
  return (
    <div className="grid min-h-svh bg-background lg:grid-cols-[minmax(320px,0.9fr)_minmax(480px,1.1fr)]">
      {/* 品牌面板：固定深色（brand-panel 令牌），光晕只用主色与信息色令牌 */}
      <aside className="relative hidden overflow-hidden bg-brand-panel text-brand-panel-foreground lg:flex">
        <div className="absolute -top-32 -left-24 size-96 rounded-full bg-primary/25 blur-3xl" />
        <div className="absolute -right-24 -bottom-40 size-96 rounded-full bg-info/25 blur-3xl" />
        <div className="absolute -right-24 -top-24 size-72 rounded-full border border-brand-panel-foreground/10" />
        <div className="absolute -bottom-40 -left-24 size-96 rounded-full border border-brand-panel-foreground/10" />
        <div className="relative flex w-full flex-col justify-between p-10 xl:p-14">
          <Logo
            variant="full"
            className="text-brand-panel-foreground"
            asLink={false}
          />

          <div className="max-w-md">
            <div className="mb-6 inline-flex items-center gap-2 rounded-full border border-brand-panel-foreground/15 bg-brand-panel-foreground/10 px-3 py-1.5 text-sm text-brand-panel-foreground/80 backdrop-blur-sm">
              <ShieldCheck className="size-4 text-brand-panel-accent" />
              安全工作区
            </div>
            <h2 className="text-4xl font-semibold leading-tight tracking-tight xl:text-5xl">
              推动工作向前所需的一切。
            </h2>
            <p className="mt-6 max-w-sm text-base leading-7 text-brand-panel-foreground/65">
              为下一个项目准备的专注起点，能够随着团队一起成长。
            </p>
          </div>

          <p className="text-sm text-brand-panel-foreground/45">
            安全、专注，随时为你准备。
          </p>
        </div>
      </aside>

      <main className="flex min-h-svh flex-col px-6 py-6 md:px-10 md:py-8">
        <div className="flex items-center justify-between lg:justify-end">
          <div className="lg:hidden">
            <Logo variant="full" className="text-base" asLink={false} />
          </div>
          <Appearance />
        </div>

        <div className="flex flex-1 items-center justify-center py-10">
          <div className="w-full max-w-[440px] rounded-3xl border bg-card/80 p-6 shadow-lg backdrop-blur-sm md:p-8">
            {children}
          </div>
        </div>
        <Footer />
      </main>
    </div>
  )
}
