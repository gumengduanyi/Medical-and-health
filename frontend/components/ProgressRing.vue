<template>
  <view class="ring" :class="theme" :style="{ '--progress': `${progress}%` }">
    <view class="ring-track"></view>
    <view class="ring-progress"></view>
    <view v-if="progress > 0 && progress < 100" class="ring-caps">
      <view class="ring-axis"><view class="ring-cap" /></view>
      <view class="ring-axis" :style="{ transform: `rotate(${progress * 3.6}deg)` }"><view class="ring-cap" /></view>
    </view>
    <view class="ring-center">
      <text class="ring-value">{{ value == null ? '—' : value }}<text v-if="value != null" class="ring-unit">%</text></text>
      <text v-if="label" class="ring-label">{{ label }}</text>
    </view>
  </view>
</template>

<script>
export default {
  options: { virtualHost: true },
  props: {
    value: { type: Number, default: null },
    label: { type: String, default: '' },
    theme: { type: String, default: 'light' }
  },
  computed: {
    progress() { return Number.isFinite(this.value) ? Math.min(100, Math.max(0, this.value)) : 0 }
  }
}
</script>

<style scoped>
.ring { position: relative; width: 100%; height: 100%; padding: 10rpx; box-sizing: border-box; border-radius: 50%; background: transparent; }
.ring-track, .ring-progress, .ring-caps, .ring-axis { position: absolute; top: 0; right: 0; bottom: 0; left: 0; border-radius: 50%; }
.ring-track { background: #AEDDD8; }
.ring-progress { background: conic-gradient(#19A89D, #3287C1 var(--progress), transparent 0); }
.ring-cap { position: absolute; top: 0; left: 50%; width: 10rpx; height: 10rpx; margin-left: -5rpx; border-radius: 50%; background: #19A89D; }
.ring-axis:last-child .ring-cap { background: #3287C1; }
.ring-progress, .ring-caps { animation: ring-in .28s ease-out; }
@keyframes ring-in { from { opacity: 0; } to { opacity: 1; } }
@media (prefers-reduced-motion: reduce) { .ring-progress, .ring-caps { animation: none; } }
.ring-center { position: relative; z-index: 1; height: 100%; border-radius: 50%; background: #DEF1EE; color: #16454C; display: flex; flex-direction: column; align-items: center; justify-content: center; }
.ring-value { font-size: 50rpx; font-weight: 750; line-height: 1; font-variant-numeric: tabular-nums; }
.ring-unit { font-size: 26rpx; margin-left: 2rpx; }
.ring-label { margin-top: 8rpx; font-size: 19rpx; }
.dark .ring-track { background: #4C9EA7; }
.dark .ring-progress { background: conic-gradient(#FFE29A, #F7B087 var(--progress), transparent 0); }
.dark .ring-cap { background: #FFE29A; }
.dark .ring-axis:last-child .ring-cap { background: #F7B087; }
.dark .ring-center { background: #0B6B80; color: #FFFFFF; }
</style>
