// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

export class OpusWorkerClient {
  private worker: Worker
  private failure: Error | undefined
  private queued = 0
  private readyResolve!: () => void
  private readyReject!: (error: Error) => void
  private finishResolve: ((value: { chunks: number; duration_ms: number }) => void) | undefined
  private finishReject: ((error: Error) => void) | undefined
  private timer: ReturnType<typeof setTimeout> | undefined
  readonly ready: Promise<void>

  constructor(private sourceRate: number, onChunk: (data: Uint8Array<ArrayBuffer>) => void,
    private onFailure: (message: string) => void) {
    this.worker = new Worker(new URL('./opus-worker.ts', import.meta.url), { type: 'module' })
    this.ready = new Promise((resolve, reject) => { this.readyResolve = resolve; this.readyReject = reject })
    this.worker.onmessage = ({ data }) => {
      if (data.type === 'ready') { clearTimeout(this.timer); this.readyResolve() }
      else if (data.type === 'chunk') {
        try { onChunk(data.bytes) } catch (error) { this.fail(error as Error) }
      } else if (data.type === 'accepted') this.queued -= data.samples
      else if (data.type === 'finished') { clearTimeout(this.timer); this.finishResolve?.(data) }
      else if (data.type === 'error') this.fail(new Error(data.message))
    }
    this.worker.onerror = event => { event.preventDefault(); this.fail(new Error('Opus 编码器加载失败，请检查本地资源或浏览器的 WebAssembly 支持')) }
    this.timer = setTimeout(() => this.fail(new Error('Opus 编码器加载超时，请检查连接后重试')), 15000)
    this.worker.postMessage({ type: 'initialize', sampleRate: sourceRate })
  }

  private fail(error: Error) {
    if (this.failure) return
    this.failure = error; clearTimeout(this.timer)
    this.readyReject(error); this.finishReject?.(error); this.onFailure(error.message)
  }

  push(samples: Float32Array<ArrayBuffer>, validSamples: number) {
    if (this.failure) throw this.failure
    this.queued += validSamples
    this.worker.postMessage({ type: 'pcm', samples: samples.buffer, validSamples }, [samples.buffer])
    if (this.queued > this.sourceRate * 2) this.onFailure('设备编码速度不足，正在停止以保存已录音频')
  }

  finish(): Promise<{ chunks: number; duration_ms: number }> {
    if (this.failure) return Promise.reject(this.failure)
    return new Promise((resolve, reject) => {
      this.finishResolve = resolve; this.finishReject = reject
      this.timer = setTimeout(() => this.fail(new Error('录音编码未能完整结束，请放弃中断段后重试')), 15000)
      this.worker.postMessage({ type: 'finish' })
    })
  }

  close() { clearTimeout(this.timer); this.worker.terminate() }
}
