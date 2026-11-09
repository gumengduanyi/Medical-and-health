import { request } from '@/services/request.js'

const root = '/medicines'
const encoded = value => encodeURIComponent(value)
export function operationId() { return `cabinet-${Date.now()}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}` }
export function getCabinetOverview(date) { return request({ url: `${root}/manage/overview`, data: { date } }) }
export function getMovements(id) { return request({ url: `${root}/${encoded(id)}/movements` }) }
export function moveStock(id, data) { return request({ url: `${root}/${encoded(id)}/movements`, method: 'POST', data }) }
export function undoMovement(id, request_id) { return request({ url: `${root}/movements/${encoded(id)}/undo`, method: 'POST', data: { request_id } }) }
export function createPlan(id, data) { return request({ url: `${root}/${encoded(id)}/plans`, method: 'POST', data }) }
export function updatePlan(id, data) { return request({ url: `${root}/plans/${encoded(id)}`, method: 'PUT', data }) }
export function checkInPlan(id, data) { return request({ url: `${root}/plans/${encoded(id)}/check-in`, method: 'POST', data }) }
export function getMatchedLeaflets(id) { return request({ url: `${root}/${encoded(id)}/leaflets` }) }
export function getLegacyMedicines() { return request({ url: `${root}/legacy` }) }
export function claimMedicine(id) { return request({ url: `${root}/${encoded(id)}/claim`, method: 'POST' }) }
