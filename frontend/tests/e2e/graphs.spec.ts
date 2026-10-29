// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { randomUUID } from 'node:crypto'
import { expect, test, type Locator } from '@playwright/test'
import type { EvidenceGraphNode, RecallChain, ReasonablenessRun } from '../../src/api'
import type { ClinicalDocument } from '../../src/completion/types'

const types = ['conclusion', 'term', 'term', 'query', 'query', ...Array(6).fill('evidence'),
  ...Array(3).fill('guideline'), 'finding', 'rule', 'history', 'imaging'] as string[]
const labels = ['审查结论：请补充事实依据', '脑梗死', '肢体无力', '脑梗死诊疗查询', '肌力查体查询',
  ...Array.from({ length: 6 }, (_, i) => `原文命中 ${i + 1}`), '指南依据：脑梗死诊疗', '指南依据：神经系统查体', '指南依据：病历规范',
  '审查提示：核对来源', '规则：核对病历要素', '既往病历对照', '影像证据摘要']
const nodes: EvidenceGraphNode[] = types.map((type, index) => ({ id: 'node-' + index, type, label: labels[index]!,
  detail: `完整节点详情 ${index}：仅用于图形界面测试，保留原始证据内容。`,
  source: type === 'guideline' ? 'knowledge_base' : 'clinical_text', severity: type === 'finding' ? 'yellow' : 'info',
  similarity: type === 'guideline' ? 0.73 : null, similarity_label: type === 'guideline' ? '相关度' : null, ref: 'fixture-reference-' + index }))
const edges = [[0, 1], [0, 2], [1, 3], [2, 4], [3, 5], [3, 6], [3, 7], [4, 8], [4, 9], [4, 10],
  [5, 11], [6, 12], [7, 13], [8, 11], [9, 12], [10, 13], [0, 14], [14, 15], [0, 16], [0, 17]].map(([from, to]) => ({
  from: 'node-' + from, to: 'node-' + to, relation: 'supported_by', label: '证据支持',
}))
const chain: RecallChain = { run_id: 'graph-fixture', mode: 'recall', summary: '2 条查询 → 6 条命中 → 3 个指南父块；图形界面测试。', nodes, edges,
  queries: [3, 4].map(index => ({ term: labels[index]!, query: labels[index]!, query_kind: 'standard', scope: 'current', query_index: index, hit_count: 3, error: null })) }

async function expectFitted(graph: Locator) {
  await expect.poll(async () => graph.evaluate(element => {
    const viewport = element.querySelector('.recall-viewport')!.getBoundingClientRect()
    const rects = [...element.querySelectorAll('.recall-node')].map(node => node.getBoundingClientRect())
    if (!rects.length || !viewport.width || !viewport.height) return false
    const left = Math.min(...rects.map(rect => rect.left)), right = Math.max(...rects.map(rect => rect.right))
    const top = Math.min(...rects.map(rect => rect.top)), bottom = Math.max(...rects.map(rect => rect.bottom))
    return left >= viewport.left + 12 && right <= viewport.right - 12
      && top >= viewport.top + 12 && bottom <= viewport.bottom - 12
      && Math.abs((left + right) / 2 - (viewport.left + viewport.right) / 2) < 3
      && Math.abs((top + bottom) / 2 - (viewport.top + viewport.bottom) / 2) < 3
      && Math.max((right - left) / viewport.width, (bottom - top) / viewport.height) > 0.72
  })).toBe(true)
}

async function expectAllStarLabelsShown(star: Locator) {
  await expect.poll(() => star.locator('.star-node-label').evaluateAll(labels => labels.every(label => {
    const style = getComputedStyle(label)
    return style.opacity === '1' && style.visibility === 'visible' && style.display !== 'none'
  }))).toBe(true)
  await expect(star.locator('.star-node.active')).toHaveCount(1)
}

