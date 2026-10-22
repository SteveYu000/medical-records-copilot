// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api'
import { ChunkUploader } from './uploader'

const mockApi = vi.hoisted(() => vi.fn())
vi.mock('../api', async importOriginal => ({ ...await importOriginal<typeof import('../api')>(), api: mockApi }))

afterEach(() => { vi.useRealTimers(); mockApi.mockReset() })

describe('bounded uploader recovery', () => {
  it('retries the same chunk and digest after a lost response without double-counting saved bytes', async () => {
    vi.useFakeTimers()
    mockApi.mockRejectedValueOnce(new TypeError('offline')).mockResolvedValue({ duplicate: true })
    const snapshots: { savedBytes: number; pendingBytes: number }[] = []
    const uploader = new ChunkUploader('recording-1', 2 * 1024 * 1024, value => snapshots.push(value), vi.fn())
    uploader.enqueue(new Uint8Array([1, 2, 3]))
    await vi.waitFor(() => expect(mockApi).toHaveBeenCalledTimes(1))
    await vi.advanceTimersByTimeAsync(5000)
    await vi.waitFor(() => expect(mockApi).toHaveBeenCalledTimes(2))
    await uploader.drained()
    expect(mockApi.mock.calls[1][0]).toBe(mockApi.mock.calls[0][0])
    expect(mockApi.mock.calls[1][1].headers['X-Content-SHA256']).toBe(mockApi.mock.calls[0][1].headers['X-Content-SHA256'])
    expect(snapshots.at(-1)).toMatchObject({ savedBytes: 3, pendingBytes: 0 })
    uploader.dispose()
  })

  it('preserves unacknowledged data through session expiry and manual retry', async () => {
    mockApi.mockRejectedValueOnce(new ApiError(401, 'expired')).mockResolvedValue({})
    const failure = vi.fn()
    const uploader = new ChunkUploader('recording-2', 2 * 1024 * 1024, vi.fn(), failure)
    uploader.enqueue(new Uint8Array([4, 5]))
    await vi.waitFor(() => expect(failure).toHaveBeenCalled())
    uploader.retry()
    await uploader.drained()
    expect(mockApi).toHaveBeenCalledTimes(2)
    uploader.dispose()
  })
})
