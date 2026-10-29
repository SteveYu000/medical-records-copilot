// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'

test('paper sections use model candidates, referenced continuation and cancel stale previews', async ({ page }, info) => {
  const errors: string[] = []
  const requestedSections: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('request', request => {
    if (request.url().includes('/completion/candidates')) requestedSections.push(request.postDataJSON().section_id)
  })
  await page.goto('/')
  await page.getByLabel('密码', { exact: true }).fill('demo-change-me')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await page.getByRole('button', { name: '选择 测试患者2', exact: true }).click()
  await page.getByRole('button', { name: '新建病历', exact: true }).click()
  await page.locator('#round-input').fill('神志清楚。')
  await page.locator('#next-step').click()
  await expect(page.locator('.paper-draft-label')).toContainText('1 条来源事实')
  await page.getByRole('button', { name: '进入编辑', exact: true }).click()

  const paper = page.locator('.paper-editor')
  const objective = paper.locator('#paper-edit-objective')
  const subjective = paper.locator('#paper-edit-subjective')
  await expect(objective).toHaveAttribute('contenteditable', 'true')
  const roundId = await page.locator('.round-picker select').inputValue()
  const round = await (await page.request.get('/api/rounds/' + roundId)).json()
  const documents = await (await page.request.get('/api/encounters/' + round.encounter_id + '/documents')).json()
  const documentId = documents.find((doc: { round_id: string }) => doc.round_id === roundId).id

  await objective.fill('神')
  const candidates = paper.getByRole('list', { name: '候选词' })
  await expect(candidates.getByRole('button', { name: '神志清楚', exact: true })).toBeVisible({ timeout: 3000 })
  await expect(candidates.getByRole('button', { name: '神志不清', exact: true })).toBeVisible()
  await candidates.getByRole('button', { name: '神志不清', exact: true }).click()
  await expect(objective).toHaveText('神志不清')
  await objective.press(process.platform === 'darwin' ? 'Meta+z' : 'Control+z')
  await expect(objective).toHaveText('神')
  expect(requestedSections).toContain('objective')

  // A response arriving after 3 seconds must still show a valid fact-bound continuation.
  let delayed = false
  await page.route('**/completion/continuation', async route => {
    const body = route.request().postDataJSON()
    if (body.section_id === 'objective' && body.prefix === '查体：' && !delayed) {
      delayed = true
      const response = await route.fetch()
      await new Promise(resolve => setTimeout(resolve, 3500))
      await route.fulfill({ response })
    } else await route.continue()
  })
  await objective.fill('查体：')
  await expect(paper.getByRole('status', { name: '补全状态' })).toContainText('正在生成续写')
  await expect(paper.locator('.completion-ghost')).toHaveText('神志清楚。', { timeout: 12000 })
  expect(delayed).toBe(true)
  await page.emulateMedia({ media: 'print' })
  await expect(paper.locator('.completion-ghost')).toBeHidden()
  await page.emulateMedia({ media: 'screen' })
  await page.unroute('**/completion/continuation')
  // Merely previewing a continuation must not persist it in the medical record.
  await paper.getByRole('button', { name: '保存本次病历', exact: true }).click()
  await expect(paper.locator('.paper-edit-bar')).toContainText('已与服务器一致')
  let saved = await (await page.request.get('/api/documents/' + documentId)).json()
  expect(saved.sections.find((part: { id: string }) => part.id === 'objective').text).toBe('查体：')
  expect(saved.sections.find((part: { id: string }) => part.id === 'objective').bindings).toEqual([])

  await objective.click(); await objective.press('End')
  await expect(paper.locator('.completion-ghost')).toHaveText('神志清楚。', { timeout: 12000 })
  await objective.dispatchEvent('compositionstart', { data: '新' })
  await expect(paper.locator('.completion-ghost')).toHaveCount(0)
  await objective.dispatchEvent('compositionend', { data: '新' })
  await objective.fill('医生继续输入')
  await expect(paper.locator('.completion-ghost')).toHaveCount(0)

  await objective.fill('查体：')
  await expect(paper.locator('.completion-ghost')).toHaveText('神志清楚。', { timeout: 12000 })
  await subjective.click()
  await expect(paper.locator('.completion-ghost')).toHaveCount(0)
  await objective.click(); await objective.press('End')
  await expect(paper.locator('.completion-ghost')).toHaveText('神志清楚。', { timeout: 12000 })
  await objective.press('Tab')
  await expect(paper.locator('.completion-ghost')).toHaveCount(0)
  await expect(objective).toHaveText('查体：神志清楚。')
  await objective.press(process.platform === 'darwin' ? 'Meta+z' : 'Control+z')
  await expect(objective).toHaveText('查体：')
  await expect(paper.locator('.completion-ghost')).toHaveText('神志清楚。', { timeout: 12000 })
  await objective.press('Tab')
  await expect(paper.locator('.completion-ghost')).toHaveCount(0)
  await paper.getByRole('button', { name: '保存本次病历', exact: true }).click()
  await expect(paper.locator('.paper-edit-bar')).toContainText('已与服务器一致')
  saved = await (await page.request.get('/api/documents/' + documentId)).json()
  const section = saved.sections.find((part: { id: string }) => part.id === 'objective')
  expect(section.text).toBe('查体：神志清楚。')
  expect(section.bindings).toHaveLength(1)
  expect(section.bindings[0].fact_ids).toEqual([])
  expect(section.bindings[0].source_ids).toHaveLength(1)
  await page.reload()
  await expect(page.getByRole('button', { name: '进入编辑', exact: true })).toBeEnabled()
  await page.getByRole('button', { name: '进入编辑', exact: true }).click()
  await expect(objective).toHaveText('查体：神志清楚。')
  await expect(paper.locator('.inline-notice')).toContainText('神志清楚。')
  await page.screenshot({ path: '../work/paper-completion-' + info.project.name + '.png', fullPage: true })
  expect(errors).toEqual([])
})


