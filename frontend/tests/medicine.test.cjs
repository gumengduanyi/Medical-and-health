const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const path = require('node:path')
function load(file, deps = {}) {
  const source = fs.readFileSync(path.join(__dirname, '..', file), 'utf8')
  const script = source.match(/<script>([\s\S]*?)<\/script>/)[1].replace(/^import .*$/gm, '').replace('export default', 'module.exports =')
  const ctx = { module: { exports: {} }, uni: {}, FloatingAction: {}, setTimeout, ...deps }
  vm.runInNewContext(script, ctx)
  const def = ctx.module.exports
  const instance = { ...def.data(), ...def.methods }
  for (const [name, getter] of Object.entries(def.computed || {})) Object.defineProperty(instance, name, { get: () => getter.call(instance) })
  return instance
}
const cabinet = 'pages/medication/medication.vue'
const form = 'pages-sub/ocr_scan/ocr_scan.vue'
const detail = 'pages-sub/medicine_detail/medicine_detail.vue'
test('empty cabinet, local filtering and quantity without percentage truncation', () => {
  const x = load(cabinet)
  assert.equal(x.medicines.length, 0)
  x.medicines = [{ name: '药品甲', stock: 160, stock_verified: true, stock_unit: '片' }]
  x.query = '甲'
  assert.equal(x.filteredMedicines.length, 1)
  assert.equal(x.stockLabel(x.medicines[0]), '160 片')
  assert.match(x.stockLabel({ stock: 80 }), /待核对/)
})
test('cabinet summary counts expiry risks and unverified inventory', () => {
  const x = load(cabinet)
  x.medicines = [{ stock_verified: false, stock_unit: '' }, { stock_verified: true, stock_unit: '片' }]
  x.cabinetFindings = [{ code: 'expired' }, { code: 'expiring' }, { code: 'low_stock' }]
  assert.equal(x.riskCount, 2)
  assert.equal(x.unverifiedCount, 1)
  x.setFilter('expired')
  assert.equal(x.filter, 'expired')
})
test('inspection failure preserves loaded list', async () => {
  const x = load(cabinet, { getMedicines: async () => [{ id: 'a' }], inspectCabinet: async () => { throw Error('offline') } })
  await x.loadMedicines()
  assert.equal(x.medicines.length, 1)
  assert.match(x.inspectionError, /核查失败/)
})
test('failed reload clears stale list and allows retry', async () => {
  const x = load(cabinet, { getMedicines: async () => { throw Error('offline') } })
  x.medicines = [{ id: 'old' }]
  await x.loadMedicines()
  assert.equal(x.medicines.length, 0)
  assert.equal(x.loading, false)
  assert.equal(x.loadError, 'offline')
})
test('changed query discards stale RAG result', async () => {
  let resolve
  const x = load(cabinet, { searchMedicineKnowledge: () => new Promise(done => { resolve = done }) })
  x.query = '甲'
  const pending = x.searchKnowledge()
  x.query = '乙'
  x.invalidateSearch()
  resolve({ status: 'ready', results: [{ id: 'old' }] })
  await pending
  assert.equal(x.searchResults.length, 0)
  assert.equal(x.searchState, '')
})
test('form rejects blank name, negative quantity and impossible date', async () => {
  const messages = []
  const x = load(form, { uni: { showToast: item => messages.push(item.title) } })
  x.medicine.name = ' '
  await x.saveMedicine()
  x.medicine.name = '甲'; x.medicine.stock = '-1'
  await x.saveMedicine()
  x.medicine.stock = '20'; x.medicine.stock_unit = '片'; x.medicine.expire = '2027-02-30'
  await x.saveMedicine()
  assert.equal(messages.length, 3)
})
test('edit preserves provenance and explicitly verifies quantity', async () => {
  let saved
  const x = load(form, { getMedicine: async () => ({ id: 'a', name: '甲', dose: '', expire: '', stock: 20, stock_verified: true, stock_unit: '片', image_path: '/old.png' }), updateMedicine: async (id, payload) => { saved = payload }, setTimeout() {}, uni: { showToast() {}, showLoading() {}, hideLoading() {} } })
  x.medicineId = 'a'
  await x.loadMedicine()
  await x.saveMedicine()
  assert.equal(saved.image_path, '/old.png')
  assert.equal(saved.stock_verified, true)
})
test('legacy percentage is never auto-filled as quantity', async () => {
  const x = load(form, { getMedicine: async () => ({ stock: 80, stock_verified: false }) })
  x.medicineId = 'a'
  await x.loadMedicine()
  assert.equal(x.medicine.stock, '')
})
test('restock requires positive integer and refreshes after atomic add', async () => {
  const calls = []
  const x = load(detail, { operationId: () => 'request-1', moveStock: async (id, payload) => { calls.push(payload.quantity); assert.equal(payload.request_id, 'request-1') }, uni: { showToast() {}, showModal: opts => opts.success({ confirm: true }) } })
  x.id = 'a'; x.medicine = { stock: 20, stock_verified: true, stock_unit: '片' }; x.quantity = '0'
  await x.restock()
  assert.equal(calls.length, 0)
  x.quantity = '5'; x.load = async () => { x.medicine.stock = 25; calls.push('refresh') }
  await x.restock()
  assert.deepEqual(calls, [5, 'refresh'])
  assert.equal(x.medicine.stock, 25)
  assert.equal(x.busy, false)
})
test('classification and expiry sorting use backend findings', () => {
  const x = load(cabinet)
  x.medicines = [{ id: 'b', name: '乙', expire: '2028-01-01' }, { id: 'a', name: '甲', expire: '2027-01-01' }]
  x.cabinetFindings = [{ id: 'a', code: 'low_stock' }]
  assert.equal(x.filteredMedicines[0].id, 'a')
  x.filter = 'low_stock'
  assert.equal(x.filteredMedicines.length, 1)
  assert.equal(x.filteredMedicines[0].id, 'a')
})
test('uncertain inventory request reuses operation key on retry', async () => {
  const keys = []
  const x = load(detail, { operationId: () => 'same-key', moveStock: async (id, payload) => { keys.push(payload.request_id); throw Error('timeout') }, uni: { showToast() {}, showModal: opts => opts.success({ confirm: true }) } })
  x.id = 'a'; x.medicine = { stock_verified: true, stock_unit: '片' }; x.quantity = '5'
  await x.restock(); await x.restock()
  assert.deepEqual(keys, ['same-key', 'same-key'])
})
test('plan rejects malformed daily schedule without creating it', async () => {
  let created = false
  const x = load(detail, { createPlan: async () => { created = true }, uni: { showToast() {} } })
  x.medicine = { stock_verified: true, stock_unit: '片' }; x.planTimes = '25:00'; x.planQuantity = '1'; x.planStart = '2026-11-01'
  await x.savePlan()
  assert.equal(created, false)
})
test('management computes real adherence and excludes unusable batch selections', () => {
  const x = load('pages-sub/medicine_manage/medicine_manage.vue')
  x.overview = { adherence: { taken: 1, total: 4 }, plans: [{ id: 'p', medicine_id: 'a' }], groups: [{ id: 'g', batches: [{ id: 'a', stock: 2, stock_verified: true, stock_unit: '片', expire: '2099-01-01' }, { id: 'b', stock: 8, stock_verified: false, stock_unit: '片', expire: '2099-01-01' }] }] }
  assert.equal(x.rateLabel, '25%')
  assert.equal(x.taskBatches({ plan_id: 'p' }).length, 1)
  assert.equal(x.batchOptions({ plan_id: 'p' })[0].id, '')
})
test('management check-in sends selected batch and idempotency key', async () => {
  let payload
  const x = load('pages-sub/medicine_manage/medicine_manage.vue', { operationId: () => 'check-key', checkInPlan: async (id, data) => { payload = data }, uni: { showToast() {}, showModal: opts => opts.success({ confirm: true }) } })
  const task = { plan_id: 'p', date: '2026-11-01', time: '08:00', name: '甲', quantity: 1, unit: '片' }
  x.selectedBatches[x.taskKey(task)] = 'a'
  x.overview = { plans: [{ id: 'p', medicine_id: 'a' }], groups: [{ id: 'g', batches: [{ id: 'a', stock: 2, stock_verified: true, stock_unit: '片', expire: '2099-01-01' }] }] }
  x.load = async () => {}
  await x.checkIn(task)
  assert.equal(payload.batch_id, 'a')
  assert.equal(payload.request_id, 'check-key')
  assert.equal(x.busy, false)
})
test('medicine detail is registered', () => {
  const routes = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'pages.json'), 'utf8'))
  assert.ok(routes.subPackages.some(group => group.pages.some(page => page.path === 'medicine_detail/medicine_detail')))
})
test('new batch entry uses batch endpoint and preserves identity fields', () => {
  const service = fs.readFileSync(path.join(__dirname, '..', 'services/modules/medicine.service.js'), 'utf8')
  const formSource = fs.readFileSync(path.join(__dirname, '..', form), 'utf8')
  const detailSource = fs.readFileSync(path.join(__dirname, '..', detail), 'utf8')
  assert.match(service, /createMedicineBatch[\s\S]*API_ENDPOINTS\.medicine\.batches/)
  assert.match(formSource, /batchOf \? '新建药品批次'/)
  assert.match(formSource, /createMedicineBatch\(this\.batchOf, payload\)/)
  assert.match(detailSource, /@click="createBatch"/)
  assert.match(detailSource, /batchOf=/)
})

