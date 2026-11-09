const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

function loadRouter({ stack, failBack = false, failSwitch = false }) {
  const source = fs.readFileSync(path.join(__dirname, '../utils/router.js'), 'utf8')
    .replace(/^import .*$/gm, '')
    .replace(/^export /gm, '')
  const calls = []
  const context = {
    TAB_ROUTE_LIST: [],
    getCurrentPages: () => stack,
    uni: {
      navigateBack(options) { calls.push(['back', options.delta]); if (failBack) options.fail() },
      switchTab(options) { calls.push(['tab', options.url]); if (failSwitch) options.fail() },
      reLaunch(options) { calls.push(['launch', options.url]) }
    }
  }
  vm.runInNewContext(source + '\nthis.safeNavigateBack = safeNavigateBack', context)
  return { safeNavigateBack: context.safeNavigateBack, calls }
}

test('safe back uses history then falls back to requested tab when navigation fails', () => {
  const router = loadRouter({ stack: [{ route: 'pages/index/index' }, { route: 'pages-sub/example' }], failBack: true })
  router.safeNavigateBack('/pages/medication/medication')
  assert.deepEqual(router.calls, [['back', 1], ['tab', '/pages/medication/medication']])
})

test('safe back replaces to home if there is no navigation history', () => {
  const router = loadRouter({ stack: [], failSwitch: true })
  router.safeNavigateBack()
  assert.deepEqual(router.calls, [['tab', '/pages/index/index'], ['launch', '/pages/index/index']])
})
