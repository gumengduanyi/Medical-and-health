<template>
  <view v-if="src || compact" class="medicine-photo" :class="{ compact }">
    <image v-if="!src" class="photo-placeholder" src="/static/icons/dashboard/capsule.png" mode="aspectFit" />
    <image v-if="localPath" class="photo" :src="localPath" mode="aspectFit" @click="preview" @error="imageFailed" />
    <text v-else-if="loading">药品图片加载中…</text>
    <view v-if="error" class="photo-error"><text>{{ error }}</text><button size="mini" @click="load">{{ compact ? '重试' : '重新加载图片' }}</button></view>
  </view>
</template>

<script>
import { downloadFile } from '@/services/request.js'

export default {
  props: { src: { type: String, default: '' }, compact: Boolean },
  data() { return { localPath: '', loading: false, error: '', loadVersion: 0 } },
  watch: { src: { immediate: true, handler() { this.load() } } },
  beforeUnmount() { this.loadVersion += 1 },
  methods: {
    async load() {
      const version = ++this.loadVersion
      this.localPath = ''; this.error = ''; this.loading = Boolean(this.src)
      if (!this.src) return
      try {
        const path = await downloadFile({ url: this.src })
        if (version === this.loadVersion) this.localPath = path
      } catch (error) {
        if (version === this.loadVersion) this.error = error?.message || '药品图片加载失败'
      } finally {
        if (version === this.loadVersion) this.loading = false
      }
    },
    imageFailed() { this.localPath = ''; this.error = '药品图片无法显示，请重新加载' },
    preview() { if (this.localPath) uni.previewImage({ current: this.localPath, urls: [this.localPath] }) }
  }
}
</script>

<style scoped>
.medicine-photo { margin: 16rpx 0; color: #71817a; }
.photo { display: block; width: 100%; height: 240rpx; border-radius: 16rpx; }
.compact { min-height: 154rpx; margin: 0; padding: 8rpx; box-sizing: border-box; display: flex; align-items: center; justify-content: center; border-radius: 18rpx; background: #EDF3EF; color: #50645D; text-align: center; font-size: 19rpx; }
.compact .photo { height: 138rpx; }
.photo-placeholder { width: 56rpx; height: 56rpx; }
.compact .photo-error button { margin: 6rpx 0 0; padding: 0 10rpx; font-size: 20rpx; }
</style>
