const reasonLabels: Record<string, string> = {
  MISSING_REVIEW_INPUT: '缺少可核对的原文或关联风险，需要人工补充核验',
  DIRECTED_BUDGET_EXHAUSTED: '自动复查未完成，请继续人工核对',
  INVALID_DIRECTED_OUTPUT: '复查回答未通过格式或引用校验，需要人工核验',
  FACT_REVIEW_ONLY: '仅核对事实意见，依据有效性仍需单独判断',
}
export function workflowExplanation(value: string) {
  if (!value) return '尚未形成明确复查说明，请人工核对'
  if (reasonLabels[value]) return reasonLabels[value]
  return /\b[A-Z][A-Z0-9_]{3,}\b/.test(value) ? '系统复查未形成可采纳结论，请人工核对；原始记录见技术详情' : value
}
export const agentLabel = (agent: string) => ({ legal: '法务', finance: '财务', system: '规则校验' })[agent] || '其他审查来源'
