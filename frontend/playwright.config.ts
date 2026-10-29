// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { defineConfig } from '@playwright/test'
import { environment, python } from './tests/e2e/environment'

const baseURL = process.env.E2E_BASE_URL ?? 'http://127.0.0.1:5173'
const apiURL = `http://127.0.0.1:${process.env.E2E_API_PORT ?? '8000'}`
const chromium = {
  browserName: 'chromium' as const, permissions: ['microphone'],
  launchOptions: { args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] },
}

export default defineConfig({
  testDir: 'tests/e2e', timeout: 90000, workers: 1, fullyParallel: false,
  use: {
    baseURL, headless: true, trace: 'retain-on-failure',
  },
  projects: process.env.E2E_BROWSER_CHANNEL ? [
    { name: process.env.E2E_BROWSER_CHANNEL, use: { ...chromium, channel: process.env.E2E_BROWSER_CHANNEL } },
  ] : [
    { name: 'chromium', use: chromium },
    { name: 'firefox', use: { browserName: 'firefox', permissions: [], launchOptions: { firefoxUserPrefs: {
      'media.navigator.streams.fake': true, 'media.navigator.permission.disabled': true,
    } } } },
    { name: 'webkit', use: { browserName: 'webkit', permissions: [] } },
  ],
  webServer: process.env.E2E_EXTERNAL_SERVERS === '1' ? undefined : [
    { command: `"${python}" -m app.devserver`, cwd: '../backend',
      url: `${apiURL}/api/health/ready`, env: environment, timeout: 60000, reuseExistingServer: false },
    { command: `npm run ${process.env.E2E_PRODUCTION === '1' ? 'preview' : 'dev'} -- --port ${new URL(baseURL).port || '5173'} --strictPort`,
      url: baseURL, env: { API_PROXY_TARGET: apiURL }, timeout: 30000, reuseExistingServer: false },
    { command: 'node tests/e2e/model-server.mjs', env: environment,
      url: `http://127.0.0.1:${process.env.E2E_MODEL_PORT ?? '8039'}/health`, timeout: 10000, reuseExistingServer: false },
  ],
})
