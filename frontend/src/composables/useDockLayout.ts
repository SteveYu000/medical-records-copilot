// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  DOCK_MAX_WIDTH, DOCK_MIN_WIDTH, MAIN_MIN_WIDTH, STANDARD_DOCK_WIDTH, WIDE_DOCK_WIDTH, LAYOUT_STORAGE,
} from '../app/constants'
import type { LayoutPreset } from '../app/types'

function readStoredWidth() {
  const value = Number(sessionStorage.getItem(LAYOUT_STORAGE.dockWidth))
  return Number.isFinite(value) && value > 0 ? value : null
}

export function useDockLayout() {
  const dockCollapsed = ref(sessionStorage.getItem(LAYOUT_STORAGE.dockCollapsed) === 'true')
  const dockWide = ref(sessionStorage.getItem(LAYOUT_STORAGE.dockWide) === 'true')
  const dockWidth = ref<number | null>(readStoredWidth())
  const contextCollapsed = ref(sessionStorage.getItem(LAYOUT_STORAGE.contextCollapsed) === 'true')
  const viewportWidth = ref(window.innerWidth)

  const maxDockWidth = computed(() => Math.max(DOCK_MIN_WIDTH, Math.min(DOCK_MAX_WIDTH, viewportWidth.value - MAIN_MIN_WIDTH)))

  function clampDockWidth(value: number) {
    return Math.round(Math.min(maxDockWidth.value, Math.max(DOCK_MIN_WIDTH, value)))
  }

  const effectiveDockWidth = computed(() => dockWidth.value ?? clampDockWidth(dockWide.value ? WIDE_DOCK_WIDTH : STANDARD_DOCK_WIDTH))
  const layoutPresets = computed<LayoutPreset[]>(() => [
    { id: 'standard', label: '标准布局', hint: '侧栏与病历均衡显示', width: clampDockWidth(STANDARD_DOCK_WIDTH) },
    { id: 'paper', label: '病历优先', hint: '收窄侧栏，放大病历纸张', width: clampDockWidth(DOCK_MIN_WIDTH) },
    { id: 'dock', label: '助手优先', hint: '加宽录入与审查面板', width: clampDockWidth(WIDE_DOCK_WIDTH) },
  ])
  const activeLayout = computed(() => {
    const matched = layoutPresets.value.find(preset => Math.abs(effectiveDockWidth.value - preset.width) <= 6)
    return matched?.id ?? 'custom'
  })
  const frameStyle = computed((): Record<string, string> => {
    if (dockCollapsed.value || !dockWidth.value) return {}
    return { '--dock-width': dockWidth.value + 'px' }
  })

  function currentDockWidth() {
    return document.getElementById('workspace-dialog')?.getBoundingClientRect().width ?? effectiveDockWidth.value
  }

  function applyWidth(value: number) {
    dockWidth.value = clampDockWidth(value)
  }

  function persistWidth() {
    if (dockWidth.value) sessionStorage.setItem(LAYOUT_STORAGE.dockWidth, String(dockWidth.value))
  }

  function nudgeWidth(delta: number) {
    applyWidth(currentDockWidth() + delta)
    persistWidth()
  }

  function setWidthLimit(edge: 'min' | 'max') {
    applyWidth(edge === 'min' ? DOCK_MIN_WIDTH : maxDockWidth.value)
    persistWidth()
  }

  function resetWidth() {
    dockWidth.value = null
    dockWide.value = false
    sessionStorage.removeItem(LAYOUT_STORAGE.dockWidth)
    sessionStorage.setItem(LAYOUT_STORAGE.dockWide, 'false')
  }

  function chooseLayout(preset: LayoutPreset) {
    applyWidth(preset.width)
    persistWidth()
    dockWide.value = preset.id === 'dock'
    sessionStorage.setItem(LAYOUT_STORAGE.dockWide, String(dockWide.value))
  }

  function toggleDock() {
    dockCollapsed.value = !dockCollapsed.value
    sessionStorage.setItem(LAYOUT_STORAGE.dockCollapsed, String(dockCollapsed.value))
  }

  function revealDock() {
    dockCollapsed.value = false
    sessionStorage.setItem(LAYOUT_STORAGE.dockCollapsed, 'false')
  }

  function toggleContext() {
    contextCollapsed.value = !contextCollapsed.value
    sessionStorage.setItem(LAYOUT_STORAGE.contextCollapsed, String(contextCollapsed.value))
  }

  function handleViewportResize() {
    viewportWidth.value = window.innerWidth
    if (dockWidth.value) dockWidth.value = clampDockWidth(dockWidth.value)
  }

  onMounted(() => {
    window.addEventListener('resize', handleViewportResize)
    if (dockWidth.value) dockWidth.value = clampDockWidth(dockWidth.value)
  })
  onUnmounted(() => window.removeEventListener('resize', handleViewportResize))

  return {
    dockCollapsed, dockWide, contextCollapsed,
    maxDockWidth, effectiveDockWidth, layoutPresets, activeLayout, frameStyle,
    applyWidth, persistWidth, nudgeWidth, setWidthLimit, resetWidth, chooseLayout,
    toggleDock, revealDock, toggleContext,
  }
}
