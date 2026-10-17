<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  decideReasonablenessFinding, getReasonableness, runReasonableness,
  type ReasonablenessFinding, type ReasonablenessGuideline, type ReasonablenessRun,
} from '../api'
import type { ClinicalDocument } from '../completion/types'

const props = defineProps<{ documentId?: string; document?: ClinicalDocument | null }>()
const run = ref<ReasonablenessRun | null>(null)
const busy = ref(false)
const error = ref('')
const info = ref('')

const factorLabels: Record<string, string> = {
  timeline: '时间线', completeness: '完整性', triad_consistency: '诊断-查体-影像一致',
  history_consistency: '既往-本次一致', fact_support: '事实支持率', norm_conformance: '规范符合度',
}
const severityLabel: Record<string, string> = { red: '红色·法律风险强提醒', yellow: '黄色·完整性警告', green: '绿色·规范性提示' }
const degradeLabels: Record<string, string> = {
  model_unavailable: '规则模式（未接文本模型）', history_unavailable: '无既往病历（仅按本次）',
  retrieval_unavailable: '指南检索不可用', no_evidence: '无达到阈值的指南依据',
  web_unavailable: '二级检索（网络百科）不可用',
}

async function load() {
  if (!props.documentId) return
  busy.value = true; error.value = ''
  try {
    run.value = await getReasonableness(props.documentId)
    info.value = run.value ? '上次审查 · ' + new Date(run.value.scored_at * 1000).toLocaleString('zh-CN') : '尚未审查，可运行一次。'
  } catch (caught) { error.value = (caught as Error).message }
  finally { busy.value = false }
}

async function execute() {
  if (!props.documentId) return
  busy.value = true; error.value = ''; info.value = ''
  try {
    run.value = await runReasonableness(props.documentId)
    info.value = '审查完成 · ' + run.value.grade + ' · ' + run.value.total_score + ' 分'
  } catch (caught) { error.value = (caught as Error).message }
  finally { busy.value = false }
}

async function decide(item: ReasonablenessFinding, status: string) {
  try {
    const saved = await decideReasonablenessFinding(item.id, status)
    item.review_status = saved.review_status
  } catch (caught) { error.value = (caught as Error).message }
}

function escapeHtml(value: string) {
  return (value ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c] as string))
}
// 仅「高度错误嫌疑」的红色提示：取其 evidence 引用片段，在正文里标记为红色。
const redFragments = computed(() => {
  const out = new Set<string>()
  for (const finding of run.value?.findings ?? []) {
    if (finding.severity !== 'red') continue
    for (const item of (finding.evidence ?? []) as Array<{ quote?: string }>) {
      if (item?.quote) out.add(item.quote)
    }
  }
  return Array.from(out).sort((a, b) => b.length - a.length)
})
function highlightDocument(text: string) {
  let html = escapeHtml(text || '')
  const reds = redFragments.value
  for (const fragment of reds) {
    const esc = escapeHtml(fragment)
    html = html.split(esc).join('<mark class="red-hit">' + esc + '</mark>')
  }
  const terms = Array.from(new Set((run.value?.terms ?? []).filter(t => !t.negated).map(t => t.std_term).filter(Boolean)))
    .filter(term => !reds.includes(term))
  terms.sort((a, b) => b.length - a.length)
  for (const term of terms) {
    const fragment = escapeHtml(term)
    html = html.split(fragment).join('<mark class="term-hit">' + fragment + '</mark>')
  }
  return html
}
function highlightGuideline(item: ReasonablenessGuideline) {
  let html = escapeHtml(item.parent_content || '')
  for (const raw of item.matched_child_texts ?? []) {
    const fragment = escapeHtml((raw || '').trim())
    if (fragment) html = html.split(fragment).join('<mark class="rag-hit">' + fragment + '</mark>')
  }
  return html
}

watch(() => props.documentId, () => { run.value = null; info.value = ''; error.value = ''; void load() })
onMounted(() => { if (props.documentId) void load() })
</script>

