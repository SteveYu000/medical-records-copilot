<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  decideReasonablenessFinding, decideReasonablenessQuestion, getReasonableness,
  getReasonablenessRecall, runReasonableness,
  type EvidenceGraphEdge, type EvidenceGraphNode,
  type ExamComparisonItem, type ExamQuestion,
  type ReasonablenessFinding, type ReasonablenessRun,
  type RecallChain,
} from '../api'
import type { ClinicalDocument } from '../completion/types'
import RecallChainGraph from './RecallChainGraph.vue'
import { factorLabels, findingEvidence, reviewAnchors, reviewCardId, severityLabels, sortFindings } from '../review/annotations'

const props = defineProps<{ documentId?: string; document?: ClinicalDocument | null; activeFindingIds?: string[];
  canLocateFindings?: boolean }>()
const emit = defineEmits<{ busy: [value: boolean]; reviewChanged: [run: ReasonablenessRun | null]; locateFinding: [id: string] }>()
const run = ref<ReasonablenessRun | null>(null)
const busy = ref(false)
const error = ref('')
const info = ref('')
const recall = ref<RecallChain | null>(null)
const recallBusy = ref(false)
const recallError = ref('')
const recallOpen = ref(true)
const recallGraph = ref<InstanceType<typeof RecallChainGraph> | null>(null)
let requestVersion = 0
watch(busy, value => emit('busy', value), { flush: 'sync' })
onUnmounted(() => { requestVersion++; emit('busy', false); emit('reviewChanged', null) })
watch(run, value => emit('reviewChanged', value), { immediate: true })
const severityLabel: Record<string, string> = { red: '红色·法律风险强提醒', yellow: '黄色·完整性警告', green: '绿色·规范性提示' }
const degradeLabels: Record<string, string> = {
  model_unavailable: '规则模式（未接文本模型）', history_unavailable: '无既往病历（仅按本次）',
  retrieval_unavailable: '指南检索不可用', no_evidence: '无达到阈值的指南依据',
  web_unavailable: '二级检索（网络百科）不可用', imaging_unavailable: '影像证据读取不可用',
}
const ruleCount = computed(() => run.value?.provenance?.finding_sources?.hardcoded_rule
  ?? (run.value?.findings ?? []).filter(item => item.source !== 'retrieval_rule').length)
const gateCount = computed(() => run.value?.provenance?.finding_sources?.retrieval_rule
  ?? (run.value?.findings ?? []).filter(item => item.source === 'retrieval_rule').length)
const localCount = computed(() => run.value?.provenance?.guideline_sources?.knowledge_base
  ?? (run.value?.guidelines ?? []).filter(item => item.source !== 'web_search').length)
const webCount = computed(() => run.value?.provenance?.guideline_sources?.web_search
  ?? (run.value?.guidelines ?? []).filter(item => item.source === 'web_search').length)
const kbThreshold = computed(() => run.value?.provenance?.similarity?.knowledge_base?.threshold ?? 0.12)
const webThreshold = computed(() => run.value?.provenance?.similarity?.web_search?.threshold ?? null)
const selectionLabel = computed(() => {
  const meta = run.value?.selection
  if (!meta) return '未记录'
  if (meta.mode === 'agentic') return `语义选择 ${meta.candidates.length} → ${meta.selected.length}`
  if (meta.mode === 'rrf_fallback') return `RRF 回退${meta.error ? '（' + meta.error + '）' : ''}`
  return meta.enabled ? 'RRF（模型不可用）' : 'RRF（未启用语义选择）'
})
const expanded = ref<Set<string>>(new Set())
const graph = computed(() => run.value?.evidence_graph ?? null)
const nodeMap = computed(() => new Map((graph.value?.nodes ?? []).map(node => [node.id, node])))
const childMap = computed(() => {
  const result = new Map<string, { node: EvidenceGraphNode; edge: EvidenceGraphEdge }[]>()
  for (const edge of graph.value?.edges ?? []) {
    const node = nodeMap.value.get(edge.to)
    if (!node) continue
    const list = result.get(edge.from) ?? []
    list.push({ node, edge })
    result.set(edge.from, list)
  }
  return result
})
const graphRoots = computed(() => {
  const nodes = graph.value?.nodes ?? []
  const incoming = new Set((graph.value?.edges ?? []).map(edge => edge.to))
  const roots = nodes.filter(node => !incoming.has(node.id))
  return roots.length ? roots : nodes.filter(node => node.type === 'conclusion' || node.type === 'finding').slice(0, 1)
})
const graphRows = computed(() => {
  const rows: { node: EvidenceGraphNode; depth: number; edgeLabel: string; hasChildren: boolean }[] = []
  const seen = new Set<string>()
  const walk = (id: string, depth: number, edgeLabel: string) => {
    if (seen.has(id)) return
    const node = nodeMap.value.get(id)
    if (!node) return
    seen.add(id)
    const children = childMap.value.get(id) ?? []
    rows.push({ node, depth, edgeLabel, hasChildren: children.length > 0 })
    if (!expanded.value.has(id)) return
    for (const child of children) {
      walk(child.node.id, depth + 1, child.edge.label || relationLabel(child.edge.relation))
    }
  }
  for (const root of graphRoots.value) walk(root.id, 0, '')
  return rows
})
const sourceLabels: Record<string, string> = {
  hardcoded_rule: '硬编码规则', clinical_text: '病历原文', knowledge_base: '本地知识库',
  web_search: '网络检索', history: '既往病历', imaging: '影像证据', text_model: '文本模型',
}
const relationLabels: Record<string, string> = {
  derived_from: '规则推导', supported_by: '原文支持', retrieved_from: '检索命中',
  references: '引用', contradicts: '既往史对照', applies_to: '适用于', contains: '包含',
}
function sourceLabel(value: string) { return sourceLabels[value] || value }
function relationLabel(value: string) { return relationLabels[value] || value }
function toggleNode(id: string) {
  const next = new Set(expanded.value)
  if (next.has(id)) next.delete(id); else next.add(id)
  expanded.value = next
}
function expandAll() { expanded.value = new Set((graph.value?.nodes ?? []).map(node => node.id)) }
function collapseAll() { expanded.value = new Set(graphRoots.value.map(node => node.id)) }
watch(graph, value => {
  const roots = graphRoots.value.map(node => node.id)
  const branches = (value?.nodes ?? []).filter(node => node.type === 'query' || node.type === 'conclusion')
    .map(node => node.id)
  expanded.value = new Set([...roots, ...branches])
}, { immediate: true })

