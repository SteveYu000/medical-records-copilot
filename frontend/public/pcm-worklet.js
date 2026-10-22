// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

class PCMCollector extends AudioWorkletProcessor {
  constructor(options) {
    super()
    this.frameSize = options.processorOptions?.frameSize ?? 960
    this.frame = new Float32Array(this.frameSize)
    this.offset = 0
    this.running = false
    this.port.onmessage = ({ data }) => {
      if (data === 'start') this.running = true
      if (data === 'stop') {
        this.running = false
        if (this.offset) {
          this.port.postMessage({ type: 'pcm', samples: this.frame, validSamples: this.offset }, [this.frame.buffer])
          this.frame = new Float32Array(this.frameSize)
          this.offset = 0
        }
        this.port.postMessage({ type: 'stopped' })
      }
    }
  }
  process(inputs) {
    const channel = inputs[0]?.[0]
    if (this.running && channel) {
      for (const sample of channel) {
        this.frame[this.offset++] = sample
        if (this.offset === this.frameSize) {
          this.port.postMessage({ type: 'pcm', samples: this.frame, validSamples: this.frameSize }, [this.frame.buffer])
          this.frame = new Float32Array(this.frameSize)
          this.offset = 0
        }
      }
    }
    return true
  }
}
registerProcessor('pcm-collector', PCMCollector)
