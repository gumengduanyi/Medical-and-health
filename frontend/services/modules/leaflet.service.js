import { API_CONFIG, API_ENDPOINTS } from '@/config/api.config.js'
import { request } from '@/services/request.js'

export function saveLeafletDraft(data) {
  return request({
    url: API_ENDPOINTS.leaflet.drafts,
    method: 'POST',
    data,
    loadingText: '保存说明书待审核草稿'
  })
}

export function importBaikeLeaflet(data) {
  return request({
    url: API_ENDPOINTS.leaflet.importBaike,
    method: 'POST',
    data,
    loadingText: '导入说明书中'
  })
}

export function discoverLeaflet(data) {
  return request({
    url: API_ENDPOINTS.leaflet.discover,
    timeout: API_CONFIG.aiTimeout,
    method: 'POST',
    data,
    loadingText: '查找说明书中'
  })
}

export function previewLeafletSource(data) {
  return request({
    url: `${API_ENDPOINTS.leaflet.list}/source-preview`,
    timeout: API_CONFIG.aiTimeout,
    method: 'POST',
    data,
    loadingText: '读取来源并整理摘要'
  })
}

export function confirmLeafletSource(data) {
  return request({
    url: `${API_ENDPOINTS.leaflet.list}/source-confirm`,
    timeout: API_CONFIG.aiTimeout,
    method: 'POST',
    data,
    loadingText: '保存待审核说明书摘要'
  })
}

export function getLeafletReviewQueue() {
  return request({
    url: `${API_ENDPOINTS.leaflet.list}/review-queue`,
    method: 'GET',
    loadingText: '加载待审核说明书'
  })
}

export function approveLeaflet(id, note = '') {
  return request({
    url: API_ENDPOINTS.leaflet.approve.replace(':id', id),
    method: 'POST',
    data: { note },
    loadingText: '审核说明书中'
  })
}