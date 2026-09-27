export type Encounter = { id: string; patient_ref: string; department: string; doctor_id: string; version: number };
export type Transcript = { id: string; raw_text: string; corrected_text: string; source: string };
export type Event = { id: string; transcript_id: string; type: string; text: string; source_quote: string; status: string | null; review_status: 'pending' | 'confirmed' | 'rejected' };
export type Draft = { id: string; version: number; state_version: number; content: string; evidence_map: { section: string; text: string; event_ids: string[]; source_quotes: string[] }[]; model_id: string | null; confirmed: boolean };
export type Quality = { id: string; code: string; severity: string; message: string; resolved: boolean };
export type Task = { id: string; kind: string; status: string; result_ref: string | null; error: string | null };
export type Health = { status: string; demo_auth: boolean; chat_configured: boolean; asr_configured: boolean };

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    ...options,
    headers: options.body instanceof FormData ? options.headers : { 'Content-Type': 'application/json', ...options.headers },
  });
  if (!response.ok) {
    let detail = `请求失败（${response.status}）`;
    try {
      const payload = await response.json();
      detail = typeof payload.detail === 'string' ? payload.detail : detail;
    } catch { /* keep status message */ }
    throw new Error(detail);
  }
  return response.json();
}

export const getHealth = () => request<Health>('/health');
export const createEncounter = (patient_ref: string, department: string) =>
  request<Encounter>('/api/encounters', { method: 'POST', body: JSON.stringify({ patient_ref, department }) });
export const getTranscripts = (id: string) => request<Transcript[]>(`/api/encounters/${id}/transcripts`);
export const addTranscript = (id: string, text: string) =>
  request<Transcript>(`/api/encounters/${id}/transcripts`, { method: 'POST', body: JSON.stringify({ text }) });
export const uploadAudio = (id: string, file: File) => {
  const form = new FormData();
  form.append('file', file);
  return request<Task>(`/api/encounters/${id}/audio`, { method: 'POST', body: form });
};
export const startExtraction = (id: string) => request<Task>(`/api/encounters/${id}/extract`, { method: 'POST' });
export const getEvents = (id: string) => request<Event[]>(`/api/encounters/${id}/events`);
export const reviewEvent = (id: string, eventId: string, review_status: 'confirmed' | 'rejected') =>
  request<Event>(`/api/encounters/${id}/events/${eventId}`, { method: 'PATCH', body: JSON.stringify({ review_status }) });
export const addManualEvent = (id: string, data: Record<string, string | null>) =>
  request<Event>(`/api/encounters/${id}/events/manual`, { method: 'POST', body: JSON.stringify(data) });
export const startDraft = (id: string) => request<Task>(`/api/encounters/${id}/drafts`, { method: 'POST' });
export const getDrafts = (id: string) => request<Draft[]>(`/api/encounters/${id}/drafts`);
export const editDraft = (id: string, draftId: string, content: string, expected_version: number) =>
  request<Draft>(`/api/encounters/${id}/drafts/${draftId}`, { method: 'PATCH', body: JSON.stringify({ content, expected_version }) });
export const confirmDraft = (id: string, draftId: string, expected_version: number) =>
  request<Draft>(`/api/encounters/${id}/drafts/${draftId}/confirm`, { method: 'POST', body: JSON.stringify({ expected_version }) });
export const getQuality = (id: string, draftId: string) => request<Quality[]>(`/api/encounters/${id}/drafts/${draftId}/quality`);
export const getTask = (id: string) => request<Task>(`/api/tasks/${id}`);
