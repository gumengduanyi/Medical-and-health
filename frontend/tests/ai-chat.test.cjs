const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const path = require('node:path')

const source = fs.readFileSync(path.join(__dirname, '../pages-sub/ai_chat/ai_chat.vue'), 'utf8')
const script = source.match(/<script>([\s\S]*?)<\/script>/)[1]
  .replace(/^import .*$/gm, '')
  .replace('export default', 'module.exports =')

function loadChat(overrides = {}) {
  const requests = []
  const context = {
    module: { exports: {} },
    sendAiMessage: async payload => {
      requests.push(payload)
      return { content: `由模型生成的第${requests.length}轮回答`, sources: [] }
    },
    safeNavigateBack() {},
    smoothNavigateTo() {},
    clearAiSession: async () => {},
    ...overrides
  }
  vm.runInNewContext(script, context)
  return { page: context.module.exports, requests }
}

test('AI chat sends the conversation transcript and has no scripted assistant message', async () => {
  const { page, requests } = loadChat()
  const chat = { ...page.data(), ...page.methods }

  assert.equal(chat.messages.length, 0)
  await chat.ask('你好')
  await chat.ask('那报告指标呢？')

  assert.deepEqual(JSON.parse(JSON.stringify(requests[0].history)), [])
  assert.deepEqual(JSON.parse(JSON.stringify(requests[1].history)), [
    { role: 'user', content: '你好' },
    { role: 'assistant', content: '由模型生成的第1轮回答' }
  ])
})

test('AI v2 keeps the server session and renders structured followups', async () => {
  const requests = []
  const { page } = loadChat({ sendAiMessage: async payload => {
    requests.push(payload)
    return { content: 'Fixture care', session_id: 'owner-session', status: 'needs_clarification',
      cards: [{ kind: 'care', title: 'Fixture', text: 'Care' }],
      questions: [{ id: 'age', text: 'Age?', choices: [] }], requires_clinician: true }
  } })
  const chat = { ...page.data(), ...page.methods }
  await chat.ask('Fixture symptom')
  assert.equal(chat.sessionId, 'owner-session')
  assert.equal(chat.messages[1].questions[0].id, 'age')
  assert.equal(chat.messages[1].cards[0].kind, 'care')
  assert.equal(chat.messages[1].requiresClinician, true)
  await chat.ask('30 years')
  assert.equal(requests[1].context.session_id, 'owner-session')
  assert.match(source, /item\.questions/)
  assert.match(source, /card\.kind === 'warning'/)
})

test('clear deletes the server session and clears UI only on success', async () => {
  const deleted = []
  const { page } = loadChat({ clearAiSession: async id => deleted.push(id) })
  const chat = { ...page.data(), ...page.methods, sessionId: 'fixture', messages: [{ content: 'private' }] }
  await chat.clearConversation()
  assert.deepEqual(deleted, ['fixture'])
  assert.equal(chat.sessionId, '')
  assert.equal(chat.messages.length, 0)
  const failed = loadChat({ clearAiSession: async () => { throw Error('Fixture clear failed') } }).page
  const retry = { ...failed.data(), ...failed.methods, sessionId: 'keep', messages: [{ content: 'private' }] }
  await retry.clearConversation()
  assert.equal(retry.sessionId, 'keep')
  assert.equal(retry.messages.length, 1)
  assert.match(retry.sessionError, /Fixture clear failed/)
})

test('AI chat view renders citation ids and links report-backed sources', () => {
  assert.match(source, /source\.metadata\.citation_id/)
  assert.match(source, /source\.metadata\.report_id/)
  assert.match(source, /pages\/report_detail\/report_detail\?id=/)
})

test('AI source labels distinguish database facts, summaries and search status', () => {
  const { page } = loadChat()
  const label = page.methods.sourceMethod
  assert.match(label({ metadata: { retrieval: 'database' } }), /数据库查询.*非向量/)
  assert.match(label({ source_type: 'tool_status' }), /非健康结论/)
  assert.match(label({ source_type: 'leaflet_summary' }), /非原文/)
  assert.match(label({ source_type: 'leaflet_link' }), /不作为用法依据/)
  assert.match(label({ source_type: 'web' }), /非网页全文/)
})

test('database source display keeps actual values instead of only the notice', () => {
  const { page } = loadChat()
  const excerpt = page.methods.sourceExcerpt
  const source = data => ({ metadata: { retrieval: 'database' }, excerpt: JSON.stringify(data) })
  const report = excerpt(source({ results: [{ date: '2026-11-01', label: 'Fixture metric', value: '5.1', unit: 'mmol/L', reference: '3.9-6.1' }], notice: 'Confirmed data only' }))
  assert.match(report, /5\.1/)
  assert.match(report, /Confirmed data only/)
  assert.match(excerpt(source({ fields: { age: 31 }, notice: 'Fixture notice' })), /年龄：31/)
  assert.match(excerpt(source({ trends: [{ label: 'Fixture metric', unit: 'mg', delta: null, points: [{ date: '2026-11-01', value: '5' }] }], notice: 'Fixture notice' })), /未计算变化/)
  const medicine = excerpt(source({ results: [{ medicine_id: 'm1', name: 'Fixture', stock: null, stock_unit: '', expire: '' }] }))
  assert.match(medicine, /库存待核实/)
  assert.doesNotMatch(medicine, /库存 0/)
  assert.match(excerpt({ metadata: { retrieval: 'database' }, excerpt: 'not-json' }), /格式异常/)
  assert.equal(excerpt({ source_type: 'web', excerpt: 'Search snippet' }), 'Search snippet')
})
