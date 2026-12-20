const assert = require('node:assert/strict')
const { test } = require('node:test')

test('custom header centers on the WeChat capsule and reserves space for it', async () => {
  const { navigationLayout } = await import('../utils/navigation-layout.js')
  const layout = navigationLayout({
    getWindowInfo: () => ({ statusBarHeight: 47, windowWidth: 390 }),
    getMenuButtonBoundingClientRect: () => ({ top: 54, left: 296, right: 382, width: 86, height: 32 })
  })
  assert.equal(layout.status + layout.row / 2, 54 + 32 / 2)
  assert.equal(390 - layout.reserve, 296 - 8)
})

test('custom header falls back to a visible status area and unavailable capsule', async () => {
  const { navigationLayout } = await import('../utils/navigation-layout.js')
  const layout = navigationLayout({
    getWindowInfo: () => ({ statusBarHeight: 0, windowWidth: 320 }),
    getSystemInfoSync: () => ({ statusBarHeight: 0, windowWidth: 320 }),
    getMenuButtonBoundingClientRect: () => ({ top: 0, left: 0, right: 0, width: 0, height: 0 })
  })
  assert.deepEqual(layout, { status: 20, row: 44, reserve: 0 })
})

test('custom header uses legacy system info when window info omits the status height', async () => {
  const { navigationLayout } = await import('../utils/navigation-layout.js')
  const layout = navigationLayout({
    getWindowInfo: () => ({ statusBarHeight: 0, windowWidth: 320 }),
    getSystemInfoSync: () => ({ statusBarHeight: 47, windowWidth: 320 })
  })
  assert.equal(layout.status, 47)
})