test('Chinese composition uses current evidence without requiring a document snapshot rebind', async ({ page, browserName }, info) => {
  await page.goto('/')
  await page.getByLabel('密码', { exact: true }).fill('demo-change-me')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByRole('button', { name: '选择 测试患者3', exact: true })).toBeEnabled({ timeout: 30000 })
  const encounters = (await (await page.request.get('/api/encounters')).json()).items
  const encounter = encounters.find((item: { name: string }) => item.name === '测试患者3')
  const factsBefore = await (await page.request.get('/api/encounters/' + encounter.id + '/facts')).json()
  const roundResponse = await page.request.post('/api/rounds', { data: { encounter_id: encounter.id, client_key: randomUUID() } })
  expect(roundResponse.status()).toBe(201)
  const round = await roundResponse.json()
  const documentResponse = await page.request.post('/api/encounters/' + encounter.id + '/documents', {
    data: { document_type: 'rounds', round_id: round.id, client_key: randomUUID() },
  })
  expect(documentResponse.status()).toBe(201)
  const document = await documentResponse.json()
  const factResponse = await page.request.post('/api/encounters/' + encounter.id + '/facts', {
    data: { statement: '本次神志清楚。', section: 'objective', concept: '意识状态', round_id: round.id },
  })
  expect(factResponse.status()).toBe(201)
  const fact = await factResponse.json()
  expect((await page.request.post('/api/facts/' + fact.id + '/decision', { data: { status: 'confirmed' } })).ok()).toBe(true)
  const snapshot = await page.request.post('/api/fact-snapshots', { data: {
    encounter_id: encounter.id, expected_version: factsBefore.snapshot?.version ?? 0, fact_ids: [fact.id],
  } })
  expect(snapshot.status()).toBe(201)
  const latest = await snapshot.json()
  expect(document.snapshot_id).not.toBe(latest.id)

  const candidateResponses: number[] = []
  page.on('response', response => {
    if (response.url().includes('/documents/' + document.id + '/completion/candidates')) candidateResponses.push(response.status())
  })
  await page.getByRole('button', { name: '选择 测试患者3', exact: true }).click()
  await page.getByRole('button', { name: '进入编辑', exact: true }).click()
  const paper = page.locator('.paper-editor')
  const objective = paper.locator('#paper-edit-objective')
  await expect(objective).toHaveAttribute('contenteditable', 'true')
  await expect(page.locator('.round-picker select')).toHaveValue(round.id)
  await objective.fill('体温38.5℃，')
  await objective.click(); await objective.press('End')
  if (browserName === 'chromium') {
    // Commit through Chromium's real composition path, rather than fill() alone.
    const input = await page.context().newCDPSession(page)
    await input.send('Input.imeSetComposition', { text: '神智', selectionStart: 2, selectionEnd: 2 })
    await input.send('Input.insertText', { text: '神智' })
    await input.detach()
  } else {
    await objective.dispatchEvent('compositionstart', { data: '' })
    await page.keyboard.insertText('神智')
    await objective.dispatchEvent('compositionend', { data: '神智' })
  }
  await expect(objective).toHaveText('体温38.5℃，神智')
  const candidates = paper.getByRole('list', { name: '候选词' })
  await expect(candidates.getByRole('button', { name: '神志清楚', exact: true })).toBeVisible({ timeout: 3000 })
  await expect(candidates.getByRole('button', { name: '神志不清', exact: true })).toBeVisible()
  await expect(candidates.getByRole('button')).toHaveCount(2)
  await expect(candidates.locator('.selected')).toHaveCount(0)
  const field = objective.locator('xpath=ancestor::div[contains(@class,"document-editor")][1]')
  await expect(field.getByRole('alert', { name: '补全错误' })).toHaveCount(0)
  await expect(paper.locator('.completion-ghost')).toHaveCount(0)
  await page.screenshot({ path: '../work/paper-screenshot-candidates-' + info.project.name + '.png', fullPage: true })
  await candidates.getByRole('button', { name: '神志清楚', exact: true }).click()
  await expect(candidates).toHaveCount(0)
  await expect(objective).toHaveText('体温38.5℃，神志清楚')
  await paper.getByRole('button', { name: '保存本次病历', exact: true }).click()
  await expect(paper.locator('.paper-edit-bar')).toContainText('已与服务器一致')
  const saved = await (await page.request.get('/api/documents/' + document.id)).json()
  expect(saved.sections.find((part: { id: string }) => part.id === 'objective').text).toBe('体温38.5℃，神志清楚')
  expect(saved.snapshot_id).toBe(document.snapshot_id)
  expect(candidateResponses.length).toBeGreaterThan(0)
  expect(candidateResponses.every(status => status === 200)).toBe(true)
  await page.screenshot({ path: '../work/paper-screenshot-prefix-' + info.project.name + '.png', fullPage: true })
})
