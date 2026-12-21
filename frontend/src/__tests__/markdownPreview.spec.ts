// 功能：验证 MarkdownPreview 组件的 XSS 转义、页码标记渲染与基础 Markdown 语法转换。
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, type App } from 'vue'
import MarkdownPreview from '@/components/MarkdownPreview.vue'

interface MountedView {
  container: HTMLDivElement
  app: App<Element>
}

const mountedViews: MountedView[] = []

function mountPreview(content: string): HTMLDivElement {
  const container = document.createElement('div')
  document.body.appendChild(container)
  const app = createApp(MarkdownPreview, { content })
  app.mount(container)
  mountedViews.push({ container, app })
  return container
}

afterEach(() => {
  while (mountedViews.length > 0) {
    const view = mountedViews.pop()
    if (!view) continue
    view.app.unmount()
    view.container.remove()
  }
})

describe('MarkdownPreview', () => {
  it('escapes HTML and XSS payloads without creating script or img elements', () => {
    const payload = [
      '<script>alert(1)</script>',
      '<img src=x onerror=alert(1)>',
      '包含 **<img src=x onerror=alert(2)>** 与 `<script>bad()</script>` 的段落',
      '# <script>headingXss()</script> & "quotes" \'single\'',
    ].join('\n')

    const container = mountPreview(payload)
    const preview = container.querySelector('.md-preview')
    expect(preview).not.toBeNull()

    expect(container.querySelectorAll('script')).toHaveLength(0)
    expect(container.querySelectorAll('img')).toHaveLength(0)
    expect(container.querySelector('[onerror]')).toBeNull()

    const html = preview?.innerHTML ?? ''
    expect(html).toContain('&lt;script&gt;alert(1)&lt;/script&gt;')
    expect(html).toContain('&lt;img src=x onerror=alert(1)&gt;')
    expect(html).toContain('&lt;script&gt;headingXss()&lt;/script&gt; &amp;')

    const text = preview?.textContent ?? ''
    expect(text).toContain('<script>alert(1)</script>')
    expect(text).toContain('<img src=x onerror=alert(1)>')
    expect(text).toContain('<script>headingXss()</script> & "quotes" \'single\'')
  })

  it('renders standalone page comments as page-marker badges without raw comment text', () => {
    const content = [
      '- 列表项',
      '<!-- page: 2 -->',
      '正文内容 <!-- page: 3 -->',
      '<!--  PAGE:  12  -->',
    ].join('\n')

    const container = mountPreview(content)
    const preview = container.querySelector('.md-preview')
    expect(preview).not.toBeNull()

    const markers = Array.from(container.querySelectorAll<HTMLDivElement>('.page-marker.mono'))
    expect(markers).toHaveLength(2)
    expect(markers[0]?.textContent).toBe('Page 2')
    expect(markers[1]?.textContent).toBe('Page 12')

    // 原始注释不应残留于 HTML 或纯文本中
    expect(preview?.innerHTML ?? '').not.toContain('<!--')
    expect(preview?.textContent ?? '').not.toContain('page: 2')
    expect(preview?.textContent ?? '').not.toContain('page: 3')

    const paragraph = container.querySelector('p')
    expect(paragraph?.textContent).toBe('正文内容')
  })

  it('renders headings (#, ##, ###) cleanly with inline formatting', () => {
    const content = [
      '# 一级标题',
      '## 二级标题 **重点**',
      '### 三级标题 `query_knowledge_hub`',
    ].join('\n')

    const container = mountPreview(content)
    const h2 = container.querySelector('h2')
    const h3 = container.querySelector('h3')
    const h4 = container.querySelector('h4')

    expect(h2?.textContent).toBe('一级标题')
    expect(h3?.querySelector('strong')?.textContent).toBe('重点')
    expect(h3?.textContent).toBe('二级标题 重点')
    expect(h4?.querySelector('code')?.textContent).toBe('query_knowledge_hub')
    expect(h4?.textContent).toBe('三级标题 query_knowledge_hub')
  })

  it('renders bullet lists, ordered lists, bold text, and inline code cleanly', () => {
    const content = [
      '- 第一项包含 **加粗** 文本',
      '* 第二项包含 `bm25_score` 代码',
      '1. 第三项有序条目',
      '2. 第四项包含 **复合** 与 `rrf`',
      '',
      '普通段落包含 **重要提示** 和 `top_k=5` 参数。',
    ].join('\r\n')

    const container = mountPreview(content)
    const lists = container.querySelectorAll('ul')
    expect(lists).toHaveLength(1)

    const items = Array.from(container.querySelectorAll('ul > li'))
    expect(items).toHaveLength(4)
    expect(items[0]?.querySelector('strong')?.textContent).toBe('加粗')
    expect(items[1]?.querySelector('code')?.textContent).toBe('bm25_score')
    expect(items[2]?.textContent).toBe('第三项有序条目')
    expect(items[3]?.querySelector('strong')?.textContent).toBe('复合')
    expect(items[3]?.querySelector('code')?.textContent).toBe('rrf')

    const paragraph = container.querySelector('p')
    expect(paragraph?.querySelector('strong')?.textContent).toBe('重要提示')
    expect(paragraph?.querySelector('code')?.textContent).toBe('top_k=5')
    expect(paragraph?.textContent).toBe('普通段落包含 重要提示 和 top_k=5 参数。')
  })
})
