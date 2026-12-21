// 功能：提供 PDF 原文预览的片段清洗、中英文高亮词元提取与页码边界校验纯函数。

const STOP_WORDS = new Set([
  'the',
  'and',
  'for',
  'with',
  'that',
  'this',
  'from',
  'into',
  'are',
  'was',
  'were',
  'has',
  'have',
  'not',
  'but',
  'page',
])

export function cleanPdfChunkText(text: string | null): string {
  if (!text) return '(无文本内容)'
  return text.replace(/<!--\s*page:\s*\d+\s*-->\s*/gi, '').trim()
}

export function clampPdfPage(page: number, total: number): number {
  if (!Number.isFinite(page) || total <= 0) return 1
  return Math.max(1, Math.min(Math.trunc(page), total))
}

export function extractHighlightTokens(text: string | null, maxTokens = 16): string[] {
  if (!text || maxTokens <= 0) return []
  const cleaned = text
    .replace(/<!--\s*page:\s*\d+\s*-->/gi, ' ')
    .replace(/[#*`>|]/g, ' ')
    .trim()
  const rawMatches = cleaned.match(/[A-Za-z0-9][A-Za-z0-9._-]{2,}|[\u4e00-\u9fff]{2,6}/g) ?? []
  const unique: string[] = []
  for (const token of rawMatches) {
    const lower = token.toLowerCase()
    if (STOP_WORDS.has(lower)) continue
    if (!unique.includes(lower)) unique.push(lower)
    if (unique.length >= maxTokens) break
  }
  return unique
}
