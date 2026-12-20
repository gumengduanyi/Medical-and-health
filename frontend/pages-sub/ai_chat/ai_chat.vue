<template>
  <view class="page-container watercolor-page page-home">
    <app-header title="AI 健康问答" back action="清空" @back="goBack" @action="clearConversation" />

    <view class="page-content">
    <view class="chat-card watercolor-card art-list">
      <text v-if="sessionError" class="care-warning">{{ sessionError }}</text>
      <view v-if="!messages.length" class="chat-empty">可以直接提问，也可以选择下方问题开始对话。</view>
      <view v-for="item in messages" :key="item.id" class="chat-item" :class="item.role">
        <view v-if="item.role === 'assistant'" class="avatar assistant-avatar" aria-label="AI"><image src="/static/icons/dashboard/ai.png" mode="aspectFit" /></view>
        <view class="bubble" :class="{ 'user-bubble': item.role === 'user' }">
          <text v-if="!item.cards || !item.cards.length" class="bubble-text">{{ item.content }}</text>
          <view v-for="(card, cardIndex) in item.cards || []" :key="`${item.id}-card-${cardIndex}`" class="answer-card watercolor-card art-list" :class="{ warning: card.kind === 'warning' }">
            <text class="card-heading">{{ card.title }}</text>
            <text selectable class="bubble-text">{{ card.text }}</text>
            <text v-if="card.source_ids && card.source_ids.length" class="source-domain">来源：{{ card.source_ids.join('、') }}</text>
          </view>
          <view v-if="item.requiresClinician" class="care-warning">请留意就医提示，不要等待 AI 排除风险。</view>
          <view v-for="question in item.questions || []" :key="`${item.id}-${question.id}`" class="followup-question">
            <text class="bubble-text">{{ question.text }}</text>
            <text v-for="choice in question.choices || []" :key="choice" class="chip" @click="ask(choice)">{{ choice }}</text>
          </view>
          <view v-if="item.sources && item.sources.length" class="source-list">
            <view class="source-item" v-for="(source, index) in item.sources" :key="`${source.id}-${index}`" :class="{ linked: source.metadata && (source.metadata.report_id || source.metadata.record_id || source.metadata.medicine_id || source.metadata.visit_id) }" @click="openSource(source)">
              <text v-if="source.metadata && source.metadata.citation_id" class="citation-id">[{{ source.metadata.citation_id }}]</text>
              <text class="source-title">{{ source.title }}</text>
              <text class="source-domain">{{ sourceMethod(source) }}</text>
              <text class="source-excerpt">{{ sourceExcerpt(source) }}</text>
              <text v-if="source.metadata && source.metadata.domain" class="source-domain">{{ source.metadata.domain }}{{ source.metadata.published_at ? ` · ${source.metadata.published_at}` : '' }}</text>
              <text v-if="source.metadata && (source.metadata.report_id || source.metadata.record_id || source.metadata.medicine_id || source.metadata.visit_id || source.metadata.url)" class="source-open">{{ source.metadata.report_id ? '查看报告 ›' : source.metadata.record_id ? '查看健康记录 ›' : source.metadata.medicine_id ? '查看药品 ›' : source.metadata.visit_id ? '查看诊疗记录 ›' : '复制来源链接' }}</text>
            </view>
          </view>
          <text v-if="item.safetyNotice" class="safety-note">{{ item.safetyNotice }}</text>
          <text v-if="item.retryMessage" class="retry-message" @click="retry(item.retryMessage)">{{ item.retryMessage }}</text>
        </view>
        <view v-if="item.role === 'user'" class="avatar user-avatar">我</view>
      </view>
      <view class="question-chips">
        <text class="chip" v-for="item in questions" :key="item" @click="ask(item)">{{ item }}</text>
      </view>
    </view>

    </view>

    <view class="chat-input-row">
      <input class="chat-input" v-model="inputText" placeholder="输入你想问的问题" confirm-type="send" @confirm="ask(inputText)" />
      <view class="send-btn" :class="{ disabled: loading }" @click="ask(inputText)">{{ loading ? '...' : '发送' }}</view>
    </view>
  </view>