<template>
  <div class="reason-panel">
    <!-- 高亮信息：置顶展开 -->
    <section class="reason-highlight">
      <div class="section-heading"><h3>高亮信息</h3>
        <span v-if="run" class="badge" :class="run.grade === '存疑' ? 'badge-amber' : 'badge-mint'">{{ run.grade }} · {{ run.total_score }}</span></div>
      <p v-if="run && run.terms.length" class="reason-terms">病名：
        <span v-for="t in run.terms" :key="t.id" class="reason-chip" :class="t.negated ? 'negated' : ''">{{ t.std_term }}</span></p>
      <div v-if="run && document" class="reason-preview">
        <div v-for="part in document.sections" :key="part.id"><strong>{{ part.title }}：</strong>
          <span v-html="highlightDocument(part.text)"></span></div>
      </div>
      <div v-if="run && run.guidelines.length" class="reason-guidelines-open">
        <div v-for="g in run.guidelines" :key="g.id" class="reason-guideline">
          <div class="reason-guideline-head"><span class="badge badge-blue">{{ g.relevance_label }} {{ g.relevance }}</span>
            <span class="badge badge-neutral">{{ g.heading_path || g.doc_id || '指南' }}</span>
            <span class="badge badge-neutral">命中子块 {{ g.matched_child_ids.length }} 段（标红）</span></div>
          <p class="muted" v-html="highlightGuideline(g)"></p>
        </div>
      </div>
      <p v-if="run && (run.no_evidence || !run.guidelines.length)" class="reason-noev">未检索到达到相似度阈值的指南依据 —— 本项回答「不知道」（不臆断）。</p>
      <p v-if="!run" class="muted">运行「审查病历」后在此展开高亮信息。</p>
    </section>

    <!-- 审查结论 -->
    <section class="reason-result">
      <div class="section-heading"><h3>审查病历</h3>
        <button class="text-button" :disabled="busy || !documentId" @click="execute">{{ busy ? '审查中…' : (run ? '重新审查' : '运行审查') }}</button></div>
      <p v-if="info" class="muted">{{ info }}</p>
      <p v-if="error" class="reason-error" role="alert">{{ error }}</p>
      <p v-if="run?.degraded" class="reason-degrade">降级：{{ (run.degrade_reason || '').split(',').filter(Boolean).map(c => degradeLabels[c] || c).join('、') }}</p>
      <div v-if="run" class="reason-factors">
        <div v-for="f in run.factor_scores" :key="f.factor" class="reason-factor">
          <span class="reason-factor-name">{{ factorLabels[f.factor] || f.factor }}</span>
          <span class="reason-bar"><span :style="{ width: f.score + '%' }" :class="f.score < 60 ? 'low' : f.score < 85 ? 'mid' : 'high'"></span></span>
          <span class="reason-factor-score">{{ f.score }}</span>
        </div>
      </div>
    </section>

    <!-- 分级提示 -->
    <section class="reason-findings">
      <article v-for="item in run?.findings ?? []" :key="item.id" class="reason-finding" :class="'sev-' + item.severity">
        <div class="reason-finding-head"><span class="badge" :class="item.severity === 'red' ? 'badge-amber' : item.severity === 'yellow' ? 'badge-neutral' : 'badge-mint'">{{ severityLabel[item.severity] }}</span>
          <span class="badge badge-neutral">{{ factorLabels[item.factor] || item.factor }}</span></div>
        <p class="reason-finding-msg">{{ item.message }}</p>
        <p v-if="item.suggestion" class="reason-finding-sug">建议：{{ item.suggestion }}</p>
        <div v-if="item.review_status === 'open'" class="reason-finding-actions">
          <button class="text-button" @click="decide(item, 'acknowledged')">已知情</button>
          <button class="text-button" @click="decide(item, 'not_applicable')">不适用</button>
        </div>
        <p v-else class="muted">已处理：{{ item.review_status === 'acknowledged' ? '已知情' : '不适用' }}</p>
      </article>
      <p v-if="run && !run.findings.length" class="muted">未发现明显问题。</p>
    </section>
  </div>
</template>

<style scoped>
.reason-panel { display: flex; flex-direction: column; gap: 12px; padding: 10px 12px; }
.reason-highlight { border: 1px solid var(--line, #e3e3e3); border-radius: 8px; padding: 8px 10px; background: #fffdf7; }
.reason-result { border: 1px solid var(--line, #e3e3e3); border-radius: 8px; padding: 8px 10px; }
.reason-error { color: #c0392b; }
.reason-degrade { color: #8a6d3b; background: #fcf8e3; border-radius: 6px; padding: 6px 8px; font-size: 12px; }
.reason-noev { color: #8a6d3b; background: #fdf3d7; border-radius: 6px; padding: 6px 8px; font-size: 12px; }
.reason-factors { display: flex; flex-direction: column; gap: 4px; margin: 8px 0; }
.reason-factor { display: grid; grid-template-columns: 96px 1fr 32px; align-items: center; gap: 6px; font-size: 12px; }
.reason-bar { background: #eef1f5; border-radius: 4px; height: 8px; overflow: hidden; }
.reason-bar > span { display: block; height: 100%; }
.reason-bar .high { background: #2ecc71; } .reason-bar .mid { background: #f1c40f; } .reason-bar .low { background: #e74c3c; }
.reason-factor-score { text-align: right; color: #6b7480; }
.reason-findings { display: flex; flex-direction: column; gap: 8px; }
.reason-finding { border: 1px solid var(--line, #e3e3e3); border-left: 3px solid #95a5a6; border-radius: 6px; padding: 8px 10px; }
.reason-finding.sev-red { border-left-color: #e74c3c; } .reason-finding.sev-yellow { border-left-color: #f1c40f; } .reason-finding.sev-green { border-left-color: #2ecc71; }
.reason-finding-head { display: flex; gap: 6px; margin-bottom: 4px; flex-wrap: wrap; }
.reason-finding-msg { margin: 0 0 4px; line-height: 1.5; }
.reason-finding-sug { margin: 0 0 4px; color: #2f6fed; font-size: 12px; }
.reason-finding-actions { display: flex; gap: 10px; }
.reason-preview { margin: 6px 0; line-height: 1.7; font-size: 13px; }
.reason-guidelines-open { display: flex; flex-direction: column; gap: 8px; margin-top: 6px; }
.reason-guideline { border: 1px solid var(--line, #e3e3e3); border-radius: 6px; padding: 8px 10px; }
.reason-guideline-head { display: flex; gap: 6px; margin-bottom: 4px; flex-wrap: wrap; }
.reason-guideline p { margin: 0; line-height: 1.5; max-height: 220px; overflow: auto; }
.reason-terms { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; font-size: 13px; margin: 4px 0; }
.reason-chip { background: #eef3ff; color: #2f6fed; border-radius: 10px; padding: 1px 8px; font-size: 12px; }
.reason-chip.negated { background: #f2f2f2; color: #8a8f98; text-decoration: line-through; }
/* 病名/RAG 命中为「信息性」高亮（非错误）；仅 red-hit 代表高度错误嫌疑 */
:deep(.term-hit) { background: #e8f0ff; color: #1c43c6; border-radius: 3px; padding: 0 2px; }
:deep(.rag-hit) { background: #fff4d6; color: #8a6d3b; border-radius: 3px; padding: 0 2px; }
:deep(.red-hit) { background: #ffe3e3; color: #c0392b; font-weight: 600; border-radius: 3px; padding: 0 2px; }
</style>
