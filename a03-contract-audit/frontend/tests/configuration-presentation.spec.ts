import { expect, test } from '@playwright/test'
import { auditLogMatchesDateRange, knowledgeCardPresentation } from '../src/utils/configuration-presentation'

const knowledge = { id: 'K01', cat: '法律法规' as const, date: '2026-11-03', chips: [] }

test('已有条次和主题突出展示并保留法源名称', () => {
  expect(knowledgeCardPresentation({ ...knowledge, title: '《民法典》第585条 违约金', desc: '当事人可以约定…' })).toEqual({
    displayTitle: '第585条 · 违约金', source: '《民法典》',
  })
  expect(knowledgeCardPresentation({ ...knowledge, title: '中华人民共和国民法典', desc: '第五百八十五条【违约金】当事人可以约定…' })).toEqual({
    displayTitle: '第五百八十五条 · 违约金', source: '中华人民共和国民法典',
  })
})

test('正文中引用的其他条次不能冒充本条标题', () => {
  const card = { ...knowledge, title: '司法解释说明', desc: '依照第五百八十五条规定，适用以下原则。' }
  expect(knowledgeCardPresentation(card)).toEqual({ displayTitle: card.title, source: '' })
})

test('日志范围按本地日历包含结束日任意时间', () => {
  const range: [Date, Date] = [new Date(2026, 10, 3), new Date(2026, 10, 4)]
  expect(auditLogMatchesDateRange('2026-11-03 00:00', range)).toBe(true)
  expect(auditLogMatchesDateRange('2026-11-04 23:59', range)).toBe(true)
  expect(auditLogMatchesDateRange('2026-11-02 23:59', range)).toBe(false)
  expect(auditLogMatchesDateRange('2026-11-05 00:00', range)).toBe(false)
  expect(auditLogMatchesDateRange('未记录', range)).toBe(false)
  expect(auditLogMatchesDateRange('2026-11-05 00:00', null)).toBe(true)
})
