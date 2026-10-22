// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from '@playwright/test'
import { execFile } from 'node:child_process'
import path from 'node:path'
import { promisify } from 'node:util'
import { readdirSync } from 'node:fs'
import { environment, projectRoot, python } from './environment'

test('WASM Opus capture, upload, playback, and review confirmation', async ({ page, context, browserName, browser }, testInfo) => {
  await context.addInitScript(({ virtualMicrophone }) => {
    // All engines must record without native WebCodecs, including browsers that expose it.
    Object.defineProperty(window, 'AudioEncoder', { value: undefined })
    if (virtualMicrophone && typeof window.AudioContext === 'function' && typeof navigator.mediaDevices?.getUserMedia === 'function') {
      // Playwright WebKit cannot grant microphone permissions on Windows. Keep the actual
      // AudioWorklet/Worker/WASM pipeline, substituting only a test-owned PCM source.
      const NativeContext = window.AudioContext
      window.AudioContext = class extends NativeContext {
        constructor(options?: AudioContextOptions) { super({ ...options, sampleRate: 44100 }) }
      }
      navigator.mediaDevices.getUserMedia = async () => {
        const source = new NativeContext({ sampleRate: 44100 })
        const oscillator = source.createOscillator()
        const gain = source.createGain(); gain.gain.value = 0.1
        const destination = source.createMediaStreamDestination()
        oscillator.frequency.value = 440; oscillator.connect(gain); gain.connect(destination)
        oscillator.start(); await source.resume()
        return destination.stream
      }
    }
  }, { virtualMicrophone: browserName === 'webkit' })
  const browserErrors: string[] = []
  page.on('pageerror', error => browserErrors.push(error.message))
  await page.goto('/')
  const nativeCapture = await page.evaluate(() => typeof navigator.mediaDevices?.getUserMedia === 'function' && 'AudioWorkletNode' in window)
  await testInfo.attach('browser-capabilities', { contentType: 'application/json', body: JSON.stringify({
    version: browser.version(), engine: browserName, nativeCapture,
    platform: process.platform, virtualMicrophone: browserName === 'webkit',
  }) })
  await page.getByLabel('账号', { exact: true }).fill('doctor')
  await page.getByLabel('密码', { exact: true }).fill('demo-change-me')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await page.getByRole('button', { name: '选择 测试患者1', exact: true }).click()
  await page.getByRole('button', { name: '新建病历', exact: true }).click()
  await expect(page.locator('#round-input')).toBeEnabled()
  await page.locator('.recording-details > summary').click()
  if (nativeCapture) {
    await page.getByRole('button', { name: '开始录音', exact: true }).click()
    await expect(page.getByRole('button', { name: '停止录音', exact: true })).toBeEnabled({ timeout: 25000 })
    await expect(page.getByRole('button', { name: '选择 测试患者2', exact: true })).toBeDisabled()
    await expect(page.getByText(/服务器已保存.*1 块/)).toBeVisible({ timeout: 15000 })
    await context.setOffline(true)
    await page.waitForTimeout(2200)
    await page.getByRole('button', { name: '停止录音', exact: true }).click()
    await expect(page.getByRole('button', { name: '开始录音', exact: true })).toBeDisabled()
    await context.setOffline(false)
    await expect(page.getByRole('status', { name: '操作提示' })).toContainText('音频已完整提交', { timeout: 45000 })
  } else {
    expect(browserName).toBe('webkit')
    // Windows WebKit has no Web Audio/getUserMedia. Exercise the real module Worker
    // using a test PCM fixture, without asserting a microphone test was performed.
    const workerURL = process.env.E2E_PRODUCTION === '1'
      ? `/assets/${readdirSync(path.join(projectRoot, 'frontend/dist/assets')).find(name => name.startsWith('opus-worker-'))}`
      : '/src/audio/opus-worker.ts?worker_file&type=module'
    const encoded = await page.evaluate(async workerURL => {
      const blocks: Uint8Array[] = []
      return await new Promise<{ blocks: number[][]; duration_ms: number }>((resolve, reject) => {
        const worker = new Worker(workerURL, { type: 'module' })
        worker.onerror = () => { worker.terminate(); reject(new Error('WASM Worker failed')) }
        worker.onmessage = ({ data }) => {
          if (data.type === 'ready') {
            const rate = 44100, total = Math.round(rate * 5.213)
            for (let offset = 0; offset < total; offset += 882) {
              const samples = Float32Array.from({ length: Math.min(882, total - offset) },
                (_, n) => 0.2 * Math.sin(2 * Math.PI * 440 * (n + offset) / rate))
              worker.postMessage({ type: 'pcm', samples: samples.buffer, validSamples: samples.length }, [samples.buffer])
            }
            worker.postMessage({ type: 'finish' })
          } else if (data.type === 'chunk') blocks.push(data.bytes)
          else if (data.type === 'finished') {
            worker.terminate(); resolve({ blocks: blocks.map(block => Array.from(block)), duration_ms: data.duration_ms })
          } else if (data.type === 'error') { worker.terminate(); reject(new Error(data.message)) }
        }
        worker.postMessage({ type: 'initialize', sampleRate: 44100 })
      })
    }, workerURL)
    const encounters = (await (await page.request.get('/api/encounters')).json()).items
    const rounds = await (await page.request.get(`/api/encounters/${encounters.find((item: { name: string }) => item.name === '测试患者1').id}/rounds`)).json()
    const recording = await (await page.request.post('/api/recordings', { data: {
      round_id: rounds[0].id, client_key: crypto.randomUUID(),
    } })).json()
    for (let i = 0; i < encoded.blocks.length; i++) {
      const block = Buffer.from(encoded.blocks[i])
      const { createHash } = await import('node:crypto')
      const upload = await page.request.put(`/api/recordings/${recording.id}/chunks/${i}`, {
        data: block, headers: { 'X-Content-SHA256': createHash('sha256').update(block).digest('hex') },
      })
      expect(upload.ok()).toBeTruthy()
    }
    expect((await page.request.post(`/api/recordings/${recording.id}/stop`, {
      data: { expected_chunks: encoded.blocks.length, duration_ms: encoded.duration_ms },
    })).ok()).toBeTruthy()
    expect((await page.request.post(`/api/recordings/${recording.id}/complete`)).ok()).toBeTruthy()
    await page.getByRole('button', { name: '选择 测试患者1', exact: true }).click()
  }
  const recordingId = await page.evaluate(() => document.querySelector('audio')?.getAttribute('src'))
  expect(recordingId).toBeUndefined() // ASR worker has not yet validated the submitted recording.
  const encounterResponse = await page.request.get('/api/encounters')
  const encounter = (await encounterResponse.json()).items.find((item: { name: string }) => item.name === '测试患者1')
  const rounds = await (await page.request.get(`/api/encounters/${encounter.id}/rounds`)).json()
  const recordings = await (await page.request.get(`/api/rounds/${rounds[0].id}/recordings`)).json()
  const recording = recordings.at(-1)
  expect(recording).toMatchObject({ codec: 'opus', bitrate: 64000, application: 'voip', channels: 1, upload_state: 'complete' })
  expect(recording.duration_ms).toBeGreaterThan(5000)
  await promisify(execFile)(python, ['-m', 'app.cli', 'worker', '--once'], {
    cwd: path.join(projectRoot, 'backend'), env: environment,
  })
  const taskList = await (await page.request.get(`/api/recordings/${recording.id}/jobs`)).json()
  expect(taskList[0].status).toBe('completed')
  if (nativeCapture) {
    const audioUrl = `**/api/recordings/${recording.id}/audio*`
    await page.route(audioUrl, route => route.abort('failed'))
    await page.getByRole('button', { name: '刷新状态', exact: true }).click()
    await expect(page.locator('audio')).toBeVisible()
    await expect(page.getByRole('status', { name: '回放状态' })).toContainText('回放加载失败')
    await expect(page.getByRole('alert')).toContainText('无法连接回放接口')
    await expect(page.getByRole('button', { name: /^0\.0 秒/ })).toBeDisabled()
    await page.unroute(audioUrl)
    await page.getByRole('button', { name: '重试回放', exact: true }).click()
    await expect(page.getByRole('status', { name: '回放状态' })).toContainText('回放已就绪')
    // Exercise the compatibility container even on engines that normally play Ogg.
    await page.locator('audio').evaluate((element: HTMLAudioElement) => {
      element.pause(); element.src = `${element.src.split('?')[0]}?container=webm&compat-test=1`; element.load()
    })
    await expect.poll(() => page.locator('audio').evaluate((element: HTMLAudioElement) => element.readyState)).toBeGreaterThanOrEqual(2)
    await page.getByRole('button', { name: /^0\.0 秒/ }).click()
    await expect.poll(() => page.locator('audio').evaluate((element: HTMLAudioElement) => element.currentTime)).toBeGreaterThan(0.2)
    await expect(page.getByText('当前为演示文本', { exact: false })).toBeVisible()
    await expect.poll(() => page.locator('audio').evaluate((element: HTMLAudioElement) => element.duration)).toBeGreaterThan(5)
    await page.getByRole('button', { name: /^0\.0 秒/ }).click()
    await expect.poll(() => page.locator('audio').evaluate((element: HTMLAudioElement) => element.currentTime)).toBeGreaterThan(0.2)
    await page.route(audioUrl, route => route.fulfill({ status: 401, contentType: 'application/json', body: '{}' }))
    await page.getByRole('button', { name: '重试回放', exact: true }).click()
    await expect(page.getByRole('alert')).toContainText('登录已失效')
    await page.unroute(audioUrl)
    await page.getByRole('button', { name: '重试回放', exact: true }).click()
    await expect(page.getByRole('status', { name: '回放状态' })).toContainText('回放已就绪')
  } else {
    // Windows WebKit also lacks reliable native media playback. Check the real
    // authorized WebM response; native playback assertions run on the other engines.
    const compatibility = await page.request.get(`/api/recordings/${recording.id}/audio?container=webm`, {
      headers: { Range: 'bytes=0-99' },
    })
    expect(compatibility.status()).toBe(206)
    expect(compatibility.headers()['content-type']).toBe('audio/webm')
    expect((await compatibility.body()).subarray(0, 4)).toEqual(Buffer.from([0x1a, 0x45, 0xdf, 0xa3]))
    await page.getByRole('button', { name: '刷新状态', exact: true }).click()
    await expect(page.locator('audio')).toHaveAttribute('src', new RegExp(`/recordings/${recording.id}/audio\\?container=webm`))
  }
  await page.getByLabel(/人工修订/).fill('左侧疼痛，药物剂量 5mg，请人工核对。')
  await page.getByRole('button', { name: '保存修订', exact: true }).click()
  await expect(page.getByRole('status', { name: '操作提示' })).toContainText('修订已保存')
  await expect(page.getByRole('button', { name: '确认当前版本', exact: true })).toBeDisabled()
  const checkboxes = page.getByRole('checkbox')
  await expect(checkboxes.first()).toBeVisible()
  for (let i = 0; i < await checkboxes.count(); i++) await checkboxes.nth(i).check()
  await page.getByRole('button', { name: '确认当前版本', exact: true }).click()
  await expect(page.getByText('此修订版本已确认', { exact: true })).toBeVisible()
  const versions = await (await page.request.get(`/api/recordings/${recording.id}/transcripts`)).json()
  expect(versions[0].text).toContain('演示输出')
  expect(browserErrors).toEqual([])
  await page.screenshot({ path: path.join(projectRoot, `work/test-ui-${testInfo.project.name}.png`), fullPage: true })
})
