// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { SpeechOggEncoder } from './wasm-encoder'

let encoder: SpeechOggEncoder | undefined
let failed = false
type EncoderRequest =
  | { type: 'initialize'; sampleRate: number }
  | { type: 'pcm'; samples: ArrayBuffer; validSamples: number }
  | { type: 'finish' }
const workerScope = self as unknown as {
  onmessage: ((event: MessageEvent<EncoderRequest>) => void) | null
  postMessage(message: unknown, transfer?: Transferable[]): void
}
workerScope.onmessage = async ({ data }) => {
  if (failed) return
  try {
    if (data.type === 'initialize') {
      if (encoder) throw new Error('编码器重复初始化')
      encoder = await SpeechOggEncoder.create(data.sampleRate, bytes => workerScope.postMessage({ type: 'chunk', bytes }, [bytes.buffer as ArrayBuffer]))
      workerScope.postMessage({ type: 'ready', version: encoder.version })
    } else if (data.type === 'pcm') {
      if (!encoder) throw new Error('编码器尚未就绪')
      encoder.push(new Float32Array(data.samples).subarray(0, data.validSamples))
      workerScope.postMessage({ type: 'accepted', samples: data.validSamples })
    } else if (data.type === 'finish') {
      if (!encoder) throw new Error('编码器尚未就绪')
      const result = encoder.finish()
      encoder.close(); encoder = undefined
      workerScope.postMessage({ type: 'finished', ...result })
    }
  } catch (error) {
    failed = true; encoder?.close(); encoder = undefined
    workerScope.postMessage({ type: 'error', message: (error as Error).message })
  }
}
