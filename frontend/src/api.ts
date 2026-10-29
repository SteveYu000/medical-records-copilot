// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

export class ApiError extends Error {
  constructor(public status: number, message: string, public details: Record<string, unknown> = {}) {
    super(message)
  }
}

export async function api<T>(path: string, init: RequestInit = {}, timeoutMs = 20000): Promise<T> {
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const response = await fetch(`/api${path}`, {
      ...init, credentials: 'same-origin', signal: controller.signal,
      headers: { ...(typeof init.body === 'string' ? { 'Content-Type': 'application/json' } : {}), ...init.headers },
    })
    if (!response.ok) {
      const body = await response.json().catch(() => ({}))
      const detail = body.detail ?? {}
      throw new ApiError(response.status,
        typeof detail === 'string' ? detail : detail.message ?? `请求失败 (${response.status})`, detail)
    }
    return await response.json() as T
  } finally {
    clearTimeout(timeout)
  }
}

export const json = (method: string, value: unknown): RequestInit => ({ method, body: JSON.stringify(value) })

export interface User { id: string; username: string; name: string; department: string; role: string }
export interface Encounter {
  id: string; patient_id: string; name: string; hospital_no: string; sex: string; birth_date: string;
  ward: string; bed: string; department: string; admitted_at: string; synced_at: number;
}
export interface NewEncounterInput {
  name: string; sex?: string; birth_date?: string; hospital_no?: string;
  department?: string; ward?: string; bed?: string; admitted_at?: string;
}
export const createEncounter = (input: NewEncounterInput) =>
  api<Encounter>('/encounters', json('POST', input))
export interface Round {
  id: string; encounter_id: string; owner_id: string; status: string; created_at: number;
  occurred_at: number | null; input_revision: number; input_text: string; updated_at: number;
}
export interface Recording {
  id: string; round_id: string; encounter_id: string; owner_id: string;
  capture_state: string; upload_state: string; audio_state: string;
  duration_ms: number | null; expected_chunks: number | null; created_at: number;
}
export interface Job { id: string; status: string; generation: number; attempts: number; error: string | null }
export interface Transcript {
  id: string; version: number; text: string; is_demo: boolean; model: string; model_version: string;
  segments: { start: number; end: number; text: string; alignment?: string }[];
}
export interface Suggestion { id: string; original: string; replacement: string; start: number; end: number; basis: string; status: string }
export interface Change { id: string; before: string; after: string; risks: string[] }
export interface Review {
  revision: number; revision_id: string | null; text: string; changes: Change[];
  confirmation: { actor_id: string; created_at: number } | null; suggestions: Suggestion[];
  history: { id: string; number: number; author_id: string; created_at: number }[];
}
export interface ImagingConfig {
  available: boolean; model: string; explicit_vision_model: boolean;
  output_format: string; max_bytes: number; max_dimension: number;
}
export interface RuntimeConfig {
  asr_provider: string; text_model_provider: string; text_model_protocol?: string;
  asr_model?: string; asr_api_configured?: boolean;
  max_recording_seconds: number; max_pending_bytes: number;
  imaging?: ImagingConfig;
}
export interface ReasonablenessTerm {
  id: string; std_term: string; raw_text: string; category: string; negated: boolean; certainty: string;
  kind: string; span_start: number; span_end: number; retrieval_keys: string[];
}
export interface ReasonablenessGuideline {
  id: string; parent_chunk_id: string; doc_id: string | null; heading_path: string | null;
  parent_content: string; matched_child_ids: string[]; matched_child_texts: string[]; relevance: number; relevance_label: string;
  scores: number[]; seeds: number[]; low_confidence: boolean;
  source?: 'knowledge_base' | 'web_search'; source_label?: string; similarity?: number;
  similarity_label?: string; similarity_type?: string; similarity_threshold?: number | null;
}
export interface ReasonablenessFinding {
  id: string; code: string; severity: 'green' | 'yellow' | 'red'; factor: string; message: string;
  location: string | null; evidence: unknown[]; suggestion: string | null;
  highlight_start: number | null; highlight_end: number | null; review_status: string;
  source?: string; source_label?: string; similarity?: number | null; similarity_type?: string;
}
export interface EvidenceGraphNode {
  id: string; type: string; label: string; detail: string; source: string; severity: string;
  similarity: number | null; similarity_label: string | null; ref: string | null;
}
export interface EvidenceGraphEdge { from: string; to: string; relation: string; label: string }
export interface EvidenceGraph { mode: 'ai' | 'rule' | 'recall'; summary: string; nodes: EvidenceGraphNode[]; edges: EvidenceGraphEdge[] }
export interface RecallQuery {
  term: string; query: string; query_kind: 'standard' | 'retrieval_key' | string;
  scope: 'current' | 'history' | string; query_index: number; hit_count: number; error: string | null;
}
export interface HistoryTimelineItem {
  encounter_id: string; department: string; admitted_at: string; discharged_at: string | null;
  document_id: string; document_type: string; document_label: string; revision: number;
  confirmed_at: number; text: string; sequence: number; days_before_current: number | null;
}
export interface HistoryGuideline {
  parent_chunk_id: string; doc_id: string | null; heading_path: string | null;
  relevance: number; relevance_label: string; matched_child_ids: string[]; matched_child_texts: string[];
}
export interface HistoryEvidence {
  queries: string[]; guidelines: HistoryGuideline[]; error: string | null;
}
export interface RecallChain extends EvidenceGraph {
  run_id: string; queries: RecallQuery[];
}

