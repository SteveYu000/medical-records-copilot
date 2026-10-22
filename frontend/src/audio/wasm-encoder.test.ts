// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { afterAll, expect, test } from 'vitest'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, mkdirSync, writeFileSync, unlinkSync, rmdirSync } from 'node:fs'
import path from 'node:path'
import { concatenate } from './ogg'
import { SpeechOggEncoder } from './wasm-encoder'

const root = path.resolve('../work/wasm-tests')
mkdirSync(root, { recursive: true })
const folder = mkdtempSync(path.join(root, 'encoder-'))
const files: string[] = []
afterAll(() => { for (const file of files) unlinkSync(file); rmdirSync(folder) })

test.each([44100, 48000, 96000])('libopus at %i Hz retains exact duration and the final spoken samples', async sourceRate => {
  const count = Math.round(sourceRate * 5.013)
  const pcm = Float32Array.from({ length: count }, (_, n) => 0.3 * Math.sin(2 * Math.PI * 1000 * n / sourceRate))
  const chunks: Uint8Array[] = []
  const encoder = await SpeechOggEncoder.create(sourceRate, chunk => chunks.push(chunk))
  let result
  try {
    for (let offset = 0; offset < pcm.length;) {
      const size = [137, 882, 2048, 43][offset % 4]
      encoder.push(pcm.subarray(offset, offset + size)); offset += size
    }
    result = encoder.finish()
  } finally { encoder.close() }
  expect(result.duration_ms).toBe(5013)
  expect(chunks.length).toBeGreaterThan(1) // A page was emitted before recording ended.
  const file = path.join(folder, `tone-${sourceRate}.ogg`)
  files.push(file); writeFileSync(file, concatenate(chunks))
  const probe = JSON.parse(execFileSync(process.env.FFPROBE_BIN ?? 'ffprobe', [
    '-v', 'error', '-show_streams', '-show_packets', '-of', 'json', file,
  ], { encoding: 'utf8' }))
  expect(probe.streams[0]).toMatchObject({ codec_name: 'opus', channels: 1, sample_rate: '48000' })
  expect(new Set(probe.packets.map((packet: { size: string }) => Number(packet.size)))).toEqual(new Set([160]))
  const decoded = execFileSync(process.env.FFMPEG_BIN ?? 'ffmpeg', [
    '-nostdin', '-v', 'error', '-xerror', '-i', file, '-ar', '48000', '-ac', '1', '-f', 'f32le', 'pipe:1',
  ], { maxBuffer: 4 * 1024 * 1024 })
  expect(decoded.byteLength / 4).toBe(Math.round(count * 48000 / sourceRate))
  // Checking the last 20 ms catches missing codec-delay drain, beyond Ogg metadata checks.
  let energy = 0
  for (let n = decoded.length - 960 * 4; n < decoded.length; n += 4) energy += decoded.readFloatLE(n) ** 2
  expect(Math.sqrt(energy / 960)).toBeGreaterThan(0.15)
})

test('a recording shorter than one frame still decodes completely', async () => {
  const chunks: Uint8Array[] = []
  const encoder = await SpeechOggEncoder.create(44100, chunk => chunks.push(chunk))
  try { encoder.push(new Float32Array(221).fill(0.1)); encoder.finish() } finally { encoder.close() }
  const file = path.join(folder, 'short.ogg')
  files.push(file); writeFileSync(file, concatenate(chunks))
  const decoded = execFileSync(process.env.FFMPEG_BIN ?? 'ffmpeg', [
    '-nostdin', '-v', 'error', '-xerror', '-i', file, '-ar', '48000', '-ac', '1', '-f', 'f32le', 'pipe:1',
  ])
  expect(decoded.length / 4).toBe(Math.round(221 * 48000 / 44100))
})
