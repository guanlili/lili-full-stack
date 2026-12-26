import { AxiosError } from "axios"
import { VALIDATION_ERROR_MESSAGE } from "@/lib/apiError"

function translateErrorMessage(message: string): string {
  return ERROR_MESSAGE_TRANSLATIONS[message] ?? message
}

// 后端直接给出的中文提示原样展示；只有「不在翻译表里的非中文」才算漏网的英文技术文案
const HAS_CJK = /[\u3400-\u9fff]/
// http 适配器超时是 ECONNABORTED，fetch 适配器是 ETIMEDOUT
const isTimeout = (err: AxiosError) =>
  err.code === "ECONNABORTED" || err.code === "ETIMEDOUT"

// 提取并翻译后端错误信息；只对 AxiosError 生效，非 HTTP 错误（JS 异常、
// chunk 加载失败等）由调用方（如 ErrorComponent）自行分流展示
export function extractErrorMessage(err: unknown): string {
  if (err instanceof AxiosError && isTimeout(err)) {
    return "请求超时，请稍后重试。"
  }
  if (!(err instanceof AxiosError) || !err.response) {
    return "网络请求失败，请检查网络后重试。"
  }

  // FastAPI 的错误体：HTTPException 是 string，422 校验错误是 {msg} 数组
  const body = err.response.data as
    | { detail?: string | Array<{ msg: string }> }
    | undefined
  const errDetail = body?.detail
  if (Array.isArray(errDetail) && errDetail.length > 0) {
    const translated = translateErrorMessage(errDetail[0].msg)
    // Pydantic 的默认校验文案是英文技术描述（String should have at least 8 characters…），
    // 直接透出用户看不懂；没翻译、也不是后端给的中文时收敛成通用提示
    if (translated !== errDetail[0].msg || HAS_CJK.test(translated)) {
      return translated
    }
    return VALIDATION_ERROR_MESSAGE
  }
  return typeof errDetail === "string"
    ? translateErrorMessage(errDetail)
    : "操作失败，请稍后重试。"
}

export const handleError = function (
  this: (msg: string) => void,
  err: unknown,
) {
  const errorMessage = extractErrorMessage(err)
  this(errorMessage)
}

export const getInitials = (name: string): string => {
  return name
    .split(" ")
    .slice(0, 2)
    .map((word) => word[0])
    .join("")
    .toUpperCase()
}

const ERROR_MESSAGE_TRANSLATIONS: Record<string, string> = {
  "Could not validate credentials": "登录凭证无效",
  "Incorrect email or password": "邮箱或密码错误",
  "Incorrect password": "密码错误",
  "Inactive user": "账号未启用",
  "User not found": "用户不存在",
  "The user doesn't have enough privileges": "你没有执行此操作的权限",
  "The user with this id does not exist in the system": "用户不存在",
  "The user with this email already exists in the system.": "该邮箱已注册",
  "User with this email already exists": "该邮箱已注册",
  "Open user registration is forbidden on this server":
    "当前服务器未开放用户注册",
  "Super users are not allowed to delete themselves":
    "超级管理员不能删除自己的账号",
  "New password cannot be the same as the current one":
    "新密码不能与当前密码相同",
  "Password updated successfully": "密码修改成功",
  "User updated successfully": "用户信息更新成功",
  "User deleted successfully": "用户删除成功",
  "Invalid token": "链接无效或已过期",
  "Too many requests": "请求过于频繁，请稍后再试",
  "The user with this email already exists in the system": "该邮箱已注册",
  "Administrators cannot revoke their own admin access or deactivate themselves":
    "管理员不能取消自己的管理员权限或停用自己",
  "Administrators have immutable full access": "管理员拥有不可变更的全部权限",
  "Role not found": "角色不存在",
  "Unknown role": "角色不存在",
  "Role name already exists": "角色名称已存在",
  "Role name cannot be blank": "角色名称不能为空",
  "Unknown or administrator-only permission": "包含未知或仅管理员可用的权限",
  "Permission catalog is not initialized": "权限目录未初始化，请联系管理员",
  "Unknown permission": "未知的权限",
  "Permission denied": "没有权限执行此操作",
  "Session has been revoked": "会话已被撤销，请重新登录",
}