export interface ExamSource { kind: string; ref: string; quote: string; label: string }
export interface ExamValue {
  status: 'recorded' | 'not_recorded' | 'unable_to_assess' | 'unrecognized' | 'no_baseline' | 'unavailable';
  value: string | null; detail: string | null; recorded_at: number | null;
  source: ExamSource | null; unable: boolean;
}
export interface ExamComparisonItem {
  key: string; label: string; priority: string;
  current: ExamValue; previous: ExamValue; trend: string;
}
export interface ExamQuestion {
  id: string; code: string; priority: string; target: string; question: string;
  options: string[]; source_refs: ExamSource[]; status: string; note?: string;
}
export interface ExamComparison {
  status: 'ready' | 'degraded' | 'unavailable';
  items: ExamComparisonItem[]; questions: ExamQuestion[];
}

export interface ImagingEvidence {
  id: string; kind: string; model_id: string | null; prompt_version: string; sha256: string;
  findings: string; impression: string; quality: string; status: string; degraded: boolean;
  created_at: number; reviewed_at: number | null;
}
export interface SelectionMeta {
  enabled: boolean; mode: 'rrf' | 'rrf_fallback' | 'agentic'; model_id: string | null;
  candidates: string[]; selected: string[]; reasons: Record<string, string>;
  error: string | null; duration_ms: number;
}
export interface FactorScore { factor: string; score: number; reason: string }
export interface ReasonablenessRun {
  id: string; encounter_id: string; document_id: string; state_version: number; total_score: number;
  grade: string; factor_scores: FactorScore[]; degraded: boolean; degrade_reason: string | null;
  no_evidence?: boolean;
  model_id: string | null; scored_at: number; terms: ReasonablenessTerm[];
  guidelines: ReasonablenessGuideline[]; findings: ReasonablenessFinding[];
  exam_comparison?: ExamComparison | null;
  evidence_graph?: EvidenceGraph;
  selection?: SelectionMeta | null;
  history_timeline?: HistoryTimelineItem[] | null;
  history_evidence?: HistoryEvidence | null;
  imaging_evidence?: ImagingEvidence[] | null;
  provenance?: {
    findings_engine: string; model_review_enabled?: boolean;
    finding_sources: Record<string, number>; guideline_sources: Record<string, number>;
    similarity: Record<string, { method: string; field: string; range: number[]; threshold: number | null }>;
    text_model: { id: string | null; role: string }; web_search_enabled: boolean;
    imaging_sources?: number;
  };
}

