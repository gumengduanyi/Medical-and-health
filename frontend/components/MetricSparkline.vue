<template>
  <view v-if="coordinates.length" class="sparkline">
    <view class="grid-line grid-one"></view><view class="grid-line grid-two"></view>
    <view class="plot">
      <view class="area" :style="{ clipPath: `polygon(0% 100%, ${shape}, 100% 100%)` }" />
      <view class="stroke" :style="{ clipPath: `polygon(${shape}, ${strokeEdge})` }" />
      <view v-for="(point, index) in coordinates" :key="index" class="point" :style="{ left: `${point.x}%`, top: `${point.y}%` }" />
    </view>
    <view class="dates"><text>{{ trend.points[0].date }}</text><text>{{ trend.points[trend.points.length - 1].date }}</text></view>
  </view>
</template>

<script>
export default {
  props: { trend: { type: Object, required: true } },
  computed: {
    coordinates() {
      if (this.trend.delta == null) return []
      const points = this.trend.points
      if (points.length < 2) return []
      const values = points.map(point => Number(point.value))
      if (!values.every(Number.isFinite)) return []
      const dates = points.map(point => Date.parse(point.date))
      const duration = dates[dates.length - 1] - dates[0]
      if (!dates.every(Number.isFinite) || duration <= 0) return []
      const min = Math.min(...values)
      const range = Math.max(...values) - min
      return values.map((value, index) => ({
        x: (dates[index] - dates[0]) * 100 / duration,
        y: range ? 83 - (value - min) * 65 / range : 50
      }))
    },
    shape() { return this.coordinates.map(({ x, y }) => `${x}% ${y}%`).join(', ') },
    strokeEdge() { return this.coordinates.slice().reverse().map(({ x, y }) => `${x}% ${y + 3}%`).join(', ') }
  }
}
</script>

<style scoped>
.sparkline { position: relative; margin: 6rpx 9rpx; }
.plot { position: relative; height: 132rpx; }
.area, .stroke { position: absolute; top: 0; right: 0; bottom: 0; left: 0; }
.area { background: linear-gradient(rgba(76, 185, 160, .32), rgba(233, 249, 244, .2)); }
.stroke { background: #087F71; }
.point { position: absolute; width: 10rpx; height: 10rpx; border: 3rpx solid #FFF; border-radius: 50%; background: #087F71; transform: translate(-50%, -40%); }
.dates { display: flex; justify-content: space-between; margin-top: 7rpx; font-size: 20rpx; color: #50645D; font-variant-numeric: tabular-nums; }
.grid-line { position: absolute; left: 0; right: 0; border-top: 1rpx dashed #DDEDE8; }
.grid-one { top: 36rpx; }.grid-two { top: 89rpx; }
</style>
