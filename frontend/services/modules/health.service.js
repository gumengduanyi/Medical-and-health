import { API_CONFIG, API_ENDPOINTS } from '@/config/api.config.js'
import { request } from '@/services/request.js'
import { getAuthToken } from '@/store/user.js'

export function getHealthProfile() {
  return request({ url: API_ENDPOINTS.health.profile })
}

export function saveHealthProfile(data) {
  return request({ url: API_ENDPOINTS.health.profile, method: 'POST', data })
}

export function getHealthRecords() {
  return request({ url: API_ENDPOINTS.health.records })
}

export function getHealthMetrics() {
  return request({ url: API_ENDPOINTS.health.metrics })
}

export function getHealthScore() {
  return request({ url: API_ENDPOINTS.health.score })
}

export function submitReport(data) {
  return request({ url: API_ENDPOINTS.report.create, method: 'POST', data })
}

export function getReports() {
  return request({ url: API_ENDPOINTS.report.list })
}

export function getReport(id) {
  return request({ url: API_ENDPOINTS.report.detail.replace(':id', id) })
}

export function downloadPrivateFile(path) {
  const url = /^https?:\/\//.test(path)
    ? path
    : path.startsWith('/api/')
      ? `${API_CONFIG.baseURL.replace(/\/api$/, '')}${path}`
      : `${API_CONFIG.baseURL}${path}`
  return new Promise((resolve, reject) => {
    uni.downloadFile({
      url,
      header: { Authorization: `Bearer ${getAuthToken()}` },
      success(response) {
        if (response.statusCode === 200 && response.tempFilePath) resolve(response.tempFilePath)
        else reject(new Error('文件下载失败'))
      },
      fail(error) { reject(new Error(error.errMsg || '文件下载失败')) }
    })
  })
}

export function downloadReportExport(id) {
  return downloadPrivateFile(API_ENDPOINTS.report.export.replace(':id', id))
}

export function updateReport(id, data) {
  return request({ url: API_ENDPOINTS.report.update.replace(':id', id), method: 'PUT', data })
}

export function deleteReport(id) {
  return request({ url: API_ENDPOINTS.report.remove.replace(':id', id), method: 'DELETE' })
}

export function getVisits() {
  return request({ url: API_ENDPOINTS.visit.list })
}

export function getVisit(id) {
  return request({ url: API_ENDPOINTS.visit.detail.replace(':id', id) })
}

export function createVisit(data) {
  return request({ url: API_ENDPOINTS.visit.create, method: 'POST', data })
}

export function updateVisit(id, data) {
  return request({ url: API_ENDPOINTS.visit.update.replace(':id', id), method: 'PUT', data })
}

export function deleteVisit(id) {
  return request({ url: API_ENDPOINTS.visit.remove.replace(':id', id), method: 'DELETE' })
}
