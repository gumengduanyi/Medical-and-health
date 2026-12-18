let connected = true
let listening = false

function onNetworkChange({ isConnected }) {
  const next = Boolean(isConnected)
  if (connected && !next) uni.showToast({ title: '网络已断开，请连接后重试', icon: 'none', duration: 3000 })
  connected = next
}

export function startNetworkMonitoring() {
  if (listening) return
  listening = true
  uni.onNetworkStatusChange(onNetworkChange)
  uni.getNetworkType({
    success: ({ networkType }) => onNetworkChange({ isConnected: networkType !== 'none' }),
    fail: () => console.warn('无法获取当前网络状态，将以实际请求结果为准')
  })
}

export function assertNetworkAvailable() {
  if (!connected) throw Object.assign(new Error('网络已断开，请连接后重试'), { code: 'NETWORK_OFFLINE' })
}
