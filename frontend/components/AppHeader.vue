<template>
  <view class="header-spacer" :class="{ dark }" :style="{ height: `${height}px` }">
    <view class="app-header" :class="{ dark }" :style="{ paddingTop: `${layout.status}px` }">
      <view class="header-row" :class="{ 'header-sub': back }" :style="{ height: `${layout.row}px`, paddingRight: layout.reserve ? `${layout.reserve}px` : '' }">
        <view v-if="back" class="header-back" role="button" aria-label="返回" hover-class="header-pressed" @tap.stop="$emit('back')">
          <image src="/static/icons/dashboard/chevron.png" mode="aspectFit" />
        </view>
        <view v-else class="header-leading"><slot name="leading" /></view>
        <text class="header-title">{{ title }}</text>
        <view v-if="action" class="header-action" :class="{ danger }" role="button" hover-class="header-pressed" @tap.stop="$emit('action')">{{ action }}</view>
      </view>
      <slot name="overlay" />
    </view>
  </view>
</template>

<script>
import { navigationLayout } from '@/utils/navigation-layout.js'

export default {
  props: { title: String, back: Boolean, dark: Boolean, action: String, danger: Boolean },
  emits: ['back', 'action'],
  data() { return { layout: navigationLayout(uni) } },
  computed: { height() { return this.layout.status + this.layout.row } },
  mounted() { uni.onWindowResize?.(this.updateLayout) },
  beforeUnmount() { uni.offWindowResize?.(this.updateLayout) },
  methods: { updateLayout() { this.layout = navigationLayout(uni) } }
}
</script>

<style scoped>
.header-spacer { position: relative; z-index: 2; display: block; flex: none; background: transparent; }
.header-spacer.dark { background: transparent; }
.app-header { position: relative; width: 100%; box-sizing: border-box; z-index: 1; background: transparent; border-bottom: 1rpx solid rgba(15, 82, 75, 0.12); }
.app-header.dark { background: transparent; border-color: transparent; }
.header-row { position: relative; display: flex; align-items: center; gap: 12rpx; padding: 0 24rpx; box-sizing: border-box; }
.header-title { position: absolute; top: 50%; left: 50%; width: calc(100% - 176rpx); transform: translate(-50%, -50%); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: center; color: #173F35; font-size: 34rpx; font-weight: 700; }
.header-sub .header-title { text-align: left; }
.header-sub .header-title { position: static; width: auto; flex: 1; transform: none; }
.header-leading { width: 64rpx; flex-shrink: 0; }
.dark .header-title { color: #FFF; }
.header-back, .header-action { flex-shrink: 0; display: flex; align-items: center; justify-content: center; height: 60rpx; border-radius: 18rpx; background: #E7F2EC; color: #176857; }
.header-back { width: 60rpx; }
.header-back image { width: 32rpx; height: 32rpx; transform: rotate(180deg); }
.header-action { padding: 0 14rpx; font-size: 24rpx; font-weight: 600; }
.header-action.danger { background: #F8EAE6; color: #9C3E33; }
.header-pressed { opacity: .65; }
</style>
