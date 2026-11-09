<template>
  <view class="page-container">
    <view class="custom-nav">
      <view class="status-bar"></view>
      <view class="nav-content">
        <view class="nav-back" @click="goBack"><text class="nav-back-icon">‹</text></view>
        <text class="nav-title">AI 健康问答</text>
        <view class="nav-placeholder"></view>
      </view>
    </view>

    <view class="page-content">
    <view class="chat-card">
      <view v-if="!messages.length" class="chat-empty">可以直接提问，也可以选择下方问题开始对话。</view>
      <view v-for="item in messages" :key="item.id" class="chat-item" :class="item.role">
        <view v-if="item.role === 'assistant'" class="avatar">AI</view>
        <view class="bubble" :class="{ 'user-bubble': item.role === 'user' }">
          <text class="bubble-text">{{ item.content }}</text>
          <view v-if="item.sources && item.sources.length" class="source-list">
            <view class="source-item" v-for="(source, index) in item.sources" :key="`${source.id}-${index}`" :class="{ linked: source.metadata && (source.metadata.report_id || source.metadata.record_id) }" @click="openSource(source)">
              <text v-if="source.metadata && source.metadata.citation_id" class="citation-id">[{{ source.metadata.citation_id }}]</text>
              <text class="source-title">{{ source.title }}</text>
              <text class="source-excerpt">{{ source.excerpt }}</text>
              <text v-if="source.metadata && source.metadata.domain" class="source-domain">{{ source.metadata.domain }}{{ source.metadata.published_at ? ` · ${source.metadata.published_at}` : '' }}</text>
              <text v-if="source.metadata && (source.metadata.report_id || source.metadata.record_id || source.metadata.url)" class="source-open">{{ source.metadata.report_id ? '查看报告 ›' : source.metadata.record_id ? '查看健康记录 ›' : '复制来源链接' }}</text>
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
import { sendAiMessage } from '@/services/modules/ai.service.js'
import { safeNavigateBack, smoothNavigateTo } from '@/utils/router.js'

export default {
  data() {
    return {
      inputText: '',
      nextMessageId: 1,
      messages: [],
      loading: false,
      questions: ['我的血压为什么偏高？', '这份体检报告要注意什么？', '阿司匹林有什么禁忌？', '我今天该先处理什么？']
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
        const response = await sendAiMessage({ message, history })
        this.updateAssistantMessage(assistantId, {
          content: response.content || '当前资料不足，暂时没有可返回的结论。',
          sources: response.sources || [],
          safetyNotice: response.safety_notice || ''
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
    openSource(source) {
      const metadata = source && source.metadata ? source.metadata : {}
      if (metadata.report_id) {
        smoothNavigateTo(`/pages/report_detail/report_detail?id=${encodeURIComponent(metadata.report_id)}`)
      } else if (metadata.record_id) {
        smoothNavigateTo('/pages/health_records/health_records')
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
.page-container { min-height: 100vh; background: #F4F7F5; }
.custom-nav { position: fixed; top: 0; left: 0; right: 0; z-index: 999; background: rgba(244, 247, 245, 0.92); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px); border-bottom: 1rpx solid #DDE7E1; }
.status-bar { height: var(--status-bar-height); }
.nav-content { height: 100rpx; padding: 0 32rpx; display: flex; align-items: center; justify-content: space-between; }
.nav-back { width: 60rpx; height: 60rpx; display: flex; align-items: center; justify-content: center; }
.nav-back-icon { font-size: 56rpx; color: #17231F; font-weight: 300; line-height: 1; }
.nav-placeholder { width: 60rpx; }
.nav-title { position: absolute; left: 50%; transform: translateX(-50%); font-size: 36rpx; font-weight: 700; color: #17231F; }
.page-content { padding: 32rpx; padding-top: calc(var(--status-bar-height) + 100rpx + 32rpx); padding-bottom: 150rpx; }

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
</style>
