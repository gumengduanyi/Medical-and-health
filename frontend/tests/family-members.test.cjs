const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

function load(file, context, names) {
  const source = fs.readFileSync(path.join(__dirname, '..', file), 'utf8')
    .replace(/^import .*$/gm, '').replace(/^export /gm, '')
  vm.runInNewContext(source + String.fromCharCode(10) + 'this.result = { ' + names + ' }', context)
  return context.result
}

test('member selection resets on logout and cannot survive an account change', () => {
  const store = load('store/user.js', {
    getStorage: (_, fallback) => fallback, setStorage() {}, removeStorage() {},
    STORAGE_KEYS: { authToken: 'token', currentUser: 'user' }
  }, 'setAuthSession, getActiveMemberId, selectHealthMember, clearAuthSession')
  assert.throws(() => store.selectHealthMember('child'), /请先登录/)
  store.setAuthSession({ token: 'one', user: { id: 'a' } })
  store.selectHealthMember('child')
  assert.equal(store.getActiveMemberId(), 'child')
  store.setAuthSession({ token: 'two', user: { id: 'b' } })
  assert.equal(store.getActiveMemberId(), '')
  store.selectHealthMember('parent')
  store.clearAuthSession()
  assert.equal(store.getActiveMemberId(), '')
})

test('requests and uploads carry member headers and reject stale responses', async () => {
  let selected = 'self'
  const pending = []
  const client = load('services/request.js', {
    API_CONFIG: { baseURL: 'http://fixture/api', timeout: 100, uploadTimeout: 200 },
    clearAuthSession() {}, getAuthToken: () => 'token', getActiveMemberId: () => selected,
    getAuthSessionRevision: () => 0, getRefreshToken: () => '', assertNetworkAvailable() {},
    uni: { request: options => pending.push(options), uploadFile: options => pending.push(options) }
  }, 'request, uploadFile')
  const first = client.request({ url: '/reports' })
  assert.equal(pending[0].header['X-Health-Member'], 'self')
  const rejection = assert.rejects(first, error => error.code === 'SCOPE_CHANGED')
  selected = 'child'
  pending[0].success({ statusCode: 200, data: ['old member data'] })
  await rejection
  const upload = client.uploadFile({ url: '/upload/photo', filePath: 'fixture' })
  assert.equal(pending[1].header['X-Health-Member'], 'child')
  const uploadRejection = assert.rejects(upload, error => error.code === 'SCOPE_CHANGED')
  selected = 'self'
  pending[1].success({ statusCode: 200, data: '{}' })
  await uploadRejection
})

test('family page is registered under its actual subpackage source path', () => {
  const pages = JSON.parse(fs.readFileSync(path.join(__dirname, '../pages.json'), 'utf8'))
  const familyPackage = pages.subPackages.find(item => item.root === 'pages-sub')
  assert.equal(familyPackage.pages.some(page => page.path === 'family_members/family_members'), true)
  assert.equal(pages.pages.some(page => page.path === 'family_members/family_members'), false)
  const mine = fs.readFileSync(path.join(__dirname, '../pages/mine/mine.vue'), 'utf8')
  assert.match(mine, /\/pages-sub\/family_members\/family_members/)
})

test('public requests attach neither member selection nor auth token', async () => {
  const calls = []
  const client = load('services/request.js', {
    API_CONFIG: { baseURL: 'http://fixture/api' }, getAuthToken: () => 'token',
    getActiveMemberId: () => 'child', clearAuthSession() {},
    getAuthSessionRevision: () => 0, getRefreshToken: () => '', assertNetworkAvailable() {},
    uni: { request(options) { calls.push(options); options.success({ statusCode: 200, data: {} }) } }
  }, 'request')
  await client.request({ url: '/auth/wechat-login', useAuth: false })
  assert.equal(calls[0].header.Authorization, undefined)
  assert.equal(calls[0].header['X-Health-Member'], undefined)
})
