// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { expect, test } from '@playwright/test'

test('generated draft cleans dictation and shows the preserved original through editing and review', async ({ page }, info) => {
  await page.goto('/')
  await page.getByLabel('密码', { exact: true }).fill('demo-change-me')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByRole('button', { name: '选择 测试患者1', exact: true })).toBeEnabled({ timeout: 30000 })
  await page.getByRole('button', { name: '选择 测试患者1', exact: true }).click()
  await page.getByRole('button', { name: '新建病历', exact: true }).click()
  const original = '嗯，病人说，神志清楚，右上肢肌力3级啊。\n拟明日复查CT。'
  await page.locator('#round-input').fill(original)
  await page.getByRole('button', { name: '整理本次记录', exact: true }).click()
  await expect(page.locator('#medical-paper')).toContainText('患者诉神志清楚，右上肢肌力3级。')
  const report = page.locator('#dock-panel-write .normalization-review')
  await expect(report).toContainText('1 段已整理')
  await expect(report).toContainText('原文：嗯，病人说')
  await expect(page.locator('#round-input')).toHaveValue(original)
  await page.reload()
  await expect(report).toContainText('原文：嗯，病人说')
  await page.getByRole('button', { name: '进入编辑', exact: true }).click()
  await page.getByRole('button', { name: '完成并审查', exact: true }).click()
  await expect(page.locator('#dock-panel-review .normalization-review')).toContainText('右上肢肌力3级')
  await expect(page.getByRole('button', { name: '完成本次编辑', exact: true })).toBeEnabled({ timeout: 30000 })
  await page.screenshot({ path: '../work/normalization-' + info.project.name + '.png', fullPage: true })
})