test('medicine scan fills blank form fields while keeping quantity and unit editable', async () => {
  let finishScan
  const scanFinished = new Promise(resolve => { finishScan = resolve })
  const x = load(form, {
    scanMedicine: async () => ({
      fields: [
        { label: '药品名称', value: '测试药' },
        { label: '规格', value: '10mg' },
        { label: '有效期', value: '2027-12-10' }
      ],
      confidence: 0.92,
      storedFile: '/uploads/box.png',
      outputDir: '/uploads/ocr/box'
    }),
    discoverLeaflet: async identity => ({
      candidates: [{
        status: 'candidate', title: identity.generic_name, candidate_id: 'candidate-1', content_hash: 'hash-1',
        sections: { 作用功效: '候选功效', 禁忌: '候选禁忌' }, reason: '待审核候选', source_url: 'https://example.test'
      }]
    }),
    uni: {
      chooseImage: options => options.success({ tempFilePaths: ['/tmp/box.png'] }).then(finishScan),
      showLoading() {}, hideLoading() {}, showToast() {}
    }
  })
  x.pageMode = 'medicine'
  x.medicine.stock = ''
  x.chooseAndScan('medicine', '药品信息', ['album'])
  await scanFinished

  assert.equal(x.scanImagePath, '/tmp/box.png')
  assert.equal(x.medicine.name, '测试药')
  assert.equal(x.medicine.imagePath, '/uploads/box.png')
  assert.equal(x.medicine.specification, '10mg')
  assert.equal(x.medicine.expire, '2027-12-10')
  assert.equal(x.medicine.stock, '')
  assert.equal(x.medicine.stock_unit, '')
})

