<template>
  <view v-if="visible" class="usage-fallback">
    <text class="usage-title">说明书用法用量（参考，非个人医嘱）</text>
    <text v-if="loading" class="usage-note">正在按药名、规格、厂家查询并核验来源…</text>
    <template v-else-if="usage">
      <text selectable class="usage-text">{{ usage.text }}</text>
      <text class="usage-note">{{ usage.specification }} · {{ usage.manufacturer }}</text>
      <text class="usage-note">来源：{{ usage.sourceTitle }}</text>
      <text selectable class="usage-source">{{ usage.sourceUrl }}</text>
      <text class="usage-note">以上为来源内容的 AI 转述摘要，不是完整原文，也未经过独立人工审核；请打开原说明书核对。未写入个人用药用法或服药计划。</text>
    </template>
    <text v-else-if="error" class="usage-note">{{ error }}</text>
    <button v-if="!loading" class="usage-retry" @click="$emit('retry')">重新查询说明书用法</button>
  </view>
</template>

<script>
export default {
  props: {
    personalDose: { type: String, default: '' },
    usage: { type: Object, default: null },
    loading: { type: Boolean, default: false },
    error: { type: String, default: '' }
  },
  emits: ['retry'],
  computed: {
    visible() { return !this.personalDose.trim() && Boolean(this.usage || this.loading || this.error) }
  }
}
</script>

<style scoped>
.usage-fallback { margin-top: 18rpx; padding: 20rpx; border: 1rpx solid #DDE7E1; border-radius: 12rpx; background: #F0F7F4; }
.usage-title, .usage-text, .usage-note, .usage-source { display: block; line-height: 1.65; }
.usage-title { color: #0E7F72; font-size: 25rpx; font-weight: 700; }
.usage-text { margin-top: 12rpx; color: #17231F; font-size: 25rpx; white-space: pre-wrap; }
.usage-note { margin-top: 10rpx; color: #71817A; font-size: 22rpx; }
.usage-source { color: #0E7F72; font-size: 21rpx; word-break: break-all; }
.usage-retry { margin-top: 14rpx; color: #0E7F72; background: #E1F3ED; font-size: 23rpx; }
</style>