test('recall page fits real content on first open, then keeps manual zoom and pan', async ({ page }, info) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.route('**/api/reasonableness/runs/graph-fixture/recall', route => route.fulfill({ json: chain }))
  await page.goto('/graph?run=graph-fixture')
  const graph = page.locator('.recall-chain')
  await expect(graph.locator('.recall-node')).toHaveCount(nodes.length)
  await expectFitted(graph)
  await page.screenshot({ path: '../work/recall-fit-' + info.project.name + '.png', fullPage: true })
  await graph.getByRole('button', { name: '放大图谱', exact: true }).click()
  const zoom = await graph.locator('.recall-scale').textContent()
  const before = await graph.locator('.recall-stage').getAttribute('style')
  const viewport = await graph.locator('.recall-viewport').boundingBox()
  await page.mouse.move(viewport!.x + 10, viewport!.y + 10)
  await page.mouse.down()
  await page.mouse.move(viewport!.x + 110, viewport!.y + 65, { steps: 6 })
  await page.mouse.up()
  expect(await graph.locator('.recall-stage').getAttribute('style')).not.toBe(before)
  await page.setViewportSize({ width: 1250, height: 850 })
  await expect(graph.locator('.recall-scale')).toHaveText(zoom!)
  await graph.getByRole('button', { name: '适应', exact: true }).click()
  await expectFitted(graph)
  await graph.getByRole('button', { name: '全屏', exact: true }).click()
  await expectFitted(graph)
  await page.keyboard.press('Escape')
  await expectFitted(graph)
  await page.getByRole('button', { name: '全部收起', exact: true }).click()
  await expect(graph.locator('.recall-node')).toHaveCount(1)
  await page.getByRole('button', { name: '一键展开', exact: true }).click()
  await expect(graph.locator('.recall-node')).toHaveCount(nodes.length)
  await expectFitted(graph)
  expect(errors).toEqual([])
})

