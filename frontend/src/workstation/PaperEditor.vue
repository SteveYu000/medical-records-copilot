<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { api, getReasonableness, json, runReasonableness, type ReasonablenessRun } from '../api'
import { suggest } from '../completion/suggest'
import type { ClinicalDocument, SectionId } from '../completion/types'

const props = defineProps<{ document: ClinicalDocument; title: string; editable: boolean }>()
const emit = defineEmits<{ saved: [doc: ClinicalDocument] }>()

const busy = ref(false)
const error = ref('')
const note = ref('')
const texts = ref<Record<string, string>>({})
const date = (value: number) => new Date(value * 1000).toLocaleString('zh-CN')

// 病历检查（合理度审查）
const review = ref<ReasonablenessRun | null>(null)
const reviewBusy = ref(false)
const reviewError = ref('')
const reviewInfo = ref('')

// 上下文补全状态（按当前章节）
const sugSection = ref<SectionId | ''>('')
const sugItems = ref<string[]>([])
const sugActive = ref(-1)
const sugStart = ref(0)
const sugEnd = ref(0)

function reset(doc: ClinicalDocument) {
  error.value = ''; busy.value = false
  note.value = doc.pending_note ?? ''
  texts.value = Object.fromEntries(doc.sections.map(s => [s.id, s.text ?? '']))
  clearSuggestions()
}
watch(() => props.document, reset, { immediate: true, deep: false })

async function loadReview() {
  reviewError.value = ''
  try {
    review.value = await getReasonableness(props.document.id)
    reviewInfo.value = review.value ? '上次检查 · ' + new Date(review.value.scored_at * 1000).toLocaleString('zh-CN') : '尚未检查，可运行一次。'
  } catch (caught) { reviewError.value = (caught as Error).message }
}
watch(() => props.document.id, () => { review.value = null; void loadReview() }, { immediate: true })

async function runReview() {
  reviewBusy.value = true; reviewError.value = ''; reviewInfo.value = ''
  try {
    review.value = await runReasonableness(props.document.id)
    reviewInfo.value = '检查完成 · ' + review.value.grade + ' · ' + review.value.total_score + ' 分'
  } catch (caught) { reviewError.value = (caught as Error).message }
  finally { reviewBusy.value = false }
}

function escapeHtml(value: string) {
  return (value ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c] as string))
}
function highlightTerms(text: string) {
  let html = escapeHtml(text || '')
  const terms = Array.from(new Set((review.value?.terms ?? []).filter(t => !t.negated).map(t => t.std_term).filter(Boolean)))
  terms.sort((a, b) => b.length - a.length)
  for (const term of terms) {
    const fragment = escapeHtml(term)
    html = html.split(fragment).join('<mark class="term-hit">' + fragment + '</mark>')
  }
  return html
}
const previewText = (id: SectionId) => (props.editable ? (texts.value[id] ?? '') : (props.document.sections.find(s => s.id === id)?.text ?? ''))

const dirty = computed(() => {
  if (!props.editable) return false
  if (note.value !== (props.document.pending_note ?? '')) return true
  return props.document.sections.some(s => (texts.value[s.id] ?? '') !== (s.text ?? ''))
})

function clearSuggestions() { sugSection.value = ''; sugItems.value = []; sugActive.value = -1 }

function textToTiptap(text: string) {
  const lines = (text ?? '').split('\n')
  return { type: 'doc', content: lines.map(line => line
    ? { type: 'paragraph', content: [{ type: 'text', text: line }] }
    : { type: 'paragraph' }) }
}

function onInput(id: SectionId, event: Event) {
  const el = event.target as HTMLTextAreaElement
  const result = suggest(id, el.value, el.selectionStart ?? el.value.length)
  if (!result.items.length) { clearSuggestions(); return }
  sugSection.value = id; sugItems.value = result.items
  sugActive.value = -1; sugStart.value = result.start; sugEnd.value = result.end
}

