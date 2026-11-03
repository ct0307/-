import type { Rectification } from '@/mock/rectify'

type Actor = { role: string; username: string }
export const isRectificationOpen = (item: Rectification) => !['已闭环', '已接受风险'].includes(item.status)
export function needsMyAction(item: Rectification, actor: Actor) {
  const professional = ['legal', 'finance', 'admin'].includes(actor.role)
  const independent = item.owner !== actor.username && item.submitted_by !== actor.username
  if (item.status === '待复核') return professional && independent && (item.can_review ?? true)
  if (item.status === '待风险接受') return actor.role === 'admin' && independent && (item.can_accept ?? true)
  if (!['待处理', '处理中'].includes(item.status)) return false
  return (item.owner === actor.username && (item.can_execute ?? true))
    || (professional && (item.can_manage ?? true) && (!item.owner || !item.due || !item.acceptance_criteria || !item.note?.trim() || !item.contract_stage || !item.handling_method))
}

export function localDate(date = new Date()) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}
export const isRectificationOverdue = (item: Rectification) => isRectificationOpen(item) && Boolean(item.due) && item.due < localDate()
export function isRectificationDueSoon(item: Rectification) {
  const end = new Date()
  end.setDate(end.getDate() + 3)
  return isRectificationOpen(item) && Boolean(item.due) && item.due >= localDate() && item.due <= localDate(end)
}