test('medicine form hides duplicate preview and selects unit alongside quantity', () => {
  const source = fs.readFileSync(path.join(__dirname, '..', form), 'utf8')
  assert.match(source, /class="result-card" v-if="scanResult && !isMedicineMode"/)
  assert.match(source, /class="stock-input-row"><input v-model="medicine.stock"[^>]*><picker class="stock-unit-picker"/)
  assert.doesNotMatch(source, /<text class="medicine-form-label">(?:批准文号|批号|库存单位)<\/text>/)
  assert.doesNotMatch(source, /medicine-source-preview/)
  const x = load(form)
  assert.equal(x.medicine.stock_unit, '')
  x.selectStockUnit({ detail: { value: '3' } })
  assert.equal(x.medicine.stock_unit, '盒')
  x.selectStockUnit({ detail: { value: '999' } })
  assert.equal(x.medicine.stock_unit, '盒')
})

test('tab bar icon assets exist in supported dimensions', () => {
  const routes = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'pages.json'), 'utf8'))
  assert.equal(routes.tabBar.list.length, 4)
  for (const item of routes.tabBar.list) {
    for (const iconPath of [item.iconPath, item.selectedIconPath]) {
      const fullPath = path.join(__dirname, '..', iconPath)
      const png = fs.readFileSync(fullPath)
      assert.equal(png.toString('ascii', 1, 4), 'PNG')
      assert.equal(png.readUInt32BE(16), 81)
      assert.equal(png.readUInt32BE(20), 81)
      assert.ok(png.length < 40 * 1024)
    }
  }
})

