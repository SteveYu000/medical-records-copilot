import { ApiError, api, json } from '../api'
import type { Candidate, CompletionResult, RequestContext } from './types'

async function checked(response: Response) {
  if (response.ok) return response
  const body = await response.json().catch(() => ({}))
  const detail = body.detail ?? {}
  throw new ApiError(response.status, typeof detail === 'string' ? detail : detail.message ?? '补全请求失败', detail)
}

export async function completionRequest(documentId: string, mode: 'candidates',
  body: RequestContext, signal: AbortSignal): Promise<CompletionResult> {
  // Caller signal and the input's remaining budget are preserved, unlike general API calls.
  const timeout = AbortSignal.timeout(body.remaining_budget_ms)
  const response = await checked(await fetch(`/api/documents/${documentId}/completion/${mode}`, {
    method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body), signal: AbortSignal.any([signal, timeout]),
  }))
  return response.json()
}

export async function candidateStreamRequest(documentId: string, body: RequestContext, signal: AbortSignal,
  onCandidate: (candidate: Candidate, event: CompletionResult) => void,
  status: () => void): Promise<CompletionResult> {
  const timeout = AbortSignal.timeout(body.remaining_budget_ms)
  const response = await checked(await fetch(`/api/documents/${documentId}/completion/candidates/stream`, {
    method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body), signal: AbortSignal.any([signal, timeout]),
  }))
  if (!response.body) throw new Error('当前浏览器未提供响应流')
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let size = 0
  let result: CompletionResult | undefined
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      size += value.length
      if (size > 262144) throw new Error('补全响应过大')
      buffer += decoder.decode(value, { stream: true })
      let newline: number
      while ((newline = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, newline); buffer = buffer.slice(newline + 1)
        if (!line.trim()) continue
        const event = JSON.parse(line) as CompletionResult
        if (event.event === 'candidate' && event.candidate) onCandidate(event.candidate, event)
        else if (event.event === 'result') result = event
        else if (event.event === 'status') status()
      }
    }
    if (!result) throw new Error('候选响应未完成')
    return result
  } finally { await reader.cancel().catch(() => {}); reader.releaseLock() }
}

export function acceptCompletion(documentId: string, requestId: string, candidateId: string) {
  return api<{ request_id: string; candidate: Candidate }>(
    `/documents/${documentId}/completion/${requestId}/accept`,
    json('POST', { candidate_id: candidateId }),
  )
}

export async function continuationRequest(documentId: string, body: RequestContext, signal: AbortSignal,
  status: () => void): Promise<CompletionResult> {
  const response = await checked(await fetch(`/api/documents/${documentId}/completion/continuation`, {
    method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body), signal,
  }))
  if (!response.body) throw new Error('当前浏览器未提供响应流')
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let size = 0
  let result: CompletionResult | undefined
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      size += value.length
      if (size > 262144) throw new Error('补全响应过大')
      buffer += decoder.decode(value, { stream: true })
      let newline: number
      while ((newline = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, newline); buffer = buffer.slice(newline + 1)
        if (!line.trim()) continue
        const event = JSON.parse(line) as CompletionResult
        if (event.event === 'result') result = event
        else if (event.event === 'status') status()
      }
    }
    if (!result) throw new Error('续写响应未完成')
    return result
  } finally { await reader.cancel().catch(() => {}); reader.releaseLock() }
}

export function cancelCompletion(documentId: string, sessionId: string, inputSeq: number, localVersion: number,
  requestIds: string[]) {
  const root = `/api/documents/${documentId}/completion`
  // The shared session head handles cancellation arriving before the inference request is registered.
  void fetch(`${root}/cancel`, { method: 'POST', credentials: 'same-origin', keepalive: true,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ editor_session_id: sessionId, input_seq: inputSeq, local_version: localVersion }),
  }).catch(() => {})
  for (const id of requestIds) {
    void fetch(`${root}/${id}`, { method: 'DELETE', credentials: 'same-origin', keepalive: true }).catch(() => {})
  }
}

