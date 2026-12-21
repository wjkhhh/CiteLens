<!-- 功能：提供统一的自研下拉选择组件，支持单行省略、防裁剪悬浮菜单、明暗主题适配与完整键盘导航。 -->
<script setup lang="ts" generic="T extends string | number">
import { Check, ChevronDown } from 'lucide-vue-next'
import { computed, nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'

export interface UiSelectOption<V extends string | number = string | number> {
  value: V
  label: string
  meta?: string
  disabled?: boolean
}

const props = withDefaults(
  defineProps<{
    modelValue: T
    options: ReadonlyArray<UiSelectOption<T>>
    placeholder?: string
    ariaLabel?: string
    disabled?: boolean
    size?: 'sm' | 'md'
    menuMinWidth?: number
    align?: 'left' | 'right'
  }>(),
  {
    placeholder: '请选择',
    ariaLabel: undefined,
    disabled: false,
    size: 'md',
    menuMinWidth: undefined,
    align: 'left',
  },
)

const emit = defineEmits<{
  (e: 'update:modelValue', value: T): void
  (e: 'change', value: T): void
}>()

const listboxId = `ui-select-list-${useId()}`
const triggerRef = ref<HTMLButtonElement | null>(null)
const menuRef = ref<HTMLDivElement | null>(null)
const isOpen = ref(false)
const highlightedIndex = ref(-1)
const menuStyle = ref<Record<string, string>>({})
const openUpward = ref(false)

const selectedOption = computed(
  () => props.options.find((opt) => opt.value === props.modelValue) ?? null,
)

const displayLabel = computed(() => selectedOption.value?.label ?? props.placeholder)

function findFirstEnabledIndex(start = 0, step = 1): number {
  const len = props.options.length
  if (!len) return -1
  let idx = start
  for (let i = 0; i < len; i += 1) {
    const normalized = ((idx % len) + len) % len
    const item = props.options[normalized]
    if (item && !item.disabled) return normalized
    idx += step
  }
  return -1
}

function updatePosition() {
  const trigger = triggerRef.value
  if (!trigger) return
  const rect = trigger.getBoundingClientRect()
  const vw = window.innerWidth
  const vh = window.innerHeight
  const margin = 8
  const gap = 5
  const estimatedHeight = Math.min(280, Math.max(44, props.options.length * 36 + 10))
  const spaceBelow = vh - rect.bottom - margin
  const spaceAbove = rect.top - margin
  const shouldFlipUp = spaceBelow < estimatedHeight && spaceAbove > spaceBelow
  openUpward.value = shouldFlipUp

  const maxAllowedWidth = Math.max(120, vw - margin * 2)
  const desiredWidth = Math.max(rect.width, props.menuMinWidth ?? 0)
  const width = Math.min(desiredWidth, maxAllowedWidth)

  let left = props.align === 'right' ? rect.right - width : rect.left
  left = Math.max(margin, Math.min(left, vw - width - margin))

  const style: Record<string, string> = {
    position: 'fixed',
    left: `${Math.round(left)}px`,
    minWidth: `${Math.round(width)}px`,
    maxWidth: `${Math.round(maxAllowedWidth)}px`,
  }
  if (shouldFlipUp) {
    style.bottom = `${Math.round(vh - rect.top + gap)}px`
    style.maxHeight = `${Math.max(120, Math.min(280, Math.floor(spaceAbove - gap)))}px`
  } else {
    style.top = `${Math.round(rect.bottom + gap)}px`
    style.maxHeight = `${Math.max(120, Math.min(280, Math.floor(spaceBelow - gap)))}px`
  }
  menuStyle.value = style
}

async function openMenu() {
  if (props.disabled || isOpen.value) return
  const selectedIdx = props.options.findIndex(
    (opt) => opt.value === props.modelValue && !opt.disabled,
  )
  highlightedIndex.value = selectedIdx >= 0 ? selectedIdx : findFirstEnabledIndex(0, 1)
  isOpen.value = true
  updatePosition()
  await nextTick()
  updatePosition()
  scrollHighlightedIntoView()
}

function closeMenu(restoreFocus = false) {
  if (!isOpen.value) return
  isOpen.value = false
  if (restoreFocus) {
    triggerRef.value?.focus()
  }
}

function toggleMenu() {
  if (isOpen.value) {
    closeMenu(false)
  } else {
    void openMenu()
  }
}

function selectOption(option: UiSelectOption<T>) {
  if (option.disabled) return
  if (option.value !== props.modelValue) {
    emit('update:modelValue', option.value)
    emit('change', option.value)
  }
  closeMenu(true)
}

function scrollHighlightedIntoView() {
  const menu = menuRef.value
  if (!menu || highlightedIndex.value < 0) return
  const items = menu.querySelectorAll<HTMLButtonElement>('[role="option"]')
  const target = items[highlightedIndex.value]
  if (target && typeof target.scrollIntoView === 'function') {
    target.scrollIntoView({ block: 'nearest' })
  }
}

function moveHighlight(step: number) {
  if (!props.options.length) return
  const base = highlightedIndex.value < 0 ? (step > 0 ? 0 : props.options.length - 1) : highlightedIndex.value + step
  highlightedIndex.value = findFirstEnabledIndex(base, step)
  scrollHighlightedIntoView()
}

function handleTriggerKeydown(event: KeyboardEvent) {
  if (props.disabled) return
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    if (!isOpen.value) {
      void openMenu()
    } else {
      moveHighlight(1)
    }
    return
  }
  if (event.key === 'ArrowUp') {
    event.preventDefault()
    if (!isOpen.value) {
      void openMenu()
    } else {
      moveHighlight(-1)
    }
    return
  }
  if (event.key === 'Home' && isOpen.value) {
    event.preventDefault()
    highlightedIndex.value = findFirstEnabledIndex(0, 1)
    scrollHighlightedIntoView()
    return
  }
  if (event.key === 'End' && isOpen.value) {
    event.preventDefault()
    highlightedIndex.value = findFirstEnabledIndex(props.options.length - 1, -1)
    scrollHighlightedIntoView()
    return
  }
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault()
    if (!isOpen.value) {
      void openMenu()
      return
    }
    const current = props.options[highlightedIndex.value]
    if (current) {
      selectOption(current)
    }
    return
  }
  if (event.key === 'Escape' && isOpen.value) {
    event.preventDefault()
    event.stopPropagation()
    closeMenu(true)
    return
  }
  if (event.key === 'Tab' && isOpen.value) {
    closeMenu(false)
  }
}

