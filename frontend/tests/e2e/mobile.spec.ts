// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { test, expect } from '@playwright/test'

test.use({ viewport: { width: 390, height: 844 } })

test('create a local patient from the capture tab', async ({ page }) => {
  await page.goto('/mobile')
  await page.waitForSelector('.mn-login, .mn-page', { timeout: 20000 })
  if (await page.locator('.mn-login').count()) {
    await page.getByLabel('账号').fill('doctor')
    await page.getByLabel('密码').fill('demo-change-me')
    await page.getByRole('button', { name: '登录' }).click()
  }
  await expect(page.getByRole('heading', { name: '我的患者' })).toBeVisible({ timeout: 20000 })
  await page.getByRole('button', { name: '查房', exact: true }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  const name = '移动端测试' + Date.now().toString().slice(-6)
  await page.locator('.mn-sheet input').first().fill(name)
  await page.getByRole('button', { name: '创建并开始查房' }).click()
  await expect(page.getByRole('heading', { name: new RegExp(name) })).toBeVisible({ timeout: 20000 })
  await expect(page.locator('.mn-main')).toContainText(/尚未创建本次查房|查房内容/)
})

test('doctor mobile UI renders and opens a patient', async ({ page }) => {
  await page.goto('/mobile')
  await expect(page.locator('.mn-shell')).toBeVisible()
  await page.waitForSelector('.mn-login, .mn-page', { timeout: 20000 })
  if (await page.locator('.mn-login').count()) {
    await page.getByLabel('账号').fill('doctor')
    await page.getByLabel('密码').fill('demo-change-me')
    await page.getByRole('button', { name: '登录' }).click()
  }
  await expect(page.getByRole('heading', { name: '我的患者' })).toBeVisible({ timeout: 20000 })
  const first = page.locator('.mn-patient').first()
  await expect(first).toBeVisible()
  await first.click()
  await expect(page.locator('.mn-page')).toContainText(/查房内容|尚未创建本次查房/, { timeout: 20000 })
  await expect(page.locator('.mn-nav')).toBeVisible()
  const nav = page.locator('.mn-nav')
  const firstBox = await nav.boundingBox()
  expect(firstBox).not.toBeNull()
  expect(Math.abs(firstBox!.y + firstBox!.height - 844)).toBeLessThanOrEqual(2)
  await page.locator('.mn-main').evaluate(element => { element.scrollTop = element.scrollHeight })
  const secondBox = await nav.boundingBox()
  expect(secondBox).not.toBeNull()
  expect(Math.abs(secondBox!.y + secondBox!.height - 844)).toBeLessThanOrEqual(2)
  await page.getByRole('button', { name: '病历' }).click()
  await expect(page.getByRole('heading', { name: '我的病历' })).toBeVisible()
  if (await page.locator('.mn-patient').count()) {
    await page.locator('.mn-patient').first().click()
    await expect(page.locator('.mn-section').first()).toBeVisible({ timeout: 20000 })
  }
  await page.getByRole('button', { name: '我的', exact: true }).click()
  await expect(page.getByRole('heading', { name: '医生工作台' })).toBeVisible()
  const brand = page.locator('.mn-me .mn-brand-panel img')
  await expect(brand).toBeVisible()
  expect(await brand.evaluate((img) => (img as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)
  const headerLogo = page.locator('.mn-header .mn-brand img')
  expect(await headerLogo.evaluate((img) => (img as HTMLImageElement).naturalWidth)).toBeGreaterThan(0)
  await page.screenshot({ path: 'test-results/mobile-capture.png', fullPage: true })
})
