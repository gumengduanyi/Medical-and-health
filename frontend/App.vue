<script>
import { startNetworkMonitoring } from '@/services/network.js'

export default {
  onLaunch() {
    startNetworkMonitoring()
    uni.$on('auth:expired', () => uni.showToast({ title: '登录已过期，请重新登录', icon: 'none' }))
  }
}
</script>

<style>
/* 每个页面公共 css */
page {
  background: #F4F7F5;
  color: #17231F;
  font-family: "Avenir Next", "PingFang SC", "Microsoft YaHei", sans-serif;
  --status-bar-height: 44px;
}

button::after {
  border: none;
}

.tab-item,
.menu-item,
.quick-card,
.shortcut-card,
.entry-card,
button {
  transition: transform 120ms ease-out, opacity 120ms ease-out;
}

.tab-item:active,
.menu-item:active,
.quick-card:active,
.shortcut-card:active,
.entry-card:active,
button:active {
  transform: scale(0.96);
  opacity: 0.82;
}
</style>