function handleDocumentPointerDown(event: MouseEvent) {
  if (!isOpen.value) return
  const target = event.target as Node | null
  if (!target) return
  if (triggerRef.value?.contains(target) || menuRef.value?.contains(target)) {
    return
  }
  closeMenu(false)
}

function handleViewportChange(event?: Event) {
  if (!isOpen.value) return
  if (event && event.target && menuRef.value?.contains(event.target as Node)) {
    return
  }
  updatePosition()
}

watch(isOpen, (open) => {
  if (open) {
    document.addEventListener('mousedown', handleDocumentPointerDown, true)
    window.addEventListener('resize', handleViewportChange)
    window.addEventListener('scroll', handleViewportChange, true)
  } else {
    document.removeEventListener('mousedown', handleDocumentPointerDown, true)
    window.removeEventListener('resize', handleViewportChange)
    window.removeEventListener('scroll', handleViewportChange, true)
  }
})

onBeforeUnmount(() => {
  document.removeEventListener('mousedown', handleDocumentPointerDown, true)
  window.removeEventListener('resize', handleViewportChange)
  window.removeEventListener('scroll', handleViewportChange, true)
})
</script>

<template>
  <div class="ui-select" :class="[`size-${size}`, { open: isOpen, disabled }]">
    <button
      ref="triggerRef"
      type="button"
      class="ui-select-trigger"
      role="combobox"
      :aria-label="ariaLabel"
      :aria-expanded="isOpen"
      aria-haspopup="listbox"
      :aria-controls="listboxId"
      :disabled="disabled"
      :title="selectedOption?.meta ? `${displayLabel} (${selectedOption.meta})` : displayLabel"
      @click="toggleMenu"
      @keydown="handleTriggerKeydown"
    >
      <span class="ui-select-value" :class="{ placeholder: !selectedOption }">
        {{ displayLabel }}
      </span>
      <span v-if="selectedOption?.meta" class="ui-select-trigger-meta mono">
        {{ selectedOption.meta }}
      </span>
      <ChevronDown :size="14" class="ui-select-chevron" :class="{ rotated: isOpen }" />
    </button>

    <Teleport to="body">
      <div
        v-if="isOpen"
        :id="listboxId"
        ref="menuRef"
        class="ui-select-menu"
        :class="{ upward: openUpward }"
        role="listbox"
        :style="menuStyle"
      >
        <button
          v-for="(option, index) in options"
          :key="String(option.value)"
          type="button"
          role="option"
          class="ui-select-option"
          :class="{
            selected: option.value === modelValue,
            highlighted: index === highlightedIndex,
            disabled: option.disabled,
          }"
          :aria-selected="option.value === modelValue"
          :disabled="option.disabled"
          :title="option.meta ? `${option.label} (${option.meta})` : option.label"
          @mouseenter="highlightedIndex = index"
          @mousedown.prevent
          @click="selectOption(option)"
        >
          <span class="ui-select-option-main">
            <span class="ui-select-check-slot" aria-hidden="true">
              <Check v-if="option.value === modelValue" :size="14" />
            </span>
            <span class="ui-select-option-label">{{ option.label }}</span>
          </span>
          <span v-if="option.meta" class="ui-select-option-meta mono">
            {{ option.meta }}
          </span>
        </button>
        <div v-if="!options.length" class="ui-select-empty">暂无可选项</div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.ui-select {
  position: relative;
  display: inline-block;
  width: 100%;
  min-width: 0;
}

