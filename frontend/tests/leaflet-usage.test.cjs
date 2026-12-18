const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

function load(deps = {}, medicine = {}) {
  const source = fs.readFileSync(path.join(__dirname, '../mixins/leafletUsage.js'), 'utf8')
    .replace(/^import .*$/gm, '').replace('export default', 'module.exports =')
  const calls = { discover: [], preview: [] }
  const ctx = { module: { exports: {} },
    discoverLeaflet: async payload => {
      calls.discover.push(payload)
      return deps.discover ? deps.discover(payload) : { source_links: [{ title: 'Official source', url: 'https://www.medicines.org.uk/example/pil' }] }
    },
    previewLeafletSourceApi: async payload => {
      calls.preview.push(payload)
      return deps.preview ? deps.preview(payload) : matched(payload)
    }
  }
  vm.runInNewContext(source, ctx)
  const def = ctx.module.exports
  const x = { ...def.data(), ...def.methods, leafletSourceLinks: [], medicine: {
    name: 'Example', specification: '10mg', manufacturer: 'Example Pharma',
    approval_number: '', dose: '', ...medicine
  } }
  for (const [name, getter] of Object.entries(def.computed)) {
    Object.defineProperty(x, name, { get: () => getter.call(x) })
  }
  return { x, calls, def }
}

function matched(payload, changes = {}) {
  return { genericName: payload.genericName, sourceUrl: payload.sourceUrl, sourceTitle: 'Official source',
    identityStatus: 'verified', matchedFields: ['通用名', '规格', '厂家'], missingFields: [],
    conflictingFields: [], sections: { 用法用量: 'Fixture leaflet usage, not a personal prescription' }, ...changes }
}

function deferred() {
  let resolve
  const promise = new Promise(done => { resolve = done })
  return { promise, resolve }
}

test('verified usage is a display-only fallback, never personal dose or saved leaflet draft', async () => {
  const { x, calls } = load()
  const original = JSON.stringify(x.medicine)
  await x.lookupLeafletUsage()
  assert.equal(calls.discover.length, 1)
  assert.equal(calls.preview.length, 1)
  assert.equal(x.leafletUsageFallback.text, 'Fixture leaflet usage, not a personal prescription')
  assert.equal(x.leafletUsageFallback.sourceUrl, 'https://www.medicines.org.uk/example/pil')
  assert.equal(JSON.stringify(x.medicine), original)
  assert.equal(x.leafletUsageLoading, false)
  assert.equal(x.leafletUsageError, '')
  assert.equal(x.leafletSections, undefined)
  assert.equal(x.leafletSourcePreview, undefined)
})

test('personal instructions always win including when entered while request is in progress', async () => {
  const gate = deferred()
  const { x } = load({ preview: async payload => { await gate.promise; return matched(payload) } })
  const running = x.lookupLeafletUsage()
  x.medicine.dose = 'User-entered personal instructions'
  gate.resolve()
  await running
  assert.equal(x.leafletUsageFallback, null)
  assert.equal(x.medicine.dose, 'User-entered personal instructions')
  x.medicine.dose = '  '
  assert.equal(x.leafletUsageFallback.sourceTitle, 'Official source')
})

for (const field of ['specification', 'manufacturer']) {
  test(`missing ${field} searches links but does not show unverified usage`, async () => {
    const { x, calls } = load({}, { [field]: '' })
    await x.lookupLeafletUsage()
    assert.equal(calls.discover.length, 1)
    assert.equal(calls.preview.length, 0)
    assert.equal(x.leafletUsageFallback, null)
    assert.match(x.leafletUsageError, /补全.*规格和厂家/)
  })
}

