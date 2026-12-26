import assert from "node:assert/strict"
import { test } from "node:test"
import {
  AxiosError,
  AxiosHeaders,
  type InternalAxiosRequestConfig,
} from "axios"

import { extractErrorMessage, getInitials, handleError } from "../src/utils"

function axiosError(status: number, detail?: unknown) {
  // 完整的 config / response：axios 的类型要求 headers 等字段齐全，测试桩不能只给 {}
  const config: InternalAxiosRequestConfig = { headers: new AxiosHeaders() }
  return new AxiosError(
    `Request failed with status ${status}`,
    String(status),
    config,
    null,
    {
      status,
      data: detail ? { detail } : {},
      statusText: "",
      headers: {},
      config,
    },
  )
}

test("非 AxiosError / 无响应体回退网络异常提示", () => {
  assert.equal(
    extractErrorMessage(new Error("boom")),
    "网络请求失败，请检查网络后重试。",
  )
  assert.equal(extractErrorMessage(null), "网络请求失败，请检查网络后重试。")
})

test("string 型 detail 命中中英文案翻译", () => {
  const err = axiosError(400, "Incorrect email or password")
  assert.equal(extractErrorMessage(err), "邮箱或密码错误")
})

test("422 detail 数组：首条 msg 命中翻译表就用翻译文案，第二条不参与取值", () => {
  const err = axiosError(422, [
    { msg: "Incorrect password", type: "value_error" },
    { msg: "field required", type: "missing" },
  ])
  assert.equal(extractErrorMessage(err), "密码错误")
})

test("422 detail 数组：未翻译的英文技术文案不透出，收敛成通用提示", () => {
  const err = axiosError(422, [
    {
      msg: "Value error, some untranslated validation message",
      type: "value_error",
    },
  ])
  assert.equal(extractErrorMessage(err), "提交的信息有误，请检查后重试")
})

test("422 detail 数组：后端直接给的中文提示原样展示", () => {
  const err = axiosError(422, [
    { msg: "密码过于常见，请换一个更难猜的密码", type: "value_error" },
  ])
  assert.equal(extractErrorMessage(err), "密码过于常见，请换一个更难猜的密码")
})

test("注册时邮箱已存在（后端文案无句点）也有中文提示", () => {
  const err = axiosError(
    400,
    "The user with this email already exists in the system",
  )
  assert.equal(extractErrorMessage(err), "该邮箱已注册")
})

test("超时给出超时文案，而不是笼统的网络异常", () => {
  const err = new AxiosError("timeout", "ECONNABORTED")
  assert.equal(extractErrorMessage(err), "请求超时，请稍后重试。")
})

test("未命中翻译表的英文 string detail 原样返回", () => {
  const err = axiosError(500, "some unknown backend message")
  assert.equal(extractErrorMessage(err), "some unknown backend message")
})

test("空 detail 回退通用操作失败提示", () => {
  const err = axiosError(500)
  assert.equal(extractErrorMessage(err), "操作失败，请稍后重试。")
})

test("handleError 以 this 回调下发翻译后文案", () => {
  let captured = ""
  const bound = handleError.bind((msg: string) => {
    captured = msg
  })
  bound(axiosError(400, "Incorrect email or password"))
  assert.equal(captured, "邮箱或密码错误")
})

test("getInitials 取前两个单词首字母并大写", () => {
  assert.equal(getInitials("Ada Lovelace"), "AL")
  assert.equal(getInitials("bob"), "B")
  assert.equal(getInitials("grace hopper"), "GH")
})
