<template>
  <view v-if="candidates.length" class="ocr-regions">
    <text class="ocr-regions-title">局部复识别 · 待核对</text>
    <text class="ocr-regions-note">以下仅是文字候选，不是已确认药名或规格，不会自动填入。请对照原图后手动编辑；坐标基于缩放或转正后的图片。</text>
    <view v-for="(region, index) in candidates" :key="index" class="ocr-region">
      <text class="ocr-region-source">区域 {{ index + 1 }} · {{ region.model }} · 处理后坐标 {{ region.position }}</text>
      <text selectable class="ocr-region-original">首轮文字：{{ region.originalText || '未读清' }}</text>
      <text v-for="(item, candidateIndex) in region.options" :key="candidateIndex" selectable class="ocr-region-option">{{ item.text }}（引擎分数 {{ item.percent }}%，非正确率；旋转 {{ item.angle }}°）</text>
      <text v-if="!region.options.length" class="ocr-regions-note">本区域没有可展示的可靠候选，请查看原图或重新拍摄。</text>
    </view>
  </view>
</template>

<script>
export default {
  props: { regions: { type: Array, default: () => [] } },
  computed: {
    candidates() {
      return this.regions.slice(0, 3).filter(region => region && typeof region === 'object').map(region => {
        const seen = new Set()
        const alternatives = Array.isArray(region.alternatives) ? region.alternatives : []
        const options = alternatives.filter(item => {
          if (!item || typeof item.text !== 'string' || !item.text.trim() || typeof item.score !== 'number'
            || !Number.isFinite(item.score) || item.score < 0.85 || item.score > 1) return false
          const key = item.text.trim()
          if (seen.has(key)) return false
          seen.add(key)
          return true
        }).slice(0, 5).map(item => ({ text: item.text.trim(), percent: Math.round(item.score * 100),
          angle: [0, 90, 180, 270].includes(item.rotationCCW) ? item.rotationCCW : 0 }))
        const box = Array.isArray(region.box) && region.box.length === 4
          && region.box.every(value => typeof value === 'number' && Number.isFinite(value))
          ? region.box.map(value => Math.round(value)).join(', ') : '未提供'
        return { originalText: typeof region.originalText === 'string' ? region.originalText : '',
          model: ['mobile', 'server'].includes(region.model) ? region.model : 'OCR', position: box, options }
      })
    }
  }
}
</script>

<style scoped>
.ocr-regions { margin-top: 24rpx; padding: 22rpx; border: 1rpx solid #DDE7E1; border-radius: 14rpx; background: #F4F7F5; }
.ocr-regions-title { display: block; color: #17231F; font-size: 27rpx; font-weight: 700; }
.ocr-regions-note { display: block; margin-top: 10rpx; color: #71817A; font-size: 23rpx; line-height: 1.6; }
.ocr-region { margin-top: 16rpx; padding-top: 14rpx; border-top: 1rpx solid #DDE7E1; }
.ocr-region-source, .ocr-region-original, .ocr-region-option { display: block; margin-top: 8rpx; font-size: 23rpx; line-height: 1.6; word-break: break-all; }
.ocr-region-source { color: #71817A; }.ocr-region-original { color: #50605A; }.ocr-region-option { color: #0E7F72; }
</style>
