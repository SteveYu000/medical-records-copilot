// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

export type SectionId = 'subjective' | 'objective' | 'assessment' | 'plan' | 'history' | 'course'
export interface Binding { request_id: string; text: string; fact_ids: string[]; source_ids?: string[]; requires_review: boolean }
export interface DocSection {
  id: SectionId; title: string; editor_json: Record<string, unknown>; text: string; bindings: Binding[];
}
export interface NormalizationEvidence {
  id: string; source: 'knowledge_base' | 'web_search'; term: string; text: string;
  title: string; reference: string; url: string;
  retrieval_mode?: 'hybrid' | 'local_chunks';
}
export interface NormalizationEdit {
  id: string; original: string; replacement: string;
  kind: 'terminology' | 'wording' | 'filler' | 'formatting' | 'disfluency' | 'correction'; reason: string;
  evidence?: { evidence_id: string; quote: string }[]; review_reason?: string;
}
export interface NormalizationReport {
  mode?: 'disabled' | 'rules' | 'model-evidence'; model_id?: string | null;
  changes?: { unit_id: string; original: string; text: string; edits: NormalizationEdit[]; requires_review: boolean }[];
  suggestions?: NormalizationEdit[]; evidence?: NormalizationEvidence[];
}
export interface ClinicalDocument {
  id: string; encounter_id: string; document_type: string; revision: number; snapshot_id: string | null;
  sections: DocSection[]; history: { number: number }[];
  updated_at?: number;
  round_id?: string | null; owner_id?: string; pending_note?: string; confirmation?: DocumentConfirmation | null;
  generation?: { id: string; input_revision: number; document_revision: number; fact_count: number;
    fact_ids: string[]; extractor: string; model_id: string | null; warnings: string[];
    normalization?: NormalizationReport } | null;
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
export interface Candidate { id: string; text: string; replace_chars: number; replace_tail?: string; fact_ids: string[]; source_ids?: string[] }
export interface CompletionResult extends Context {
  request_id: string; status: string; provider: string; candidates?: Candidate[]; candidate?: Candidate;
  text?: string; fact_ids?: string[];
  requires_review?: boolean; source_ids?: string[]; event?: string;
  evidence_quotes?: { source_id: string; quote: string }[];
}

