// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { createReadStream, readFileSync, statSync } from 'node:fs'
import path from 'node:path'
import type { IncomingMessage, ServerResponse } from 'node:http'

// Preview uses the deployed CSP so browser tests also cover WASM compilation permissions.
const policy = readFileSync(new URL('./nginx.conf', import.meta.url), 'utf8')
  .match(/Content-Security-Policy "([^"]+)"/)![1]
const proxy = { '/api': process.env.API_PROXY_TARGET ?? 'http://127.0.0.1:8000' }

// Serve the archive as a downloadable file, not an HTTP content-encoded body.
// Automatic decoding of a .gz response would otherwise change its SHA-256.
function sourceDownload(file: string) {
  return (request: IncomingMessage, response: ServerResponse, next: () => void) => {
    if (request.url?.split('?')[0] !== '/source.tar.gz' || !['GET', 'HEAD'].includes(request.method ?? '')) return next()
    try {
      const size = statSync(file).size
      response.writeHead(200, {
        'Content-Type': 'application/gzip', 'Content-Length': size,
        'Content-Disposition': 'attachment; filename="source.tar.gz"',
        'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
      })
      if (request.method === 'HEAD') response.end()
      else createReadStream(file).on('error', error => response.destroy(error)).pipe(response)
    } catch {
      response.writeHead(503, { 'Content-Type': 'text/plain; charset=utf-8' })
      response.end('源码包暂不可用')
    }
  }
}

export default defineConfig({
  plugins: [vue(), {
    name: 'corresponding-source-download',
    configureServer(server) {
      server.middlewares.use(sourceDownload(path.join(server.config.publicDir || 'public', 'source.tar.gz')))
    },
    configurePreviewServer(server) {
      server.middlewares.use(sourceDownload(path.resolve(server.config.root, server.config.build.outDir, 'source.tar.gz')))
    },
  }],
  optimizeDeps: { include: ['libopus-wasm'] },
  server: { proxy, allowedHosts: ['38.95.74.93', '38-95-74-93.sslip.io', 'mrc.38-95-74-93.sslip.io', 'mobile.38-95-74-93.sslip.io', 'medical-records-copilot.cailivaiyue.com'] },
  preview: {
    proxy,
    headers: { 'Content-Security-Policy': policy, 'X-Content-Type-Options': 'nosniff' },
    allowedHosts: ['38.95.74.93', '38-95-74-93.sslip.io', 'mrc.38-95-74-93.sslip.io', 'mobile.38-95-74-93.sslip.io', 'medical-records-copilot.cailivaiyue.com'],
  },
})
