// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { test, expect } from '@playwright/test'

test('mobile pages fit the viewport width', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 })
  await page.goto('/mobile')
  await page.waitForSelector('.mn-login, .mn-page', { timeout: 20000 })
  if (await page.locator('.mn-login').count()) {
    await page.getByLabel('账号').fill('doctor')
    await page.getByLabel('密码').fill('demo-change-me')
    await page.getByRole('button', { name: '登录' }).click()
  }
  await expect(page.getByRole('heading', { name: '我的患者' })).toBeVisible({ timeout: 20000 })
  await page.getByRole('button', { name: '我的', exact: true }).click()
  await expect(page.getByRole('heading', { name: '医生工作台' })).toBeVisible()

  for (const width of [320, 360, 390, 412, 480, 600, 768, 1024, 1280]) {
    await page.setViewportSize({ width, height: 800 })
    const metrics = await page.evaluate(() => {
      const main = document.querySelector('.mn-main') as HTMLElement
      return {
        documentWidth: document.documentElement.scrollWidth,
        clientWidth: document.documentElement.clientWidth,
        mainWidth: Math.round(main.getBoundingClientRect().width),
        mainLeft: Math.round(main.getBoundingClientRect().left),
      }
    })
    console.log(width, JSON.stringify(metrics))
    expect(metrics.documentWidth).toBeLessThanOrEqual(metrics.clientWidth + 1)
    expect(metrics.mainWidth).toBeLessThanOrEqual(Math.min(width, 760) + 1)
    if (width > 760) expect(metrics.mainLeft).toBeGreaterThan(0)
  }
})
