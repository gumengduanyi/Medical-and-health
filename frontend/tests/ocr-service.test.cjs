const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

function service(request, onSleep = () => {}, storage = { value: null }, scope = { ownerId: 'owner-1', memberId: 'member-1' }) {
  let uploadedJobs = 0
  const source = fs.readFileSync(path.join(__dirname, '../services/modules/ocr.service.js'), 'utf8')
    .replace(/^import .*$/gm, '').replace(/^export /gm, '')
  const context = {
    API_ENDPOINTS: { ocr: { scanReport: '/reports', scanMedicine: '/medicines', job: '/jobs/:id' } },
    uploadFile: async () => ({ jobId: `job-${++uploadedJobs}` }), request,
    getActiveMemberId: () => scope.memberId,
    getAuthSessionRevision: () => 0,
    prepareOcrImage: async filePath => filePath,
    getUserState: () => ({ user: { id: scope.ownerId } }),
    STORAGE_KEYS: { pendingOcrJobs: 'pending-ocr' },
    getStorage: (key, fallback) => storage.value || fallback,
    setStorage: (key, value) => { storage.value = value; return true },
    removeStorage: () => { storage.value = null; return true },
    setTimeout: (callback, ms) => { onSleep(ms); callback() }
  }
  vm.runInNewContext(source + '\nthis.api = { scanReport, scanMedicine, resumePendingOcr, hasPendingOcr }', context)
  return context.api
}

test('report OCR can wait through a ten-minute queue and ten-minute execution', async () => {
  let polls = 0
  let elapsed = 0
  const api = service(async ({ url }) => {
    assert.equal(url, '/jobs/job-1')
    polls += 1
    if (elapsed < 600000) return { status: 'queued' }
    if (elapsed < 1200000) return { status: 'processing' }
    return { status: 'succeeded', result: { fields: [] } }
  }, ms => { elapsed += ms })
  const result = await api.scanReport('fixture.png')
  assert.equal(elapsed, 1200000)
  assert.equal(polls, 601)
  assert.equal(result.fields.length, 0)
})

test('polling timeout indicates that the task may continue', async () => {
  let elapsed = 0
  const api = service(async () => ({ status: 'processing' }), ms => { elapsed += ms })
  await assert.rejects(api.scanReport('fixture.png'), /任务可能仍在后台处理/)
  assert.equal(elapsed, 30 * 60 * 1000)
})

test('job can be resumed after the original page loses its network connection', async () => {
  const storage = { value: [] }
  const api = service(async () => { throw new Error('network unavailable') }, () => {}, storage)
  await assert.rejects(api.scanReport('fixture.png'), /network unavailable/)
  assert.equal(api.hasPendingOcr('report'), true)
  assert.equal(JSON.stringify(storage.value[0]), JSON.stringify({
    jobId: 'job-1', sourceType: 'report', ownerId: 'owner-1', memberId: 'member-1'
  }))

  const resumed = service(async ({ url }) => {
    assert.equal(url, '/jobs/job-1')
    return { status: 'succeeded', result: { fields: [{ label: 'fixture' }] } }
  }, () => {}, storage)
  const result = await resumed.resumePendingOcr('report')
  assert.equal(result.fields[0].label, 'fixture')
  assert.equal(storage.value, null)
})

test('pending jobs are not exposed to a different account or selected member', async () => {
  const storage = { value: [{ jobId: 'private-job', sourceType: 'report', ownerId: 'owner-1', memberId: 'member-1' }] }
  for (const scope of [{ ownerId: 'owner-2', memberId: 'member-1' }, { ownerId: 'owner-1', memberId: 'member-2' }]) {
    const api = service(async () => assert.fail('must not poll another scope'), () => {}, storage, scope)
    assert.equal(api.hasPendingOcr('report'), false)
    assert.equal(await api.resumePendingOcr('report'), null)
  }
})

test('report and medicine jobs retain separate resumable IDs', async () => {
  const storage = { value: [] }
  let medicinePolls = 0
  const api = service(async ({ url }) => {
    if (url === '/jobs/job-1') return { status: 'processing' }
    if (url === '/jobs/job-2') {
      medicinePolls += 1
      return medicinePolls > 900 ? { status: 'succeeded', result: { fields: [] } } : { status: 'processing' }
    }
    assert.fail(`unexpected URL ${url}`)
  }, () => {}, storage)
  await assert.rejects(api.scanReport('report.png'), /等待识别超时/)
  await assert.rejects(api.scanMedicine('medicine.png'), /等待识别超时/)
  assert.equal(storage.value.length, 2)
  assert.equal(storage.value[0].sourceType, 'report')
  assert.equal(storage.value[1].sourceType, 'medicine')
  await api.resumePendingOcr('medicine')
  assert.equal(storage.value.length, 1)
  assert.equal(storage.value[0].sourceType, 'report')
})

test('job removed from server is cleared from local pending state', async () => {
  const storage = { value: [{ jobId: 'expired-job', sourceType: 'report', ownerId: 'owner-1', memberId: 'member-1' }] }
  const api = service(async () => { throw { statusCode: 404, message: 'not found' } }, () => {}, storage)
  await assert.rejects(api.resumePendingOcr('report'), error => error.statusCode === 404)
  assert.equal(storage.value, null)
})

test('member switch between polls stops polling without deleting the resumable job', async () => {
  const storage = { value: [] }
  const scope = { ownerId: 'owner-1', memberId: 'member-1' }
  let polls = 0
  const api = service(async () => { polls++; return { status: 'processing' } },
    () => { scope.memberId = 'member-2' }, storage, scope)
  await assert.rejects(api.scanReport('fixture.png'), error => error.code === 'SCOPE_CHANGED')
  assert.equal(polls, 1)
  assert.equal(storage.value[0].memberId, 'member-1')
  scope.memberId = 'member-1'
  assert.equal(api.hasPendingOcr('report'), true)
})