test('medicine save submits edited candidate leaflet as a pending-review draft', async () => {
  let medicinePayload
  let leafletPayload
  const x = load(form, {
    createMedicine: async payload => { medicinePayload = payload; return { id: 'medicine-1' } },
    importBaikeLeaflet: async payload => { leafletPayload = payload },
    setTimeout() {},
    uni: { showToast() {}, showLoading() {}, hideLoading() {} }
  })
  Object.assign(x.medicine, { name: '测试药', stock: '12', stock_unit: '片', manufacturer: '测试厂家', specification: '10mg' })
  x.leafletCandidate = { status: 'candidate', candidate_id: 'candidate-1', content_hash: 'hash-1' }
  x.leafletLookupIdentity = { generic_name: '测试药', manufacturer: '测试厂家', specification: '10mg', approval_number: '' }
  x.leafletSections['作用功效'] = '用户修改后的功效'
  x.leafletSections['禁忌'] = '用户补充禁忌'

  await x.saveMedicine()

  assert.equal(medicinePayload.stock, 12)
  assert.equal(x.medicineId, 'medicine-1')
  assert.equal(leafletPayload.confirmed, true)
  assert.equal(leafletPayload.sections['作用功效'], '用户修改后的功效')
  assert.equal(leafletPayload.sections['禁忌'], '用户补充禁忌')
  assert.equal(leafletPayload.sections['用法用量'], '')
  assert.equal(x.leafletDraftSaved, true)
})


test('leaflet search requires explicit candidate selection and clears previous sections', async () => {
  const x = load(form, {
    discoverLeaflet: async () => ({ candidates: [
      { status: 'candidate', title: '测试药', candidate_id: 'c1', content_hash: 'h1', sections: { 作用功效: '候选一', 禁忌: '禁忌一' }, source_url: 'https://baike.baidu.com/item/1' },
      { status: 'candidate', title: '测试药2', candidate_id: 'c2', content_hash: 'h2', sections: { 作用功效: '候选二' }, source_url: 'https://baike.baidu.com/item/2' }
    ] })
  })
  x.medicine.name = '测试药'
  await x.findLeaflet()
  assert.equal(x.leafletCandidates.length, 2)
  assert.equal(x.leafletCandidate, null)
  assert.equal(x.leafletSections['作用功效'], '')
  x.selectLeafletCandidate(0)
  assert.equal(x.leafletSections['作用功效'], '候选一')
  x.selectLeafletCandidate(1)
  assert.equal(x.leafletSections['作用功效'], '候选二')
  assert.equal(x.leafletSections['禁忌'], '')
  x.selectLeafletCandidate(999)
  assert.equal(x.leafletCandidateIndex, 1)
})

test('leaflet lookup exposes vetted source links without importing them', async () => {
  const x = load(form, { discoverLeaflet: async () => ({
    candidates: [{ status: 'not_found', title: 'Panadol', source_url: '', sections: {} }],
    source_links: [{ title: 'Panadol leaflet', url: 'https://www.medicines.org.uk/emc/product/100367/pil' }]
  }) })
  x.medicine.name = 'Panadol'
  await x.findLeaflet()
  assert.equal(x.leafletSourceLinks.length, 1)
  assert.equal(x.leafletCandidate, null)
  assert.equal(x.leafletSections['作用功效'], '')
  x.selectLeafletCandidate(0)
  assert.equal(x.leafletSections['作用功效'], '')
})

