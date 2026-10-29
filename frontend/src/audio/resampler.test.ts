// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from 'vitest'
import { PCMResampler } from './resampler'

test.each([8000, 44100, 48000, 96000, 192000])('streaming %i Hz capture keeps tone timing across irregular blocks', sourceRate => {
  const count = Math.round(sourceRate * 1.137)
  const input = Float32Array.from({ length: count }, (_, n) => 0.5 * Math.sin(2 * Math.PI * 1000 * n / sourceRate))
  const converter = new PCMResampler(sourceRate)
  const output: number[] = []
  for (let offset = 0; offset < count; offset += 731) output.push(...converter.push(input.subarray(offset, offset + 731)))
  output.push(...converter.finish())
  expect(output.length).toBe(Math.round(count * 48000 / sourceRate))
  let error = 0
  for (let n = 400; n < output.length - 400; n++) error += (output[n] - 0.5 * Math.sin(2 * Math.PI * 1000 * n / 48000)) ** 2
  expect(Math.sqrt(error / (output.length - 800))).toBeLessThan(0.004)
})

test('downsampling rejects frequencies above the output Nyquist limit', () => {
  const converter = new PCMResampler(96000)
  const input = Float32Array.from({ length: 96000 }, (_, n) => Math.sin(2 * Math.PI * 30000 * n / 96000))
  const output = [...converter.push(input), ...converter.finish()]
  const middle = output.slice(400, -400)
  expect(Math.sqrt(middle.reduce((sum, sample) => sum + sample ** 2, 0) / middle.length)).toBeLessThan(0.01)
})