</template>

<script>
import { sendAiMessage, clearAiSession } from '@/services/modules/ai.service.js'
import { safeNavigateBack, smoothNavigateTo } from '@/utils/router.js'

export default {
  data() {
    return {
      inputText: '',
      nextMessageId: 1,
      messages: [],
      loading: false,
      sessionId: '',
      sessionError: '',
      questions: ['我现在有点感冒，应该怎么办？', '我的最近一次空腹血糖是多少？', '我的药箱里有什么药？', '阿司匹林有什么作用？']
    }
  },
  methods: {
    goBack() { safeNavigateBack('/pages/index/index') },
    async ask(text) {
      const message = String(text || '').trim()
      if (!message || this.loading) return

      const history = this.messages
        .filter(item => ['user', 'assistant'].includes(item.role) && !item.retryMessage)
        .map(item => ({ role: item.role, content: item.content }))
        .slice(-12)

      this.inputText = ''
      this.messages.push({ id: this.nextMessageId++, role: 'user', content: message })
      const assistantId = this.nextMessageId++
      this.messages.push({
        id: assistantId,
        role: 'assistant',
        content: '正在检索资料...',
        sources: [],
        safetyNotice: ''
      })
      this.loading = true
      try {
        const response = await sendAiMessage({ message, history, context: { session_id: this.sessionId } })
        this.sessionId = response.session_id || ''
        this.updateAssistantMessage(assistantId, {
          content: response.content || '当前资料不足，暂时没有可返回的结论。',
          sources: response.sources || [],
          safetyNotice: response.safety_notice || '',
          cards: response.cards || [], questions: response.questions || [],
          requiresClinician: Boolean(response.requires_clinician), status: response.status || 'ready'
        })
      } catch (error) {
        const errorMessage = error && error.message ? error.message : '请确认手机与电脑连接同一网络，并检查后端服务是否运行。'
        this.updateAssistantMessage(assistantId, {
          content: `暂时无法获取检索结果：${errorMessage}`,
          sources: [],
          safetyNotice: '请检查网络连接和后端服务。',
          retryMessage: message
        })
      } finally {
        this.loading = false
      }
    },
    retry(message) {
      if (!this.loading) this.ask(message)
    },
    async clearConversation() {
      if (this.loading) return
      this.loading = true
      try {
        if (this.sessionId) await clearAiSession(this.sessionId)
        this.sessionId = ''
        this.messages = []
        this.inputText = ''
        this.sessionError = ''
      } catch (error) {
        this.sessionError = error?.message || '会话清空失败，请重试。'
      } finally { this.loading = false }
    },
    sourceMethod(source) {
      const metadata = source.metadata || {}
      if (metadata.retrieval === 'database') return `当前账号数据库查询 · 非向量检索${metadata.tool_name ? ` · ${metadata.tool_name}` : ''}`
      if (source.source_type === 'tool_status') return '查询状态提示 · 非健康结论'
      if (source.source_type === 'drug_leaflet') return '已审核说明书 · 身份核验通过'
      if (source.source_type === 'leaflet_summary') return '来源 AI 转述摘要 · 非原文'
      if (source.source_type === 'leaflet_link') return '来源候选 · 不作为用法依据'
      if (source.source_type === 'web') return '搜索摘要 · 非网页全文'
      if (source.source_type === 'care_guidance') return '公开照护资料 · 未经独立临床审核'
      return '公共知识文档'
    },
    sourceExcerpt(source) {
      const metadata = source.metadata || {}
      if (metadata.retrieval !== 'database') return source.excerpt || ''
      let result
      try { result = JSON.parse(source.excerpt) } catch (error) { return '查询结果格式异常，请重试。' }
      if (result.fields) {
        const labels = { name: '姓名', sex: '性别', age: '年龄', height: '身高', weight: '体重', allergy: '过敏史', disease: '既往病史', family_history: '家族史' }
        return Object.entries(result.fields).map(([key, value]) => `${labels[key] || key}：${value || '未填写'}`).join('\n')
      }
      if (result.trends) {
        return result.trends.flatMap(item => [
          `${item.label} (${item.unit || '单位未记录'})${item.delta === null ? ' · 样本不足或日期重复，未计算变化' : ` · 变化 ${item.delta}`}`,
          ...(item.points || []).map(point => `  ${point.date}：${point.value}`)
        ]).join('\n') || result.notice || '未找到可比较的指标'
      }
      const rows = result.results || []
      const lines = rows.map(row => {
        if (row.label) return `${row.date} · ${row.report_name || '健康报告'} · ${row.label}：${row.value || '未记录'} ${row.unit || ''}${row.reference ? `（参考 ${row.reference}）` : ''}`
        if (row.medicine_id) return `${row.name} · ${row.stock === null ? '库存待核实' : `库存 ${row.stock} ${row.stock_unit}`} · 有效期 ${row.expire || '未记录'}`
        if (row.visit_id) return `${row.date} · ${row.hospital || '就诊地点未记录'} · ${row.diagnosis_recorded}`
        return ''
      }).filter(Boolean)
      if (result.findings?.length) lines.push(...result.findings.map(item => `${item.name}：${item.message}`))
      if (result.total > rows.length || result.truncated) lines.push('结果过多，仅显示部分；可缩小查询范围。')
      if (result.text_truncated) lines.push('诊疗记录正文为节选。')
      if (result.notice) lines.push(result.notice)
      return lines.join('\n') || '没有找到匹配的已确认资料。'
    },
    openSource(source) {
      const metadata = source && source.metadata ? source.metadata : {}
      if (metadata.report_id) {
        smoothNavigateTo(`/pages/report_detail/report_detail?id=${encodeURIComponent(metadata.report_id)}`)
      } else if (metadata.record_id) {
        smoothNavigateTo('/pages/health_records/health_records')
      } else if (metadata.medicine_id) {
        smoothNavigateTo(`/pages-sub/medicine_detail/medicine_detail?id=${encodeURIComponent(metadata.medicine_id)}`)
      } else if (metadata.visit_id) {
        smoothNavigateTo('/pages/visit_records/visit_records')
      } else if (metadata.url) {
        uni.setClipboardData({ data: metadata.url, success: () => uni.showToast({ title: '来源链接已复制', icon: 'none' }) })
      }
    },
    updateAssistantMessage(id, updates) {
      const index = this.messages.findIndex(item => item.id === id)
      if (index < 0) return
      this.messages[index] = { ...this.messages[index], ...updates }
    }
  }
}
</script>

