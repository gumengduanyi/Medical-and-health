import { API_ENDPOINTS, IS_DEVELOPMENT } from '@/config/api.config.js'
import { request } from '@/services/request.js'
import { clearAuthSession, getAuthSessionRevision, setAuthSession, setCurrentUser } from '@/store/user.js'

export function loginWithWechat(extraData = {}) {
  return new Promise((resolve, reject) => {
    uni.login({
      provider: 'weixin',
      success: async ({ code }) => {
        try {
          const response = await request({
            url: API_ENDPOINTS.auth.wechatLogin,
            method: 'POST',
            data: { code, ...extraData },
            useAuth: false,
            loadingText: '登录中'
          })
          const token = response.token || response.accessToken || response.access_token
          if (!token || !response.user) throw new Error('登录响应缺少用户信息或凭证')
          setAuthSession({ token, refreshToken: response.refreshToken || response.refresh_token || '', user: response.user })
          resolve(response)
        } catch (error) {
          reject(error)
        }
      },
      fail(error) {
        reject({ message: error.errMsg || '微信登录失败', data: error })
      }
    })
  })
}

export async function loginWithTestAccount() {
  if (!IS_DEVELOPMENT) throw new Error('测试账号仅限开发环境登录')
  const response = await request({
    url: API_ENDPOINTS.auth.wechatLogin,
    method: 'POST',
    data: { code: 'test-account-20261031', nickname: '测试' },
    useAuth: false,
    loadingText: '登录中'
  })
  if (response.user?.id !== 'user_2d18df539da0b7e5cc043855' || !(response.token || response.accessToken || response.access_token)) {
    throw new Error('测试账号身份验证失败')
  }
  setAuthSession({ token: response.token || response.accessToken || response.access_token,
    refreshToken: response.refreshToken || response.refresh_token || '', user: response.user })
  return response
}

export async function fetchCurrentUser() {
  const user = await request({ url: API_ENDPOINTS.auth.me })
  setCurrentUser(user)
  return user
}

export async function logout() {
  const revision = getAuthSessionRevision()
  try {
    await request({ url: API_ENDPOINTS.auth.logout, method: 'POST' })
  } finally {
    if (revision === getAuthSessionRevision()) clearAuthSession()
  }
}
