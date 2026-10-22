// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { test, expect } from '@playwright/test'

test('mobile host root opens the mobile UI', async ({ page }) => {
  test.skip(!process.env.E2E_MOBILE_HOST, '仅部署验证时运行：E2E_MOBILE_HOST=1')
  await page.goto('/')
  await expect(page.locator('.mn-shell')).toBeVisible()
  await expect(page.locator('.workstation-frame')).toHaveCount(0)
})

test('web host root opens the workstation', async ({ page }) => {
  const url = process.env.E2E_WEB_URL
  test.skip(!url, '仅部署验证时运行：E2E_WEB_URL=<web root>')
  await page.goto(url!)
  await expect(page.locator('.workstation-frame')).toBeVisible()
})
