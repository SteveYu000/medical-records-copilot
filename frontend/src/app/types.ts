// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

export type WorkspacePage = 'writing' | 'inpatients' | 'admin'
export type DockTab = 'write' | 'review'
export type EditMode = 'read' | 'edit' | 'review'

export type StatusTone = 'blue' | 'mint' | 'neutral'

export interface DocumentStatus {
  tone: StatusTone
  label: string
}

export interface HistoryItem {
  admitted_at: string
  department: string
  document_type: string
  document_label: string
  revision: number
  confirmed_at: number
  text: string
}

export interface HistoryBundle {
  available: boolean
  items: HistoryItem[]
  text: string
  truncated: boolean
}

export interface LayoutPreset {
  id: 'standard' | 'paper' | 'dock'
  label: string
  hint: string
  width: number
}
