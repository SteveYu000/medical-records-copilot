// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { createHash } from 'node:crypto'
import { test, expect } from '@playwright/test'

for (const entry of [
  { path: '/', name: 'desktop', width: 1280, height: 800 },
  { path: '/mobile', name: 'mobile', width: 390, height: 844 },
]) {
  test(`${entry.name} offers licenses and corresponding source before login`, async ({ page }) => {
    await page.setViewportSize({ width: entry.width, height: entry.height })
    await page.goto(entry.path)
    const links = page.locator('.license-links:visible').first()
    await expect(links).toBeVisible()
    await expect(links).toContainText('SteveYu000、happiness-hash')
    await expect(links.getByRole('link', { name: 'AGPL-3.0 许可证' })).toHaveAttribute('href', '/LICENSE.txt')
    await expect(links.getByRole('link', { name: '第三方声明' })).toHaveAttribute('href', '/THIRD_PARTY_NOTICES.txt')
    const download = page.waitForEvent('download')
    await links.getByRole('link', { name: '下载本版本对应源码' }).click()
    expect((await download).suggestedFilename()).toBe('source.tar.gz')
  })
}

test('public legal files and source manifest match the downloadable archive', async ({ request }) => {
  const license = await request.get('/LICENSE.txt')
  expect(license.ok()).toBe(true)
  expect(await license.text()).toContain('GNU AFFERO GENERAL PUBLIC LICENSE')
  const notices = await request.get('/THIRD_PARTY_NOTICES.txt')
  expect(notices.ok()).toBe(true)
  const noticeText = await notices.text()
  for (const name of ['libopus', 'Feather', 'Emscripten', 'musl']) expect(noticeText).toContain(name)
  const response = await request.get('/source-manifest.json')
  expect(response.ok()).toBe(true)
  const manifest = await response.json() as { archive_sha256: string; files: { path: string }[] }
  const paths = manifest.files.map(item => item.path)
  for (const path of ['LICENSE', 'COPYRIGHT', 'backend/app/main.py', 'frontend/package.json', '.dockerignore']) {
    expect(paths).toContain(path)
  }
  expect(paths.some(path => /(^|\/)\.env$|(^|\/)work\/|\/output\/data\.jsonl$/.test(path))).toBe(false)
  const archive = await request.get('/source.tar.gz')
  expect(archive.ok()).toBe(true)
  expect(createHash('sha256').update(await archive.body()).digest('hex')).toBe(manifest.archive_sha256)
})
