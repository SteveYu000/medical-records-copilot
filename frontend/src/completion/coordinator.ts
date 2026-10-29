// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { randomUuid } from '../utils/uuid'
import { cancelCompletion, candidateStreamRequest, continuationRequest } from './client'
import type { Candidate, CompletionResult, Context, RequestContext } from './types'

export const COMPLETION_DEADLINE_MS = 8000

interface Callbacks {
  context: () => Omit<Context, 'editor_session_id' | 'input_seq' | 'local_version'> | null;
  candidates: (result: CompletionResult | null) => void;
  candidate?: (candidate: Candidate, event: CompletionResult) => void;
  ghost: (result: CompletionResult | null) => void;
  status: (value: string) => void;
  error: (error: Error) => void;
}

export class CompletionCoordinator {
  readonly sessionId = randomUuid()
  inputSeq = 0
  localVersion = 0
  composing = false
  private timers: ReturnType<typeof setTimeout>[] = []
  private controllers = new Map<string, AbortController>()
  private lastResult = false
  private disposed = false
  constructor(private documentId: string, private callbacks: Callbacks,
    private deadlineMs = COMPLETION_DEADLINE_MS) {}

  context(): Context | null {
    const value = this.callbacks.context()
    return value && { ...value, editor_session_id: this.sessionId, input_seq: this.inputSeq, local_version: this.localVersion }
  }
  matches(result: Context): boolean {
    const current = this.context()
    const keys = ['editor_session_id', 'input_seq', 'local_version', 'document_revision', 'section_id',
      'cursor', 'snapshot_id', 'prefix', 'suffix'] as const
    return !this.disposed && !this.composing && current !== null && keys.every(key => current[key] === result[key])
  }

  cancel(docChanged = false) {
    this.inputSeq++
    if (docChanged) this.localVersion++
    this.timers.forEach(clearTimeout); this.timers = []
    const ids = [...this.controllers.keys()]
    this.controllers.forEach(controller => controller.abort()); this.controllers.clear()
    if (ids.length || this.lastResult) cancelCompletion(this.documentId, this.sessionId, this.inputSeq, this.localVersion, ids)
    this.lastResult = false
    this.callbacks.candidates(null); this.callbacks.ghost(null); this.callbacks.status('')
  }

  changed(docChanged = true) {
    this.cancel(docChanged)
    if (this.disposed || this.composing || !this.context()) return
    const start = performance.now()
    const context = this.context()!
    this.timers.push(setTimeout(() => void this.findCandidates(context, start), 150))
    this.timers.push(setTimeout(() => void this.findContinuation(context), 600))
  }

  stop(requestId: string) {
    const controller = this.controllers.get(requestId)
    if (controller) { controller.abort(); this.controllers.delete(requestId) }
  }
  compositionStart() { this.composing = true; this.cancel() }
  compositionEnd() { this.composing = false; this.changed(false) }
  dispose() { this.cancel(); this.disposed = true }

  private body(context: Context, budget = COMPLETION_DEADLINE_MS): RequestContext {
    return { ...context, request_id: randomUuid(), remaining_budget_ms: Math.max(1, Math.floor(budget)) }
  }
  private controller(body: RequestContext) {
    const controller = new AbortController(); this.controllers.set(body.request_id, controller)
    return controller
  }
  private async findCandidates(context: Context, start: number) {
    const remaining = () => this.deadlineMs - (performance.now() - start)
    if (!this.matches(context) || remaining() <= 0) return
    const body = this.body(context, remaining())
    const controller = this.controller(body)
    try {
      const result = await candidateStreamRequest(this.documentId, body, controller.signal,
        (candidate, event) => {
          if (!this.matches(event) || controller.signal.aborted || remaining() <= 0) return
          this.lastResult = true
          this.callbacks.candidate?.(candidate, { ...event, request_id: body.request_id })
        },
        () => {
          if (this.matches(context)) this.callbacks.status('正在生成候选…')
        })
      if (!this.matches(result) || controller.signal.aborted || remaining() <= 0 || result.status === 'cancelled') return
      this.lastResult = true; this.callbacks.candidates(result)
      if (result.status === 'unavailable') this.callbacks.status('候选模型不可用，请检查后端文本模型配置')
    } catch (error) {
      if (this.matches(context) && !controller.signal.aborted && (error as Error).name !== 'TimeoutError'
        && (error as Error).name !== 'AbortError') this.callbacks.error(error as Error)
    } finally { this.controllers.delete(body.request_id) }
  }
  private async findContinuation(context: Context) {
    if (!this.matches(context)) return
    const body = this.body(context)
    const controller = this.controller(body)
    this.callbacks.status('正在生成续写…')
    try {
      const result = await continuationRequest(this.documentId, body, controller.signal, () => {
        if (this.matches(context)) this.callbacks.status('正在生成续写…（继续输入会停止）')
      })
      if (!this.matches(result) || controller.signal.aborted) return
      this.lastResult = true
      if (result.status === 'cancelled') return
      this.callbacks.ghost(result.text ? result : null)
      this.callbacks.status(result.text ? 'Tab 接受续写；Esc 关闭。接受后仍需医生核对。'
        : ({ busy: '续写服务繁忙，请继续编辑', timeout: '续写服务等待超时，请继续编辑',
          unavailable: '文本模型不可用或输出格式无效，请检查后端配置', empty: '模型生成续写完毕' }[result.status] ?? '没有续写建议'))
    } catch (error) {
      if (this.matches(context) && !controller.signal.aborted) this.callbacks.error(error as Error)
    } finally { this.controllers.delete(body.request_id) }
  }
}

