export type SectionId = 'subjective' | 'objective' | 'assessment' | 'plan' | 'history' | 'course'
export interface Fact {
  id: string; statement: string; section: SectionId; concept: string; status: string;
  subject: string; temporal: string; polarity: string; certainty: string; event_state: string;
  source: { kind: string; recording_id?: string; text?: string; round_id?: string; input_revision?: number;
    line?: number; occurred_at?: number; revision_id?: string }; is_demo: boolean;
}
export interface Snapshot { id: string; version: number; facts: Fact[] }
export interface FactsView { items: Fact[]; version: number; snapshot: Snapshot | null }
export interface Binding { request_id: string; text: string; fact_ids: string[]; source_ids?: string[]; requires_review: boolean }
export interface DocSection {
  id: SectionId; title: string; editor_json: Record<string, unknown>; text: string; bindings: Binding[];
}
export interface ClinicalDocument {
  id: string; encounter_id: string; document_type: string; revision: number; snapshot_id: string | null;
  sections: DocSection[]; history: { number: number }[];
  updated_at?: number;
  round_id?: string | null; pending_note?: string; confirmation?: DocumentConfirmation | null;
}
export interface DocumentConfirmation {
  id: string; document_id: string; revision: number; revision_id: string; actor_id: string; created_at: number; text: string;
  patient_context: { encounter_id: string; patient_id: string; name: string; hospital_no: string;
    department: string; bed: string; occurred_at: number; actor_name: string };
}
export interface Context {
  editor_session_id: string; input_seq: number; local_version: number; document_revision: number;
  section_id: SectionId; prefix: string; suffix: string; cursor: number; snapshot_id: string | null;
  document_sections?: { id: SectionId; text: string }[];
}
export interface RequestContext extends Context { request_id: string; remaining_budget_ms: number }
export interface Candidate { id: string; text: string; replace_chars: number; replace_tail?: string; mutual_group: string | null; fact_ids: string[]; source_ids?: string[] }
export interface CompletionResult extends Context {
  request_id: string; status: string; provider: string; candidates?: Candidate[]; candidate?: Candidate;
  text?: string; fact_ids?: string[];
  requires_review?: boolean; source_ids?: string[]; event?: string;
  evidence_quotes?: { source_id: string; quote: string }[];
}

