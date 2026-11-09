import { API_ENDPOINTS } from '@/config/api.config.js'
import { uploadFile } from '@/services/request.js'
import { downloadPrivateFile } from '@/services/modules/health.service.js'

export function uploadPhoto(filePath) {
  return uploadFile({
    url: API_ENDPOINTS.upload.photo,
    filePath,
    loadingText: '上传图片中'
  })
}

export function downloadUploadedFile(path) {
  return downloadPrivateFile(path)
}

export function uploadReportFile(filePath) {
  return uploadFile({
    url: API_ENDPOINTS.upload.file,
    filePath,
    loadingText: '上传文件中'
  })
}
