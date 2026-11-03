interface PresentableRisk {
  category?: string
  risk_reason?: string
}

// 直接使用既有说明的完整首句，保留数字、币种和不确定语气，不生成新结论。
export function riskTitle(risk: PresentableRisk): string {
  const reason = risk.risk_reason?.trim() || ''
  const sentence = reason.split(/[。！？\n]/u).map(part => part.trim()).find(Boolean)
  if (!sentence || /^[A-Z0-9_\s;；]+$/u.test(sentence)) return risk.category?.trim() || '待核对风险'
  return sentence
}