test('review renders every original star, rotates in 3D and fits a recall graph initially hidden in details', async ({ page }, info) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 1536, height: 960 })
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/')
  await page.getByLabel('账号', { exact: true }).fill('doctor')
  await page.getByLabel('密码', { exact: true }).fill('demo-change-me')
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByRole('button', { name: '测试医生 / 神经外科', exact: true })).toBeVisible()
  const patientName = '星图测试-' + randomUUID().slice(0, 6)
  const patient = await (await page.request.post('/api/encounters', { data: { name: patientName, ward: 'A', bed: '00' } })).json()
  const round = await (await page.request.post('/api/rounds', { data: { encounter_id: patient.id, client_key: randomUUID() } })).json()
  const document: ClinicalDocument = await (await page.request.post(`/api/encounters/${patient.id}/documents`, {
    data: { document_type: 'rounds', client_key: randomUUID(), round_id: round.id },
  })).json()
  const result: ReasonablenessRun = { id: chain.run_id, document_id: document.id, encounter_id: patient.id,
    state_version: document.revision, total_score: 97, grade: '优', findings: [], terms: [], guidelines: [], factor_scores: [],
    degraded: false, degrade_reason: null, model_id: null, scored_at: Date.now() / 1000,
    evidence_graph: { ...chain, mode: 'ai' } }
  let reviewed = false
  await page.route(`**/api/documents/${document.id}/reasonableness`, route => {
    if (route.request().method() === 'POST') reviewed = true
    return route.fulfill({ json: reviewed ? result : null })
  })
  await page.route('**/api/reasonableness/runs/graph-fixture/recall', route => route.fulfill({ json: chain }))
  await page.reload()
  await page.getByRole('button', { name: '选择 ' + patientName, exact: true }).click()
  await page.getByRole('tab', { name: '审查病历', exact: true }).click()
  await page.getByRole('button', { name: '运行审查', exact: true }).click()
  const recall = page.locator('.recall-chain')
  await expect(recall).toHaveCount(1)
  await expect(recall).toBeHidden()
  await page.getByText('查体、既往与审查过程', { exact: true }).click()
  await expectFitted(recall)
  const star = page.locator('.evidence-star-graph')
  await expect(star.locator('.star-node')).toHaveCount(nodes.length)
  await expect(star.locator('.star-link')).toHaveCount(edges.length)
  await expect(star.locator('.star-signal')).toHaveCount(0)
  await expectAllStarLabelsShown(star)
  await star.getByRole('button', { name: '星图全屏', exact: true }).click()
  const scene = star.getByRole('group', { name: '三维证据星图', exact: true })
  const initialYaw = await scene.getAttribute('data-yaw')
  const box = await scene.boundingBox()
  await page.mouse.move(box!.x + 25, box!.y + 80)
  await page.mouse.down()
  await page.mouse.move(box!.x + 120, box!.y + 130, { steps: 10 })
  await page.mouse.up()
  expect(await scene.getAttribute('data-yaw')).not.toBe(initialYaw)
  await scene.focus()
  const yaw = await scene.getAttribute('data-yaw')
  await scene.press('ArrowRight')
  expect(await scene.getAttribute('data-yaw')).not.toBe(yaw)
  await star.getByLabel('选择证据节点', { exact: true }).selectOption('node-11')
  await expect(star.locator('.star-detail')).toContainText('指南依据：脑梗死诊疗')
  await expect(star.locator('.star-detail')).toContainText('完整节点详情 11')
  await expect(star.locator('.star-detail')).toContainText('本地知识库')
  await expect(star.locator('.star-detail')).toContainText('fixture-reference-11')
  await expect(star.locator('.star-detail')).toContainText('相关度 73%')
  await expectAllStarLabelsShown(star)
  const unrelated = star.locator('.star-node[data-node-id="node-17"]')
  const unrelatedOpacity = await unrelated.evaluate(node => getComputedStyle(node).opacity)
  await star.locator('.star-node[data-node-id="node-5"]').click()
  await expect(star.locator('.star-detail')).toContainText('完整节点详情 5')
  await expectAllStarLabelsShown(star)
  expect(await unrelated.evaluate(node => getComputedStyle(node).opacity)).toBe(unrelatedOpacity)
  await star.locator('.star-node[data-node-id="node-8"]').hover()
  await expect(star.locator('.star-node[data-node-id="node-5"]')).toHaveClass(/active/)
  await expect(star.locator('.star-node[data-node-id="node-8"]')).not.toHaveClass(/active/)
  await star.locator('.star-relations').getByRole('button', { name: /指南依据：脑梗死诊疗/ }).click()
  await expect(star.locator('.star-detail')).toContainText('完整节点详情 11')
  await expectAllStarLabelsShown(star)
  const starZoom = await star.locator('.star-scale').textContent()
  await scene.hover({ position: { x: 20, y: 20 } })
  await page.mouse.wheel(0, -120)
  await expect(star.locator('.star-scale')).not.toHaveText(starZoom!)
  await star.getByRole('button', { name: '复位', exact: true }).click()
  await page.screenshot({ path: '../work/evidence-stars-' + info.project.name + '.png', fullPage: true })
  await star.getByRole('button', { name: '播放动效', exact: true }).click()
  await expect(star.locator('.star-signal')).toHaveCount(edges.length)
  await page.mouse.move(1, 1)
  const rotatingYaw = await scene.getAttribute('data-yaw')
  await expect.poll(() => scene.getAttribute('data-yaw')).not.toBe(rotatingYaw)
  await star.getByRole('button', { name: '暂停动效', exact: true }).click()
  await page.keyboard.press('Escape')
  await expect(star).not.toHaveClass(/is-fullscreen/)
  await recall.getByRole('button', { name: '放大图谱', exact: true }).click()
  const transform = await recall.locator('.recall-stage').getAttribute('style')
  const toggle = page.getByRole('button', { name: '展开或收起召回链路知识图谱', exact: true })
  await toggle.click(); await toggle.click()
  await expect(recall.locator('.recall-stage')).toHaveAttribute('style', transform!)
  expect(errors).toEqual([])
})