for (const [label, change] of [
  ['conflict', { identityStatus: 'conflict', conflictingFields: ['厂家'] }],
  ['unverified', { identityStatus: 'unverified' }],
  ['missing manufacturer match', { matchedFields: ['通用名', '规格'] }],
  ['contradictory missing field', { missingFields: ['厂家'] }],
  ['wrong name', { genericName: 'Other medicine' }],
  ['empty usage', { sections: {} }],
  ['empty text', { sections: { 用法用量: '   ' } }],
  ['insecure source', { sourceUrl: 'http://example.test/pil' }],
  ['missing conflict evidence', { conflictingFields: undefined }],
  ['missing identity completeness evidence', { missingFields: undefined }]
]) {
  test(`${label} does not become a dosage fallback`, async () => {
    const { x } = load({ preview: payload => matched(payload, change) })
    await x.lookupLeafletUsage()
    assert.equal(x.leafletUsageFallback, null)
    assert.equal(x.medicine.dose, '')
    assert.match(x.leafletUsageError, /未找到.*均匹配/)
  })
}

test('partial status is acceptable only when all three requested identity fields match', async () => {
  const { x } = load({ preview: payload => matched(payload, { identityStatus: 'partial', missingFields: ['批准文号'] }) })
  await x.lookupLeafletUsage()
  assert.ok(x.leafletUsageFallback)
})

test('supplied approval number also requires a source match', async () => {
  const { x, calls } = load({}, { approval_number: 'TEST123' })
  await x.lookupLeafletUsage()
  assert.equal(calls.preview[0].approvalNumber, 'TEST123')
  assert.equal(x.leafletUsageFallback, null)
  assert.ok(x.leafletUsageError)
})

test('tries at most three unique HTTPS sources and explicitly reports read failures', async () => {
  const url = n => `https://www.medicines.org.uk/example/${n}/pil`
  const { x, calls } = load({ discover: () => ({ source_links: [
    { url: url(1) }, { url: url(1) }, { url: 'http://insecure.test' }, null,
    { url: url(2) }, { url: url(3) }, { url: url(4) }
  ] }), preview: () => { throw new Error('Reader unavailable') } })
  await x.lookupLeafletUsage()
  assert.deepEqual(calls.preview.map(p => p.sourceUrl), [url(1), url(2), url(3)])
  assert.equal(x.leafletUsageFallback, null)
  assert.match(x.leafletUsageError, /来源读取失败/)
  assert.equal(x.leafletUsageLoading, false)
})

test('skips a conflicting source and uses the next fully matched source', async () => {
  let count = 0
  const { x, calls } = load({
    discover: () => ({ source_links: [{ url: 'https://www.medicines.org.uk/a/pil' }, { url: 'https://www.medicines.org.uk/b/pil' }] }),
    preview: payload => matched(payload, ++count === 1 ? { identityStatus: 'conflict', conflictingFields: ['规格'] } : {})
  })
  await x.lookupLeafletUsage()
  assert.equal(calls.preview.length, 2)
  assert.equal(x.leafletUsageFallback.sourceUrl, 'https://www.medicines.org.uk/b/pil')
})

test('missing sources and discovery failures remain explicit, not generated use instructions', async () => {
  for (const discover of [() => ({ source_links: [] }), () => { throw new Error('Search unavailable') }]) {
    const { x, calls } = load({ discover })
    await x.lookupLeafletUsage()
    assert.equal(calls.preview.length, 0)
    assert.equal(x.leafletUsageFallback, null)
    assert.ok(x.leafletUsageError)
    assert.equal(x.leafletUsageLoading, false)
  }
})

test('editing identity invalidates the visible result immediately', async () => {
  const { x, def } = load()
  await x.lookupLeafletUsage()
  assert.ok(x.leafletUsageFallback)
  x.medicine.specification = '20mg'
  assert.equal(x.leafletUsageFallback, null)
  def.watch.leafletUsageIdentityKey.call(x, x.leafletUsageIdentityKey)
  assert.equal(x.leafletUsage, null)
  assert.equal(x.leafletUsageLoading, false)
})

