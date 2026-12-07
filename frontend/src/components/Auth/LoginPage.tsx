import { zodResolver } from "@hookform/resolvers/zod"
import {
  getRouteApi,
  Link as RouterLink,
  useRouter,
} from "@tanstack/react-router"
import { useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"
import type { BodyLoginLoginAccessToken as AccessToken } from "@/client"
import { Login as LoginService } from "@/client"
import { AuthLayout } from "@/components/Common/AuthLayout"
import { Button } from "@/components/ui/button"
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import { PasswordInput } from "@/components/ui/password-input"
import { APP_NAME } from "@/config"
import useAuth from "@/hooks/useAuth"

const formSchema = z.object({
  username: z.email({ message: "请输入有效的邮箱地址" }),
  password: z
    .string()
    .min(1, { message: "请输入密码" })
    .min(8, { message: "密码至少需要 8 个字符" }),
}) satisfies z.ZodType<AccessToken>

type FormData = z.infer<typeof formSchema>

// 页面组件从路由文件抽出（routes/login.tsx 只留路由配置）：路由文件因 head / beforeLoad
// 被入口 chunk 静态引入，留在里面的 z.object() 会把整个 zod 拖进首屏
const routeApi = getRouteApi("/login")

export function LoginPage() {
  const { loginMutation } = useAuth()
  const router = useRouter()
  const { redirect } = routeApi.useSearch()
  const [demoCredentialsLoading, setDemoCredentialsLoading] = useState(false)
  const form = useForm<FormData>({
    resolver: zodResolver(formSchema),
    mode: "onBlur",
    criteriaMode: "all",
    defaultValues: {
      username: "",
      password: "",
    },
  })

  const onSubmit = (data: FormData) => {
    if (loginMutation.isPending) return
    loginMutation.mutate(data, {
      onSuccess: () => {
        // 回跳到 401 前的页面；redirect 是完整路径（可能含查询串），走 history.push
        router.history.push(redirect ?? "/")
      },
    })
  }

  const fillDemoCredentials = async () => {
    setDemoCredentialsLoading(true)
    try {
      const credentials = await LoginService.demoCredentials({
        throwOnError: true,
      }).then((response) => response.data)
      form.setValue("username", credentials.username, { shouldValidate: true })
      form.setValue("password", credentials.password, { shouldValidate: true })
    } finally {
      setDemoCredentialsLoading(false)
    }
  }

  return (
    <AuthLayout>
      <Form {...form}>
        <form
          onSubmit={form.handleSubmit(onSubmit)}
          className="flex flex-col gap-6"
        >
          <div className="space-y-2">
            <p className="text-sm font-medium text-primary">欢迎回来</p>
            <h1 className="text-3xl font-semibold tracking-tight">
              登录你的账号
            </h1>
            <p className="text-sm leading-6 text-muted-foreground">
              输入账号信息，继续使用 {APP_NAME}。
            </p>
          </div>

          <div className="grid gap-4">
            {import.meta.env.DEV && (
              <div className="rounded-md border border-dashed p-3 text-sm text-muted-foreground">
                <p>本地开发演示账号</p>
                <Button
                  type="button"
                  variant="outline"
                  className="mt-2 w-full"
                  disabled={demoCredentialsLoading}
                  onClick={fillDemoCredentials}
                >
                  {demoCredentialsLoading ? "读取中…" : "填入演示账号"}
                </Button>
              </div>
            )}

            <FormField
              control={form.control}
              name="username"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>邮箱</FormLabel>
                  <FormControl>
                    <Input
                      data-testid="email-input"
                      placeholder="请输入邮箱"
                      type="email"
                      autoComplete="email"
                      className="h-11"
                      {...field}
                    />
                  </FormControl>
                  <FormMessage className="text-xs" />
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="password"
              render={({ field }) => (
                <FormItem>
                  <div className="flex items-center">
                    <FormLabel>密码</FormLabel>
                    <RouterLink
                      to="/recover-password"
                      className="ml-auto text-sm underline-offset-4 hover:underline"
                    >
                      忘记密码？
                    </RouterLink>
                  </div>
                  <FormControl>
                    <PasswordInput
                      data-testid="password-input"
                      placeholder="请输入密码"
                      autoComplete="current-password"
                      className="h-11"
                      {...field}
                    />
                  </FormControl>
                  <FormMessage className="text-xs" />
                </FormItem>
              )}
            />

            <LoadingButton
              type="submit"
              className="h-11 w-full"
              loading={loginMutation.isPending}
            >
              登录
            </LoadingButton>
          </div>

          <div className="border-t pt-5 text-center text-sm text-muted-foreground">
            还没有账号？{" "}
            <RouterLink
              to="/signup"
              className="font-medium text-foreground underline-offset-4 hover:underline"
            >
              立即注册
            </RouterLink>
          </div>
        </form>
      </Form>
    </AuthLayout>
  )
}
