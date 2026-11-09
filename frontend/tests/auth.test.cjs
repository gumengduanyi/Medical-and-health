const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const path = require('node:path')

function loadAuth(isDevelopment, request) {
  const source = fs.readFileSync(path.join(__dirname, '../services/modules/auth.service.js'), 'utf8')
    .replace(/^import .*$/gm, '')
    .replace(/^export /gm, '')
  const session = []
  const context = {
    API_ENDPOINTS: { auth: { wechatLogin: '/auth/wechat-login' } },
    IS_DEVELOPMENT: isDevelopment,
    request,
    setAuthSession: (value) => session.push(value),
    clearAuthSession() {},
    setCurrentUser() {},
    uni: { login: ({ success }) => success({ code: 'wx-code' }) }
  }
  vm.runInNewContext(source + '\nthis.auth = { loginWithWechat, loginWithTestAccount }', context)
  return { ...context.auth, session }
}

test('development test login uses the existing account and persists its token', async () => {
  const user = { id: 'user_2d18df539da0b7e5cc043855', nickname: '测试' }
  const calls = []
  const auth = loadAuth(true, async (options) => { calls.push(options); return { token: 'issued-token', user } })
  await auth.loginWithTestAccount()
  assert.equal(calls[0].url, '/auth/wechat-login')
  assert.equal(calls[0].data.code, 'test-account-20261031')
  assert.equal(calls[0].useAuth, false)
  assert.equal(auth.session[0].token, 'issued-token')
  assert.equal(auth.session[0].user.id, user.id)
})

test('production cannot invoke development test login', async () => {
  let calls = 0
  const auth = loadAuth(false, async () => { calls++ })
  await assert.rejects(auth.loginWithTestAccount(), /仅限开发环境/)
  assert.equal(calls, 0)
})

test('unrecognized account or absent token never becomes a session', async () => {
  for (const response of [
    { token: 'issued-token', user: { id: 'other' } },
    { user: { id: 'user_2d18df539da0b7e5cc043855' } }
  ]) {
    const auth = loadAuth(true, async () => response)
    await assert.rejects(auth.loginWithTestAccount(), /身份验证失败/)
    assert.equal(auth.session.length, 0)
  }
})

test('WeChat login saves a valid session', async () => {
  const auth = loadAuth(false, async (options) => {
    assert.equal(options.data.code, 'wx-code')
    return { token: 'wechat-token', user: { id: 'wx-user' } }
  })
  await auth.loginWithWechat()
  assert.equal(auth.session[0].user.id, 'wx-user')
})