test('queued Vue identity watcher does not cancel a lookup started by the same OCR fill', async () => {
  const gate = deferred()
  const { x, def } = load({ preview: async payload => { await gate.promise; return matched(payload) } })
  x.medicine.name = 'New OCR medicine'
  const run = x.lookupLeafletUsage()
  def.watch.leafletUsageIdentityKey.call(x, x.leafletUsageIdentityKey)
  gate.resolve()
  await run
  assert.ok(x.leafletUsageFallback)
})

test('late previous lookup cannot overwrite the newer medicine or loading state', async () => {
  const old = deferred()
  const { x } = load({ preview: async payload => {
    if (payload.genericName === 'Example') await old.promise
    return matched(payload)
  } })
  const first = x.lookupLeafletUsage()
  await Promise.resolve()
  x.medicine.name = 'New medicine'
  const second = x.lookupLeafletUsage()
  await second
  const latest = x.leafletUsage
  old.resolve()
  await first
  assert.equal(x.leafletUsage, latest)
  assert.equal(x.leafletUsageLoading, false)
  assert.equal(x.leafletUsageError, '')
})

test('reset and page unload invalidate pending source responses', async () => {
  for (const unload of [false, true]) {
    const gate = deferred()
    const { x, def } = load({ preview: async payload => { await gate.promise; return matched(payload) } })
    const run = x.lookupLeafletUsage()
    await Promise.resolve()
    if (unload) def.onUnload.call(x)
    else x.resetLeafletUsage()
    gate.resolve()
    await run
    assert.equal(x.leafletUsage, null)
    assert.equal(x.leafletUsageLoading, false)
  }
})

test('late discovery after reset cannot replace current source links or start reading', async () => {
  const gate = deferred()
  const { x, calls } = load({ discover: () => gate.promise })
  const run = x.lookupLeafletUsage()
  x.resetLeafletUsage()
  x.leafletSourceLinks = [{ url: 'https://www.medicines.org.uk/new/pil' }]
  gate.resolve({ source_links: [{ url: 'https://www.medicines.org.uk/old/pil' }] })
  await run
  assert.equal(calls.preview.length, 0)
  assert.equal(x.leafletSourceLinks[0].url, 'https://www.medicines.org.uk/new/pil')
  assert.equal(x.leafletUsageLoading, false)
})

test('source read failure does not prevent trying a later matched source', async () => {
  const { x, calls } = load({
    discover: () => ({ source_links: [{ url: 'https://www.medicines.org.uk/failed/pil' }, { url: 'https://www.medicines.org.uk/matched/pil' }] }),
    preview: payload => {
      if (payload.sourceUrl.includes('/failed/')) throw new Error('Reader unavailable')
      return matched(payload)
    }
  })
  await x.lookupLeafletUsage()
  assert.equal(calls.preview.length, 2)
  assert.equal(x.leafletUsageFallback.sourceUrl, 'https://www.medicines.org.uk/matched/pil')
  assert.equal(x.leafletUsageError, '')
})

test('fallback component only displays when personal instructions are blank', () => {
  const source = fs.readFileSync(path.join(__dirname, '../components/LeafletUsageFallback.vue'), 'utf8')
  const script = source.split('<script>')[1].split('</script>')[0].replace('export default', 'module.exports =')
  const ctx = { module: { exports: {} } }
  vm.runInNewContext(script, ctx)
  const visible = ctx.module.exports.computed.visible
  assert.equal(visible.call({ personalDose: '', usage: { text: 'Fixture' }, loading: false, error: '' }), true)
  assert.equal(visible.call({ personalDose: '   ', usage: null, loading: true, error: '' }), true)
  assert.equal(visible.call({ personalDose: 'Personal instructions', usage: { text: 'Fixture' }, loading: false, error: '' }), false)
  assert.equal(visible.call({ personalDose: '', usage: null, loading: false, error: '' }), false)
  assert.match(source, /非个人医嘱/)
  assert.match(source, /AI 转述摘要/)
  assert.doesNotMatch(source, /v-html|v-model|medicine\.dose\s*=/)
})
