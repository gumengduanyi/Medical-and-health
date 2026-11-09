import { request } from '@/services/request.js'

export function getNotificationStatus() {
  return request({ url: '/notifications/status' })
}

export function getNotificationHistory() {
  return request({ url: '/notifications/history' })
}

export function recordNotificationSubscription(data) {
  return request({ url: '/notifications/subscriptions', method: 'POST', data })
}

// Call from a user tap; WeChat disallows permission prompts from background timers.
export async function subscribeNotifications() {
  const status = await getNotificationStatus()
  if (!status.enabled) return { ...status, message: status.message || '微信提醒未启用' }
  const templateIds = [...new Set(Object.values(status.templates || {}))].slice(0, 3)
  if (!templateIds.length || typeof uni.requestSubscribeMessage !== 'function') {
    return { enabled: false, message: '请在微信小程序中订阅提醒' }
  }
  const result = await new Promise((resolve, reject) => {
    uni.requestSubscribeMessage({ tmplIds: templateIds, success: resolve, fail: reject })
  })
  const operation = `${Date.now().toString(36)}_${Math.random().toString(36).slice(2)}`
  let accepted = 0
  for (let index = 0; index < templateIds.length; index += 1) {
    const templateId = templateIds[index]
    const consent = result[templateId] === 'accept'
    // Reuse this request_id if the transport retries: never mint a second consent.
    await recordNotificationSubscription({
      request_id: `${operation}_${index}`, template_id: templateId, accepted: consent
    })
    if (consent) accepted += 1
  }
  return {
    enabled: true, accepted,
    message: accepted ? '已申请一次性提醒；实际发送以微信授权和服务配置为准' : '未授权提醒，可再次主动申请'
  }
}
