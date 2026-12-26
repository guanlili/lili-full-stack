import { MutationCache, QueryCache, QueryClient } from "@tanstack/react-query"
import axios from "axios"
import { describeApiError } from "@/lib/apiError"
import { expireSession } from "@/lib/session"
import { toastErrorMessage } from "@/lib/toast"

const handleApiError = (error: Error) => {
  if (axios.isCancel(error)) return
  // 只在 401（token 无效/过期）时登出；403 是"已登录但权限不足"，
  // 一并登出会把正常用户误踢下线（例如访问一个无权限的资源）
  if (axios.isAxiosError(error) && error.response?.status === 401) {
    expireSession()
    toastErrorMessage(describeApiError(error))
    return
  }

  // 其余状态码（403/422/500/网络异常等）统一收敛为中文友好提示，
  // 不透出原始英文报错或 Pydantic 校验数组
  toastErrorMessage(describeApiError(error))
}

/**
 * 导出纯分流函数便于单测：401 触发登出，其余状态码只弹中文提示。
 * 不直接挂在缓存实例上，避免测试依赖 React Query 内部 onError 调用时序。
 */
export const handleQueryError = handleApiError

/** mutation 自带 onError 时，缓存级分流只认这一点，不依赖 React Query 内部类型 */
type MutationWithErrorHandler = { options: { onError?: unknown } }

/**
 * mutation 失败的分流，同样导出纯函数便于单测。
 * mutation 自己写了 onError 的由它负责提示（通常是更具体的文案）；缓存级只兜底没写
 * onError 的 mutation——两边都弹会让同一次失败先后出现两个 toast。
 * 返回 false 表示已交给 mutation 自己处理。
 */
export const handleMutationError = (
  error: Error,
  _variables: unknown,
  _context: unknown,
  mutation: MutationWithErrorHandler,
): boolean => {
  if (mutation.options.onError) return false
  handleApiError(error)
  return true
}

/**
 * 查询失败的重试策略：网络异常与 5xx 重试一次。4xx 是确定性失败（没权限、参数错、
 * 资源不存在），重试只会让用户多等一轮、服务端多收一次注定失败的请求；429 例外，
 * 稍后重试可能就过了。被取消的请求（会话切换等）不重试。
 */
export const retryQuery = (failureCount: number, error: Error): boolean => {
  if (axios.isCancel(error)) return false
  if (axios.isAxiosError(error)) {
    const status = error.response?.status
    if (status !== undefined && status < 500 && status !== 429) return false
  }
  return failureCount < 1
}

export const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: handleApiError,
  }),
  mutationCache: new MutationCache({
    onError: handleMutationError,
  }),
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: retryQuery,
      staleTime: 30_000,
    },
  },
})