async function load() {
  if (!props.documentId) return
  const version = ++requestVersion
  busy.value = true; error.value = ''
  try {
    const result = await getReasonableness(props.documentId)
    if (version !== requestVersion) return
    const stale = result && props.document && result.state_version !== props.document.revision
    run.value = stale ? null : result
    recall.value = null
    recallError.value = ''
    info.value = stale ? '正文已更新，请重新审查。' : run.value ? '上次审查 · ' + new Date(run.value.scored_at * 1000).toLocaleString('zh-CN') : '尚未审查，可运行一次。'
  } catch (caught) { if (version === requestVersion) error.value = (caught as Error).message }
  finally { if (version === requestVersion) busy.value = false }
}

async function execute() {
  if (!props.documentId) return false
  const version = ++requestVersion
  busy.value = true; error.value = ''; info.value = ''; run.value = null
  try {
    const result = await runReasonableness(props.documentId)
    if (version !== requestVersion) return false
    run.value = result
    recall.value = null
    recallError.value = ''
    info.value = '审查完成 · ' + run.value.grade + ' · ' + run.value.total_score + ' 分'
    void loadRecall()
    return true
  } catch (caught) { if (version === requestVersion) error.value = (caught as Error).message; return false }
  finally { if (version === requestVersion) busy.value = false }
}

async function loadRecall() {
  if (!run.value?.id) return
  const version = requestVersion
  recallBusy.value = true
  recallError.value = ''
  try {
    const result = await getReasonablenessRecall(run.value.id)
    if (version !== requestVersion) return
    recall.value = result
    if (recallOpen.value) {
      await nextTick()
      recallGraph.value?.resetView()
    }
  } catch (caught) {
    if (version === requestVersion) recallError.value = (caught as Error).message
  } finally {
    recallBusy.value = false
  }
}

async function toggleRecall() {
  recallOpen.value = !recallOpen.value
  if (recallOpen.value) {
    await nextTick()
    recallGraph.value?.resetView()
  }
}
function expandRecall() { recallGraph.value?.expandAll() }
function collapseRecall() { recallGraph.value?.collapseAll() }
function openGraphPage() {
  if (!run.value?.id) return
  const url = new URL('/graph', window.location.origin)
  url.searchParams.set('run', run.value.id)
  window.location.assign(url.toString())
}

async function decide(item: ReasonablenessFinding, status: string) {
  try {
    const saved = await decideReasonablenessFinding(item.id, status)
    item.review_status = saved.review_status
  } catch (caught) { error.value = (caught as Error).message }
}

