// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'
import type { ClinicalDocument } from '../../src/completion/types'
import type { ReasonablenessFinding, ReasonablenessRun } from '../../src/api'

test('review links paper markers and evidence cards in both directions without changing medical content', async ({ page }, info) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.setViewportSize({ width: 1536, height: 960 })
  await page.goto('/')
  await page.getByLabel('账号', { exact: true }).fill('doctor')
  await page.getByLabel('密码', { exact: true }).fill('demo-change-me')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByRole('button', { name: '测试医生 / 神经外科', exact: true })).toBeVisible()

  const patientName = '标注联动-' + randomUUID().slice(0, 6)
  const patientResponse = await page.request.post('/api/encounters', { data: { name: patientName, ward: 'A', bed: '00' } })
  expect(patientResponse.status()).toBe(201)
  const patient = await patientResponse.json()
  const roundResponse = await page.request.post('/api/rounds', { data: { encounter_id: patient.id, client_key: randomUUID() } })
  expect(roundResponse.status()).toBe(201)
  const round = await roundResponse.json()
  const createdResponse = await page.request.post(`/api/encounters/${patient.id}/documents`, {
    data: { document_type: 'rounds', client_key: randomUUID(), round_id: round.id },
  })
  expect(createdResponse.status()).toBe(201)
  const created: ClinicalDocument = await createdResponse.json()
  const texts: Record<string, string> = {
    subjective: '患者诉头痛。😀 <img src=x onerror=alert(1)>\n' + '本段仅用于验证长病历中的滚动定位。\n'.repeat(45),
    objective: '右侧肢体肌力3级。', assessment: '诊断：脑梗死。',
    plan: '拟使用青霉素，拟完善头颅MRI。复核青霉素用药。',
  }
  const savedResponse = await page.request.put(`/api/documents/${created.id}`, { data: {
    expected_revision: created.revision, snapshot_id: null, sections: created.sections.map(section => ({
      id: section.id, bindings: [], editor_json: { type: 'doc', content: [{ type: 'paragraph', content: [{ type: 'text', text: texts[section.id] }] }] },
    })),
  } })
  expect(savedResponse.status()).toBe(200)
  const saved: ClinicalDocument = await savedResponse.json()
  const finding = (id: string, severity: ReasonablenessFinding['severity'], quote: string, message: string): ReasonablenessFinding => ({
    id, severity, code: id, message, factor: 'triad_consistency', location: null,
    evidence: quote ? [{ kind: 'current', ref: 'document', quote }] : [], suggestion: '请核对原始记录后处理。',
    highlight_start: null, highlight_end: null, review_status: 'open', source: 'hardcoded_rule',
  })
  const findings = [finding('allergy', 'red', '青霉素', '本次用药与既往过敏记录存在冲突，请优先核对。'),
    finding('exam', 'yellow', '右侧肢体肌力3级', '请补充肌力变化的前后对照。'),
    { ...finding('missing_chief_complaint', 'yellow', '', '主诉缺少症状与时长。'), factor: 'completeness' },
    finding('imaging', 'green', '拟完善头颅MRI', '建议核对并补充影像依据。'),
    { ...finding('support', 'green', '', '核对全文事实来源。'), factor: 'fact_support' }]
  const result: ReasonablenessRun = { id: 'review-inline-run', document_id: saved.id, encounter_id: patient.id,
    state_version: saved.revision, total_score: 72, grade: '良', findings, terms: [], guidelines: [], factor_scores: [],
    degraded: false, degrade_reason: null, model_id: null, scored_at: Date.now() / 1000 }
  let reviewed = false
  await page.route(`**/api/documents/${saved.id}/reasonableness`, route => {
    if (route.request().method() === 'POST') reviewed = true
    return route.fulfill({ json: reviewed ? result : null })
  })
  await page.route('**/api/reasonableness/runs/review-inline-run/recall', route => route.fulfill({ json: {
    run_id: result.id, mode: 'rule', summary: '界面测试', nodes: [], edges: [], queries: [],
  } }))
  await page.route('**/api/reasonableness/findings/*', route => {
    const item = findings.find(f => route.request().url().endsWith('/' + f.id))!
    item.review_status = route.request().postDataJSON().review_status
    return route.fulfill({ json: item })
  })

  await page.reload()
  await page.getByRole('button', { name: '选择 ' + patientName, exact: true }).click()
  await expect(page.locator('#medical-paper')).toContainText('右侧肢体肌力3级')
  await page.getByRole('button', { name: '进入编辑', exact: true }).click()
  await page.getByRole('button', { name: '完成并审查', exact: true }).click()
  await expect(page.locator('.review-card')).toHaveCount(5)
  const paper = page.locator('#medical-paper')
  await expect(paper.locator('.review-mark-red')).toHaveCount(2)
  await expect(paper.locator('.review-mark-yellow')).toHaveCount(2)
  await expect(paper.locator('.review-mark-green')).toHaveCount(2)
  await expect(paper.locator('img')).toHaveCount(0)
  await expect(paper).toContainText('<img src=x onerror=alert(1)>')
  await expect(page.locator('.reason-highlight, .reason-preview')).toHaveCount(0)
  await expect(page.locator('.review-card-source')).toHaveCount(5)

  const scroll = page.locator('.review-content')
  const redCard = page.locator('[data-finding-id="allergy"]')
  await scroll.evaluate(element => { element.scrollTop = element.scrollHeight })
  await paper.locator('.review-mark-red').first().hover()
  await expect(redCard).toHaveClass(/is-active/)
  await expect.poll(async () => {
    const [card, panel] = await Promise.all([redCard.boundingBox(), scroll.boundingBox()])
    return Boolean(card && panel && card.y >= panel.y - 1 && card.y + card.height <= panel.y + panel.height + 1)
  }).toBe(true)
  await expect(redCard).toContainText('证据来源')
  await expect(redCard.locator('blockquote')).toHaveText('青霉素')
  await page.screenshot({ path: '../work/review-inline-' + info.project.name + '.png', fullPage: true })

  const greenCard = page.locator('[data-finding-id="imaging"]')
  await paper.locator('.review-mark-green').filter({ hasText: '拟完善头颅MRI' }).focus()
  await expect(greenCard).toHaveClass(/is-active/)

  const paperScroll = page.locator('.paper-scroll')
  async function settledPaperScroll() {
    return paperScroll.evaluate(element => new Promise<number>(resolve => {
      let previous = element.scrollTop, stableFrames = 0
      function frame() {
        const current = element.scrollTop
        stableFrames = current === previous ? stableFrames + 1 : 0
        previous = current
        if (stableFrames >= 6) resolve(current)
        else requestAnimationFrame(frame)
      }
      requestAnimationFrame(frame)
    }))
  }
  async function expectPaperTargetVisible(target: ReturnType<typeof paper.locator>) {
    await expect(target).toHaveClass(/is-active/)
    await expect.poll(async () => {
      const [mark, viewport] = await Promise.all([target.boundingBox(), paperScroll.boundingBox()])
      return Boolean(mark && viewport && mark.y >= viewport.y - 1 && mark.y + mark.height <= viewport.y + viewport.height + 1)
    }).toBe(true)
  }
  // Clicking card text scrolls the paper, without focusing its mark and scrolling the dock back.
  await greenCard.scrollIntoViewIfNeeded()
  await paperScroll.evaluate(element => { element.scrollTop = 0 })
  const dockBefore = await scroll.evaluate(element => element.scrollTop)
  await greenCard.locator('.review-card-conclusion').click()
  await expectPaperTargetVisible(paper.locator('.review-mark-green').filter({ hasText: '拟完善头颅MRI' }))
  expect(Math.abs(await scroll.evaluate(element => element.scrollTop) - dockBefore)).toBeLessThanOrEqual(1)
  expect(await paperScroll.evaluate(element => element.scrollTop)).toBeGreaterThan(0)

  // Native locate buttons also support the keyboard, and repeated quotes locate the first mark.
  const redLocate = redCard.getByRole('button', { name: /^定位正文：/ })
  await redLocate.focus()
  await redLocate.press('Enter')
  await expectPaperTargetVisible(paper.locator('.review-mark-red').first())
  const headingCard = page.locator('[data-finding-id="missing_chief_complaint"]')
  await headingCard.getByRole('button', { name: /^定位正文：/ }).click()
  await expectPaperTargetVisible(paper.locator('[data-review-section="subjective"] > strong .review-mark'))
  const globalCard = page.locator('[data-finding-id="support"]')
  await globalCard.locator('.review-card-conclusion').click()
  await expectPaperTargetVisible(paper.locator('.paper-review-overview .review-mark'))
  const paperBeforeAction = await settledPaperScroll()
  await greenCard.getByRole('button', { name: '已知情', exact: true }).click()
  await expect(greenCard).toContainText('重新打开')
  await expect(globalCard).toHaveClass(/is-active/)
  expect(Math.abs(await settledPaperScroll() - paperBeforeAction)).toBeLessThanOrEqual(1)
  // Annotations are display-only and never persist as medical-record content.
  const after: ClinicalDocument = await (await page.request.get('/api/documents/' + saved.id)).json()
  expect(after.sections.map(s => s.text)).toEqual(saved.sections.map(s => s.text))
  expect(JSON.stringify(after.sections)).not.toContain('review-mark')

  // A new document revision must not reuse the previous result or its markers.
  await page.getByRole('button', { name: '进入编辑', exact: true }).click()
  await paper.locator('#paper-edit-objective').fill('右侧肢体肌力4级。')
  await paper.getByRole('button', { name: '保存本次病历', exact: true }).click()
  await expect(page.locator('.reason-panel')).toContainText('正文已更新，请重新审查。')
  await expect(page.locator('.review-card')).toHaveCount(0)
  await expect(paper.locator('.review-mark')).toHaveCount(0)
  expect(errors).toEqual([])
})
