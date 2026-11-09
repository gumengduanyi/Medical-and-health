const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const path = require('node:path')

const source = fs.readFileSync(path.join(__dirname, '../pages-sub/ai_chat/ai_chat.vue'), 'utf8')
const script = source.match(/<script>([\s\S]*?)<\/script>/)[1]
  .replace(/^import .*$/gm, '')
  .replace('export default', 'module.exports =')

function loadChat() {
  const requests = []
  const context = {
    module: { exports: {} },
    sendAiMessage: async payload => {
      requests.push(payload)
      return { content: `由模型生成的第${requests.length}轮回答`, sources: [] }
    },
    safeNavigateBack() {},
    smoothNavigateTo() {}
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

test('AI chat view renders citation ids and links report-backed sources', () => {
  assert.match(source, /source\.metadata\.citation_id/)
  assert.match(source, /source\.metadata\.report_id/)
  assert.match(source, /pages\/report_detail\/report_detail\?id=/)
})
