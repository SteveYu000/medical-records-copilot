// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { describe, expect, it } from 'vitest'
import type { ReasonablenessFinding, ReasonablenessRun } from '../api'
import type { ClinicalDocument, DocSection } from '../completion/types'
import { findingEvidence, reviewAnchors, reviewSegments } from './annotations'

function finding(values: Partial<ReasonablenessFinding> = {}): ReasonablenessFinding {
  return { id: 'finding', code: 'test', severity: 'yellow', factor: 'completeness', message: '核对记录',
    location: null, evidence: [], suggestion: null, highlight_start: null, highlight_end: null, review_status: 'open', ...values }
}
function document(text = '青霉素，复核青霉素。'): ClinicalDocument {
  return { id: 'doc', revision: 2, encounter_id: 'enc', document_type: 'rounds', snapshot_id: null, history: [],
    sections: [{ id: 'subjective', title: '主诉与症状', text, editor_json: {}, bindings: [] },
      { id: 'objective', title: '查体', text: '', editor_json: {}, bindings: [] }] }
}
function run(findings: ReasonablenessFinding[]): ReasonablenessRun {
  return { id: 'run', document_id: 'doc', encounter_id: 'enc', state_version: 2, total_score: 80, grade: '良',
    findings, guidelines: [], terms: [], factor_scores: [], model_id: null, scored_at: 1, degraded: false, degrade_reason: null }
}

describe('review annotations', () => {
  it('keeps every repeated quote, prioritizes overlapping findings, and preserves the original text', () => {
    const doc = document('青霉素，复核青霉素。<img src=x>')
    const result = run([finding({ id: 'yellow', evidence: [{ quote: '复核青霉素' }] }),
      finding({ id: 'red', severity: 'red', evidence: [{ quote: '青霉素' }] })])
    const anchors = reviewAnchors(doc, result)
    expect(anchors.filter(a => a.finding.id === 'red')).toHaveLength(2)
    const segments = reviewSegments(doc.sections[0]!.text, anchors)
    expect(segments.map(s => s.text).join('')).toBe(doc.sections[0]!.text)
    expect(segments.find(s => s.findings.length === 2)?.findings.map(f => f.id)).toEqual(['red', 'yellow'])
    expect(segments.at(-1)?.text).toContain('<img src=x>')
  })

  it('converts Python code point offsets including trimmed whitespace and emoji', () => {
    const doc = document('  😀脑梗死')
    doc.sections[1]!.text = '查体清楚  '
    const anchors = reviewAnchors(doc, run([finding({ highlight_start: 1, highlight_end: 4 })]))
    expect(anchors).toMatchObject([{ sectionId: 'subjective', start: 4, end: 7, kind: 'text' }])
    expect(reviewSegments(doc.sections[0]!.text, anchors).find(s => s.findings.length)?.text).toBe('脑梗死')
  })

  it('splits a quote across section boundaries without adding or losing text', () => {
    const doc = document('主诉头痛')
    doc.sections[1]!.text = '查体清楚'
    const anchors = reviewAnchors(doc, run([finding({ evidence: [{ quote: '头痛\n查体' }] })]))
    expect(anchors.map(a => [a.sectionId, a.start, a.end])).toEqual([['subjective', 2, 4], ['objective', 0, 2]])
  })

  it('ignores stale document revisions and other patients’ document ids', () => {
    const result = run([finding({ evidence: [{ quote: '青霉素' }] })])
    expect(reviewAnchors({ ...document(), revision: 3 }, result)).toEqual([])
    expect(reviewAnchors({ ...document(), id: 'another-doc' }, result)).toEqual([])
  })

  it('anchors missing content on a section heading, including an empty section', () => {
    const doc = document()
    const anchors = reviewAnchors(doc, run([finding({ code: 'missing_physical_exam' })]))
    expect(anchors).toMatchObject([{ sectionId: 'objective', start: 0, end: 0, kind: 'section' }])
    expect(reviewSegments(doc.sections[0]!.text, anchors).every(s => !s.findings.length)).toBe(true)
  })

  it('uses a document hint for unlocatable findings, rather than marking unrelated words', () => {
    const anchors = reviewAnchors(document(), run([finding({ evidence: [{ quote: '病历中没有的内容' }] })]))
    expect(anchors).toMatchObject([{ kind: 'document', sectionId: '' }])
  })

  it('anchors each missing required section without fabricating its contents', () => {
    const doc = document()
    doc.sections.push({ id: 'assessment', title: '评估', text: '脑梗死', editor_json: {}, bindings: [] } as DocSection)
    const anchors = reviewAnchors(doc, run([finding({ code: 'norm_missing_fields', message: '书写规范强制项缺失：主诉、查体、诊断。' })]))
    expect(anchors.map(a => a.sectionId)).toEqual(['subjective', 'objective', 'assessment'])
    expect(anchors.every(a => a.kind === 'section')).toBe(true)
  })

  it('does not present unlinked retrieved guidelines as evidence for a rule', () => {
    const result = run([])
    result.guidelines = [{ id: 'g1', parent_chunk_id: 'p1', matched_child_ids: ['c1'],
      matched_child_texts: ['指南原文'], heading_path: '参考指南', source: 'knowledge_base' }] as ReasonablenessRun['guidelines']
    expect(findingEvidence(finding(), result)).toEqual([])
    expect(findingEvidence(finding({ evidence: [{ ref: 'opaque-internal-id', quote: '病历原文' }] }), result))
      .toEqual([{ label: '本次病历', reference: '', quote: '病历原文', url: undefined }])
    const evidence = findingEvidence(finding({ evidence: [{ ref: 'p1', url: 'javascript:alert(1)' }] }), result)
    expect(evidence).toEqual([{ label: '本地知识库', reference: '参考指南', quote: '指南原文', url: undefined }])
  })
})
