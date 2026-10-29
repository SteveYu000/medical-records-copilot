// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { Application, Signal, createEncoder, loadLibopus, type OpusEncoderHandle } from 'libopus-wasm'
import { concatenate, OggOpusMuxer } from './ogg'
import { PCMResampler } from './resampler'

export const opusSettings = {
  sampleRate: 48000 as const, channels: 1 as const, application: Application.Voip,
  bitrate: 64000, signal: Signal.Voice, vbr: false, complexity: 8, dtx: false, frameSize: 960,
}

export class SpeechOggEncoder {
  private readonly resampler: PCMResampler
  private readonly muxer: OggOpusMuxer
  private frame = new Float32Array(960)
  private filled = 0
  private encodedSamples = 0
  private parts: Uint8Array[] = []
  private partBytes = 0
  private chunks = 0
  private ended = false
  readonly preSkip: number

  private constructor(private codec: OpusEncoderHandle, readonly sourceRate: number,
    private emit: (data: Uint8Array<ArrayBuffer>) => void, readonly version: string) {
    this.resampler = new PCMResampler(sourceRate)
    this.preSkip = codec.getLookahead()
    const head = new Uint8Array(19)
    head.set(new TextEncoder().encode('OpusHead')); head[8] = 1; head[9] = 1
    const view = new DataView(head.buffer)
    view.setUint16(10, this.preSkip, true); view.setUint32(12, sourceRate, true)
    this.muxer = new OggOpusMuxer(page => {
      this.parts.push(page); this.partBytes += page.length
      if (this.partBytes >= 32768) this.flushTransport()
    })
    this.muxer.initialize(head)
  }

  static async create(sourceRate: number, emit: (data: Uint8Array<ArrayBuffer>) => void) {
    const { version } = await loadLibopus()
    const codec = await createEncoder(opusSettings)
    try {
      if (codec.getBitrate() !== 64000 || codec.application !== Application.Voip) throw new Error('Opus 语音编码参数校验失败')
      return new SpeechOggEncoder(codec, sourceRate, emit, version)
    } catch (error) { codec.free(); throw error }
  }

  push(samples: Float32Array) {
    if (this.ended) throw new Error('录音编码已经结束')
    this.append(this.resampler.push(samples))
  }

  private append(samples: Float32Array) {
    let offset = 0
    while (offset < samples.length) {
      const count = Math.min(960 - this.filled, samples.length - offset)
      this.frame.set(samples.subarray(offset, offset + count), this.filled)
      this.filled += count; offset += count
      if (this.filled === 960) this.encodeFrame()
    }
  }

  private encodeFrame() {
    this.muxer.packet(this.codec.encodeFloat(this.frame), 20000)
    this.encodedSamples += 960; this.filled = 0; this.frame.fill(0)
  }

  finish() {
    if (this.ended || !this.resampler.inputSamples) throw new Error('没有可保存的录音，请重新开始录音')
    this.append(this.resampler.finish())
    const required = this.resampler.outputSamples + this.preSkip
    // Encode the codec delay as well as a partial last frame, then trim only EOS.
    while (this.encodedSamples < required) this.encodeFrame()
    this.muxer.finish(this.resampler.outputSamples)
    this.flushTransport(); this.ended = true
    return { chunks: this.chunks, duration_ms: Math.max(1, Math.round(this.resampler.inputSamples * 1000 / this.sourceRate)) }
  }

  private flushTransport() {
    if (!this.partBytes) return
    const chunk = concatenate(this.parts)
    this.parts = []; this.partBytes = 0; this.chunks++
    this.emit(chunk)
  }

  close() { this.codec.free(); this.ended = true; this.parts = [] }
}
