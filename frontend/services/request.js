import { API_CONFIG } from '@/config/api.config.js'
import { clearAuthSession, getActiveMemberId, getAuthSessionRevision, getAuthToken, getRefreshToken, setRefreshedAuthSession } from '@/store/user.js'
import { assertNetworkAvailable } from '@/services/network.js'

let pendingRefresh = null

function buildUrl(url, useAuth) {
  if (!/^https?:\/\//i.test(url)) {
    if (url.startsWith('/api/')) return `${API_CONFIG.baseURL.replace(/\/api(?:\/v1)?$/, '')}${url}`
    return `${API_CONFIG.baseURL}${url}`
  }
  const origin = value => (value.match(/^https?:\/\/[^/]+/i) || [''])[0].toLowerCase()
  if (useAuth && origin(url) !== origin(API_CONFIG.baseURL)) {
    throw new Error('不能向其他服务发送登录凭证')
  }
  return url
}

function normalizeError(error = {}) {
  const data = error.data || {}
  const detail = Array.isArray(data.detail) ? data.detail.map(item => item.msg || '').filter(Boolean).join('；') : data.detail
  const headers = error.header || {}
  const retryAfterHeader = Object.entries(headers).find(([name]) => name.toLowerCase() === 'retry-after')?.[1]
  const fallback = { 401: '登录已过期，请重新登录', 403: '没有访问权限', 429: '请求过于频繁，请稍后重试' }
  return {
    statusCode: error.statusCode || 0,
    code: data.code || error.code || error.errCode || 'REQUEST_ERROR',
    message: data.message || detail || error.errMsg || error.message || fallback[error.statusCode] || '服务暂不可用，请稍后重试',
    retryAfter: Number(error.retryAfter || retryAfterHeader) || 0,
    data
  }
}

function checkScope(scope) {
  if (scope && (scope.revision !== getAuthSessionRevision() || scope.member !== getActiveMemberId())) {
    throw Object.assign(new Error('账号或家庭档案已切换，请重新加载'), { code: 'SCOPE_CHANGED' })
  }
}

function sendOnce(kind, options) {
  assertNetworkAvailable()
  const { url, method = 'GET', data = {}, header = {}, useAuth = true } = options
  const token = useAuth ? getAuthToken() : ''
  const member = useAuth ? getActiveMemberId() : ''
  const headers = {
    ...(kind === 'request' ? { 'Content-Type': 'application/json' } : {}),
    ...header,
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(token && member ? { 'X-Health-Member': member } : {})
  }
  return new Promise((resolve, reject) => {
    const args = {
      url: buildUrl(url, useAuth), header: headers,
      timeout: options.timeout || (kind === 'request' ? API_CONFIG.timeout : API_CONFIG.uploadTimeout),
      success(response) {
        if (response.statusCode >= 200 && response.statusCode < 300) {
          if (kind === 'downloadFile') {
            if (response.tempFilePath) resolve(response.tempFilePath)
            else reject(normalizeError({ message: '文件下载结果无效' }))
            return
          }
          if (kind === 'uploadFile' && typeof response.data === 'string') {
            try { resolve(JSON.parse(response.data)) }
            catch (error) { reject(normalizeError({ message: '上传服务返回了无效响应' })) }
            return
          }
          resolve(response.data)
        } else {
          let responseData = response.data
          if (typeof responseData === 'string') {
            try { responseData = JSON.parse(responseData) }
            catch (error) { responseData = {} }
          }
          reject(normalizeError({ statusCode: response.statusCode, data: responseData, header: response.header }))
        }
      },
      fail(error) { reject(normalizeError(error)) }
    }
    if (kind === 'request') Object.assign(args, { method, data })
    if (kind === 'uploadFile') Object.assign(args, { filePath: options.filePath, name: options.name || 'file', formData: options.formData || {} })
    uni[kind](args)
  })
}

function refreshAccessToken(revision) {
  if (pendingRefresh?.revision === revision) return pendingRefresh.promise
  const refreshToken = getRefreshToken()
  if (!refreshToken) return Promise.reject(normalizeError({ statusCode: 401 }))
  const current = { revision }
  current.promise = sendOnce('request', {
    url: '/auth/refresh', method: 'POST', data: { refreshToken }, useAuth: false
  }).then(response => {
    setRefreshedAuthSession({ token: response.token || response.accessToken || response.access_token,
      refreshToken: response.refreshToken || response.refresh_token, user: response.user }, revision, refreshToken)
  }).finally(() => { if (pendingRefresh === current) pendingRefresh = null })
  pendingRefresh = current
  return current.promise
}

async function execute(kind, options) {
  const scope = options.useAuth === false ? null : { revision: getAuthSessionRevision(), member: getActiveMemberId() }
  const sentToken = getAuthToken()
  let retryCount = 0
  const maxRetries = 2
  
  while (true) {
    try {
      let result
      try {
        result = await sendOnce(kind, options)
      } catch (error) {
        checkScope(scope)
        // 处理 429 限流自动重试
        if (error.statusCode === 429 && retryCount < maxRetries && error.retryAfter > 0) {
          retryCount++
          const delay = Math.min(error.retryAfter * 1000, 30000) // 最多等待 30 秒
          console.log(`请求被限流，${delay / 1000}秒后自动重试（${retryCount}/${maxRetries}）`)
          await new Promise(resolve => setTimeout(resolve, delay))
          continue // 重试
        }
        if (!scope || error.statusCode !== 401) throw error
        if (sentToken === getAuthToken()) await refreshAccessToken(scope.revision)
        checkScope(scope)
        result = await sendOnce(kind, options)
      }
      checkScope(scope)
      return result
    } catch (error) {
      if (error.code === 'AUTH_STORAGE_ERROR') throw normalizeError(error)
      checkScope(scope)
      if (scope && error.statusCode === 401) {
        clearAuthSession()
        uni.$emit?.('auth:expired')
      }
      throw normalizeError(error)
    }
  }
}

function run(kind, options) {
  const title = options.loadingText
  if (!title) return execute(kind, options)
  uni.showLoading({ title, mask: true })
  return execute(kind, options).finally(() => uni.hideLoading())
}

export function request(options = {}) { return run('request', options) }
export function uploadFile(options = {}) { return run('uploadFile', options) }
export function downloadFile(options = {}) { return run('downloadFile', options) }
