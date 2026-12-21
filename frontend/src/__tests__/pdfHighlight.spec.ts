// 功能：验证 PDF 高亮工具函数的片段清洗、页码边界校验与中英文词元提取行为。
import { describe, expect, it } from 'vitest'
import { cleanPdfChunkText, clampPdfPage, extractHighlightTokens } from '@/utils/pdfHighlight'

describe('cleanPdfChunkText', () => {
  it('strips page comments and trims surrounding whitespace', () => {
    expect(cleanPdfChunkText('前文\n<!-- page: 12 -->\n后文')).toBe('前文\n后文')
    expect(cleanPdfChunkText('<!-- PAGE: 3 -->\n正文内容')).toBe('正文内容')
    expect(cleanPdfChunkText('正文内容 <!-- page: 9 -->')).toBe('正文内容')
  })

  it('handles null and empty input gracefully', () => {
    expect(cleanPdfChunkText(null)).toBe('(无文本内容)')
    expect(cleanPdfChunkText('')).toBe('(无文本内容)')
  })
})

describe('clampPdfPage', () => {
  it('clamps pages within bounds and handles non-finite values or zero totals', () => {
    expect(clampPdfPage(0, 10)).toBe(1)
    expect(clampPdfPage(-5, 10)).toBe(1)
    expect(clampPdfPage(15, 10)).toBe(10)
    expect(clampPdfPage(Number.NaN, 10)).toBe(1)
    expect(clampPdfPage(Number.POSITIVE_INFINITY, 10)).toBe(1)
    expect(clampPdfPage(Number.NEGATIVE_INFINITY, 10)).toBe(1)
    expect(clampPdfPage(5, 0)).toBe(1)
    expect(clampPdfPage(5, -3)).toBe(1)
  })

  it('truncates decimal page numbers', () => {
    expect(clampPdfPage(0.5, 10)).toBe(1)
    expect(clampPdfPage(3.9, 10)).toBe(3)
    expect(clampPdfPage(10.9, 10)).toBe(10)
  })
})

describe('extractHighlightTokens', () => {
  it('extracts mixed Chinese and English/numeric tokens, normalizes and deduplicates', () => {
    const tokens = extractHighlightTokens(
      '# 语义 检索 with **BM25** and `top_k=5` <!-- page: 12 --> | 2024 BM25 the Page',
    )
    expect(tokens).toEqual(['语义', '检索', 'bm25', 'top_k', '2024'])
  })

  it('strips page comments without tokenizing page numbers', () => {
    expect(extractHighlightTokens('alpha <!-- page: 123 --> beta gamma')).toEqual([
      'alpha',
      'beta',
      'gamma',
    ])
  })

  it('honors maxTokens and degrades gracefully for empty input', () => {
    expect(extractHighlightTokens('alpha alpha beta gamma delta', 2)).toEqual(['alpha', 'beta'])
    expect(extractHighlightTokens('alpha beta', 0)).toEqual([])
    expect(extractHighlightTokens(null)).toEqual([])
  })
})
