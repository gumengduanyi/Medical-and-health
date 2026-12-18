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

test('network monitoring registers once, reports offline transitions and allows recovery', () => {
  let callback
  let registrations = 0
  const toasts = []
  const api = load('services/network.js', { uni: {
    onNetworkStatusChange(handler) { callback = handler; registrations++ },
    getNetworkType({ success }) { success({ networkType: 'wifi' }) },
    showToast(value) { toasts.push(value.title) }
  } }, 'startNetworkMonitoring, assertNetworkAvailable')
  api.startNetworkMonitoring()
  api.startNetworkMonitoring()
  assert.equal(registrations, 1)
  callback({ isConnected: false })
  callback({ isConnected: false })
  assert.equal(toasts.length, 1)
  assert.throws(api.assertNetworkAvailable, error => error.code === 'NETWORK_OFFLINE')
  callback({ isConnected: true })
  api.assertNetworkAvailable()
})

test('OCR scales only oversized copies to 2400px without changing aspect ratio or input path', async () => {
  const operations = []
  const sizes = { original: { width: 6000, height: 4000 }, copy: { width: 2400, height: 1600 }, small: { width: 1000, height: 1500 } }
  const api = load('utils/ocr-image.js', { API_CONFIG: { ocrMaxSide: 2400 }, uni: {
    getImageInfo({ src, success }) { success(sizes[src]) },
    compressImage(options) { operations.push(options); options.success({ tempFilePath: 'copy' }) },
    showToast() { assert.fail('valid image should not require fallback') }
  } }, 'prepareOcrImage')
  assert.equal(await api.prepareOcrImage('original'), 'copy')
  assert.equal(operations[0].src, 'original')
  assert.equal(operations[0].compressedWidth, 2400)
  assert.equal(operations[0].compressedHeight, 1600)
  assert.equal(operations[0].quality, 90)
  assert.equal(await api.prepareOcrImage('small'), 'small')
  assert.equal(operations.length, 1)
})

test('unsupported or failed image processing explicitly reports use of original', async () => {
  for (const supported of [true, false]) {
    const notices = []
    const warnings = []
    const api = load('utils/ocr-image.js', {
      console: { warn: message => warnings.push(message) }, API_CONFIG: { ocrMaxSide: 2400 },
      uni: {
        ...(supported ? { getImageInfo: ({ fail }) => fail({ errMsg: 'unavailable' }), compressImage() {} } : {}),
        showToast: value => notices.push(value.title)
      }
    }, 'prepareOcrImage')
    assert.equal(await api.prepareOcrImage('original'), 'original')
    assert.equal(notices.length, 1)
    assert.equal(warnings.length, 1)
  }
})
