import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { readFileSync } from 'node:fs'

// Preview uses the deployed CSP so browser tests also cover WASM compilation permissions.
const policy = readFileSync(new URL('./nginx.conf', import.meta.url), 'utf8')
  .match(/Content-Security-Policy "([^"]+)"/)![1]
const proxy = { '/api': process.env.API_PROXY_TARGET ?? 'http://127.0.0.1:8000' }

export default defineConfig({
  plugins: [vue()],
  optimizeDeps: { include: ['libopus-wasm'] },
  server: { proxy, allowedHosts: ['38.95.74.93', '38-95-74-93.sslip.io', 'mrc.38-95-74-93.sslip.io', 'mobile.38-95-74-93.sslip.io', 'medical-records-copilot.cailivaiyue.com'] },
  preview: {
    proxy,
    headers: { 'Content-Security-Policy': policy, 'X-Content-Type-Options': 'nosniff' },
    allowedHosts: ['38.95.74.93', '38-95-74-93.sslip.io', 'mrc.38-95-74-93.sslip.io', 'mobile.38-95-74-93.sslip.io', 'medical-records-copilot.cailivaiyue.com'],
  },
})