test('medicine form previews a paraphrased source and requires confirmation before draft save', async () => {
  let lookup
  let previewRequest
  let confirmRequest
  const copied = []
  const x = load('pages-sub/medicine_form/medicine_form.vue', {
    discoverLeaflet: async payload => { lookup = payload; return { candidates: [], source_links: [{ title: 'Panadol leaflet', url: 'https://www.medicines.org.uk/pil/500mg' }] } },
    previewLeafletSourceApi: async payload => {
      previewRequest = payload
      return {
        previewId: 'preview-1', contentHash: 'a'.repeat(64), genericName: 'Panadol',
        sourceUrl: payload.sourceUrl, sourceTitle: 'Panadol 500mg', identityStatus: 'verified',
        matchedFields: ['通用名', '规格'], missingFields: [], conflictingFields: [],
        sections: { 用法用量: '简短转述摘要，不是原文。' }, message: '名称匹配'
      }
    },
    confirmLeafletSource: async payload => { confirmRequest = payload; return { status: 'pending_review' } },
    saveLeafletDraft: async () => { throw new Error('source summary must use explicit confirmation') },
    uni: { setClipboardData: options => { copied.push(options.data); options.success() }, showToast() {} }
  })
  x.medicine.name = 'Panadol'
  x.medicine.specification = '500mg'
  await x.findLeaflet()

  assert.deepEqual(JSON.parse(JSON.stringify(lookup)), {
    generic_name: 'Panadol', manufacturer: '', specification: '500mg', approval_number: ''
  })
  assert.equal(x.leafletSourceLinks.length, 1)
  assert.equal(x.leafletSections['用法用量'], '')
  x.openLeafletSource(x.leafletSourceLinks[0].url)
  assert.deepEqual(copied, ['https://www.medicines.org.uk/pil/500mg'])

  await x.previewLeafletSource(x.leafletSourceLinks[0])
  assert.equal(previewRequest.sourceUrl, 'https://www.medicines.org.uk/pil/500mg')
  assert.equal(x.leafletSections['用法用量'], '简短转述摘要，不是原文。')
  assert.equal(x.canConfirmLeafletSource, true)
  assert.equal(await x.saveLeafletDraft(), false)
  await x.confirmLeafletSourceDraft()
  assert.equal(confirmRequest.confirmed, true)
  assert.equal(confirmRequest.previewId, 'preview-1')
  assert.equal(confirmRequest.sections['用法用量'], '简短转述摘要，不是原文。')
  assert.equal(x.leafletDraftSaved, true)
})

test('discarding an unconfirmed source summary clears its auto-filled text for manual entry', () => {
  const x = load('pages-sub/medicine_form/medicine_form.vue')
  x.leafletSourcePreview = { sections: { 用法用量: 'AI 摘要', 禁忌: 'AI禁忌摘要' } }
  x.leafletSections['用法用量'] = 'AI 摘要'
  x.leafletSections['禁忌'] = '用户已编辑'

  x.discardLeafletSourcePreview()

  assert.equal(x.leafletSourcePreview, null)
  assert.equal(x.leafletSections['用法用量'], '')
  assert.equal(x.leafletSections['禁忌'], '用户已编辑')
})

test('leaflet lookup shows a failure modal instead of an empty-page candidate', async () => {
  const modals = []
  const x = load(form, {
    discoverLeaflet: async () => ({ candidates: [{ status: 'empty_page', reason: '百度百科返回了空页面。', source_url: 'https://baike.baidu.com/item/test' }], source_links: [] }),
    uni: { showModal: options => modals.push(options) }
  })
  x.medicine.name = 'Panadol'
  await x.findLeaflet()
  assert.equal(x.leafletCandidates.length, 0)
  assert.equal(x.leafletCandidate, null)
  assert.equal(modals.length, 1)
  assert.equal(modals[0].title, '查找失败')
  assert.doesNotMatch(modals[0].content, /empty_page/)
})

test('report library loads persisted reports and owner-scoped trend records', async () => {
  let requestedReports = false
  const x = load('pages/report_library/report_library.vue', {
    getReports: async () => { requestedReports = true; return [{ id: 'r1', name: '血常规', category: '化验单', reportTime: '2026-11-05 10:00', items: [{ label: '血红蛋白', status: 'normal' }] }] },
    getHealthRecords: async () => [{ id: 'rec1', date: '2026-11-05' }],
    analyzeTrends: async records => ({ trends: [], excluded: [], notice: `共${records.length}` }),
    uni: { showToast() {} }
  })
  await x.loadReports()
  assert.equal(requestedReports, true)
  assert.equal(x.reports.length, 1)
  assert.equal(x.filteredReports[0].title, '血常规')
  assert.equal(x.filteredReports[0].date, '2026-11-05')
  assert.equal(x.loading, false)
})

