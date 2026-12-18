import { API_ENDPOINTS } from '@/config/api.config.js'
import { request, uploadFile } from '@/services/request.js'
import { getActiveMemberId, getAuthSessionRevision, getUserState } from '@/store/user.js'
import { getStorage, removeStorage, setStorage, STORAGE_KEYS } from '@/store/storage.js'
import { prepareOcrImage } from '@/utils/ocr-image.js'

const OCR_POLL_INTERVAL = 2000
const OCR_MAX_ATTEMPTS = (30 * 60 * 1000) / OCR_POLL_INTERVAL

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function getJobUrl(jobId) {
  return API_ENDPOINTS.ocr.job.replace(':id', jobId)
}

function currentJobScope() {
  return {
    ownerId: getUserState().user?.id || '',
    memberId: getActiveMemberId() || ''
  }
}

function getPendingJob(sourceType) {
  const pendingJobs = getStorage(STORAGE_KEYS.pendingOcrJobs, [])
  const scope = currentJobScope()
  if (!scope.ownerId || !Array.isArray(pendingJobs)) return null
  return pendingJobs.find(pending => pending.sourceType === sourceType
    && pending.ownerId === scope.ownerId && pending.memberId === scope.memberId) || null
}

function savePendingJob(job) {
  const pendingJobs = getStorage(STORAGE_KEYS.pendingOcrJobs, [])
  const current = Array.isArray(pendingJobs) ? pendingJobs : []
  setStorage(STORAGE_KEYS.pendingOcrJobs, [...current.filter(item => item.sourceType !== job.sourceType
    || item.ownerId !== job.ownerId || item.memberId !== job.memberId), job])
}

function clearPendingJob(jobId) {
  const pendingJobs = getStorage(STORAGE_KEYS.pendingOcrJobs, [])
  if (!Array.isArray(pendingJobs)) return
  const remaining = pendingJobs.filter(pending => pending.jobId !== jobId)
  if (remaining.length) setStorage(STORAGE_KEYS.pendingOcrJobs, remaining)
  else removeStorage(STORAGE_KEYS.pendingOcrJobs)
}

async function pollOcrJob(job) {
  const revision = getAuthSessionRevision()
  for (let attempt = 0; attempt < OCR_MAX_ATTEMPTS; attempt += 1) {
    assertJobScope(job, revision)
    let status
    try {
      status = await request({ url: getJobUrl(job.jobId), method: 'GET' })
    } catch (error) {
      if (error.statusCode === 404) clearPendingJob(job.jobId)
      throw error
    }
    assertJobScope(job, revision)
    if (status.status === 'succeeded') {
      clearPendingJob(job.jobId)
      return status.result
    }
    if (status.status === 'failed') {
      clearPendingJob(job.jobId)
      throw new Error(status.error || 'OCR 识别失败')
    }
    await sleep(OCR_POLL_INTERVAL)
  }
  throw new Error('等待识别超时，任务可能仍在后台处理')
}

async function submitAndWait(url, filePath, formData = {}, sourceType = 'report') {
  const scope = currentJobScope()
  const revision = getAuthSessionRevision()
  const preparedPath = await prepareOcrImage(filePath)
  assertJobScope(scope, revision)
  const job = await uploadFile({ url, filePath: preparedPath, formData })
  assertJobScope(scope, revision)
  if (!job.jobId) return job
  const pending = { jobId: job.jobId, sourceType, ...scope }
  savePendingJob(pending)
  return pollOcrJob(pending)
}

function assertJobScope(job, revision) {
  const scope = currentJobScope()
  if (scope.ownerId !== job.ownerId || scope.memberId !== job.memberId || revision !== getAuthSessionRevision()) {
    throw Object.assign(new Error('账号或家庭档案已切换，请重新开始识别'), { code: 'SCOPE_CHANGED' })
  }
}

export function scanReport(filePath, formData = {}) {
  return submitAndWait(API_ENDPOINTS.ocr.scanReport, filePath, formData, 'report')
}

export function scanMedicine(filePath, formData = {}) {
  return submitAndWait(API_ENDPOINTS.ocr.scanMedicine, filePath, formData, 'medicine')
}

export function resumePendingOcr(sourceType) {
  const pending = getPendingJob(sourceType)
  return pending ? pollOcrJob(pending) : Promise.resolve(null)
}

export function hasPendingOcr(sourceType) {
  return Boolean(getPendingJob(sourceType))
}

export function confirmOcrResult(data) {
  return request({
    url: API_ENDPOINTS.ocr.confirm,
    method: 'POST',
    data
  })
}
