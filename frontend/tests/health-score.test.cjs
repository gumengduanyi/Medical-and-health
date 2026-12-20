const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const path = require('node:path')

const pageSource = fs.readFileSync(path.join(__dirname, '../pages/health_records/health_records.vue'), 'utf8')
const script = pageSource.match(/<script>([\s\S]*?)<\/script>/)[1]
  .replace(/^import .*$/gm, '')
  .replace('export default', 'module.exports =')

function loadPage() {
  const context = {
    module: { exports: {} },
    FloatingAction: {},
    MetricSparkline: {},
    ProgressRing: {},
    smoothNavigateTo() {},
    analyzeTrends: async () => ({ trends: [] }),
    getHealthRecords: async () => [],
    getHealthScore: async () => ({ score: 50, available: true, scored_count: 2, in_range_count: 1, unscored_count: 1 })
  }
  vm.runInNewContext(script, context)
  return context.module.exports
}

test('health record page displays no score when there are no scoreable results', () => {
  const page = loadPage()
  const state = { healthScore: { available: false, score: null, latest_count: 2 } }
  assert.equal(page.computed.scoreValue.call(state), '—')
  assert.match(page.computed.scoreSummary.call(state), /缺失项不会按正常计算/)
})

test('health record page loads and displays the authenticated reference score', async () => {
  const page = loadPage()
  const state = page.data()
  await page.methods.loadRecords.call(state)
  assert.equal(state.healthScore.score, 50)
  assert.equal(page.computed.scoreValue.call(state), 50)
  assert.match(page.computed.scoreSummary.call(state), /1\/2 项在报告参考范围内/)
})

test('trend chart skips readings that cannot be compared and spaces points by date', () => {
  const page = loadPage()
  const points = [
    { date: '2026-12-01', value: '5' },
    { date: '2026-12-02', value: '6' },
    { date: '2026-12-05', value: '5' }
  ]
  const source = fs.readFileSync(path.join(__dirname, '../components/MetricSparkline.vue'), 'utf8')
  const context = { module: { exports: {} } }
  vm.runInNewContext(source.match(/<script>([\s\S]*?)<\/script>/)[1].replace('export default', 'module.exports ='), context)
  const coordinates = context.module.exports.computed.coordinates
  const trend = { points, delta: '0' }
  assert.equal(page.computed.chartTrendIndex.call({ trendResult: { trends: [{ delta: null }, trend] } }), 1)
  assert.equal(coordinates.call({ trend: { points, delta: null } }).length, 0)
  const plot = coordinates.call({ trend })
  assert.deepEqual(Array.from(plot, point => point.x), [0, 25, 100])
  assert.ok(plot[1].y < plot[0].y)
})