test('visit timeline routes add and edit actions to standalone form page', async () => {
  const destinations = []
  const x = load('pages/visit_records/visit_records.vue', {
    getVisits: async () => [{ id: 'v1', visitDate: '2026-11-05', diagnosis: '复诊' }],
    smoothNavigateTo: url => destinations.push(url)
  })
  await x.loadVisits()
  assert.equal(x.filteredVisits[0].visit_date, '2026-11-05')
  x.openForm()
  x.openForm({ id: 'v1' })
  assert.deepEqual(destinations, [
    '/pages-sub/visit_form/visit_form',
    '/pages-sub/visit_form/visit_form?id=v1'
  ])
  const timelineSource = fs.readFileSync(path.join(__dirname, '..', 'pages/visit_records/visit_records.vue'), 'utf8')
  assert.doesNotMatch(timelineSource, /v-if="formVisible"/)
  const routes = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'pages.json'), 'utf8'))
  assert.ok(routes.subPackages.some(group => group.pages.some(page => page.path === 'visit_form/visit_form')))
  const pageSource = fs.readFileSync(path.join(__dirname, '..', 'pages-sub/visit_form/visit_form.vue'), 'utf8')
  assert.match(pageSource, /就诊日期 \\*/)
  assert.match(pageSource, /createVisit\(this\.form\)/)
  assert.match(pageSource, /updateVisit\(this\.editingId, this\.form\)/)
})

test('report list opens dedicated electronic report detail page', () => {
  let destination
  const x = load('pages/report_library/report_library.vue', {
    smoothNavigateTo: url => { destination = url }
  })
  x.openReport({ id: 'r-test' })
  assert.equal(destination, '/pages/report_detail/report_detail?id=r-test')
})

test('visit deletion calls owner-scoped visit API and refreshes list', async () => {
  let deletedId
  let reloads = 0
  const x = load('pages/visit_records/visit_records.vue', {
    deleteVisit: async id => { deletedId = id },
    getVisits: async () => { reloads++; return [] },
    uni: { showModal: options => options.success({ confirm: true }), showToast() {} }
  })
  await x.removeVisit({ id: 'v-test', diagnosis: '测试诊断' })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(deletedId, 'v-test')
  assert.equal(reloads, 1)
})

test('report library no longer renders the removed trends notice card', () => {
  const source = fs.readFileSync(path.join(__dirname, '..', 'pages/report_library/report_library.vue'), 'utf8')
  assert.doesNotMatch(source, /已确认报告的指标趋势/)
  assert.doesNotMatch(source, /不同单位分别展示/)
})

test('visit back button falls back to home when navigation stack is empty', () => {
  let backOptions
  let fallback
  const x = load('pages/visit_records/visit_records.vue', {
    getCurrentPages: () => [{ route: 'pages/index/index' }, { route: 'pages/visit_records/visit_records' }],
    uni: {
      navigateBack: options => { backOptions = options; options.fail() },
      switchTab: options => { fallback = options.url }
    }
  })
  x.goBack()
  assert.equal(backOptions.delta, 1)
  assert.equal(fallback, '/pages/index/index')
})

test('report card opens full electronic report detail', () => {
  const source = fs.readFileSync(path.join(__dirname, '..', 'pages/report_library/report_library.vue'), 'utf8')
  assert.match(source, /@click="openReport\(item\)"/)
  const page = fs.readFileSync(path.join(__dirname, '..', 'pages/report_detail/report_detail.vue'), 'utf8')
  assert.match(page, /识别结果/)
  assert.match(page, /v-for="\(item, index\) in report.items"/)
  assert.match(page, /报告原图/)
})

test('electronic report detail loads OCR fields and original attachments', async () => {
  const x = load('pages/report_detail/report_detail.vue', {
    getReport: async id => ({ id, name: '合成报告', items: [{ label: '演示指标', value: '5.2', unit: 'mmol/L' }], images: [{ url: '/uploads/report.jpg' }] }),
    API_CONFIG: { baseURL: 'http://127.0.0.1:18000/api' },
    uni: {}
  })
  x.id = 'r1'
  await x.load()
  assert.equal(x.report.name, '合成报告')
  assert.equal(x.report.items[0].value, '5.2')
  assert.match(x.images[0].url, /\/uploads\/report.jpg$/)
})

test('visit back falls back to page stack-safe home navigation', () => {
  let switched = ''
  let relaunched = ''
  const x = load('pages/visit_records/visit_records.vue', {
    uni: {
      switchTab: options => { switched = options.url; options.fail() },
      reLaunch: options => { relaunched = options.url }
    }
  })
  x.goBack()
  assert.equal(switched, '/pages/index/index')
  assert.equal(relaunched, '/pages/index/index')
})