const exam = computed(() => run.value?.exam_comparison ?? null)
const expandedSource = ref('')
const supplementTarget = ref('')
const supplementText = ref('')
const stateLabels: Record<string, string> = {
  recorded: '已记录', not_recorded: '本次未记录', unable_to_assess: '无法评估',
  unrecognized: '未识别，请核对', no_baseline: '无历史记录', unavailable: '历史未获取',
}
function examValue(item: ExamComparisonItem, side: 'current' | 'previous') {
  const value = item[side]
  if (side === 'current') {
    if (value.status === 'not_recorded') return '本次未记录'
    if (value.status === 'unable_to_assess') return value.value || '无法评估'
    if (value.status === 'unrecognized') return '未识别，请核对'
  } else {
    if (value.status === 'no_baseline') return '无历史记录'
    if (value.status === 'unavailable') return '历史未获取'
  }
  return [value.value, value.detail].filter(Boolean).join(' · ') || '—'
}
function examSource(item: ExamComparisonItem, side: 'current' | 'previous') {
  const value = item[side]
  if (!value.source) return ''
  const time = value.recorded_at ? new Date(value.recorded_at * 1000).toLocaleString('zh-CN') : ''
  return [value.source.label, time, value.source.quote].filter(Boolean).join(' · ')
}
function toggleExamSource(item: ExamComparisonItem, side: 'current' | 'previous') {
  const text = examSource(item, side)
  expandedSource.value = expandedSource.value === text ? '' : text
}
async function decideQuestion(question: ExamQuestion, status: string, note?: string) {
  if (!run.value) return
  try {
    const saved = await decideReasonablenessQuestion(run.value.id, question.target, status, note)
    run.value.exam_comparison = saved
    if (status !== 'open') { supplementTarget.value = ''; supplementText.value = '' }
  } catch (caught) { error.value = (caught as Error).message }
}
function startSupplement(question: ExamQuestion) {
  supplementTarget.value = question.target
  supplementText.value = question.note || ''
}
async function saveSupplement(question: ExamQuestion) {
  const note = supplementText.value.trim()
  if (!note) return
  await decideQuestion(question, 'supplemented', note)
}

const findings = computed(() => sortFindings(run.value?.findings ?? []))
const anchors = computed(() => props.document ? reviewAnchors(props.document, run.value) : [])
const cardElements = new Map<string, HTMLElement>()
function registerCard(id: string, element: unknown) {
  if (element instanceof HTMLElement) cardElements.set(id, element)
  else cardElements.delete(id)
}
function focusFinding(id: string) {
  cardElements.get(id)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
}
function locateFromCard(item: ReasonablenessFinding, event: MouseEvent) {
  if (!props.canLocateFindings || (event.target instanceof Element && event.target.closest('button, a, input, textarea, select, summary'))) return
  const selection = window.getSelection()
  if (selection && !selection.isCollapsed && event.currentTarget instanceof Element && event.currentTarget.contains(selection.anchorNode)) return
  emit('locateFinding', item.id)
}
function findingLocation(item: ReasonablenessFinding) {
  const ids = new Set(anchors.value.filter(a => a.finding.id === item.id && a.sectionId).map(a => a.sectionId))
  return props.document?.sections.filter(s => ids.has(s.id)).map(s => s.title).join('、')
    || (ids.has('pending_note') ? '未处理事项' : '全文提示')
}
function evidenceFor(item: ReasonablenessFinding) { return run.value ? findingEvidence(item, run.value) : [] }
function evidenceSource(item: ReasonablenessFinding) {
  const sources = [...new Set(evidenceFor(item).map(e => e.label))]
  return [...(sources.length ? sources : ['本次病历']), item.source === 'retrieval_rule' ? '检索规则核对' : '规则核对'].join(' · ')
}

watch(() => props.documentId, () => {
  run.value = null; info.value = ''; error.value = ''
  recall.value = null; recallError.value = ''; recallBusy.value = false
  void load()
})
onMounted(() => { if (props.documentId) void load() })
defineExpose({ execute, focusFinding })
</script>