function onKeydown(id: SectionId, event: KeyboardEvent) {
  if (sugSection.value !== id || !sugItems.value.length) return
  if (event.key === 'ArrowDown') { event.preventDefault(); sugActive.value = (sugActive.value + 1) % sugItems.value.length }
  else if (event.key === 'ArrowUp') { event.preventDefault(); sugActive.value = (sugActive.value - 1 + sugItems.value.length) % sugItems.value.length }
  else if (event.key === 'Escape') { event.preventDefault(); clearSuggestions() }
  else if (event.key === 'Enter' || event.key === 'Tab') { event.preventDefault(); void accept(id) }
}

async function accept(id: SectionId) {
  const item = sugItems.value[sugActive.value >= 0 ? sugActive.value : 0]
  if (!item) return
  const value = texts.value[id] ?? ''
  const caret = sugStart.value + item.length
  texts.value[id] = value.slice(0, sugStart.value) + item + value.slice(sugEnd.value)
  clearSuggestions()
  await nextTick()
  const el = document.getElementById('paper-edit-' + id) as HTMLTextAreaElement | null
  if (el) { el.focus(); el.setSelectionRange(caret, caret) }
}

async function save() {
  busy.value = true; error.value = ''
  try {
    const saved = await api<ClinicalDocument>('/documents/' + props.document.id, json('PUT', {
      expected_revision: props.document.revision,
      snapshot_id: props.document.snapshot_id,
      pending_note: note.value,
      sections: props.document.sections.map(s => ({
        id: s.id, editor_json: textToTiptap(texts.value[s.id] ?? ''), bindings: s.bindings,
      })),
    }))
    emit('saved', saved)
  } catch (caught) {
    error.value = (caught as Error).message
  } finally { busy.value = false }
}
</script>

<template>
  <div class="paper-editor">
    <div class="course-heading"><strong>{{ date(document.updated_at ?? 0) }}</strong><b>{{ title }}</b></div>
    <template v-if="editable">
      <p class="paper-edit-hint muted">可直接修改下方正文；支持上下文补全（↑↓ 选择 · Enter/Tab 接受 · Esc 关闭），保存为新的修订版本。</p>
      <div v-for="part in document.sections" :key="part.id" class="paper-edit-section">
        <label :for="'paper-edit-' + part.id"><strong>{{ part.title }}：</strong></label>
        <textarea :id="'paper-edit-' + part.id" v-model="texts[part.id]" rows="3" maxlength="8000" :disabled="busy"
          role="combobox" :aria-expanded="sugSection === part.id && sugItems.length > 0"
          :aria-controls="'paper-sug-' + part.id" aria-autocomplete="list"
          placeholder="［本次未记录］"
          @input="onInput(part.id, $event)" @keydown="onKeydown(part.id, $event)"
          @blur="clearSuggestions"></textarea>
        <ul v-if="sugSection === part.id && sugItems.length" :id="'paper-sug-' + part.id"
          class="paper-suggestions" role="listbox" aria-label="补全建议">
          <li v-for="(item, index) in sugItems" :key="item" role="option" :aria-selected="index === sugActive">
            <button type="button" :class="{ selected: index === sugActive }" :disabled="busy"
              @mousedown.prevent @click="accept(part.id)">{{ item }}</button>
          </li>
        </ul>
      </div>
      <div class="paper-edit-section">
        <label for="paper-pending-note"><strong>未处理事项：</strong></label>
        <textarea id="paper-pending-note" v-model="note" rows="2" maxlength="2000" :disabled="busy"></textarea>
      </div>
      <div class="paper-edit-bar">
        <button class="button button-primary" :disabled="busy || !dirty" @click="save">{{ busy ? '保存中…' : '保存本次病历' }}</button>
        <button class="button button-secondary" :disabled="busy || !dirty" @click="reset(document)">放弃修改</button>
        <span class="muted">{{ dirty ? '有未保存修改' : '已与服务器一致' }}</span>
      </div>
      <p v-if="error" class="paper-edit-error" role="alert">{{ error }}</p>
    </template>
    <template v-else>
      <p v-for="part in document.sections" :key="part.id"><strong>{{ part.title }}：</strong>{{ part.text || '［本次未记录］' }}</p>
      <div v-if="document.pending_note" class="paper-note">未处理事项：{{ document.pending_note }}</div>
    </template>

    <section class="paper-review">
      <div class="paper-review-head">
        <h3>病历检查</h3>
        <span v-if="review" class="badge" :class="review.grade === '存疑' ? 'badge-amber' : 'badge-mint'">{{ review.grade }} · {{ review.total_score }}</span>
        <button class="text-button" :disabled="reviewBusy" @click="runReview">{{ reviewBusy ? '检查中…' : (review ? '重新检查' : '运行检查') }}</button>
      </div>
      <p v-if="reviewInfo" class="muted">{{ reviewInfo }}</p>
      <p v-if="reviewError" class="paper-edit-error" role="alert">{{ reviewError }}</p>
      <template v-if="review">
        <p v-if="review.degraded" class="muted">限制：{{ review.degrade_reason }}</p>
        <ul class="paper-review-findings">
          <li v-for="item in review.findings" :key="item.id" :class="'sev-' + item.severity">
            <span class="badge badge-neutral">{{ item.severity }}</span>
            <span>{{ item.message }}</span>
            <em v-if="item.suggestion"> · 建议：{{ item.suggestion }}</em>
          </li>
          <li v-if="!review.findings.length" class="muted">未发现明显问题。</li>
        </ul>
        <p v-if="review.no_evidence || !review.guidelines.length" class="paper-review-noev">未检索到达到相似度阈值的指南依据 —— 本项回答「不知道」（不臆断）。</p>
        <div v-if="review.terms.length" class="paper-review-terms">
          病名标红：
          <span v-for="term in review.terms" :key="term.id" class="badge badge-neutral">{{ term.std_term }}</span>
        </div>
        <div class="paper-review-preview">
          <div v-for="part in document.sections" :key="part.id">
            <strong>{{ part.title }}：</strong>
            <span v-html="highlightTerms(previewText(part.id))"></span>
          </div>
        </div>
      </template>
    </section>
  </div>