test('report detail downloads a generated Excel report', async () => {
  let downloadedId
  let opened
  const x = load('pages/report_detail/report_detail.vue', {
    API_CONFIG: { baseURL: 'http://127.0.0.1:18000/api' },
    downloadReportExport: async id => { downloadedId = id; return '/tmp/report.xlsx' },
    uni: {
      saveFile: options => options.success({ savedFilePath: '/saved/report.xlsx' }),
      openDocument: options => { opened = options; options.success() },
      showToast() {}
    }
  })
  x.id = 'report-1'
  x.report = { name: '报告', items: [{ label: '指标', value: '5.2' }] }
  await x.downloadReport()
  assert.equal(downloadedId, 'report-1')
  assert.equal(opened.filePath, '/saved/report.xlsx')
  assert.equal(opened.fileType, 'xlsx')
  assert.equal(x.exporting, false)
})

test('standalone visit form creates and updates records before returning to timeline', async () => {
  let created
  let updated
  let back
  const x = load('pages-sub/visit_form/visit_form.vue', {
    createVisit: async payload => { created = payload },
    getVisit: async id => ({ id, visitDate: '2026-11-05', diagnosis: '原诊断' }),
    updateVisit: async (id, payload) => { updated = { id, payload } },
    uni: { showToast() {}, navigateBack: options => { back = options; options.fail() }, redirectTo() {} },
    getCurrentPages: () => [{ route: 'pages/visit_records/visit_records' }, { route: 'pages-sub/visit_form/visit_form' }],
    setTimeout(callback) { callback() }
  })
  x.form = { visit_date: '2026-11-07', hospital: '演示医院', department: '内科', diagnosis: '演示诊断', symptoms: '演示症状', advice: '演示建议', medications: '', notes: '' }
  await x.saveVisit()
  assert.equal(created.diagnosis, '演示诊断')
  assert.equal(back.delta, 1)
  x.editingId = 'v1'
  await x.loadVisit()
  assert.equal(x.form.diagnosis, '原诊断')
  x.form.diagnosis = '更新诊断'
  await x.saveVisit()
  assert.equal(updated.id, 'v1')
  assert.equal(updated.payload.diagnosis, '更新诊断')
})

test('home dashboard loads only the signed-in account summary, metrics and real reminders', async () => {
  const calls = []
  const x = load('pages/index/index.vue', {
    getHealthProfile: async () => { calls.push('profile'); return { name: '测试用户', age: 35, height: 170, weight: 68, allergy: '无', disease: '无', familyHistory: '无' } },
    getReports: async () => { calls.push('reports'); return [{ id: 'r1' }] },
    getHealthRecords: async () => { calls.push('records'); return [{ id: 'r1', status: '已确认' }] },
    getCabinetOverview: async () => { calls.push('cabinet'); return { reminders: [{ medicine_id: 'm1', name: '测试药', kind: 'low_stock' }] } },
    analyzeTrends: async () => ({ trends: [{ label: '血糖', unit: 'mmol/L', points: [{ date: '2026-11-06', value: '5.2' }], delta: null }] }),
    getStorage: () => ({}), setStorage() {}, getUserState: () => ({ user: { id: 'owner' } })
  })
  assert.doesNotThrow(() => x.profileSummary)
  assert.match(x.profileSummary, /0 份报告/)
  await x.loadDashboard()
  assert.deepEqual(calls.sort(), ['cabinet', 'profile', 'records', 'reports'])
  assert.equal(x.profileSummary, '已归档 1 份报告、1 条健康记录。')
  assert.equal(x.profile.name, '测试用户')
  assert.equal(x.profileCompletion, 100)
  assert.equal(x.latestMetrics[0].value, '5.2')
  assert.equal(x.notifications.length, 1)
  assert.match(x.notifications[0].desc, /阈值/)
})

test('health profile page loads and saves the authenticated profile', async () => {
  let submitted
  const x = load('pages-sub/healthInfo/healthInfo.vue', {
    getHealthProfile: async () => ({ id: 'profile-test', name: '测试用户', sex: '女', age: 35, height: 170, weight: 68, allergy: '无', disease: '无', familyHistory: '无' }),
    saveHealthProfile: async payload => { submitted = payload; return { id: 'profile-test', ...payload } },
    uni: { showToast() {} }
  })
  await x.loadProfile()
  assert.equal(x.formData.name, '测试用户')
  assert.equal(x.bmi, '23.5')
  x.isEdit = true
  await x.saveInfo()
  assert.equal(submitted.age, 35)
  assert.equal(submitted.familyHistory, '无')
  assert.equal(x.isEdit, false)
})
