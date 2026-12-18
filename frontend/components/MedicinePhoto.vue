<template>
  <view v-if="src" class="medicine-photo">
    <image v-if="localPath" class="photo" :src="localPath" mode="aspectFit" @click="preview" @error="imageFailed" />
    <text v-else-if="loading">药品图片加载中…</text>
    <view v-if="error"><text>{{ error }}</text><button size="mini" @click="load">重新加载图片</button></view>
  </view>
</template>

<script>
import { downloadFile } from '@/services/request.js'

export default {
  props: { src: { type: String, default: '' } },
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
</style>