<template>
  <div class="reason-panel">
    <!-- 审查结论 -->
    <section class="reason-result">
      <div class="section-heading"><h3>病历审查</h3>
        <button class="text-button" :disabled="busy || !documentId" @click="execute">{{ busy ? '审查中…' : (run ? '重新审查' : '运行审查') }}</button></div>
      <div v-if="run" class="review-summary"><strong>{{ run.total_score }}<small>分 · {{ run.grade }}</small></strong>
        <div class="review-counts"><span v-for="severity in (['red', 'yellow', 'green'] as const)" :key="severity" :class="'count-' + severity">
          {{ severityLabels[severity] }} {{ findings.filter(item => item.severity === severity).length }}</span></div></div>
      <p v-if="info" class="muted">{{ info }}</p>
      <p v-if="error" class="reason-error" role="alert">{{ error }}</p>
      <p v-if="run?.degraded" class="reason-degrade">降级：{{ (run.degrade_reason || '').split(',').filter(Boolean).map(c => degradeLabels[c] || c).join('、') }}</p>
      <p v-if="findings.length" class="review-link-hint">悬停正文底纹查看卡片，点击卡片定位正文。缺失项标在章节标题，无法定位的项目列为全文提示。</p>
      <p v-if="run && !findings.length" class="review-empty">本次审查未发现明显问题。</p>
      <p v-if="run && (run.no_evidence || !run.guidelines.length)" class="muted">本次未关联可用的指南依据，请核对规则提示。</p>
    </section>

    <section class="reason-findings" aria-label="分级审查卡片">
      <article v-for="(item, index) in findings" :id="reviewCardId(item.id)" :key="item.id"
        :ref="element => registerCard(item.id, element)" class="review-card" :data-finding-id="item.id"
        :class="['sev-' + item.severity, { 'is-active': activeFindingIds?.includes(item.id), handled: item.review_status !== 'open', 'is-locatable': canLocateFindings }]"
        @click="locateFromCard(item, $event)">
        <div class="review-card-meta"><strong>{{ String(index + 1).padStart(2, '0') }} · {{ severityLabels[item.severity] }}</strong>
          <span>{{ factorLabels[item.factor] || item.factor }}</span>
          <button type="button" class="review-card-locate" :disabled="!canLocateFindings" :aria-label="'定位正文：' + item.message"
            aria-controls="medical-paper"
            :title="canLocateFindings ? '定位病历正文的对应标记' : '退出正文编辑或确认版预览后可定位'"
            @click.stop="emit('locateFinding', item.id)">定位正文 <span aria-hidden="true">↗</span></button></div>
        <h4 class="review-card-conclusion">{{ item.message }}</h4>
        <p v-if="item.suggestion" class="review-card-suggestion"><b>建议</b>{{ item.suggestion }}</p>
        <div class="review-card-source"><b>证据来源</b><span>{{ evidenceSource(item) }}</span></div>
        <p class="review-card-location">对应位置：{{ findingLocation(item) }}</p>
        <div v-for="(evidence, evidenceIndex) in evidenceFor(item)" :key="evidenceIndex" class="review-evidence">
          <div>{{ evidence.label }}<template v-if="evidence.reference"> · {{ evidence.reference }}</template>
            <a v-if="evidence.url" :href="evidence.url" target="_blank" rel="noopener noreferrer">查看来源</a></div>
          <blockquote v-if="evidence.quote">{{ evidence.quote }}</blockquote>
        </div>
        <p v-if="!evidenceFor(item).length" class="review-evidence-empty">按当前病历章节、字段或事实状态核对，未附具体引文。</p>
        <div class="review-card-actions">
          <template v-if="item.review_status === 'open'">
            <button class="text-button" @click="decide(item, 'acknowledged')">已知情</button>
            <button class="text-button" @click="decide(item, 'not_applicable')">不适用</button>
          </template>
          <template v-else><span>{{ item.review_status === 'acknowledged' ? '已知情' : '不适用' }}</span>
            <button class="text-button" @click="decide(item, 'open')">重新打开</button></template>
        </div>
      </article>
    </section>

    <details v-if="run" class="reason-supporting">
      <summary>查体、既往与审查过程</summary>
      <div v-if="run" class="reason-provenance">
        <p><strong>数据来源</strong>：审查发现 {{ run.findings.length }} 条
          （硬编码规则 {{ ruleCount }}<template v-if="gateCount">，检索阈值规则 {{ gateCount }}</template>）；
          指南依据 {{ run.guidelines.length }} 条（本地知识库 {{ localCount }}，网络检索 {{ webCount }}{{ run.provenance?.web_search_enabled === false ? '（未启用）' : '' }}）；
          已确认影像 {{ run.provenance?.imaging_sources ?? run.imaging_evidence?.length ?? 0 }} 条。</p>
        <p class="muted">文本模型 {{ run.model_id || '未使用' }} 仅用于病史整合与术语抽取，不生成审查结论。
          知识库相似度为 RRF 融合相关度（阈值 {{ kbThreshold }}）；网络检索{{ run.provenance?.web_search_enabled === false ? '（未启用）' : '' }}为向量余弦（阈值 {{ webThreshold ?? '—' }}）。</p>
        <p class="muted">指南依据选择：{{ selectionLabel }}<template v-if="run.selection?.duration_ms"> · {{ run.selection.duration_ms }}ms</template></p>
      </div>
      <div v-if="run" class="reason-factors">
        <div v-for="f in run.factor_scores" :key="f.factor" class="reason-factor">
          <span class="reason-factor-name">{{ factorLabels[f.factor] || f.factor }}</span>
          <span class="reason-bar"><span :style="{ width: f.score + '%' }" :class="f.score < 60 ? 'low' : f.score < 85 ? 'mid' : 'high'"></span></span>
          <span class="reason-factor-score">{{ f.score }}</span>
        </div>
        <p v-if="run.factor_scores.some(f => f.reason.includes('直接判 0 分'))" class="muted">
          存在诊断—查体—影像或既往—本次不一致，按一票否决计 0 分。
        </p>
      </div>


    <!-- 关键查体对照 -->
    <section v-if="exam && exam.items.length" class="exam-compare">
      <div class="section-heading"><h3>神外关键查体对照</h3>
        <span class="badge" :class="exam.status === 'ready' ? 'badge-mint' : 'badge-neutral'">
          {{ exam.status === 'ready' ? '已生成' : '部分降级' }}</span></div>
      <table class="exam-table">
        <thead><tr><th>项目</th><th>上次</th><th>本次</th><th>趋势</th></tr></thead>
        <tbody>
          <tr v-for="item in exam.items" :key="item.key">
            <td>{{ item.label }}</td>
            <td>
              <span class="exam-value" :class="'exam-' + item.previous.status">{{ examValue(item, 'previous') }}</span>
              <button v-if="item.previous.source" class="text-button" @click="toggleExamSource(item, 'previous')">来源</button>
            </td>
            <td>
              <span class="exam-value" :class="'exam-' + item.current.status"
                    :title="stateLabels[item.current.status]">{{ examValue(item, 'current') }}</span>
              <button v-if="item.current.source" class="text-button" @click="toggleExamSource(item, 'current')">来源</button>
            </td>
            <td><span class="exam-trend">{{ item.trend }}</span></td>
          </tr>
        </tbody>
      </table>
      <p v-if="expandedSource" class="exam-quote">{{ expandedSource }}</p>
      <div v-if="exam.questions.length" class="exam-questions">
        <h4>需要核对（最多 3 条）</h4>
        <article v-for="question in exam.questions" :key="question.target"
                 class="exam-question" :class="{ handled: question.status !== 'open' }">
          <p>{{ question.question }}</p>
          <div v-if="question.status === 'open'" class="exam-actions">
            <button class="text-button" @click="startSupplement(question)">补充</button>
            <button class="text-button" @click="decideQuestion(question, 'deferred')">暂不处理</button>
          </div>
          <p v-else class="muted">已{{ question.status === 'deferred' ? '暂不处理' : '补充' }}<template
            v-if="question.note">：{{ question.note }}</template>
            <button class="text-button" @click="decideQuestion(question, 'open')">重新打开</button></p>
          <div v-if="supplementTarget === question.target" class="exam-supplement">
            <textarea v-model="supplementText" rows="2" placeholder="记录补充说明（不会自动改写病历）"></textarea>
            <div class="exam-actions">
              <button class="text-button" @click="saveSupplement(question)">保存补充</button>
              <button class="text-button" @click="supplementTarget = ''">取消</button>
            </div>
          </div>
        </article>
      </div>
    </section>

    <!-- 已确认影像证据 -->
    <section v-if="run?.imaging_evidence?.length" class="history-timeline">
      <div class="section-heading"><h3>影像证据</h3>
        <span class="badge badge-neutral">{{ run.imaging_evidence.length }} 条已确认</span></div>
      <article v-for="item in run.imaging_evidence" :key="item.id" class="history-evidence-item">
        <div class="reason-guideline-head">
          <span class="badge badge-blue">{{ (item.kind || '影像').toUpperCase() }}</span>
          <span v-if="item.degraded || item.quality === 'poor' || item.quality === 'unusable'" class="badge badge-amber">降级/低质量</span>
          <span class="badge badge-neutral">{{ item.model_id || '模型未记录' }}</span>
          <span class="badge badge-neutral">{{ new Date(item.created_at * 1000).toLocaleString('zh-CN') }}</span>
          <span v-if="item.sha256" class="badge badge-neutral">SHA {{ item.sha256.slice(0, 10) }}</span>
        </div>
        <p class="muted"><strong>印象：</strong>{{ item.impression || '未记录' }}</p>
        <p v-if="item.findings" class="muted"><strong>所见：</strong>{{ item.findings }}</p>
      </article>
    </section>

    <!-- 既往时间线与历史召回 -->
    <section v-if="run?.history_timeline?.length || run?.history_evidence" class="history-timeline">
      <div class="section-heading"><h3>既往时间线</h3>
        <span v-if="run?.history_timeline?.length" class="badge badge-neutral">
          {{ run.history_timeline.length }} 次就诊</span></div>
      <ol v-if="run?.history_timeline?.length" class="history-list">
        <li v-for="item in run.history_timeline" :key="item.encounter_id + ':' + item.sequence">
          <div class="history-head">
            <strong>{{ (item.admitted_at || '').slice(0, 10) }}</strong>
            <span class="badge badge-neutral">{{ item.department }}</span>
            <span class="badge badge-neutral">{{ item.document_label }} · v{{ item.revision }}</span>
            <span v-if="item.days_before_current !== null" class="badge badge-blue">
              距本次 {{ item.days_before_current }} 天</span>
          </div>
          <p class="muted">{{ item.text }}</p>
        </li>
      </ol>
      <div v-if="run?.history_evidence?.guidelines?.length" class="history-evidence">
        <h4>既往病名召回依据</h4>
        <article v-for="item in run.history_evidence.guidelines" :key="item.parent_chunk_id"
                 class="history-evidence-item">
          <div class="reason-guideline-head">
            <span class="badge badge-neutral">{{ item.heading_path || item.doc_id || '指南' }}</span>
            <span class="badge badge-blue">{{ item.relevance_label }} ·
              {{ Math.round((item.relevance || 0) * 100) }}%</span>
          </div>
          <p class="muted">{{ (item.matched_child_texts || []).join(' / ') }}</p>
        </article>
      </div>
      <p v-if="run?.history_evidence?.error" class="reason-degrade">
        既往召回失败：{{ run.history_evidence.error }}</p>
    </section>

    <!-- 证据链逻辑图 -->
    <section class="reason-graph">
      <div class="section-heading"><h3>证据链 · 逻辑图</h3>
        <span v-if="graph" class="badge badge-neutral">{{ graph.mode === 'ai' ? 'AI 生成 · JSON Schema 约束' : '规则生成' }}</span>
        <div class="graph-actions">
          <button class="text-button" :disabled="!graph" @click="expandAll">全部展开</button>
          <button class="text-button" :disabled="!graph" @click="collapseAll">全部收起</button>
        </div>
      </div>
      <p v-if="graph?.summary" class="muted">{{ graph.summary }}</p>
      <div v-if="graphRows.length" class="graph-list">
        <div v-for="row in graphRows" :key="row.node.id + ':' + row.depth" class="graph-row"
             :style="{ paddingLeft: (6 + row.depth * 16) + 'px' }">
          <button v-if="row.hasChildren" class="graph-toggle" @click="toggleNode(row.node.id)"
                  :aria-label="expanded.has(row.node.id) ? '收起' : '展开'">{{ expanded.has(row.node.id) ? '−' : '+' }}</button>
          <span v-else class="graph-bullet">·</span>
          <span v-if="row.edgeLabel" class="graph-edge">{{ row.edgeLabel }}</span>
          <span class="graph-label" :class="'type-' + row.node.type">{{ row.node.label }}</span>
          <span class="badge badge-neutral">{{ sourceLabel(row.node.source) }}</span>
          <span v-if="row.node.similarity !== null && row.node.similarity > 0" class="badge badge-blue">{{ row.node.similarity_label || '相似度' }} {{ Math.round(row.node.similarity * 100) }}%</span>
          <span v-if="row.node.severity !== 'info'" class="badge" :class="row.node.severity === 'red' ? 'badge-amber' : row.node.severity === 'yellow' ? 'badge-neutral' : 'badge-mint'">{{ severityLabel[row.node.severity] || row.node.severity }}</span>
          <span v-if="row.node.detail" class="graph-detail">{{ row.node.detail }}</span>
        </div>
      </div>
      <p v-else class="muted">暂无证据链，运行审查后生成。</p>
    </section>

    <!-- 召回链路 · 知识图谱 -->
    <section class="reason-graph recall-section">
      <div class="section-heading recall-heading">
        <button type="button" class="section-toggle" :aria-expanded="recallOpen"
          aria-label="展开或收起召回链路知识图谱" @click="toggleRecall">
          <span :class="{ open: recallOpen }">▸</span>
        </button>
        <h3>召回链路 · 知识图谱</h3>
        <span v-if="recall" class="badge badge-neutral">{{ recall.queries.length }} 条查询</span>
        <div class="graph-actions">
          <button class="text-button graph-page-button" :disabled="!run" title="在当前窗口打开全屏知识图谱"
            @click="openGraphPage">一键展开图谱</button>
          <button class="text-button" :disabled="!recall" @click="expandRecall">全部展开</button>
          <button class="text-button" :disabled="!recall" @click="collapseRecall">全部收起</button>
          <button class="text-button" :disabled="!run || recallBusy" @click="loadRecall">
            {{ recallBusy ? '查询中…' : (recall ? '刷新链路' : '查询链路') }}
          </button>
        </div>
      </div>
      <div v-show="recallOpen" class="recall-body">
        <p v-if="recallError" class="reason-error" role="alert">{{ recallError }}</p>
        <RecallChainGraph ref="recallGraph" v-if="recall" :chain="recall" />
        <p v-else class="muted">运行审查后查询召回链路：病名 → 查询 → 命中子块 → 父块。</p>
      </div>
    </section>
    </details>
  </div>
