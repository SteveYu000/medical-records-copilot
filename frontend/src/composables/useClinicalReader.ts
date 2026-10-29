// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { computed, ref } from 'vue'
import { api } from '../api'
import type { ClinicalDocument, DocumentConfirmation } from '../completion/types'
import type { Workspace } from '../workstation/useWorkspace'
import { DEFAULT_DOCUMENT_TYPE, DOCUMENT_TYPE_NAMES } from '../app/constants'
import type { HistoryBundle } from '../app/types'
import { formatDate } from '../utils/format'

export function useClinicalReader(workspace: Workspace) {
  const { patient, rounds, currentRound } = workspace
  const type = ref<string>(DEFAULT_DOCUMENT_TYPE)
  const document = ref<ClinicalDocument | null>(null)
  const historyDocument = ref<ClinicalDocument | null>(null)
  const historyBundle = ref<HistoryBundle | null>(null)
  const preview = ref<DocumentConfirmation | null>(null)
  let generation = 0

  const title = computed(() => DOCUMENT_TYPE_NAMES[type.value] ?? DOCUMENT_TYPE_NAMES[DEFAULT_DOCUMENT_TYPE])
  const historyText = computed(() => historyBundle.value?.text
    || historyDocument.value?.sections.map(section => section.title + '：' + (section.text || '［未记录］')).join('\n') || '')
  const historyTime = computed(() => {
    const first = historyBundle.value?.items[0]
    if (first) {
      const when = first.admitted_at ? first.admitted_at.slice(0, 10) : formatDate(first.confirmed_at)
      return `最近一次：${when} · ${first.department} · ${first.document_label || DOCUMENT_TYPE_NAMES[first.document_type] || first.document_type}`
    }
    return historyDocument.value ? '保存于 ' + formatDate(historyDocument.value.updated_at ?? 0) : ''
  })

  async function load() {
    const requestGeneration = ++generation
    document.value = null
    historyDocument.value = null
    historyBundle.value = null
    if (!patient.value) return
    const encounterId = patient.value.id
    const documentType = type.value
    const list = await api<{ id: string; document_type: string; round_id: string | null; updated_at: number }[]>(
      '/encounters/' + encounterId + '/documents')
    if (requestGeneration !== generation || patient.value?.id !== encounterId) return
    const roundTime = (id: string | null, fallback: number) => {
      const item = rounds.value.find(round => round.id === id)
      return item?.occurred_at ?? item?.created_at ?? fallback
    }
    const cutoff = currentRound.value?.occurred_at ?? currentRound.value?.created_at ?? Infinity
    const history = list.filter(item => item.document_type === 'rounds' && item.round_id !== currentRound.value?.id
      && roundTime(item.round_id, item.updated_at) <= cutoff)
      .sort((a, b) => roundTime(b.round_id, b.updated_at) - roundTime(a.round_id, a.updated_at))[0]
    const draft = list.find(item => item.document_type === documentType && item.round_id === currentRound.value?.id)
    const latest = draft ?? (documentType === 'rounds' ? history : list.find(item => item.document_type === documentType))
    const [loaded, previous, prior] = await Promise.all([
      latest ? api<ClinicalDocument>('/documents/' + latest.id) : Promise.resolve(null),
      history && history.id !== latest?.id ? api<ClinicalDocument>('/documents/' + history.id) : Promise.resolve(null),
      api<HistoryBundle>('/encounters/' + encounterId + '/history?limit=3').catch(() => null),
    ])
    if (requestGeneration !== generation || patient.value?.id !== encounterId) return
    document.value = loaded
    historyDocument.value = history?.id === latest?.id ? loaded : previous
    historyBundle.value = prior
  }

  function reset() {
    generation++
    document.value = null
    historyDocument.value = null
    historyBundle.value = null
    preview.value = null
  }

  function setDocument(value: ClinicalDocument | null) {
    document.value = value
  }

  function applySaved(saved: ClinicalDocument) {
    if (saved.encounter_id !== patient.value?.id) return
    if (saved.document_type === type.value && (saved.round_id === currentRound.value?.id || saved.id === document.value?.id)) {
      generation++
      document.value = JSON.parse(JSON.stringify(saved)) as ClinicalDocument
    }
    if (saved.id === historyDocument.value?.id) historyDocument.value = JSON.parse(JSON.stringify(saved)) as ClinicalDocument
  }

  function showPreview(value: DocumentConfirmation) {
    preview.value = value
  }

  function clearPreview() {
    preview.value = null
  }

  return {
    type, document, historyDocument, historyBundle, preview,
    title, historyText, historyTime,
    load, reset, setDocument, applySaved, showPreview, clearPreview,
  }
}
