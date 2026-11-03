import { expect, test } from '@playwright/test'

import { evidenceMeta, isEvidenceVerified, riskEvidenceMeta, relationEvidenceMeta, riskEvidenceDimensions } from '../src/utils/risk-evidence'
import { riskTitle } from '../src/utils/risk-presentation'


test('maps evidence status to explainable review labels', () => {
  expect(evidenceMeta('supported')).toEqual({ label: '依据与原文已核验', type: 'success' })
  expect(evidenceMeta('partially_supported')).toEqual({ label: '支持关系待核验', type: 'warning' })
  expect(evidenceMeta('unsupported')).toEqual({ label: '证据不足 · 待复核', type: 'danger' })
})

test('unknown evidence status defaults to manual review', () => {
  expect(evidenceMeta('legacy')).toEqual({ label: '证据状态未知 · 待复核', type: 'warning' })
})

test('部分支持且无可回读资料时不能宣称来源可信', () => {
  const result = riskEvidenceMeta({ evidence_status: 'partially_supported', rag_sources: [] })
  expect(result.label).not.toContain('可信')
  expect(result.type).not.toBe('success')
})

test('当前证据门禁区分完整有限规则、历史支持和人工确认', () => {
  const risk = { evidence_status: 'supported', support_relation_status: 'supported',
    original_text: '验收后付款',
    support_validator_version: 'support-deterministic-v1', original_text_verified: true,
    support_validation_failed_stage: 'none', support_validation_reason_code: 'EVIDENCE_SUPPORTS_CLAIM',
    evidence_ids: ['KC-1'], rag_sources: [{ source: '民法典', content: '测试法条', reliable: true, applicability_status: 'applicable' }] }
  expect(isEvidenceVerified(risk)).toBe(true)
  expect(riskEvidenceMeta(risk).type).toBe('success')
  expect(isEvidenceVerified({ ...risk, support_validator_version: 'rules-v2' })).toBe(false)
  expect(riskEvidenceMeta({ evidence_status: 'supported' }).type).toBe('warning')
  expect(isEvidenceVerified({ ...risk, evidence_ids: [] })).toBe(false)
  expect(isEvidenceVerified({ ...risk, original_text: '' })).toBe(false)
  expect(isEvidenceVerified({ ...risk, support_validation_failed_stage: 'facts' })).toBe(false)
  expect(isEvidenceVerified({ ...risk, rag_sources: [{ source: '网页', content: '候选', reliable: false, applicability_status: 'applicable' }] })).toBe(false)
  expect(riskEvidenceMeta({ evidence_status: 'unsupported', support_relation_status: 'unclear' }).type).toBe('danger')
  expect(relationEvidenceMeta({ status: 'supported', validator_version: 'rules-v2' }, risk).type).toBe('warning')
  const relation = { status: 'supported', validator_version: 'support-deterministic-v1', failed_stage: 'none', reason_code: 'EVIDENCE_SUPPORTS_CLAIM' }
  expect(relationEvidenceMeta(relation, risk).type).toBe('success')
  expect(relationEvidenceMeta(relation, { evidence_status: 'supported' }).type).toBe('warning')
  expect(riskEvidenceDimensions(risk).find(item => item.key === 'support')?.label).toBe('已核验支持')
  for (const patch of [
    { secondary_review_status: 'conflict' },
    { evidence_status: 'contradicted' },
    { support_relation_status: 'contradicted' },
    { support_validation_reason_code: 'CONFLICTING_EVIDENCE' },
  ]) {
    const conflictingRisk = { ...risk, ...patch }
    expect(isEvidenceVerified(conflictingRisk)).toBe(false)
    expect(riskEvidenceMeta(conflictingRisk).type).toBe('danger')
    expect(riskEvidenceDimensions(conflictingRisk).find(item => item.key === 'support')?.label).toBe('存在矛盾')
  }
})

test('缺失字段与空来源不能升格，人工确认独立于依据状态', () => {
  const missing = riskEvidenceDimensions({})
  expect(missing.map(item => item.label)).toEqual(['未记录', '无可回读资料', '未记录', '未记录'])
  const confirmed = { review_status: 'confirmed', original_text_verified: true, original_text: '',
    evidence_status: 'supported', rag_sources: [{ source: ' ', content: '正文' }, { source: '法规', content: ' ' }] }
  expect(isEvidenceVerified(confirmed)).toBe(false)
  expect(riskEvidenceDimensions(confirmed).map(item => item.label)).toEqual(['未记录', '无可回读资料', '待核验', '已确认'])
})

test('风险标题保留金额、编号和不确定语气，空说明或原因码回退类别', () => {
  expect(riskTitle({ risk_reason: '合同A_2026_001按USD 100.50/日计费，可能增加负担。请核对。' }))
    .toBe('合同A_2026_001按USD 100.50/日计费，可能增加负担')
  expect(riskTitle({ category: '付款条款', risk_reason: 'SOURCE_NOT_APPLICABLE；AS_OF_DATE_UNKNOWN' })).toBe('付款条款')
  expect(riskTitle({ category: '付款条款', risk_reason: '  ' })).toBe('付款条款')
  expect(riskTitle({})).toBe('待核对风险')
})
