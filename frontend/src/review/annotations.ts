// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import type { ReasonablenessFinding, ReasonablenessGuideline, ReasonablenessRun } from '../api'
import type { ClinicalDocument } from '../completion/types'

export const severityOrder = { red: 0, yellow: 1, green: 2 }
export const severityLabels = { red: '优先核对', yellow: '待补充核对', green: '规范建议' }
export const factorLabels: Record<string, string> = {
  timeline: '时间线', completeness: '完整性', triad_consistency: '诊断与依据',
  history_consistency: '既往与本次', fact_support: '事实支持', norm_conformance: '书写规范',
}
export const reviewCardId = (id: string) => 'review-card-' + encodeURIComponent(id)
export interface ReviewAnchor {
  finding: ReasonablenessFinding
  sectionId: string
  start: number
  end: number
  kind: 'text' | 'section' | 'document'
}
export interface ReviewSegment { text: string; findings: ReasonablenessFinding[] }
export interface ReviewEvidence { label: string; quote: string; reference: string; url?: string }

export function sortFindings(items: ReasonablenessFinding[]) {
  return [...items].sort((a, b) => severityOrder[a.severity] - severityOrder[b.severity])
}
function record(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' ? value as Record<string, unknown> : {}
}
function string(value: unknown) { return typeof value === 'string' ? value : '' }
function safeUrl(value: unknown) {
  try { const url = new URL(string(value)); return ['https:', 'http:'].includes(url.protocol) ? url.href : undefined }
  catch { return undefined }
}
function linkedGuideline(item: Record<string, unknown>, guidelines: ReasonablenessGuideline[]) {
  const refs = [item.ref, item.guideline_id, item.parent_chunk_id, item.parent_id].filter(Boolean)
  return guidelines.find(g => refs.includes(g.id) || refs.includes(g.parent_chunk_id) || g.matched_child_ids.some(id => refs.includes(id)))
}

// Only explicit evidence references can attach a guideline to a finding.
export function findingEvidence(finding: ReasonablenessFinding, run: ReasonablenessRun): ReviewEvidence[] {
  return finding.evidence.map(value => {
    const item = record(value)
    const guideline = linkedGuideline(item, run.guidelines)
    const history = item.kind === 'history' || item.source === 'history' || item.ref === 'history'
    return {
      label: guideline ? (guideline.source === 'web_search' ? '网络参考' : '本地知识库')
        : history ? '已确认既往病历' : item.source === 'web_search' ? '网络参考' : '本次病历',
      quote: typeof value === 'string' ? value : string(item.quote) || string(item.text)
        || guideline?.matched_child_texts.join('\n') || '',
      reference: string(item.title) || guideline?.heading_path || guideline?.doc_id
        || (history ? run.history_timeline?.find(h => h.document_id === item.ref || h.document_id === item.document_id)?.document_label : '') || '',
      url: safeUrl(item.url),
    }
  }).filter(item => item.quote || item.reference)
}

function fallbackSections(finding: ReasonablenessFinding): string[] {
  if (finding.location) return [finding.location]
  if (finding.code === 'missing_chief_complaint' || finding.code === 'timeline_missing_onset') return ['subjective', 'course']
  if (['missing_physical_exam', 'triad_missing_exam', 'triad_missing_imaging', 'history_hypertension_unverified'].includes(finding.code)) return ['objective']
  if (finding.code === 'norm_missing_fields') {
    const missing = finding.message.split('缺失：')[1] ?? ''
    return [...new Set([
      /主诉|现病史/.test(missing) ? 'subjective' : '', /查体/.test(missing) ? 'objective' : '',
      /诊断/.test(missing) ? 'assessment' : '',
    ].filter(Boolean))]
  }
  if (finding.factor === 'history_consistency') return ['history']
  return []
}

export function reviewAnchors(document: ClinicalDocument, run?: ReasonablenessRun | null): ReviewAnchor[] {
  if (!run || run.document_id !== document.id || run.state_version !== document.revision) return []
  const sections = [...document.sections.map(s => ({ id: s.id as string, title: s.title, text: s.text })),
    ...(document.pending_note ? [{ id: 'pending_note', title: '未处理事项', text: document.pending_note }] : [])]
  // Python review offsets count Unicode code points in joined, trimmed, nonempty section texts.
  let offset = 0
  const parts = sections.filter(s => s.text).map(section => {
    const result = { ...section, offset }; offset += section.text.length + 1; return result
  })
  const raw = parts.map(s => s.text).join('\n')
  const full = raw.trim()
  const trimStart = raw.length - raw.trimStart().length
  const anchors: ReviewAnchor[] = []
  function addRange(finding: ReasonablenessFinding, start: number, end: number) {
    for (const section of parts) {
      const from = Math.max(start, section.offset), to = Math.min(end, section.offset + section.text.length)
      if (to > from) anchors.push({ finding, sectionId: section.id, start: from - section.offset, end: to - section.offset, kind: 'text' })
    }
  }
  for (const finding of sortFindings(run.findings)) {
    const before = anchors.length
    const from = finding.highlight_start, to = finding.highlight_end
    if (Number.isInteger(from) && Number.isInteger(to) && from! >= 0 && to! > from! && to! <= Array.from(full).length) {
      const points = Array.from(full)
      addRange(finding, trimStart + points.slice(0, from!).join('').length, trimStart + points.slice(0, to!).join('').length)
    }
    if (anchors.length === before) {
      const quotes = new Set(finding.evidence.map(value => typeof value === 'string' ? value
        : string(record(value).quote) || string(record(value).text)).map(text => text.trim()).filter(Boolean))
      for (const quote of quotes) {
        for (let index = raw.indexOf(quote); index >= 0; index = raw.indexOf(quote, index + 1)) {
          addRange(finding, index, index + quote.length)
        }
      }
    }
    if (anchors.length === before) {
      const candidates = fallbackSections(finding)
      const selected = sections.filter(s => candidates.includes(s.id) || candidates.includes(s.title))
      if (selected.length) {
        // Missing text is anchored to a heading, never to invented body content.
        const targets = finding.code === 'norm_missing_fields' ? selected : selected.slice(0, 1)
        for (const section of targets) anchors.push({ finding, sectionId: section.id, start: 0, end: 0, kind: 'section' })
      } else anchors.push({ finding, sectionId: '', start: 0, end: 0, kind: 'document' })
    }
  }
  return anchors
}

export function reviewSegments(text: string, anchors: ReviewAnchor[]): ReviewSegment[] {
  const ranges = anchors.filter(a => a.kind === 'text' && a.start >= 0 && a.end <= text.length && a.end > a.start)
  const boundaries = [...new Set([0, text.length, ...ranges.flatMap(a => [a.start, a.end])])].sort((a, b) => a - b)
  return boundaries.slice(0, -1).map((start, index) => {
    const end = boundaries[index + 1]!
    return { text: text.slice(start, end), findings: sortFindings([...new Map(ranges.filter(a => a.start <= start && a.end >= end)
      .map(a => [a.finding.id, a.finding])).values()]) }
  })
}
