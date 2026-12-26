import axios from "axios"
import { Login as LoginService, type Token } from "@/client"
import { client } from "@/client/client.gen"
import { installSessionRefresh } from "./sessionRefresh"

// 请求超时。axios 默认是 0（永不超时）：连接被黑洞时请求一直 pending、按钮一直转圈，
// 重试和错误提示都不会触发。常规接口与会话刷新 15 秒足够；确有长耗时接口（大文件导出等）
// 在该请求上单独覆盖 timeout
export const REQUEST_TIMEOUT_MS = 15_000

// 生成的客户端、会话刷新拦截器与重放请求共用同一个实例，传输配置只在这里维护
const transport = axios.create({ timeout: REQUEST_TIMEOUT_MS })

export function clearSession() {
  localStorage.removeItem("session_id")
  localStorage.removeItem("access_token")
  localStorage.removeItem("refresh_token")
}

// refresh token 存 HttpOnly Cookie（后端下发，JS 不可读），本地只保留短命
// access token 与会话标记；storeTokens 兼容旧字段（refresh_token 恒为空）
function storeTokens(tokens: Token) {
  localStorage.setItem("access_token", tokens.access_token)
  if (tokens.refresh_token) {
    localStorage.setItem("refresh_token", tokens.refresh_token)
  } else {
    localStorage.removeItem("refresh_token")
  }
}

export function startSession(tokens: Token) {
  localStorage.setItem(
    "session_id",
    crypto.randomUUID?.() ?? `${Date.now()}-${Math.random()}`,
  )
  storeTokens(tokens)
}

export function expireSession() {
  // 记住当前页面，登录后回来；已在 /login（含带参）时直接去登录页避免循环
  const current = window.location.pathname + window.location.search
  clearSession()
  const target = current.startsWith("/login")
    ? "/login"
    : `/login?redirect=${encodeURIComponent(current)}`
  window.location.assign(target)
}

export function configureSession() {
  if (
    localStorage.getItem("access_token") &&
    !localStorage.getItem("session_id")
  ) {
    localStorage.setItem(
      "session_id",
      crypto.randomUUID?.() ?? `${Date.now()}-${Math.random()}`,
    )
  }
  client.setConfig({
    axios: transport,
    // node:test + tsx 的测试环境没有 import.meta.env
    baseURL: import.meta.env?.VITE_API_URL,
    auth: () => localStorage.getItem("access_token") || "",
    // refresh token 在 HttpOnly Cookie 里，刷新请求需带凭据（同源/配置好的 CORS 域）
    withCredentials: true,
    throwOnError: true,
  })
  return installSessionRefresh(transport, {
    version: () => localStorage.getItem("session_id"),
    accessToken: () => localStorage.getItem("access_token"),
    // refresh token 已 HttpOnly 化（JS 不可读）：这里返回会话哨兵，仅表示
    // "本浏览器持有一个 refresh cookie"，供拦截器判断是否可刷新/是否已被轮换替换
    refreshToken: () =>
      localStorage.getItem("session_id") ? "refresh-cookie" : null,
    refresh: () =>
      LoginService.refreshAccessToken({
        throwOnError: true,
      }).then((response) => response.data),
    save: storeTokens,
    expire: expireSession,
    exclusive: async (operation) => {
      if (navigator.locks) {
        await navigator.locks.request("session-refresh", operation)
      } else {
        await operation()
      }
    },
  })
}
