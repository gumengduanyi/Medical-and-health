import { getStorage, removeStorage, setStorage, STORAGE_KEYS } from '@/store/storage.js'

const state = {
  token: getStorage(STORAGE_KEYS.authToken, ''),
  refreshToken: getStorage(STORAGE_KEYS.refreshToken, ''),
  user: getStorage(STORAGE_KEYS.currentUser, null)
}

const listeners = []
let activeMemberId = ''
let authSessionRevision = 0

export function getAuthSessionRevision() {
  return authSessionRevision
}

export function getRefreshToken() {
  return state.refreshToken || ''
}

export function getActiveMemberId() {
  return activeMemberId
}

export function selectHealthMember(memberId) {
  if (!state.token) throw new Error('请先登录')
  activeMemberId = String(memberId || '')
}

function notify() {
  listeners.forEach((listener) => listener(getUserState()))
}

export function getUserState() {
  return {
    token: state.token,
    user: state.user,
    isLoggedIn: Boolean(state.token)
  }
}

export function getAuthToken() {
  return state.token || ''
}

export function setAuthSession({ token = '', refreshToken = '', user = null } = {}) {
  if (!token || !user?.id) throw new Error('登录响应缺少用户信息或凭证')
  const persisted = [setStorage(STORAGE_KEYS.authToken, token), setStorage(STORAGE_KEYS.refreshToken, refreshToken),
    setStorage(STORAGE_KEYS.currentUser, user)]
  if (persisted.some(result => result === false)) {
    clearAuthSession()
    throw new Error('无法保存登录凭证，请检查存储空间后重新登录')
  }
  authSessionRevision += 1
  if (state.user?.id !== user?.id || state.token !== token) activeMemberId = ''
  state.token = token
  state.refreshToken = refreshToken
  state.user = user
  notify()
}

export function setRefreshedAuthSession({ token, refreshToken, user }, expectedRevision, expectedRefreshToken) {
  if (authSessionRevision !== expectedRevision || state.refreshToken !== expectedRefreshToken || !state.token) {
    throw Object.assign(new Error('账号已切换，请重新加载'), { code: 'SCOPE_CHANGED' })
  }
  if (!token || !refreshToken || !user || user.id !== state.user?.id) {
    throw new Error('刷新响应缺少凭证或账号不一致')
  }
  if (setStorage(STORAGE_KEYS.authToken, token) === false || setStorage(STORAGE_KEYS.refreshToken, refreshToken) === false) {
    clearAuthSession()
    throw Object.assign(new Error('无法保存登录凭证，请检查存储空间后重新登录'), { code: 'AUTH_STORAGE_ERROR' })
  }
  state.token = token
  state.refreshToken = refreshToken
  notify()
}

export function setCurrentUser(user) {
  state.user = user
  setStorage(STORAGE_KEYS.currentUser, user)
  notify()
}

export function clearAuthSession() {
  authSessionRevision += 1
  activeMemberId = ''
  state.token = ''
  state.refreshToken = ''
  state.user = null
  removeStorage(STORAGE_KEYS.authToken)
  removeStorage(STORAGE_KEYS.refreshToken)
  removeStorage(STORAGE_KEYS.currentUser)
  notify()
}

export function subscribeUser(listener) {
  if (typeof listener !== 'function') return () => {}
  listeners.push(listener)
  listener(getUserState())
  return () => {
    const index = listeners.indexOf(listener)
    if (index >= 0) listeners.splice(index, 1)
  }
}