export const getReasonableness = (documentId: string) =>
  api<ReasonablenessRun | null>('/documents/' + documentId + '/reasonableness')
export const runReasonableness = (documentId: string) =>
  api<ReasonablenessRun>('/documents/' + documentId + '/reasonableness', { method: 'POST' }, 300000)
export const getReasonablenessRecall = (runId: string) =>
  api<RecallChain>('/reasonableness/runs/' + runId + '/recall')
export const decideReasonablenessFinding = (findingId: string, status: string) =>
  api<ReasonablenessFinding>('/reasonableness/findings/' + findingId, json('PATCH', { review_status: status }))
export const decideReasonablenessQuestion = (runId: string, target: string, status: string, note?: string) =>
  api<ExamComparison>('/reasonableness/runs/' + runId + '/questions/' + encodeURIComponent(target),
    json('PATCH', { status, note }))

export interface ImagingStudy {
  id: string; encounter_id: string; document_id: string | null; kind: string; filename: string;
  note: string; model_id: string | null; prompt_version: string; request_id: string;
  sha256: string; mime: string; width: number; height: number; original_width: number;
  original_height: number; bytes: number; findings: string; impression: string; quality: string;
  status: 'draft' | 'confirmed' | 'rejected' | string; degraded: boolean; error_code: string;
  latency_ms: number; reviewed_at: number | null; created_at: number;
}
export interface ImagingAnalysis { study: ImagingStudy; text: string; reused: boolean }
export interface ImportedFact {
  id: string; encounter_id: string; statement: string; section: string; concept: string;
  status: string; source: Record<string, unknown>; created_at: number;
}

// 影像输入：原始二进制 body（避免 multipart 依赖），元数据走查询参数。
export async function analyzeImaging(encounterId: string, file: File, kind: string, note = '',
  documentId?: string): Promise<ImagingAnalysis> {
  const query = new URLSearchParams({ kind, filename: file.name, note })
  if (documentId) query.set('document_id', documentId)
  return api<ImagingAnalysis>('/encounters/' + encounterId + '/imaging?' + query.toString(), {
    method: 'POST', body: file,
    headers: { 'Content-Type': file.type || 'application/octet-stream' },
  }, 120000)
}
export const listImaging = (encounterId: string) =>
  api<ImagingStudy[]>('/encounters/' + encounterId + '/imaging')
export const decideImaging = (studyId: string, status: 'confirmed' | 'rejected') =>
  api<ImagingStudy>('/imaging/' + studyId + '/decision', json('POST', { status }))
export const importImagingFact = (studyId: string) =>
  api<ImportedFact>('/imaging/' + studyId + '/import-fact', { method: 'POST' })

export interface AdminUser extends User { active: boolean }
export interface AdminUserList { items: AdminUser[]; total: number }
export interface AdminUserCreate {
  username: string; name: string; department: string; role: 'doctor' | 'admin'; password: string
}
export interface AdminUserUpdate {
  name?: string; department?: string; role?: 'doctor' | 'admin'; active?: boolean
}
export interface AuditLog {
  id: string; actor_id: string | null; actor_username: string | null; actor_name: string | null
  action: string; target_type: string; target_id: string; details: Record<string, unknown>; created_at: number
}
export interface AuditLogList { items: AuditLog[]; total: number; limit: number; offset: number }

export const listAdminUsers = (params: URLSearchParams) =>
  api<AdminUserList>('/admin/users?' + params.toString())
export const createAdminUser = (body: AdminUserCreate) =>
  api<AdminUser>('/admin/users', json('POST', body))
export const updateAdminUser = (id: string, body: AdminUserUpdate) =>
  api<AdminUser>('/admin/users/' + id, json('PATCH', body))
export const resetAdminPassword = (id: string, password: string) =>
  api<{ ok: boolean }>('/admin/users/' + id + '/password', json('POST', { password }))
export const listAuditLogs = (params: URLSearchParams) =>
  api<AuditLogList>('/audit?' + params.toString())
export const listAuditActions = () => api<{ items: string[] }>('/audit/actions')