</template>

<style scoped>
.reason-panel { display: flex; flex-direction: column; gap: 12px; padding: 10px 12px; }
.reason-result { border: 1px solid var(--line, #e3e3e3); border-radius: 8px; padding: 8px 10px; }
.reason-result > .muted { font-size: 12px; margin: 6px 0; }
.review-summary { display: flex; align-items: center; gap: 12px; margin: 12px 0 6px; }
.review-summary > strong { font-size: 28px; color: #29475f; line-height: 1.2; white-space: nowrap; }
.review-summary small { margin-left: 5px; font-size: 12px; font-weight: 400; color: #65758a; }
.review-counts { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 5px; margin-left: auto; font-size: 11px; }
.review-counts span { padding: 3px 6px; border-radius: 5px; white-space: nowrap; }
.count-red { background: #fce8e5; color: #9f3c33; }
.count-yellow { background: #fff4d3; color: #82601d; }
.count-green { background: #e8f4eb; color: #2e6c43; }
.review-link-hint { margin: 10px 0 2px; font-size: 12px; line-height: 1.7; color: #65758a; }
.review-empty { color: #2e6c43; font-size: 13px; }
.review-card { border: 1px solid var(--review-border); border-left: 4px solid var(--review-accent); background: var(--review-bg);
  border-radius: 9px; padding: 12px; color: #28394d; scroll-margin-block: 12px; transition: box-shadow .15s; }
.review-card.sev-red { --review-bg: #fff1ef; --review-border: #eccac4; --review-accent: #ba5b4e; --review-ink: #953d34; }
.review-card.sev-yellow { --review-bg: #fff9e9; --review-border: #ebdcb2; --review-accent: #b28b2f; --review-ink: #80601f; }
.review-card.sev-green { --review-bg: #eff8f1; --review-border: #cce2d2; --review-accent: #559568; --review-ink: #326b45; }
.review-card.is-active { outline: 2px solid #536f91; outline-offset: 2px; box-shadow: 0 3px 12px #243b5314; }
.review-card.is-locatable { cursor: pointer; }
.review-card-meta { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; font-size: 11px; color: var(--review-ink); }
.review-card-meta > strong { font-size: 12px; }
.review-card-locate { margin-left: auto; padding: 0; border: 0; background: transparent; color: var(--review-ink); font: inherit; white-space: nowrap; cursor: pointer; }
.review-card-locate:hover { text-decoration: underline; }
.review-card-locate:disabled { color: #89939f; cursor: default; text-decoration: none; }
.review-card-locate:focus-visible { outline: 2px solid #536f91; outline-offset: 3px; border-radius: 2px; }
.review-card-conclusion { margin: 9px 0; font-size: 14px; font-weight: 600; line-height: 1.65; }
.review-card-suggestion { margin: 0 0 10px; font-size: 12px; line-height: 1.7; }
.review-card-suggestion b { color: var(--review-ink); margin-right: 8px; }
.review-card-source { display: flex; gap: 8px; font-size: 12px; line-height: 1.6; border-top: 1px solid var(--review-border); padding-top: 9px; }
.review-card-source > b { white-space: nowrap; font-weight: 500; color: var(--review-ink); }
.review-card-location { margin: 5px 0; font-size: 11px; color: #65758a; }
.review-evidence { margin-top: 8px; font-size: 12px; line-height: 1.7; }
.review-evidence > div { color: #65758a; }
.review-evidence a { margin-left: 6px; color: #365c88; text-decoration: underline; }
.review-evidence blockquote { margin: 4px 0 0; padding: 7px 9px; background: #ffffffa6; border-radius: 5px;
  border-left: 2px solid var(--review-border); white-space: pre-wrap; max-height: 136px; overflow: auto; }
.review-evidence-empty { margin: 5px 0; color: #65758a; font-size: 12px; line-height: 1.7; }
.review-card-actions { display: flex; gap: 8px; align-items: center; margin-top: 10px; font-size: 12px; color: var(--review-ink); }
.review-card-actions .text-button { border: 1px solid var(--review-border); border-radius: 5px; padding: 4px 9px; background: #ffffff8c; color: inherit; }
.reason-supporting { font-size: 13px; }
.reason-supporting > summary { cursor: pointer; padding: 10px; border: 1px solid var(--line, #e3e3e3); border-radius: 7px; color: #52677e; }
.reason-supporting > section { margin-top: 10px; }
.reason-error { color: #c0392b; }
.reason-degrade { color: #8a6d3b; background: #fcf8e3; border-radius: 6px; padding: 6px 8px; font-size: 12px; }
.reason-provenance { margin: 8px 0; padding: 8px 10px; border-radius: 6px; background: #f5f8ff; font-size: 12px; line-height: 1.6; }
.reason-provenance p { margin: 0 0 4px; }
.reason-graph { border: 1px solid var(--line, #e3e3e3); border-radius: 8px; padding: 8px 10px; }
.graph-actions { display: flex; gap: 8px; margin-left: auto; flex-wrap: wrap; justify-content: flex-end; }
.recall-heading { flex-wrap: wrap; align-items: center; }
.recall-heading h3 { margin: 0; }
.recall-body { display: flex; flex-direction: column; gap: 8px; }
.section-toggle {
  width: 20px; height: 20px; padding: 0; border: 0; background: transparent;
  color: #6b7480; cursor: pointer; display: inline-flex; align-items: center; justify-content: center;
  flex-shrink: 0;
}
.section-toggle span { display: inline-block; font-size: 13px; line-height: 1; transition: transform .15s ease; }
.section-toggle span.open { transform: rotate(90deg); }
.section-toggle:hover { color: var(--blue); }
.graph-page-button { color: #2455f5; font-weight: 600; }
.graph-list { max-height: 420px; overflow: auto; border-top: 1px dashed #e3e7ed; margin-top: 6px; padding-top: 4px; }
.graph-row { display: flex; align-items: baseline; flex-wrap: wrap; gap: 5px; padding-top: 2px; padding-bottom: 2px;
  border-left: 1px dotted #dfe4ea; margin-left: 2px; line-height: 1.5; font-size: 12px; }
.graph-toggle { width: 18px; height: 18px; padding: 0; border: 1px solid #cfd6df; border-radius: 4px;
  background: #fff; color: #4b5563; line-height: 1; cursor: pointer; }
.graph-bullet { width: 18px; text-align: center; color: #9aa3ad; }
.graph-edge { color: #8a94a0; font-size: 11px; }
.graph-label { font-weight: 600; }
.type-finding { color: #b03a2e; } .type-rule { color: #5d6d7e; } .type-evidence { color: #2e6da4; }
.type-guideline { color: #8a6d3b; } .type-term { color: #1e8449; } .type-history { color: #7d3c98; }
.type-imaging { color: #0f766e; }
.type-conclusion { color: #1f2d3d; } .type-query { color: #4a5568; }
.graph-detail { flex-basis: 100%; margin-left: 24px; color: #6b7480; font-size: 11px; }
.reason-noev { color: #8a6d3b; background: #fdf3d7; border-radius: 6px; padding: 6px 8px; font-size: 12px; }
.history-timeline { border: 1px solid var(--line, #e3e3e3); border-radius: 8px; padding: 8px 10px; }
.history-list { list-style: none; margin: 6px 0 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.history-list > li { border-left: 3px solid #2e6da4; padding: 6px 10px; background: #f8fafc;
  border-radius: 0 6px 6px 0; }
.history-head { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; margin-bottom: 4px;
  font-size: 12px; }
.history-list p { margin: 0; max-height: 120px; overflow: auto; white-space: pre-wrap; font-size: 12px;
  line-height: 1.5; }
.history-evidence { margin-top: 10px; border-top: 1px dashed #e3e7ed; padding-top: 8px; }
.history-evidence h4 { margin: 0 0 6px; font-size: 13px; }
.history-evidence-item { border: 1px solid var(--line, #e3e3e3); border-radius: 6px; padding: 6px 9px;
  margin-bottom: 6px; }
.history-evidence-item p { margin: 0; font-size: 12px; line-height: 1.5; }
.reason-factors { display: flex; flex-direction: column; gap: 4px; margin: 8px 0; }
.reason-factor { display: grid; grid-template-columns: 96px 1fr 32px; align-items: center; gap: 6px; font-size: 12px; }
.reason-bar { background: #eef1f5; border-radius: 4px; height: 8px; overflow: hidden; }
.reason-bar > span { display: block; height: 100%; }
.reason-bar .high { background: #2ecc71; } .reason-bar .mid { background: #f1c40f; } .reason-bar .low { background: #e74c3c; }
.reason-factor-score { text-align: right; color: #6b7480; }
.reason-findings { display: flex; flex-direction: column; gap: 8px; }
.reason-guideline-head { display: flex; gap: 6px; margin-bottom: 4px; flex-wrap: wrap; }
.exam-compare { border: 1px solid var(--line, #e3e3e3); border-radius: 8px; padding: 8px 10px; }
.exam-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.exam-table th, .exam-table td { text-align: left; padding: 5px 6px; border-bottom: 1px solid #eef1f5; vertical-align: top; }
.exam-table th { color: #6b7480; font-weight: 600; }
.exam-value.exam-not_recorded { color: #b8860b; }
.exam-value.exam-unrecognized { color: #c77c02; font-weight: 600; }
.exam-value.exam-unable_to_assess { color: #2e6da4; }
.exam-value.exam-no_baseline, .exam-value.exam-unavailable { color: #8a8f98; }
.exam-trend { color: #4b5563; }
.exam-quote { margin: 6px 0 0; padding: 6px 8px; background: #f7f8fa; border-radius: 6px; font-size: 12px; line-height: 1.5; }
.exam-questions { margin-top: 10px; border-top: 1px dashed #e3e7ed; padding-top: 8px; }
.exam-questions h4 { margin: 0 0 6px; font-size: 13px; }
.exam-question { border: 1px solid #f0e2c8; background: #fffdf7; border-radius: 6px; padding: 7px 9px; margin-bottom: 6px; }
.exam-question.handled { background: #f7f8fa; border-color: #e3e7ed; }
.exam-question p { margin: 0 0 4px; line-height: 1.5; }
.exam-actions { display: flex; gap: 10px; }
.exam-supplement { margin-top: 6px; }
.exam-supplement textarea { width: 100%; box-sizing: border-box; margin-bottom: 4px; }
</style>
