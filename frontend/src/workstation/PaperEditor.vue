<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, json } from '../api'
import DocumentEditor from './DocumentEditor.vue'
import type { ClinicalDocument, SectionId } from '../completion/types'

const props = defineProps<{ document: ClinicalDocument; title: string; editable: boolean; readonly?: boolean }>()
const emit = defineEmits<{ saved: [doc: ClinicalDocument]; dirty: [value: boolean]; busy: [value: boolean] }>()

const busy = ref(false)
const error = ref('')
const note = ref('')
const draftDocument = ref<ClinicalDocument>(copyDocument(props.document))
const editorEpoch = ref(0)
const termVersion = ref(0)
const termsReady = ref(false)
const termsController = new AbortController()
const editors = new Map<SectionId, InstanceType<typeof DocumentEditor>>()
const date = (value: number) => new Date(value * 1000).toLocaleString('zh-CN')

function copyDocument(doc: ClinicalDocument): ClinicalDocument { return JSON.parse(JSON.stringify(doc)) }
function cancelCompletions() { editors.forEach(editor => editor.cancel()) }
function registerEditor(id: SectionId, value: unknown) {
  if (value) editors.set(id, value as InstanceType<typeof DocumentEditor>)
  else editors.delete(id)
}
function reset(doc: ClinicalDocument) {
  cancelCompletions()
  error.value = ''; busy.value = false
  note.value = doc.pending_note ?? ''
  draftDocument.value = copyDocument(doc)
  editorEpoch.value++
}
watch(() => props.document, reset, { immediate: true })

const dirty = computed(() => props.editable && (
  note.value !== (props.document.pending_note ?? '') ||
  draftDocument.value.sections.some(section => {
    const saved = props.document.sections.find(part => part.id === section.id)
    return section.text !== saved?.text || JSON.stringify(section.bindings) !== JSON.stringify(saved?.bindings)
  })
))
watch(dirty, value => emit('dirty', value), { immediate: true, flush: 'sync' })
watch(busy, value => emit('busy', value), { flush: 'sync' })
watch(() => props.readonly, value => { if (value) cancelCompletions() })
onMounted(async () => {
  try {
    const terms = await api<{ version: number }>('/terminology', { signal: termsController.signal })
    termVersion.value = terms.version; termsReady.value = true
  } catch (caught) {
    if (!termsController.signal.aborted) error.value = '补全词表加载失败：' + (caught as Error).message
  }
})
onUnmounted(() => {
  termsController.abort(); cancelCompletions()
  emit('dirty', false); emit('busy', false)
})

async function save() {
  if (busy.value) throw new Error('正文正在保存，请稍后再切换')
  cancelCompletions()
  editors.forEach(editor => editor.flush())
  if (!dirty.value) return
  busy.value = true; error.value = ''
  try {
    const saved = await api<ClinicalDocument>('/documents/' + props.document.id, json('PUT', {
      expected_revision: props.document.revision,
      snapshot_id: draftDocument.value.snapshot_id,
      pending_note: note.value,
      sections: draftDocument.value.sections.map(section => ({
        id: section.id, editor_json: section.editor_json, bindings: section.bindings,
      })),
    }))
    reset(saved)
    emit('saved', saved)
  } catch (caught) {
    error.value = (caught as Error).message
    throw caught
  } finally { busy.value = false }
}
function saveFromButton() { void save().catch(() => {}) }

defineExpose({ save })
</script>

<template>
  <div class="paper-editor">
    <div class="course-heading"><strong>{{ date(document.updated_at ?? 0) }}</strong><b>{{ title }}</b></div>
    <template v-if="editable">
      <p class="paper-edit-hint muted">正文支持候选词和灰色续写：↑↓ 选择 · Enter 接受候选 · Tab 接受续写 · Esc 关闭 · Ctrl/Cmd+Z 撤销。</p>
      <p class="paper-edit-hint muted">候选词最多等待 3 秒；灰色续写使用已确认事实，继续输入时停止。</p>
      <p v-if="readonly && !busy" class="paper-edit-hint muted">请先完成当前操作并保存助手区修改，再编辑正文。</p>
      <div v-for="part in draftDocument.sections" :key="part.id" class="paper-edit-section">
        <label :for="'paper-edit-' + part.id"><strong>{{ part.title }}：</strong></label>
        <DocumentEditor :key="document.id + '/' + editorEpoch + '/' + part.id"
          :ref="value => registerEditor(part.id, value)" :document="draftDocument" :single-section="part.id"
          :input-id="'paper-edit-' + part.id" :label="part.title" :term-version="termVersion"
          :active="termsReady && !busy && !readonly" :readonly="busy || readonly" @error="error = $event" />
      </div>
      <div class="paper-edit-section">
        <label for="paper-pending-note"><strong>未处理事项：</strong></label>
        <textarea id="paper-pending-note" v-model="note" rows="2" maxlength="2000" :disabled="busy || readonly"></textarea>
      </div>
      <div class="paper-edit-bar">
        <button class="button button-primary" :disabled="busy || readonly || !dirty" @click="saveFromButton">{{ busy ? '保存中…' : '保存本次病历' }}</button>
        <button class="button button-secondary" :disabled="busy || !dirty" @click="reset(document)">放弃修改</button>
        <span class="muted">{{ dirty ? '有未保存修改' : '已与服务器一致' }}</span>
      </div>
      <p v-if="error" class="paper-edit-error" role="alert">{{ error }}</p>
    </template>
    <template v-else>
      <p v-for="part in document.sections" :key="part.id"><strong>{{ part.title }}：</strong>{{ part.text || '［本次未记录］' }}</p>
      <div v-if="document.pending_note" class="paper-note">未处理事项：{{ document.pending_note }}</div>
    </template>
  </div>
</template>

<style scoped>
.paper-edit-hint { margin: 4px 0 8px; font-size: 13px; }
.paper-edit-bar { display: flex; align-items: center; gap: 10px; margin: 8px 0; flex-wrap: wrap; }
.paper-edit-section { margin: 6px 0; position: relative; }
.paper-edit-section label { display: block; margin-bottom: 2px; }
.paper-edit-section textarea, .paper-edit-section :deep(.completion-editor .tiptap) {
  width: 100%; box-sizing: border-box; font: inherit; line-height: 1.6;
  padding: 6px 8px; border: 1px solid var(--line, #d9d9d9); border-radius: 6px; }
.paper-edit-section textarea { resize: vertical; }
.paper-edit-section :deep(.completion-editor .tiptap) { min-height: 94px; }
.paper-edit-section :deep(.completion-editor .tiptap p) { margin: 0; }
.paper-edit-section :deep(.completion-candidates) { font: 14px/1.6 var(--font); }
.paper-edit-section :deep(.input-footnote), .paper-edit-section :deep(.inline-notice) { font: 12px/1.6 var(--font); }
.paper-edit-error { color: #c0392b; }
@media print {
  .paper-edit-hint, .paper-edit-bar, .paper-edit-error,
  .paper-edit-section :deep(.completion-ghost), .paper-edit-section :deep(.completion-candidates),
  .paper-edit-section :deep(.completion-status), .paper-edit-section :deep(.inline-notice) { display: none !important; }
  .paper-edit-section :deep(.completion-editor .tiptap) { min-height: 0; padding: 0; border: 0; }
}
</style>
