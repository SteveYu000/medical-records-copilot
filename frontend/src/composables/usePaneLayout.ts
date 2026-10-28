// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  LAYOUT_STORAGE, SIDEBAR_MAX_WIDTH, SIDEBAR_MIN_WIDTH, STANDARD_SIDEBAR_WIDTH,
} from '../app/constants'

function readStoredWidth(): number | null {
  const value = Number(sessionStorage.getItem(LAYOUT_STORAGE.sidebarWidth))
  return Number.isFinite(value) && value > 0 ? value : null
}

export function usePaneLayout() {
  const sidebarCollapsed = ref(sessionStorage.getItem(LAYOUT_STORAGE.sidebarCollapsed) === 'true')
  const sidebarWidth = ref<number | null>(readStoredWidth())
  const viewportWidth = ref(window.innerWidth)

  const defaultSidebarWidth = computed(() => {
    if (viewportWidth.value >= 1800) return 200
    if (viewportWidth.value <= 1200) return 154
    return STANDARD_SIDEBAR_WIDTH
  })

  const maxSidebarWidth = computed(() => Math.max(
    SIDEBAR_MIN_WIDTH,
    Math.min(SIDEBAR_MAX_WIDTH, viewportWidth.value - 900),
  ))

  function clampSidebarWidth(value: number) {
    return Math.round(Math.min(maxSidebarWidth.value, Math.max(SIDEBAR_MIN_WIDTH, value)))
  }

  const effectiveSidebarWidth = computed(() => (
    sidebarCollapsed.value ? 0 : clampSidebarWidth(sidebarWidth.value ?? defaultSidebarWidth.value)
  ))

  const sidebarStyle = computed((): Record<string, string> => ({
    '--sidebar-width': effectiveSidebarWidth.value + 'px',
  }))

  function currentSidebarWidth() {
    return document.getElementById('patient-navigation')?.getBoundingClientRect().width ?? effectiveSidebarWidth.value
  }

  function applySidebarWidth(value: number) {
    sidebarWidth.value = clampSidebarWidth(value)
  }

  function persistSidebarWidth() {
    if (sidebarWidth.value) sessionStorage.setItem(LAYOUT_STORAGE.sidebarWidth, String(sidebarWidth.value))
  }

  function nudgeSidebarWidth(delta: number) {
    applySidebarWidth(currentSidebarWidth() + delta)
    persistSidebarWidth()
  }

  function setSidebarWidthLimit(edge: 'min' | 'max') {
    applySidebarWidth(edge === 'min' ? SIDEBAR_MIN_WIDTH : maxSidebarWidth.value)
    persistSidebarWidth()
  }

  function resetSidebarWidth() {
    sidebarWidth.value = null
    sessionStorage.removeItem(LAYOUT_STORAGE.sidebarWidth)
  }

  function toggleSidebar() {
    sidebarCollapsed.value = !sidebarCollapsed.value
    sessionStorage.setItem(LAYOUT_STORAGE.sidebarCollapsed, String(sidebarCollapsed.value))
  }

  function handleViewportResize() {
    viewportWidth.value = window.innerWidth
    if (sidebarWidth.value) sidebarWidth.value = clampSidebarWidth(sidebarWidth.value)
  }

  onMounted(() => {
    window.addEventListener('resize', handleViewportResize)
    if (sidebarWidth.value) sidebarWidth.value = clampSidebarWidth(sidebarWidth.value)
  })
  onUnmounted(() => window.removeEventListener('resize', handleViewportResize))

  return {
    sidebarCollapsed, effectiveSidebarWidth, maxSidebarWidth, sidebarStyle,
    applySidebarWidth, persistSidebarWidth, nudgeSidebarWidth, setSidebarWidthLimit,
    resetSidebarWidth, toggleSidebar,
  }
}
