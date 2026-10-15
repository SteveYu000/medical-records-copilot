<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import {
  decideReasonablenessFinding, getReasonableness, runReasonableness,
  type ReasonablenessFinding, type ReasonablenessGuideline, type ReasonablenessRun,
} from '../api'

const props = defineProps<{ documentId?: string }>()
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
  retrieval_unavailable: '指南检索不可用',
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

function escapeHtml(value: string) {
  return value.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c] as string))
}
function highlightGuideline(item: ReasonablenessGuideline) {
  let html = escapeHtml(item.parent_content || '')
  for (const raw of item.matched_child_texts ?? []) {
    const fragment = escapeHtml((raw || '').trim())
    if (fragment) html = html.split(fragment).join('<mark class="rag-hit">' + fragment + '</mark>')
  }
  return html
}

async function decide(finding: ReasonablenessFinding, status: string) {
  try {
    const saved = await decideReasonablenessFinding(finding.id, status)
    finding.review_status = saved.review_status
  } catch (caught) { error.value = (caught as Error).message }
}

watch(() => props.documentId, () => { run.value = null; info.value = ''; error.value = ''; void load() })
onMounted(() => { if (props.documentId) void load() })
</script>

<template>
  <div class="reason-panel">
    <div class="section-heading"><h3>病历合理性审查 · 每 5 分钟</h3>
      <span v-if="run" class="badge" :class="run.grade === '存疑' ? 'badge-amber' : 'badge-mint'">{{ run.grade }} · {{ run.total_score }}</span></div>
    <p class="input-footnote">结合既往病历与院内指南，对时间线、完整性、诊断-查体-影像一致性等给出分级提示，仅供医生核对，不阻断提交。</p>
    <button class="text-button reason-run" :disabled="busy || !documentId" @click="execute">{{ busy ? '审查中…' : '运行合理性审查' }}</button>
    <p v-if="info" class="muted">{{ info }}</p>
    <p v-if="error" class="reason-error" role="alert">{{ error }}</p>

    <template v-if="run">
      <p v-if="run.degraded" class="reason-degrade">降级：{{ (run.degrade_reason || '').split(',').filter(Boolean).map(c => degradeLabels[c] || c).join('、') }}</p>

      <div class="reason-factors">
        <div v-for="f in run.factor_scores" :key="f.factor" class="reason-factor">
          <span class="reason-factor-name">{{ factorLabels[f.factor] || f.factor }}</span>
          <span class="reason-bar"><span :style="{ width: f.score + '%' }" :class="f.score < 60 ? 'low' : f.score < 85 ? 'mid' : 'high'"></span></span>
          <span class="reason-factor-score">{{ f.score }}</span>
        </div>
      </div>

      <div class="reason-findings">
        <article v-for="item in run.findings" :key="item.id" class="reason-finding" :class="'sev-' + item.severity">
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
        <p v-if="!run.findings.length" class="muted">未发现明显问题。</p>
      </div>

      <p v-if="run.no_evidence || !run.guidelines.length" class="reason-noev">未检索到达到相似度阈值的指南依据 —— 本项回答「不知道」（不臆断）。</p>
      <details v-if="run.guidelines.length" class="reason-guidelines">
        <summary>指南依据 Top-{{ run.guidelines.length }}（父子块）</summary>
        <article v-for="g in run.guidelines" :key="g.id" class="reason-guideline">
          <div class="reason-guideline-head"><span class="badge badge-blue">{{ g.relevance_label }} {{ g.relevance }}</span>
            <span class="badge badge-neutral">{{ g.heading_path || g.doc_id || '指南' }}</span></div>
          <p class="muted" v-html="highlightGuideline(g)"></p>
          <small v-if="g.matched_child_ids.length" class="muted">命中子块 {{ g.matched_child_ids.length }} 段（已标红）{{ g.low_confidence ? ' · 评分分歧' : '' }}</small>
        </article>
      </details>

      <p v-if="run.terms.length" class="reason-terms">
        <span v-for="t in run.terms" :key="t.id" class="reason-chip" :class="t.negated ? 'negated' : ''">{{ t.std_term }}</span>
      </p>
    </template>
    <p v-else-if="!info && !error" class="muted">生成草稿后可运行一次合理性审查。</p>
  </div>
</template>

<style scoped>
.reason-panel { margin-top: 16px; border-top: 1px dashed var(--line, #e3e3e3); padding-top: 12px; }
.reason-run { margin: 4px 0; }
.reason-error { color: #c0392b; }
.reason-degrade { color: #8a6d3b; background: #fcf8e3; border-radius: 6px; padding: 6px 8px; font-size: 12px; }
.reason-noev { color: #8a6d3b; background: #fdf3d7; border-radius: 6px; padding: 6px 8px; font-size: 12px; }
.reason-factors { display: flex; flex-direction: column; gap: 4px; margin: 8px 0; }
.reason-factor { display: grid; grid-template-columns: 96px 1fr 32px; align-items: center; gap: 6px; font-size: 12px; }
.reason-bar { background: #eef1f5; border-radius: 4px; height: 8px; overflow: hidden; }
.reason-bar > span { display: block; height: 100%; }
.reason-bar .high { background: #2ecc71; } .reason-bar .mid { background: #f1c40f; } .reason-bar .low { background: #e74c3c; }
.reason-factor-score { text-align: right; color: #6b7480; }
.reason-findings { display: flex; flex-direction: column; gap: 8px; margin-top: 8px; }
.reason-finding { border: 1px solid var(--line, #e3e3e3); border-left: 3px solid #95a5a6; border-radius: 6px; padding: 8px 10px; }
.reason-finding.sev-red { border-left-color: #e74c3c; } .reason-finding.sev-yellow { border-left-color: #f1c40f; } .reason-finding.sev-green { border-left-color: #2ecc71; }
.reason-finding-head { display: flex; gap: 6px; margin-bottom: 4px; flex-wrap: wrap; }
.reason-finding-msg { margin: 0 0 4px; line-height: 1.5; }
.reason-finding-sug { margin: 0 0 4px; color: #2f6fed; font-size: 12px; }
.reason-finding-actions { display: flex; gap: 10px; }
.reason-guidelines { margin-top: 10px; }
.reason-guidelines summary { cursor: pointer; color: #6b7480; font-size: 13px; }
.reason-guideline { border: 1px solid var(--line, #e3e3e3); border-radius: 6px; padding: 8px 10px; margin-top: 8px; }
.reason-guideline-head { display: flex; gap: 6px; margin-bottom: 4px; flex-wrap: wrap; }
.reason-guideline p { margin: 0 0 4px; line-height: 1.5; max-height: 160px; overflow: auto; }
.reason-terms { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 10px; }
.reason-chip { background: #eef3ff; color: #2f6fed; border-radius: 10px; padding: 1px 8px; font-size: 12px; }
.reason-chip.negated { background: #f2f2f2; color: #8a8f98; text-decoration: line-through; }
:deep(.rag-hit) { background: #ffe3e3; color: #c0392b; border-radius: 3px; padding: 0 2px; }
</style>
