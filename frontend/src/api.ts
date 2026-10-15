export class ApiError extends Error {
  constructor(public status: number, message: string, public details: Record<string, unknown> = {}) {
    super(message)
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), 20000)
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
export interface RuntimeConfig { asr_provider: string; text_model_provider: string; max_recording_seconds: number; max_pending_bytes: number }
export interface GuidelineHit {
  rank: number; chunk_id: string; doc_id: string | null; heading_path: string | null;
  block_type: string | null; content: string; parent_id: string | null; parent_content: string
}
export interface GuidelineSearch { query: string; model: string | null; count: number; cached: boolean; results: GuidelineHit[] }

export const searchKnowledge = (query: string, topk = 5, doc?: string) =>
  api<GuidelineSearch>('/knowledge/search?q=' + encodeURIComponent(query) + '&topk=' + topk + (doc ? '&doc=' + encodeURIComponent(doc) : ''))
export const getGuidelines = (encounterId: string, topk = 5) =>
  api<GuidelineSearch>('/encounters/' + encounterId + '/guidelines?topk=' + topk)
export const getKnowledgeHealth = () => api<{ status: string }>('/knowledge/health')
