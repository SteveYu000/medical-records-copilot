// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

// RFC 7845 / RFC 3533: Opus packets share one Ogg stream; upload blocks are transport units.
const crcTable = Array.from({ length: 256 }, (_, index) => {
  let crc = (index << 24) >>> 0
  for (let bit = 0; bit < 8; bit++) crc = ((crc << 1) ^ ((crc & 0x80000000) ? 0x04c11db7 : 0)) >>> 0
  return crc
})

export function oggCRC(bytes: Uint8Array): number {
  let crc = 0
  for (const byte of bytes) {
    crc = ((crc << 8) ^ crcTable[((crc >>> 24) ^ byte) & 255]) >>> 0
  }
  return crc
}

export function concatenate(parts: Uint8Array[]): Uint8Array<ArrayBuffer> {
  const output = new Uint8Array(parts.reduce((size, part) => size + part.length, 0))
  let offset = 0
  for (const part of parts) { output.set(part, offset); offset += part.length }
  return output
}

export class OggOpusMuxer {
  private serial = crypto.getRandomValues(new Uint32Array(1))[0]
  private sequence = 0
  private packets: Uint8Array[] = []
  private lacingCount = 0
  private granule = 0
  private preSkip = 0
  private initialized = false
  private ended = false

  constructor(private emit: (page: Uint8Array<ArrayBuffer>) => void) {}

  private page(packets: Uint8Array[], granule: number, flags: number) {
    const lacing: number[] = []
    for (const packet of packets) {
      let remaining = packet.length
      while (remaining >= 255) { lacing.push(255); remaining -= 255 }
      lacing.push(remaining)
    }
    if (lacing.length > 255) throw new Error('Ogg 页超出限制')
    const payload = concatenate(packets)
    const bytes = new Uint8Array(27 + lacing.length + payload.length)
    const view = new DataView(bytes.buffer)
    bytes.set(new TextEncoder().encode('OggS'))
    bytes[5] = flags
    view.setBigUint64(6, BigInt(granule), true)
    view.setUint32(14, this.serial, true)
    view.setUint32(18, this.sequence++, true)
    bytes[26] = lacing.length
    bytes.set(lacing, 27)
    bytes.set(payload, 27 + lacing.length)
    view.setUint32(22, oggCRC(bytes), true)
    this.emit(bytes)
  }

  initialize(description: AllowSharedBufferSource) {
    if (this.initialized) return
    const head = ArrayBuffer.isView(description)
      ? new Uint8Array(description.buffer, description.byteOffset, description.byteLength).slice()
      : new Uint8Array(description).slice()
    if (head.length < 19 || new TextDecoder().decode(head.slice(0, 8)) !== 'OpusHead' || head[9] !== 1) {
      throw new Error('单声道 Opus 音频头无效')
    }
    this.preSkip = new DataView(head.buffer, head.byteOffset).getUint16(10, true)
    this.page([head], 0, 2)
    const vendor = new TextEncoder().encode('medical-records-copilot')
    const tags = new Uint8Array(16 + vendor.length)
    tags.set(new TextEncoder().encode('OpusTags'))
    new DataView(tags.buffer).setUint32(8, vendor.length, true)
    tags.set(vendor, 12)
    this.page([tags], 0, 0)
    this.initialized = true
  }

  packet(packet: Uint8Array, durationMicros: number) {
    if (!this.initialized || this.ended) throw new Error('Opus 流状态错误')
    const segments = Math.floor(packet.length / 255) + 1
    if (segments > 255) throw new Error('Opus 帧超出限制')
    if (this.lacingCount + segments > 255) this.flush()
    this.packets.push(packet)
    this.lacingCount += segments
    const samples = Math.round(durationMicros * 48000 / 1000000)
    this.granule += samples
    // Keep the final packet pending, so EOS can carry the exact trimmed sample count.
    if (this.packets.length >= 250) {
      const tail = this.packets.pop()!
      this.page(this.packets, this.granule - samples, 0)
      this.packets = [tail]
      this.lacingCount = Math.floor(tail.length / 255) + 1
    }
  }

  private flush(finalGranule?: number) {
    if (!this.packets.length && finalGranule === undefined) return
    this.page(this.packets, finalGranule ?? this.granule, finalGranule === undefined ? 0 : 4)
    this.packets = []
    this.lacingCount = 0
  }

  finish(inputSamples: number) {
    if (!this.initialized || this.ended) throw new Error('没有可保存的音频')
    const end = inputSamples + this.preSkip
    if (end > this.granule) throw new Error('编码器未输出完整的音频结束帧')
    this.flush(end)
    this.ended = true
  }
}
