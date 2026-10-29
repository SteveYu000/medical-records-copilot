// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { COMPLETION_DEADLINE_MS, CompletionCoordinator } from './coordinator'
import { cancelCompletion, candidateStreamRequest, continuationRequest } from './client'
import type { CompletionResult, RequestContext } from './types'

vi.mock('./client', () => ({ cancelCompletion: vi.fn(), candidateStreamRequest: vi.fn(), continuationRequest: vi.fn() }))
const base = { document_revision: 0, section_id: 'objective' as const, prefix: '查体：', suffix: '', cursor: 4,
  snapshot_id: 'snapshot' }
const result = (body: RequestContext): CompletionResult => ({ ...body, status: 'ready', provider: 'test', candidates: [] })

describe('completion input lifecycle', () => {
  let coordinator: CompletionCoordinator
  const callbacks = () => ({ context: () => base, candidates: vi.fn(), ghost: vi.fn(), status: vi.fn(), error: vi.fn() })
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'performance'] })
    vi.mocked(candidateStreamRequest).mockImplementation(async (_doc, body) => result(body))
    vi.mocked(continuationRequest).mockImplementation(async (_doc, body) => ({ ...result(body), text: '神志清楚。', fact_ids: ['fact'] }))
  })
  afterEach(() => { coordinator?.dispose(); vi.useRealTimers(); vi.clearAllMocks() })

  it('calls the model once and displays candidates within the completion budget', async () => {
    const handlers = callbacks(); coordinator = new CompletionCoordinator('document', handlers)
    coordinator.changed()
    await vi.advanceTimersByTimeAsync(150)
    expect(handlers.candidates).toHaveBeenCalledWith(expect.objectContaining({ status: 'ready' }))
    const request = vi.mocked(candidateStreamRequest).mock.calls[0]![1]
    expect(request.remaining_budget_ms).toBe(COMPLETION_DEADLINE_MS - 150)
    expect(candidateStreamRequest).toHaveBeenCalledTimes(1)
  })

  it('ignores a response delivered after the completion deadline', async () => {
    vi.mocked(candidateStreamRequest).mockImplementation((_doc, body) => new Promise(resolve => {
      setTimeout(() => resolve({ ...result(body), candidates: [{ id: 'term', text: '神志清楚', replace_chars: 1, fact_ids: [] }] }), COMPLETION_DEADLINE_MS)
    }))
    const handlers = callbacks(); coordinator = new CompletionCoordinator('document', handlers)
    coordinator.changed(); await vi.advanceTimersByTimeAsync(COMPLETION_DEADLINE_MS + 300)
    expect(handlers.candidates.mock.calls.filter(([value]) => value !== null)).toHaveLength(0)
    expect(candidateStreamRequest).toHaveBeenCalledTimes(1)
  })

  it('lets ghost generation finish beyond three seconds', async () => {
    vi.mocked(continuationRequest).mockImplementation((_doc, body) => new Promise(resolve => {
      setTimeout(() => resolve({ ...result(body), text: '神志清楚。', fact_ids: ['fact'] }), 5000)
    }))
    const handlers = callbacks(); coordinator = new CompletionCoordinator('document', handlers)
    coordinator.changed(); await vi.advanceTimersByTimeAsync(5600)
    expect(handlers.ghost).toHaveBeenCalledWith(expect.objectContaining({ text: '神志清楚。' }))
  })

  it('cancels at IME compositionstart and rejects even an uncancellable late response', async () => {
    let finish!: (value: CompletionResult) => void
    vi.mocked(continuationRequest).mockImplementation(() => new Promise(resolve => { finish = resolve }))
    const handlers = callbacks(); coordinator = new CompletionCoordinator('document', handlers)
    coordinator.changed(); await vi.advanceTimersByTimeAsync(600)
    const [, body, signal] = vi.mocked(continuationRequest).mock.calls[0]!
    coordinator.compositionStart()
    expect(signal.aborted).toBe(true)
    expect(cancelCompletion).toHaveBeenCalled()
    finish({ ...result(body), text: '旧结果' }); await vi.advanceTimersByTimeAsync(0)
    expect(handlers.ghost.mock.calls.filter(([value]) => value !== null)).toHaveLength(0)
    await vi.advanceTimersByTimeAsync(1000)
    expect(continuationRequest).toHaveBeenCalledTimes(1)
    coordinator.compositionEnd(); await vi.advanceTimersByTimeAsync(600)
    expect(continuationRequest).toHaveBeenCalledTimes(2)
  })

  it('rejects results after caret, snapshot or document version changes', async () => {
    let current = { ...base }
    const handlers = { ...callbacks(), context: () => current }
    coordinator = new CompletionCoordinator('document', handlers)
    const original = coordinator.context()!
    current = { ...current, cursor: 8 }; expect(coordinator.matches(original)).toBe(false)
    current = { ...base, snapshot_id: 'new' }; expect(coordinator.matches(original)).toBe(false)
    current = { ...base, document_revision: 1 }; expect(coordinator.matches(original)).toBe(false)
  })
})

