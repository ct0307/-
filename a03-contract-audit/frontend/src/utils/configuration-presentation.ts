import type { KnowledgeCard } from '@/mock/knowledge'

// 使用日志已展示的日期与本地日期范围比较，避免 UTC 换日及结束日被截断。
export function auditLogMatchesDateRange(time: string, range: [Date, Date] | null): boolean {
  if (!range) return true
  const localDate = (date: Date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
  const date = time.slice(0, 10)
  return /^\d{4}-\d{2}-\d{2}$/.test(date)
    && date >= localDate(range[0]) && date <= localDate(range[1])
}

// 只提取资料中已有的条次和主题；不把来源名称或正文推断成法律主题。
export function knowledgeCardPresentation(card: KnowledgeCard): { displayTitle: string; source: string } {
  const fallback = { displayTitle: card.title, source: '' }
  if (card.cat !== '法律法规') return fallback
  const articlePattern = /第[零〇一二三四五六七八九十百千万两\d０-９]+条(?:之[零〇一二三四五六七八九十百千万两\d０-９]+)?/
  const titleArticle = articlePattern.exec(card.title)
  const article = titleArticle ?? new RegExp(`^${articlePattern.source}`).exec(card.desc.trimStart())
  if (!article) return fallback
  const tail = titleArticle
    ? card.title.slice(titleArticle.index + titleArticle[0].length).trim()
    : card.desc.trimStart().slice(article.index + article[0].length).trim()
  const bracketTopic = /^[【\[]([^】\]]+)[】\]]/.exec(tail)?.[1]
  const topic = bracketTopic ?? (titleArticle ? tail.replace(/^[\s:：、—-]+/, '') : '')
  return {
    displayTitle: `${article[0]}${topic ? ` · ${topic}` : ''}`,
    source: titleArticle ? card.title.slice(0, titleArticle.index).trim() : card.title,
  }
}
