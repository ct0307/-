const reasonLabels: Record<string, string> = {
  MISSING_REVIEW_INPUT: '缺少可核对的原文或关联风险，需要人工补充核验',
  DIRECTED_BUDGET_EXHAUSTED: '自动复查未完成，请继续人工核对',
  INVALID_DIRECTED_OUTPUT: '复查回答未通过格式或引用校验，需要人工核验',
  FACT_REVIEW_ONLY: '仅核对事实意见，依据有效性仍需单独判断',
  MODEL_TIMEOUT: '自动复查请求超时，请人工核对相关合同与风险',
  MODEL_UNAVAILABLE: '自动复查服务暂不可用，请人工核对相关合同与风险',
  AUDIT_BUDGET_EXHAUSTED: '自动复查已达到处理限额，请继续人工核对',
}
export function workflowExplanation(value?: string) {
  if (!value) return '尚未形成明确复查说明，请人工核对'
  if (reasonLabels[value]) return reasonLabels[value]
  return /^[A-Z][A-Z0-9_]{3,}$/.test(value) ? '自动复查未形成可采纳结论，请结合合同与风险记录人工核对' : value
}
export function directedReviewLabel(review: { status: string; verdict?: string; reason_code?: string }) {
  if (review.status === 'reviewed' && review.verdict === 'agree') return '事实意见一致'
  if (review.status === 'reviewed' && review.verdict === 'disagree') return '事实意见存在分歧'
  if (review.reason_code === 'MISSING_REVIEW_INPUT') return '缺少核对材料'
  if (review.reason_code === 'FACT_REVIEW_ONLY') return '事实意见尚不明确'
  return '自动复查未完成'
}
export const agentLabel = (agent: string) => ({ legal: '法务', finance: '财务', system: '规则校验' })[agent] || '其他审查来源'