.ui-select-trigger {
  display: inline-flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  height: 32px;
  padding: 0 9px 0 11px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-primary);
  font-family: inherit;
  font-size: 13px;
  font-weight: 450;
  line-height: 1;
  cursor: pointer;
  box-shadow: var(--shadow-sm);
  transition:
    border-color 0.15s ease,
    background-color 0.15s ease,
    box-shadow 0.15s ease;
}

.ui-select.size-sm .ui-select-trigger {
  height: 28px;
  padding: 0 8px 0 10px;
  font-size: 12.5px;
}

.ui-select-trigger:hover:not(:disabled) {
  border-color: var(--border-strong);
  background: var(--bg-elevated);
}

.ui-select-trigger:focus-visible,
.ui-select.open .ui-select-trigger {
  outline: none;
  border-color: var(--accent);
  box-shadow: 0 0 0 3px var(--accent-soft);
}

.ui-select-trigger:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.ui-select-value {
  flex: 1;
  min-width: 0;
  text-align: left;
  line-height: 1.4;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.ui-select-value.placeholder {
  color: var(--text-muted);
}

.ui-select-trigger-meta {
  flex-shrink: 0;
  font-size: 11px;
  color: var(--text-muted);
  background: var(--bg-subtle);
  padding: 2px 6px;
  border-radius: 999px;
}

.ui-select-chevron {
  flex-shrink: 0;
  color: var(--text-muted);
  transition: transform 0.16s ease, color 0.15s ease;
}

.ui-select-chevron.rotated {
  transform: rotate(180deg);
  color: var(--accent);
}
</style>

<style>
/* Teleport 到 body 的悬浮菜单样式，复用全局主题变量以兼容明暗双主题 */
.ui-select-menu {
  z-index: 2000;
  background: var(--bg-surface);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-md);
  padding: 4px;
  box-shadow: var(--shadow-lg);
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
  box-sizing: border-box;
  animation: ui-select-in 0.13s cubic-bezier(0.16, 1, 0.3, 1);
}

.ui-select-menu.upward {
  animation: ui-select-in-up 0.13s cubic-bezier(0.16, 1, 0.3, 1);
}

.ui-select-option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  width: 100%;
  min-height: 32px;
  padding: 6px 9px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-primary);
  font-family: var(--font-sans);
  font-size: 13px;
  line-height: 1.35;
  text-align: left;
  cursor: pointer;
  transition: background-color 0.1s ease, color 0.1s ease;
}

.ui-select-option.highlighted {
  background: var(--bg-subtle);
}

.ui-select-option.selected {
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 550;
}

.ui-select-option.selected.highlighted {
  background: var(--accent-soft);
}

.ui-select-option.disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.ui-select-option-main {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
  flex: 1;
}

.ui-select-check-slot {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--accent);
}

.ui-select-option-label {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.ui-select-option-meta {
  flex-shrink: 0;
  font-size: 11px;
  color: var(--text-muted);
  background: var(--bg-subtle);
  border: 1px solid var(--border-subtle);
  padding: 1px 6px;
  border-radius: 999px;
}

.ui-select-option.selected .ui-select-option-meta {
  color: var(--accent);
  border-color: var(--accent-border);
  background: var(--bg-surface);
}

.ui-select-empty {
  padding: 10px 12px;
  text-align: center;
  font-size: 12px;
  color: var(--text-muted);
}

@keyframes ui-select-in {
  from {
    opacity: 0;
    transform: translateY(-4px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@keyframes ui-select-in-up {
  from {
    opacity: 0;
    transform: translateY(4px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}
</style>
