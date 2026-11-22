import { request } from '@/services/request.js'

export function getFamilyMembers() {
  return request({ url: '/members' })
}

export function createFamilyMember(data) {
  return request({ url: '/members', method: 'POST', data })
}

export function archiveFamilyMember(id) {
  return request({ url: `/members/${encodeURIComponent(id)}`, method: 'DELETE' })
}
