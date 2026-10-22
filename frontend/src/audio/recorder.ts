// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { OpusWorkerClient } from './worker-client'

export interface Capture {
  start(): void
  stop(): Promise<{ chunks: number; duration_ms: number }>
  close(): Promise<void>
  duration_ms(): number
}

export async function prepareCapture(
  onChunk: (data: Uint8Array<ArrayBuffer>) => void,
  onFailure: (message: string) => void,
  maxSeconds: number,
): Promise<Capture> {
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
    throw new Error('录音需要 HTTPS 或 localhost，请允许浏览器访问麦克风')
  }
  if (typeof WebAssembly !== 'object' || !('AudioWorkletNode' in window) || !('Worker' in window)) {
    throw new Error('浏览器缺少 WebAssembly、AudioWorklet 或 Worker 支持，请升级浏览器')
  }
  // Resume inside the user click, before waiting for WASM/network/permission.
  // Safari can use the native device rate; the Worker resamples it to 48 kHz.
  let context: AudioContext
  try { context = new AudioContext({ sampleRate: 48000 }) }
  catch { context = new AudioContext() }
  let stream: MediaStream | undefined
  let collector: AudioWorkletNode | undefined
  let encoder: OpusWorkerClient | undefined
  let accepting = false
  const close = async () => {
    accepting = false; collector?.disconnect()
    stream?.getTracks().forEach(track => track.stop())
    encoder?.close()
    if (context.state !== 'closed') await context.close()
  }
  try {
    await context.resume()
    stream = await navigator.mediaDevices.getUserMedia({ audio: {
      channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true,
    } })
    encoder = new OpusWorkerClient(context.sampleRate, onChunk, onFailure)
    await encoder.ready
    await context.audioWorklet.addModule(`${import.meta.env.BASE_URL}pcm-worklet.js`)
    collector = new AudioWorkletNode(context, 'pcm-collector', {
      channelCount: 1, channelCountMode: 'explicit', outputChannelCount: [1],
      processorOptions: { frameSize: Math.round(context.sampleRate / 50) },
    })
    context.createMediaStreamSource(stream).connect(collector)
    collector.connect(context.destination) // Silent output, without microphone monitoring.
    let inputSamples = 0
    let stopping: Promise<{ chunks: number; duration_ms: number }> | undefined
    let stopped: (() => void) | undefined
    let stopTimer: ReturnType<typeof setTimeout> | undefined
    const stop = () => {
      if (stopping) return stopping
      stopping = (async () => {
        try {
          await new Promise<void>((resolve, reject) => {
            stopped = resolve
            stopTimer = setTimeout(() => reject(new Error('麦克风采集未能完整结束，请放弃中断段后重试')), 3000)
            collector!.port.postMessage('stop')
          })
          accepting = false
          return await encoder!.finish()
        } finally { clearTimeout(stopTimer); await close() }
      })()
      return stopping
    }
    collector.port.onmessage = ({ data }) => {
      if (data.type === 'stopped') { clearTimeout(stopTimer); stopped?.(); return }
      if (!accepting || data.type !== 'pcm') return
      const limit = maxSeconds * context.sampleRate
      if (inputSamples >= limit) { onFailure('已达到录音时间上限，正在停止当前录音'); return }
      const samples = data.samples as Float32Array<ArrayBuffer>
      const valid = Math.min(data.validSamples, limit - inputSamples)
      try { encoder!.push(samples, valid); inputSamples += valid }
      catch (error) { onFailure((error as Error).message) }
      if (inputSamples >= limit) onFailure('已达到录音时间上限，正在停止当前录音')
    }
    stream.getAudioTracks().forEach(track => {
      track.onended = () => { if (accepting && !stopping) onFailure('麦克风已断开，正在结束当前录音') }
      track.onmute = () => { if (accepting && !stopping) onFailure('麦克风采集已中断，正在结束当前录音') }
    })
    context.onstatechange = () => {
      if (accepting && !stopping && context.state !== 'running') onFailure('录音采集已暂停，正在结束当前录音')
    }
    return { start: () => { accepting = true; collector!.port.postMessage('start') }, stop, close,
      duration_ms: () => Math.round(inputSamples * 1000 / context.sampleRate) }
  } catch (error) { await close(); throw error }
}