</template>

<style scoped>
.paper-edit-hint { margin: 4px 0 8px; font-size: 13px; }
.paper-edit-bar { display: flex; align-items: center; gap: 10px; margin: 8px 0; flex-wrap: wrap; }
.paper-edit-section { margin: 6px 0; position: relative; }
.paper-edit-section label { display: block; margin-bottom: 2px; }
.paper-edit-section textarea { width: 100%; box-sizing: border-box; font: inherit; line-height: 1.6;
  padding: 6px 8px; border: 1px solid var(--line, #d9d9d9); border-radius: 6px; resize: vertical; }
.paper-edit-error { color: #c0392b; }
.paper-suggestions { list-style: none; margin: 4px 0 0; padding: 4px; border: 1px solid var(--line, #d9d9d9);
  border-radius: 6px; background: #fff; box-shadow: 0 2px 8px rgba(0, 0, 0, .08); max-width: 420px; }
.paper-suggestions button { display: block; width: 100%; text-align: left; border: 0; background: none;
  padding: 4px 6px; border-radius: 4px; cursor: pointer; font: inherit; }
.paper-suggestions button.selected,
.paper-suggestions button:hover { background: #eef3ff; color: #2f6fed; }
.paper-review { margin-top: 14px; border-top: 1px dashed var(--line, #e3e3e3); padding-top: 10px; }
.paper-review-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.paper-review-head h3 { margin: 0; font-size: 15px; }
.paper-review-findings { list-style: none; margin: 8px 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.paper-review-findings li { border-left: 3px solid #95a5a6; padding: 6px 8px; background: #fafbfc; border-radius: 4px; }
.paper-review-findings li.sev-red { border-left-color: #e74c3c; }
.paper-review-findings li.sev-yellow { border-left-color: #f1c40f; }
.paper-review-findings li.sev-green { border-left-color: #2ecc71; }
.paper-review-findings em { color: #2f6fed; font-style: normal; font-size: 13px; }
.paper-review-noev { color: #8a6d3b; background: #fdf3d7; border-radius: 6px; padding: 6px 8px; font-size: 13px; }
.paper-review-terms { margin: 6px 0; display: flex; gap: 4px; flex-wrap: wrap; align-items: center; font-size: 13px; }
.paper-review-preview { margin-top: 6px; line-height: 1.7; }
:deep(.term-hit) { background: #ffe3e3; color: #c0392b; border-radius: 3px; padding: 0 2px; }
</style>
