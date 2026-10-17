import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'
import type { ClinicalDocument } from '../../src/completion/types'

test('merged tabs preserve both editors, save before navigation and isolate patient review results', async ({ page }, info) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/')
  await page.getByLabel('账号', { exact: true }).fill('admin')
  await page.getByLabel('密码', { exact: true }).fill('demo-change-me')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  const navigation = page.getByRole('navigation', { name: '工作站导航' })
  const management = navigation.getByRole('button', { name: '住院管理', exact: true })
  const writing = navigation.getByRole('button', { name: '病历书写', exact: true })
  await expect(management).toBeEnabled({ timeout: 15000 })
  const patients = (await (await page.request.get('/api/encounters?limit=100')).json()).items
  const first = patients.find((p: { name: string }) => p.name === '测试患者1')
  const second = patients.find((p: { name: string }) => p.name === '测试患者2')
  const fixtures: { roundId: string; document: ClinicalDocument }[] = []
  for (const patient of [first, second]) {
    const roundResponse = await page.request.post('/api/rounds', { data: { encounter_id: patient.id, client_key: randomUUID() } })
    expect(roundResponse.ok()).toBe(true)
    const round = await roundResponse.json()
    const documentResponse = await page.request.post(`/api/encounters/${patient.id}/documents`, {
      data: { document_type: 'rounds', round_id: round.id, client_key: randomUUID() },
    })
    expect(documentResponse.ok()).toBe(true)
    fixtures.push({ roundId: round.id, document: await documentResponse.json() })
  }
  const firstDocument = fixtures[0]!.document
  let releaseReview!: () => void
  let releaseLoading = () => {}
  const reviewGate = new Promise<void>(resolve => { releaseReview = resolve })
  let delayed = false
  let delivered = false
  await page.route('**/api/documents/*/reasonableness', async route => {
    if (route.request().url().includes(firstDocument.id) && route.request().method() === 'POST' && !delayed) {
      delayed = true
      await reviewGate
      await route.fulfill({ json: { grade: '测试患者一的旧审查', total_score: 10, scored_at: 1,
        terms: [], findings: [], guidelines: [], factor_scores: [], no_evidence: true } })
      delivered = true
    } else await route.fulfill({ json: null })
  })
  await page.evaluate(({ firstId, roundId }) => {
    sessionStorage.setItem('neuronote-stage-' + roundId, 'draft')
    for (const key of Object.keys(sessionStorage).filter(k => k.startsWith('neuronote-patient-'))) sessionStorage.setItem(key, firstId)
  }, { firstId: first.id, roundId: fixtures[0]!.roundId })
  try {
    await page.reload()
    await expect(page.locator('#work-name')).toHaveText(first.name)
    const center = page.locator('#paper-edit-subjective')
    const assistant = page.getByRole('textbox', { name: '本次病历草稿', exact: true })
    await expect(assistant).toHaveAttribute('contenteditable', 'true', { timeout: 15000 })
    await expect(center).toHaveAttribute('contenteditable', 'true')
    await page.getByRole('tab', { name: '审查病历', exact: true }).click()
    await page.getByRole('button', { name: '运行审查', exact: true }).click()
    await expect.poll(() => delayed).toBe(true)
    await page.getByRole('tab', { name: '病历书写', exact: true }).click()
    await assistant.fill('助手编辑区修改后同步到正文。')
    await expect(center).toHaveAttribute('contenteditable', 'false')
    await page.getByRole('button', { name: '保存病历草稿', exact: true }).click()
    await expect(center).toHaveText('助手编辑区修改后同步到正文。')
    await expect(center).toHaveAttribute('contenteditable', 'true')
    await center.fill('正文编辑区保存后同步到助手。')
    await expect(assistant).toHaveAttribute('contenteditable', 'false')
    await page.getByRole('button', { name: '保存本次病历', exact: true }).click()
    await expect(assistant).toHaveText('正文编辑区保存后同步到助手。')
    await expect(assistant).toHaveAttribute('contenteditable', 'true')
    await center.fill('进入住院管理前自动保存的正文。')
    await page.getByRole('tab', { name: '审查病历', exact: true }).click()
    await expect(page.locator('#dock-panel-write')).toBeHidden()
    await page.getByRole('tab', { name: '病历书写', exact: true }).click()
    await expect(center).toHaveText('进入住院管理前自动保存的正文。')
    await management.click()
    const table = page.getByRole('table', { name: '住院患者列表' })
    await expect(table).toBeVisible()
    const saved = await (await page.request.get('/api/documents/' + firstDocument.id)).json()
    expect(saved.sections[0].text).toBe('进入住院管理前自动保存的正文。')
    await page.getByRole('button', { name: '打开 ' + first.name + ' 的病历', exact: true }).click()
    await expect(writing).toHaveAttribute('aria-current', 'page')
    await expect(page.getByRole('tab', { name: '病历书写', exact: true })).toHaveAttribute('aria-selected', 'true')
    await center.fill('发生版本冲突时保留的正文。')
    const documentURL = '**/api/documents/' + firstDocument.id
    await page.route(documentURL, route => route.request().method() === 'PUT'
      ? route.fulfill({ status: 409, json: { detail: { message: '病历版本已改变，请合并修改' } } })
      : route.continue())
    await management.click()
    await expect(page.getByRole('status', { name: '操作提示' })).toContainText('合并修改')
    await expect(writing).toHaveAttribute('aria-current', 'page')
    await expect(center).toHaveText('发生版本冲突时保留的正文。')
    await expect(page.locator('#work-name')).toHaveText(first.name)
    await page.unroute(documentURL)
    const loadingGate = new Promise<void>(resolve => { releaseLoading = resolve })
    const factsURL = '**/api/encounters/' + second.id + '/facts'
    await page.route(factsURL, async route => { await loadingGate; await route.continue() })
    await page.getByRole('button', { name: '选择 ' + second.name, exact: true }).click()
    await expect(page.locator('#work-name')).toHaveText(second.name)
    await expect(management).toBeDisabled()
    await expect(page.getByRole('button', { name: '选择 ' + first.name, exact: true })).toBeDisabled()
    releaseLoading()
    await expect(management).toBeEnabled({ timeout: 15000 })
    await page.unroute(factsURL)
    await expect(center).toHaveText('')
    const original = await (await page.request.get('/api/documents/' + firstDocument.id)).json()
    expect(original.sections[0].text).toBe('发生版本冲突时保留的正文。')
    const other = await (await page.request.get('/api/documents/' + fixtures[1]!.document.id)).json()
    expect(other.sections[0].text).toBe('')
    await page.getByRole('tab', { name: '审查病历', exact: true }).click()
    releaseReview()
    await expect.poll(() => delivered).toBe(true)
    await expect(page.locator('#dock-panel-review')).not.toContainText('测试患者一的旧审查')
    await expect(page.locator('#dock-panel-review')).toContainText('运行「审查病历」后')
    await page.getByRole('tab', { name: '病历书写', exact: true }).click()
    await page.locator('.recording-details > summary').click()
    await page.setViewportSize({ width: 1440, height: 900 })
    expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBeLessThanOrEqual(901)
    await page.screenshot({ path: '../work/merged-workstation-' + info.project.name + '.png', fullPage: true })
    expect(errors).toEqual([])
  } finally { releaseReview(); releaseLoading() }
})
