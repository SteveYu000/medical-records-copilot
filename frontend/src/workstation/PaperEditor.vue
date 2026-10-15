<script setup lang="ts">
import { ref, watch } from 'vue'
import { api, json } from '../api'
import type { ClinicalDocument } from '../completion/types'

const props = defineProps<{ document: ClinicalDocument; title: string; editable: boolean }>()
const emit = defineEmits<{ saved: [doc: ClinicalDocument] }>()

const editing = ref(false)
const busy = ref(false)
const error = ref('')
const note = ref('')
const texts = ref<Record<string, string>>({})
const date = (value: number) => new Date(value * 1000).toLocaleString('zh-CN')

function reset(doc: ClinicalDocument) {
  editing.value = false; error.value = ''; busy.value = false
  note.value = doc.pending_note ?? ''
  texts.value = Object.fromEntries(doc.sections.map(s => [s.id, s.text ?? '']))
}
watch(() => props.document, reset, { immediate: true, deep: false })

function textToTiptap(text: string) {
  const lines = (text ?? '').split('\n')
  return { type: 'doc', content: lines.map(line => line
    ? { type: 'paragraph', content: [{ type: 'text', text: line }] }
    : { type: 'paragraph' }) }
}

function start() { reset(props.document); editing.value = true }
function cancel() { editing.value = false; error.value = '' }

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
    editing.value = false
    emit('saved', saved)
  } catch (caught) {
    error.value = (caught as Error).message
  } finally { busy.value = false }
}
</script>

<template>
  <div class="paper-editor">
    <div class="course-heading"><strong>{{ date(document.updated_at ?? 0) }}</strong><b>{{ title }}</b></div>
    <template v-if="!editing">
      <p v-for="part in document.sections" :key="part.id"><strong>{{ part.title }}：</strong>{{ part.text || '［本次未记录］' }}</p>
      <div v-if="document.pending_note" class="paper-note">未处理事项：{{ document.pending_note }}</div>
      <div v-if="editable" class="paper-edit-bar">
        <button class="text-button" @click="start">编辑本文书</button>
        <span class="muted">可直接修改本次病历正文，保存为大一个修订版本。</span>
      </div>
    </template>
    <template v-else>
      <div v-for="part in document.sections" :key="part.id" class="paper-edit-section">
        <label><strong>{{ part.title }}：</strong></label>
        <textarea v-model="texts[part.id]" rows="3" maxlength="8000" :disabled="busy"
          :aria-label="part.title" placeholder="［本次未记录］"></textarea>
      </div>
      <div class="paper-edit-section">
        <label for="paper-pending-note"><strong>未处理事项：</strong></label>
        <textarea id="paper-pending-note" v-model="note" rows="2" maxlength="2000" :disabled="busy"></textarea>
      </div>
      <div class="paper-edit-bar">
        <button class="button button-primary" :disabled="busy" @click="save">{{ busy ? '保存中…' : '保存' }}</button>
        <button class="button button-secondary" :disabled="busy" @click="cancel">取消</button>
      </div>
      <p v-if="error" class="paper-edit-error" role="alert">{{ error }}</p>
    </template>
  </div>
</template>

<style scoped>
.paper-edit-bar { display: flex; align-items: center; gap: 10px; margin: 8px 0; }
.paper-edit-section { margin: 6px 0; }
.paper-edit-section label { display: block; margin-bottom: 2px; }
.paper-edit-section textarea { width: 100%; box-sizing: border-box; font: inherit; line-height: 1.6;
  padding: 6px 8px; border: 1px solid var(--line, #d9d9d9); border-radius: 6px; resize: vertical; }
.paper-edit-error { color: #c0392b; }
</style>
