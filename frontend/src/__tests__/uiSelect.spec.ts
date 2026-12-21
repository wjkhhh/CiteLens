// 功能：验证 UiSelect 下拉组件的展开收起、选项切换、键盘导航、禁用项跳过与外部点击关闭行为。
import { afterEach, describe, expect, it } from 'vitest'
import { createApp, defineComponent, h, nextTick, ref, type App } from 'vue'
import UiSelect, { type UiSelectOption } from '@/components/UiSelect.vue'

interface MountedSelect {
  container: HTMLDivElement
  app: App<Element>
  value: ReturnType<typeof ref<string | number>>
  changes: Array<string | number>
}

const mounted: MountedSelect[] = []

function mountSelect(
  initial: string | number,
  options: UiSelectOption[],
  extraProps: Record<string, unknown> = {},
): MountedSelect {
  const container = document.createElement('div')
  document.body.appendChild(container)
  const value = ref<string | number>(initial)
  const changes: Array<string | number> = []

  const Host = defineComponent({
    setup() {
      return () =>
        h(UiSelect, {
          modelValue: value.value,
          options,
          ariaLabel: '测试下拉框',
          ...extraProps,
          'onUpdate:modelValue': (next: string | number) => {
            value.value = next
          },
          onChange: (next: string | number) => {
            changes.push(next)
          },
        })
    },
  })

  const app = createApp(Host)
  app.mount(container)
  const handle = { container, app, value, changes }
  mounted.push(handle)
  return handle
}

afterEach(() => {
  while (mounted.length > 0) {
    const item = mounted.pop()
    if (!item) continue
    item.app.unmount()
    item.container.remove()
  }
  document.querySelectorAll('.ui-select-menu').forEach((el) => el.remove())
})

const SAMPLE_OPTIONS: UiSelectOption[] = [
  { value: 'cn', label: 'cn_tech_benchmark.jsonl', meta: '67 例' },
  { value: 'locked', label: '禁用测试集', disabled: true },
  { value: 'mm', label: 'mmlongbench-doc / retrieval-golden.jsonl', meta: '13 例' },
]

describe('UiSelect', () => {
  it('renders selected label with meta badge and opens teleported listbox on click', async () => {
    const { container, value, changes } = mountSelect('cn', SAMPLE_OPTIONS)

    const trigger = container.querySelector<HTMLButtonElement>('.ui-select-trigger')
    expect(trigger).not.toBeNull()
    expect(trigger?.textContent).toContain('cn_tech_benchmark.jsonl')
    expect(trigger?.textContent).toContain('67 例')
    expect(trigger?.getAttribute('aria-expanded')).toBe('false')

    trigger?.click()
    await nextTick()

    expect(trigger?.getAttribute('aria-expanded')).toBe('true')
    const menu = document.body.querySelector('.ui-select-menu')
    expect(menu).not.toBeNull()

    const optionBtns = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.ui-select-option'))
    expect(optionBtns).toHaveLength(3)
    expect(optionBtns[0]?.getAttribute('aria-selected')).toBe('true')

    optionBtns[2]?.click()
    await nextTick()

    expect(value.value).toBe('mm')
    expect(changes).toEqual(['mm'])
    expect(document.body.querySelector('.ui-select-menu')).toBeNull()
    expect(trigger?.textContent).toContain('mmlongbench-doc / retrieval-golden.jsonl')
    expect(trigger?.textContent).toContain('13 例')
  })

  it('supports keyboard ArrowDown navigation skipping disabled options, Enter select, and Escape close', async () => {
    const { container, value, changes } = mountSelect('cn', SAMPLE_OPTIONS)
    const trigger = container.querySelector<HTMLButtonElement>('.ui-select-trigger')!

    // 打开菜单（默认高亮当前选中项 index 0）
    trigger.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
    await nextTick()
    expect(document.body.querySelector('.ui-select-menu')).not.toBeNull()

    // 再按一次 ArrowDown：应跳过 disabled 的 index 1，直接高亮 index 2
    trigger.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }))
    await nextTick()
    const optionBtns = Array.from(document.body.querySelectorAll<HTMLButtonElement>('.ui-select-option'))
    expect(optionBtns[2]?.classList.contains('highlighted')).toBe(true)

    // 按 Enter 选中 index 2
    trigger.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    await nextTick()
    expect(value.value).toBe('mm')
    expect(changes).toEqual(['mm'])
    expect(document.body.querySelector('.ui-select-menu')).toBeNull()

    // 再次打开后按 Escape 关闭，不触发变更
    trigger.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', bubbles: true }))
    await nextTick()
    expect(document.body.querySelector('.ui-select-menu')).not.toBeNull()

    trigger.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await nextTick()
    expect(document.body.querySelector('.ui-select-menu')).toBeNull()
    expect(changes).toEqual(['mm'])
  })

  it('dismisses menu when clicking outside and ignores clicks on disabled options', async () => {
    const { container, value } = mountSelect('cn', SAMPLE_OPTIONS)
    const trigger = container.querySelector<HTMLButtonElement>('.ui-select-trigger')!

    trigger.click()
    await nextTick()
    const disabledBtn = document.body.querySelectorAll<HTMLButtonElement>('.ui-select-option')[1]
    disabledBtn?.click()
    await nextTick()
    expect(value.value).toBe('cn')

    document.body.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))
    await nextTick()
    expect(document.body.querySelector('.ui-select-menu')).toBeNull()
  })
})
