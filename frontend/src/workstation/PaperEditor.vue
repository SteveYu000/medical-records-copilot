<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { api, json } from '../api'
import { suggest } from '../completion/suggest'
import type { ClinicalDocument, SectionId } from '../completion/types'

const props = defineProps<{ document: ClinicalDocument; title: string; editable: boolean; readonly?: boolean }>()
const emit = defineEmits<{ saved: [doc: ClinicalDocument]; dirty: [value: boolean]; busy: [value: boolean] }>()

const busy = ref(false)
const error = ref('')
const note = ref('')
const texts = ref<Record<string, string>>({})
const date = (value: number) => new Date(value * 1000).toLocaleString('zh-CN')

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

const dirty = computed(() => {
  if (!props.editable) return false
  if (note.value !== (props.document.pending_note ?? '')) return true
  return props.document.sections.some(s => (texts.value[s.id] ?? '') !== (s.text ?? ''))
})
watch(dirty, value => emit('dirty', value), { immediate: true, flush: 'sync' })
watch(busy, value => emit('busy', value), { flush: 'sync' })
watch(() => props.readonly, value => { if (value) clearSuggestions() })
onUnmounted(() => { emit('dirty', false); emit('busy', false) })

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
  if (busy.value) throw new Error('正文正在保存，请稍后再切换')
  if (!dirty.value) return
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
      <p class="paper-edit-hint muted">可直接修改下方正文；支持上下文补全（↑↓ 选择 · Enter/Tab 接受 · Esc 关闭），保存为新的修订版本。</p>
      <p v-if="readonly && !busy" class="paper-edit-hint muted">请先完成当前操作并保存助手区修改，再编辑正文。</p>
      <div v-for="part in document.sections" :key="part.id" class="paper-edit-section">
        <label :for="'paper-edit-' + part.id"><strong>{{ part.title }}：</strong></label>
        <textarea :id="'paper-edit-' + part.id" v-model="texts[part.id]" rows="3" maxlength="8000" :disabled="busy || readonly"
          role="combobox" :aria-expanded="sugSection === part.id && sugItems.length > 0"
          :aria-controls="'paper-sug-' + part.id" aria-autocomplete="list"
          placeholder="［本次未记录］"
          @input="onInput(part.id, $event)" @keydown="onKeydown(part.id, $event)"
          @blur="clearSuggestions"></textarea>
        <ul v-if="sugSection === part.id && sugItems.length" :id="'paper-sug-' + part.id"
          class="paper-suggestions" role="listbox" aria-label="补全建议">
          <li v-for="(item, index) in sugItems" :key="item" role="option" :aria-selected="index === sugActive">
            <button type="button" :class="{ selected: index === sugActive }" :disabled="busy || readonly"
              @mousedown.prevent @click="accept(part.id)">{{ item }}</button>
          </li>
        </ul>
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
.paper-edit-section textarea { width: 100%; box-sizing: border-box; font: inherit; line-height: 1.6;
  padding: 6px 8px; border: 1px solid var(--line, #d9d9d9); border-radius: 6px; resize: vertical; }
.paper-edit-error { color: #c0392b; }
.paper-suggestions { list-style: none; margin: 4px 0 0; padding: 4px; border: 1px solid var(--line, #d9d9d9);
  border-radius: 6px; background: #fff; box-shadow: 0 2px 8px rgba(0, 0, 0, .08); max-width: 420px; }
.paper-suggestions button { display: block; width: 100%; text-align: left; border: 0; background: none;
  padding: 4px 6px; border-radius: 4px; cursor: pointer; font: inherit; }
.paper-suggestions button.selected,
.paper-suggestions button:hover { background: #eef3ff; color: #2f6fed; }
</style>
