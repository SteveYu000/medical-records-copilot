// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

export const DOCUMENT_TYPES = ['admission', 'rounds', 'discharge', 'transfer'] as const
export type DocumentType = (typeof DOCUMENT_TYPES)[number]

export const DEFAULT_DOCUMENT_TYPE: DocumentType = 'rounds'

export const DOCUMENT_TYPE_NAMES: Record<string, string> = {
  admission: '入院记录',
  rounds: '日常病程记录',
  discharge: '出院记录',
  transfer: '转科记录',
}

export const READER_FONT_SIZES = ['15', '17', '19'] as const
export const READER_FONT_STORAGE_KEY = 'neuronote-font'

export const DOCK_MIN_WIDTH = 320
export const DOCK_MAX_WIDTH = 760
export const MAIN_MIN_WIDTH = 620
export const STANDARD_DOCK_WIDTH = 448
export const WIDE_DOCK_WIDTH = 600

export const SIDEBAR_MIN_WIDTH = 156
export const SIDEBAR_MAX_WIDTH = 320
export const STANDARD_SIDEBAR_WIDTH = 182

export const LAYOUT_STORAGE = {
  dockCollapsed: 'neuronote-dock-collapsed',
  dockWide: 'neuronote-dock-wide',
  dockWidth: 'neuronote-dock-width',
  contextCollapsed: 'neuronote-context-collapsed',
  sidebarCollapsed: 'neuronote-sidebar-collapsed',
  sidebarWidth: 'neuronote-sidebar-width',
  patient: 'neuronote-patient-',
} as const
