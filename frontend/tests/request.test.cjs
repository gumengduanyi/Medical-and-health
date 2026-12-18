const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

function load(file, context, names) {
  const source = fs.readFileSync(path.join(__dirname, '..', file), 'utf8')
    .replace(/^import .*$/gm, '').replace(/^export /gm, '')
  vm.runInNewContext(source + '\nthis.api = { ' + names + ' }', context)
  return context.api
}

function client(transport, { failRefreshStorage = false } = {}) {
  const storage = new Map()
  const store = load('store/user.js', {
    STORAGE_KEYS: { authToken: 'token', refreshToken: 'refresh', currentUser: 'user' },
    getStorage: (key, fallback) => storage.get(key) || fallback,
    setStorage: (key, value) => {
      if (failRefreshStorage && value === 'new') return false
      storage.set(key, value)
      return true
    },
    removeStorage: key => storage.delete(key)
  }, 'setAuthSession, setRefreshedAuthSession, getAuthSessionRevision, getAuthToken, getRefreshToken, clearAuthSession, getActiveMemberId, selectHealthMember')
  store.setAuthSession({ token: 'old', refreshToken: 'old-refresh', user: { id: 'owner' } })
  store.selectHealthMember('child')
  const events = []
  const context = {
    ...store,
    API_CONFIG: { baseURL: 'https://api.fixture/api', timeout: 100, uploadTimeout: 100 },
    assertNetworkAvailable() {},
    setTimeout: callback => { queueMicrotask(callback); return 0 },
    uni: {
      request: options => transport('request', options),
      uploadFile: options => transport('upload', options),
      downloadFile: options => transport('download', options),
      $emit: event => events.push(event)
    }
  }
  return { ...load('services/request.js', context, 'request, uploadFile, downloadFile'), store, events, storage }
}

function refreshed() {
  return { token: 'new', refreshToken: 'new-refresh', user: { id: 'owner' } }
}

test('parallel expired requests refresh once and retain the selected member', async () => {
  let refreshes = 0
  const calls = []
  const api = client((kind, options) => {
    calls.push(options)
    if (options.url.endsWith('/auth/refresh')) {
      refreshes++
      assert.equal(options.header.Authorization, undefined)
      assert.equal(options.header['X-Health-Member'], undefined)
      queueMicrotask(() => options.success({ statusCode: 200, data: refreshed() }))
    } else if (options.header.Authorization === 'Bearer old') {
      options.success({ statusCode: 401, data: { detail: 'expired' } })
    } else {
      assert.equal(options.header['X-Health-Member'], 'child')
      options.success({ statusCode: 200, data: { ok: true } })
    }
  })
  const results = await Promise.all([api.request({ url: '/reports' }), api.request({ url: '/medicines' })])
  assert.equal(refreshes, 1)
  assert.equal(results.every(result => result.ok), true)
  assert.equal(api.store.getAuthToken(), 'new')
  assert.equal(api.store.getRefreshToken(), 'new-refresh')
  assert.equal(api.store.getActiveMemberId(), 'child')
  assert.equal(api.storage.get('refresh'), 'new-refresh')
})

test('uploads and private downloads retry authentication once', async () => {
  for (const operation of ['uploadFile', 'downloadFile']) {
    let attempts = 0
    const api = client((kind, options) => {
      if (options.url.endsWith('/auth/refresh')) options.success({ statusCode: 200, data: refreshed() })
      else {
        attempts++
        if (attempts === 1) options.success({ statusCode: 401 })
        else options.success({ statusCode: 200, data: '{"filename":"ok"}', tempFilePath: '/local/result' })
      }
    })
    const result = await api[operation]({ url: '/api/upload/assets/file', filePath: '/local/upload' })
    assert.equal(attempts, 2)
    if (operation === 'uploadFile') assert.equal(result.filename, 'ok')
    else assert.equal(result, '/local/result')
  }
})

test('refresh rejection clears the session once but temporary failure does not log out', async () => {
  for (const statusCode of [401, 503]) {
    const api = client((kind, options) => options.success({
      statusCode: options.url.endsWith('/auth/refresh') ? statusCode : 401,
      data: { detail: 'fixture failure' }
    }))
    await assert.rejects(api.request({ url: '/reports' }), error => error.statusCode === statusCode)
    assert.equal(Boolean(api.store.getAuthToken()), statusCode !== 401)
    assert.equal(api.events.length, statusCode === 401 ? 1 : 0)
  }
})

test('account change during refresh never restores the old session', async () => {
  let complete
  const api = client((kind, options) => {
    if (options.url.endsWith('/auth/refresh')) complete = options.success
    else options.success({ statusCode: 401 })
  })
  const pending = api.request({ url: '/reports' })
  await new Promise(resolve => setImmediate(resolve))
  api.store.setAuthSession({ token: 'other', refreshToken: 'other-refresh', user: { id: 'other' } })
  complete({ statusCode: 200, data: refreshed() })
  await assert.rejects(pending, error => error.code === 'SCOPE_CHANGED')
  assert.equal(api.store.getAuthToken(), 'other')
  assert.equal(api.store.getRefreshToken(), 'other-refresh')
})

test('late success after another request refreshes remains in the same account scope', async () => {
  let complete
  const api = client((kind, options) => {
    if (options.url.endsWith('/slow')) complete = options.success
    else if (options.url.endsWith('/auth/refresh')) options.success({ statusCode: 200, data: refreshed() })
    else options.success({ statusCode: options.header.Authorization === 'Bearer old' ? 401 : 200, data: {} })
  })
  const pending = api.request({ url: '/slow' })
  await api.request({ url: '/fast' })
  complete({ statusCode: 200, data: { sameMember: true } })
  assert.equal((await pending).sameMember, true)
})

test('public login failures do not clear a signed-in session and 429 retains retry timing', async () => {
  let statusCode = 401
  const api = client((kind, options) => options.success({ statusCode, header: { 'Retry-After': '12' }, data: {} }))
  await assert.rejects(api.request({ url: '/auth/wechat-login', useAuth: false }), error => error.statusCode === 401)
  assert.equal(api.store.getAuthToken(), 'old')
  statusCode = 429
  await assert.rejects(api.request({ url: '/ai/chat' }), error => error.statusCode === 429 && error.retryAfter === 12)
})

test('authenticated requests reject external origins before sending any credentials', async () => {
  const api = client(() => assert.fail('external request must not be sent'))
  await assert.rejects(api.downloadFile({ url: 'https://other.fixture/file' }), error => /不能向其他服务/.test(error.message))
})

test('refresh storage failure explicitly asks for login instead of becoming a scope-change error', async () => {
  const api = client((kind, options) => options.success({
    statusCode: options.url.endsWith('/auth/refresh') ? 200 : 401,
    data: options.url.endsWith('/auth/refresh') ? refreshed() : {}
  }), { failRefreshStorage: true })
  await assert.rejects(api.request({ url: '/reports' }), error => error.code === 'AUTH_STORAGE_ERROR' && /无法保存登录凭证/.test(error.message))
  assert.equal(api.store.getAuthToken(), '')
  assert.equal(api.storage.has('token'), false)
})
