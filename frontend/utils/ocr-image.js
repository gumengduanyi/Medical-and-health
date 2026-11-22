import { API_CONFIG } from '@/config/api.config.js'

function imageInfo(src) {
  return new Promise((resolve, reject) => uni.getImageInfo({ src, success: resolve, fail: reject }))
}

function useOriginal(filePath) {
  console.warn('OCR 图片预处理不可用，将上传原图由服务端处理')
  uni.showToast({ title: '图片预处理不可用，使用原图上传', icon: 'none' })
  return filePath
}

export async function prepareOcrImage(filePath) {
  if (!filePath) throw new Error('请选择需要识别的图片')
  if (typeof uni.getImageInfo !== 'function' || typeof uni.compressImage !== 'function') return useOriginal(filePath)
  try {
    const original = await imageInfo(filePath)
    if (![original.width, original.height].every(value => Number.isFinite(value) && value > 0)) throw new Error('图片尺寸无效')
    const longest = Math.max(original.width, original.height)
    const maxSide = API_CONFIG.ocrMaxSide
    if (longest <= maxSide) return filePath
    const scale = maxSide / longest
    const width = Math.max(1, Math.round(original.width * scale))
    const height = Math.max(1, Math.round(original.height * scale))
    const result = await new Promise((resolve, reject) => uni.compressImage({
      src: filePath, quality: 90, compressedWidth: width, compressedHeight: height,
      width: `${width}px`, height: `${height}px`, success: resolve, fail: reject
    }))
    if (!result.tempFilePath) throw new Error('图片压缩未返回文件')
    const actual = await imageInfo(result.tempFilePath)
    const expectedSides = [width, height].sort((a, b) => a - b)
    const actualSides = [actual.width, actual.height].sort((a, b) => a - b)
    if (actualSides.some((side, index) => !Number.isFinite(side) || Math.abs(side - expectedSides[index]) > 1)) {
      throw new Error('图片缩放结果未保留预期尺寸')
    }
    return result.tempFilePath
  } catch (error) {
    return useOriginal(filePath)
  }
}
