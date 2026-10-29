// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

// Streaming windowed-sinc resampling with bounded history. Future taps are
// drained at stop, keeping samples aligned with t=0 without adding audio delay.
export class PCMResampler {
  readonly targetRate = 48000
  inputSamples = 0
  outputSamples = 0
  private buffer = new Float32Array(0)
  private base = 0
  private ended = false
  private readonly half = 16
  private readonly phases = 512
  private readonly kernels: Float32Array[] = []

  constructor(readonly sourceRate: number) {
    if (!Number.isInteger(sourceRate) || sourceRate < 8000 || sourceRate > 192000) throw new Error('设备采样率不在支持范围内（8–192 kHz）')
    if (sourceRate === this.targetRate) return
    const cutoff = Math.min(1, this.targetRate / sourceRate) * 0.94
    for (let phase = 0; phase < this.phases; phase++) {
      const weights = new Float32Array(this.half * 2)
      let sum = 0
      for (let tap = 0; tap < weights.length; tap++) {
        const distance = phase / this.phases - (tap - this.half + 1)
        const x = Math.PI * distance * cutoff
        const sinc = Math.abs(x) < 1e-9 ? 1 : Math.sin(x) / x
        const window = Math.abs(distance) < this.half ? (1 + Math.cos(Math.PI * distance / this.half)) / 2 : 0
        weights[tap] = cutoff * sinc * window; sum += weights[tap]
      }
      for (let tap = 0; tap < weights.length; tap++) weights[tap] /= sum
      this.kernels.push(weights)
    }
  }

  push(samples: Float32Array): Float32Array {
    if (this.ended) throw new Error('重采样已经结束')
    this.inputSamples += samples.length
    if (this.sourceRate === this.targetRate) { this.outputSamples += samples.length; return samples }
    const joined = new Float32Array(this.buffer.length + samples.length)
    joined.set(this.buffer); joined.set(samples, this.buffer.length)
    this.buffer = joined
    return this.drain(false)
  }

  finish(): Float32Array {
    if (this.ended) throw new Error('重采样已经结束')
    this.ended = true
    return this.sourceRate === this.targetRate ? new Float32Array(0) : this.drain(true)
  }

  private drain(final: boolean) {
    const ratio = this.sourceRate / this.targetRate
    const count = Math.round(this.inputSamples / ratio)
    const output = new Float32Array(Math.max(0, count - this.outputSamples))
    let written = 0
    while (this.outputSamples < count) {
      const position = this.outputSamples * ratio
      const center = Math.floor(position)
      if (!final && center + this.half >= this.inputSamples) break
      const weights = this.kernels[Math.min(this.phases - 1, Math.floor((position - center) * this.phases))]
      let value = 0
      for (let tap = 0; tap < weights.length; tap++) {
        const index = center - this.half + 1 + tap
        if (index >= 0 && index < this.inputSamples) value += this.buffer[index - this.base] * weights[tap]
      }
      output[written++] = value; this.outputSamples++
    }
    const retainFrom = Math.max(this.base, Math.floor(this.outputSamples * ratio) - this.half)
    const drop = Math.min(this.buffer.length, retainFrom - this.base)
    this.buffer = this.buffer.slice(drop); this.base += drop
    return output.subarray(0, written)
  }
}