<style scoped>
.page-container { position: relative; min-height: 100vh; background: #F7F5EE; }
.page-container > app-header, .page-container > .page-content { position: relative; z-index: 1; }
.page-container > .chat-input-row { z-index: 2; }
.new-chat { color: #0E7F72; font-size: 25rpx; margin-left: auto; }
.answer-card { padding: 16rpx 0; border-bottom: 1rpx solid #DDE7E1; }
.answer-card.warning, .care-warning { color: #9B341D; background: #FFF1E8; padding: 16rpx; border-radius: 10rpx; }
.card-heading { display: block; font-weight: 700; margin-bottom: 10rpx; }
.followup-question { margin-top: 18rpx; padding: 16rpx; border: 1rpx solid #DDE7E1; border-radius: 10rpx; }
.followup-question .chip { display: inline-block; margin-top: 10rpx; white-space: normal; }
.custom-nav { position: fixed; top: 0; left: 0; right: 0; z-index: 999; background: rgba(247, 245, 238, 0.32); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px); border-bottom: 1rpx solid rgba(15, 82, 75, 0.08); }
.status-bar { height: var(--status-bar-height); }
.nav-content { height: 100rpx; padding: 0 32rpx; display: flex; align-items: center; justify-content: space-between; }
.nav-back { width: 60rpx; height: 60rpx; display: flex; align-items: center; justify-content: center; }
.nav-back-icon { font-size: 56rpx; color: #17231F; font-weight: 300; line-height: 1; }
.nav-placeholder { width: 60rpx; }
.nav-title { position: absolute; left: 50%; transform: translateX(-50%); font-size: 36rpx; font-weight: 700; color: #17231F; }
.page-content { padding: 24rpx 28rpx calc(150rpx + env(safe-area-inset-bottom)); }
.avatar.assistant-avatar { background: #087F71; }
.assistant-avatar image { width: 36rpx; height: 36rpx; }

.chat-card { padding: 32rpx; border-radius: 22rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; box-shadow: 0 10rpx 24rpx rgba(31, 72, 55, 0.05); }
.chat-item { display: flex; gap: 16rpx; margin-bottom: 24rpx; }.chat-item.user { justify-content: flex-end; }.avatar { width: 64rpx; height: 64rpx; border-radius: 50%; background: #E1F3ED; color: #0E9F8E; display: flex; align-items: center; justify-content: center; font-size: 22rpx; font-weight: 700; flex-shrink: 0; }.user-avatar { background: #EEF2F0; color: #50605A; }
.chat-empty { padding: 28rpx 24rpx; margin-bottom: 24rpx; border-radius: 16rpx; background: #F0F4F1; color: #71817A; font-size: 25rpx; line-height: 1.5; }
.bubble { max-width: 520rpx; padding: 20rpx 24rpx; border-radius: 16rpx; background: #F0F4F1; color: #17231F; font-size: 27rpx; line-height: 1.55; }.user-bubble { background: #E1F3ED; }
.bubble-text { display: block; }
.source-list { margin-top: 16rpx; display: grid; gap: 12rpx; }
.source-item { padding: 16rpx 18rpx; border-radius: 14rpx; background: #F4F7F5; border: 1rpx solid #DDE7E1; }
.source-item.linked { border-color: #BFE3D6; }
.citation-id { display: inline-block; margin-right: 8rpx; font-size: 20rpx; font-weight: 700; color: #0E8B7D; }
.source-title { display: inline; font-size: 23rpx; font-weight: 700; color: #0E9F8E; }
.source-excerpt { display: block; margin-top: 8rpx; font-size: 21rpx; line-height: 1.45; color: #71817A; }
.source-domain { display: block; margin-top: 6rpx; font-size: 19rpx; color: #9AA8A1; word-break: break-all; }
.source-open { display: block; margin-top: 8rpx; font-size: 21rpx; color: #0E8B7D; text-align: right; }
.safety-note { display: block; margin-top: 12rpx; font-size: 21rpx; line-height: 1.4; color: #9AA8A1; }
.question-chips { display: flex; flex-wrap: wrap; gap: 14rpx; margin: 18rpx 0 28rpx; }.chip { padding: 12rpx 20rpx; border-radius: 999rpx; background: #E1F3ED; color: #0E9F8E; font-size: 24rpx; border: 1rpx solid #BFE3D6; }
.chat-input-row { position: fixed; left: 0; right: 0; bottom: 0; display: flex; gap: 14rpx; padding: 18rpx 28rpx calc(18rpx + env(safe-area-inset-bottom)); background: rgba(244, 247, 245, 0.96); border-top: 1rpx solid #DDE7E1; }.chat-input { flex: 1; height: 76rpx; padding: 0 22rpx; border-radius: 14rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; color: #17231F; font-size: 27rpx; }.send-btn { width: 120rpx; height: 76rpx; display: flex; align-items: center; justify-content: center; border-radius: 14rpx; background: #0E9F8E; color: #FFFFFF; font-size: 26rpx; font-weight: 700; }.send-btn.disabled { opacity: 0.5; }
.chat-card { border-color: rgba(23, 63, 53, .08); }
</style>
