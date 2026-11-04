// 后端时间未带时区时按 UTC 解释，业务日期与展示统一采用北京时间。
const reportTimeZone = 'Asia/Shanghai'
const datePattern = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,9}))?)?(Z|[+-]\d{2}:?\d{2})?)?$/i

function calendarDateValid(year: number, month: number, day: number) {
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0)
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
  return year > 0 && month >= 1 && month <= 12 && day >= 1 && day <= days[month - 1]!
}

function parseReportDate(value: string | null | undefined): Date | null {
  const text = value?.trim()
  if (!text) return null
  const match = datePattern.exec(text)
  if (!match || !calendarDateValid(Number(match[1]), Number(match[2]), Number(match[3]))) return null
  if (Number(match[4] || 0) > 23 || Number(match[5] || 0) > 59 || Number(match[6] || 0) > 59) return null
  const zone = match[8]
  if (zone && zone.toUpperCase() !== 'Z') {
    const offset = zone.slice(1).replace(':', '')
    if (Number(offset.slice(0, 2)) > 23 || Number(offset.slice(2)) > 59) return null
  }
  const normalized = match[4] ? text.replace(' ', 'T') + (zone ? '' : 'Z') : `${text}T00:00:00Z`
  const date = new Date(normalized)
  return Number.isNaN(date.getTime()) ? null : date
}

function dateParts(date: Date, includeTime = false) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: reportTimeZone, year: 'numeric', month: '2-digit', day: '2-digit',
    ...(includeTime ? { hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' as const } : {}),
  }).formatToParts(date)
  return Object.fromEntries(parts.map(part => [part.type, part.value]))
}

export function reportBusinessDate(value: string | null | undefined): string | null {
  const date = parseReportDate(value)
  if (!date) return null
  // YYYY-MM-DD 是业务日期，不附加或换算时区。
  if (value!.trim().length === 10) return value!.trim()
  const parts = dateParts(date)
  return `${parts.year}-${parts.month}-${parts.day}`
}

export function formatReportDate(value: string | null | undefined): string {
  return reportBusinessDate(value) ?? (value?.trim() ? '日期无效' : '暂无记录')
}

export function formatReportDateTime(value: string | null | undefined): string {
  const date = parseReportDate(value)
  if (!date) return value?.trim() ? '日期无效' : '暂无记录'
  if (value!.trim().length === 10) return `${value!.trim()}（北京时间）`
  const parts = dateParts(date, true)
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}:${parts.second}（北京时间）`
}
