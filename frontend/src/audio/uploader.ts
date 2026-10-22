// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { api, ApiError } from '../api'

interface PendingChunk { sequence: number; data: Uint8Array<ArrayBuffer>; checksum?: string }
export interface UploadProgress { savedBytes: number; savedChunks: number; pendingBytes: number; error: string }

export class ChunkUploader {
  private queue: PendingChunk[] = []
  private nextSequence = 0
  private working = false
  private timer: ReturnType<typeof setTimeout> | undefined
  private paused = false
  private disposed = false
  private failures = 0
  private listeners: (() => void)[] = []
  private progress: UploadProgress = { savedBytes: 0, savedChunks: 0, pendingBytes: 0, error: '' }

  constructor(private recordingId: string, private maxPendingBytes: number,
    private onProgress: (progress: UploadProgress) => void, private onLimit: (message: string) => void) {}

  enqueue(data: Uint8Array<ArrayBuffer>) {
    if (this.disposed) return
    this.queue.push({ sequence: this.nextSequence++, data })
    this.progress.pendingBytes += data.length
    this.emit()
    // Stop capture before the 2 MiB cap. Encoder flushing has at most one Ogg page of overhead.
    if (this.progress.pendingBytes >= this.maxPendingBytes - 65536) {
      this.onLimit('断网缓存已接近上限，正在停止录音；恢复连接后可继续上传')
    }
    void this.pump()
  }

  private emit() { this.onProgress({ ...this.progress }) }

  private async pump() {
    if (this.working || this.paused || this.disposed || this.timer) return
    this.working = true
    try {
      while (this.queue.length && !this.paused && !this.disposed) {
        const chunk = this.queue[0]
        try {
          if (!chunk.checksum) {
            const hash = await crypto.subtle.digest('SHA-256', chunk.data)
            chunk.checksum = [...new Uint8Array(hash)].map(byte => byte.toString(16).padStart(2, '0')).join('')
          }
          await api(`/recordings/${this.recordingId}/chunks/${chunk.sequence}`, {
            method: 'PUT', body: chunk.data,
            headers: { 'Content-Type': 'application/octet-stream', 'X-Content-SHA256': chunk.checksum },
          })
          this.queue.shift()
          this.progress.savedChunks++
          this.progress.savedBytes += chunk.data.length
          this.progress.pendingBytes -= chunk.data.length
          this.progress.error = ''; this.failures = 0; this.emit()
        } catch (error) {
          const exception = error as Error
          this.progress.error = exception.message
          this.failures++
          this.emit()
          if (error instanceof ApiError && [401, 403, 404, 409, 413, 422].includes(error.status)) {
            this.paused = true
            this.onLimit(`上传暂停：${exception.message}。请保留当前页面，并处理后重试上传`)
          } else {
            const delay = Math.min(30000, 1000 * 2 ** Math.min(5, this.failures)) + Math.random() * 1000
            this.timer = setTimeout(() => { this.timer = undefined; void this.pump() }, delay)
          }
          break
        }
      }
    } finally {
      this.working = false
      if (!this.queue.length) this.listeners.splice(0).forEach(resolve => resolve())
    }
  }

  retry() {
    this.paused = false
    clearTimeout(this.timer); this.timer = undefined
    void this.pump()
  }

  async drained() {
    if (!this.queue.length) return
    await new Promise<void>(resolve => this.listeners.push(resolve))
  }

  dispose() { this.disposed = true; clearTimeout(this.timer) }
}
