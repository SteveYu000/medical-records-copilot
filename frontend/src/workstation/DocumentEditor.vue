<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { Editor, EditorContent } from '@tiptap/vue-3'
import StarterKit from '@tiptap/starter-kit'
import { closeHistory, isHistoryTransaction } from '@tiptap/pm/history'
import { api, json } from '../api'
import { acceptCompletion } from '../completion/client'
import { CompletionCoordinator } from '../completion/coordinator'
import { GhostExtension, ghostKey } from '../completion/ghost'
import type { Candidate, ClinicalDocument, CompletionResult, SectionId } from '../completion/types'
const props = defineProps<{ document: ClinicalDocument; sectionId: SectionId; readonly?: boolean;
  inputId?: string; label?: string }>()
const emit = defineEmits<{ error: [message: string] }>()
const document = ref<ClinicalDocument | null>(props.document)
const editor = shallowRef<Editor>()
const ghost = ref<CompletionResult | null>(null)
const candidateResult = ref<CompletionResult | null>(null)
const activeCandidate = ref(-1)
const accepting = ref(false)
const hint = ref('')
const error = ref('')
const section = computed(() => document.value?.sections.find(s => s.id === props.sectionId))
const items = computed(() => candidateResult.value?.candidates ?? [])
let coordinator: CompletionCoordinator | undefined
let accepted: { id: string; candidateId: string; text: string }[] = []
function clearGhost() {
  ghost.value = null
  if (editor.value && !editor.value.isDestroyed) editor.value.view.dispatch(editor.value.state.tr.setMeta(ghostKey, null))
}
function persistSection() {
  if (section.value && editor.value) {
    section.value.editor_json = editor.value.getJSON()
    section.value.text = editor.value.getText()
  }
}
function openDocument(value: ClinicalDocument) {
  coordinator?.dispose(); editor.value?.destroy(); editor.value = undefined
  document.value = value; accepted = []
  coordinator = new CompletionCoordinator(value.id, {
    context: () => {
      const instance = editor.value
      const doc = document.value
      if (props.readonly || !instance || !doc || !instance.isFocused || !instance.state.selection.empty) return null
      const { from } = instance.state.selection
      // The text around the caret is bounded and uses the current unsaved editor state.
      const prefix = instance.state.doc.textBetween(0, from, '\n').slice(-8000)
      const suffix = instance.state.doc.textBetween(from, instance.state.doc.content.size, '\n').slice(0, 1000)
      return { document_revision: doc.revision, section_id: props.sectionId, prefix, suffix, cursor: from,
        snapshot_id: doc.snapshot_id,
        document_sections: doc.sections.filter(s => s.id !== props.sectionId).map(s => ({ id: s.id, text: s.text.slice(0, 4000) })) }
    },
    candidates: value => {
      // Navigation freezes the visible order, even if the model finishes afterwards.
      if (value && activeCandidate.value >= 0) return
      candidateResult.value = value; if (!value) activeCandidate.value = -1
    },
    candidate: (candidate, event) => {
      const current = candidateResult.value
      if (!current || current.request_id !== event.request_id) {
        candidateResult.value = { ...event, candidates: [candidate] }
        activeCandidate.value = -1
      } else if (!(current.candidates ?? []).some(item => item.id === candidate.id)) {
        candidateResult.value = { ...current, candidates: [...(current.candidates ?? []), candidate] }
      }
    },
    ghost: value => {
      if (!value?.text) { clearGhost(); return }
      ghost.value = value
      editor.value?.view.dispatch(editor.value.state.tr.setMeta(ghostKey, { position: value.cursor, text: value.text }))
    },
    status: value => { hint.value = value; if (value) error.value = '' },
    error: caught => { error.value = caught.message; hint.value = '' },
  })
  editor.value = new Editor({
    injectCSS: false,
    editable: !props.readonly,
    extensions: [StarterKit.configure({ blockquote: false, bold: false, bulletList: false, code: false,
      codeBlock: false, dropcursor: false, gapcursor: false, heading: false, horizontalRule: false,
      italic: false, link: false, listItem: false, listKeymap: false, orderedList: false, strike: false,
      underline: false, trailingNode: false }), GhostExtension],
    content: section.value!.editor_json,
    editorProps: {
      attributes: { role: 'textbox', 'aria-label': props.label ?? '本次病历草稿', 'aria-multiline': 'true',
        ...(props.inputId ? { id: props.inputId } : {}) },
      handleKeyDown(_view, event) {
        if (event.isComposing || coordinator?.composing) return false
        if ((event.ctrlKey || event.metaKey) && !event.altKey && ['z', 'y'].includes(event.key.toLowerCase())) {
          coordinator?.cancel()
          if (accepting.value) return true
          if (event.shiftKey || event.key.toLowerCase() === 'y') editor.value?.commands.redo()
          else editor.value?.commands.undo()
          return true
        }
        if (event.key === 'Escape') { coordinator?.cancel(); return true }
        if (items.value.length && ['ArrowDown', 'ArrowUp'].includes(event.key)) {
          activeCandidate.value = (activeCandidate.value + (event.key === 'ArrowDown' ? 1 : -1) + items.value.length) % items.value.length
          return true
        }
        if (items.value.length && event.key === 'Enter' && activeCandidate.value >= 0) {
          void acceptCandidate(items.value[activeCandidate.value]!); return true
        }
        if (event.key === 'Tab' && !event.shiftKey && !items.value.length && ghost.value?.text) {
          void acceptGhost(); return true
        }
        // Before undo/redo or character input, clear decoration even if beforeinput is absent.
        if (event.key.length === 1 || ['Backspace', 'Delete', 'Enter'].includes(event.key)
          || ((event.ctrlKey || event.metaKey) && ['z', 'y', 'v', 'x'].includes(event.key.toLowerCase()))) coordinator?.cancel()
        return false
      },
      handleDOMEvents: {
        compositionstart: () => { coordinator?.compositionStart(); return false },
        compositionend: () => { queueMicrotask(() => coordinator?.compositionEnd()); return false },
        beforeinput: () => { coordinator?.cancel(); return false },
        paste: () => { coordinator?.cancel(); return false },
        cut: () => { coordinator?.cancel(); return false },
        drop: () => { coordinator?.cancel(); return false },
        blur: () => { coordinator?.cancel(); return false },
      },
    },
    onUpdate({ editor: instance, transaction }) {
      if (!transaction.docChanged) return
      persistSection()
      accepted = accepted.filter(item => {
        if (instance.getText().includes(item.text)) return true
        void sendFeedback(item.id, isHistoryTransaction(transaction) ? 'undone' : 'modified', item.candidateId).catch(() => {})
        if (section.value && isHistoryTransaction(transaction)) section.value.bindings = section.value.bindings.filter(b => b.request_id !== item.id)
        return false
      })
      coordinator?.changed(true)
    },
    onSelectionUpdate() { if (!accepting.value) coordinator?.changed(false) },
    onFocus() { coordinator?.changed(false) },
  })
}

function sendFeedback(id: string, status: string, candidateId = '') {
  return api(`/documents/${document.value!.id}/completion/${id}/feedback`, json('POST', {
    action: status, candidate_id: candidateId,
  }))
}
async function accept(result: CompletionResult, text: string, replaceChars: number, candidateId = '') {
  if (accepting.value || !editor.value || !coordinator?.matches(result)) return
  accepting.value = true
  hint.value = '正在校验并接受建议…'
  try {
    // Validate and record acceptance atomically before stopping the remaining stream.
    if (candidateId) {
      const accepted = await acceptCompletion(document.value!.id, result.request_id, candidateId)
      text = accepted.candidate.text
      replaceChars = accepted.candidate.replace_chars
    } else {
      await sendFeedback(result.request_id, 'accepted', candidateId)
    }
    if (!coordinator.matches(result) || !editor.value) {
      void sendFeedback(result.request_id, 'undone', candidateId).catch(() => {}); return
    }
    coordinator.stop(result.request_id)
    clearGhost()
    const { state, view } = editor.value
    // Isolate this insertion from typing history so one undo removes exactly the accepted suggestion.
    view.dispatch(closeHistory(state.tr).insertText(text, state.selection.from - replaceChars, state.selection.from))
    view.dispatch(closeHistory(view.state.tr))
    accepted.push({ id: result.request_id, candidateId, text })
    if (!candidateId && section.value) {
      section.value.bindings.push({ request_id: result.request_id, text, fact_ids: result.fact_ids ?? [],
        source_ids: result.source_ids ?? [], requires_review: true })
    }
    await nextTick()
  } catch (caught) { error.value = (caught as Error).message; coordinator?.cancel() }
  finally { accepting.value = false }
}
async function acceptCandidate(candidate: Candidate) {
  if (candidateResult.value) await accept(candidateResult.value, candidate.text, candidate.replace_chars, candidate.id)
}
async function acceptGhost() {
  if (ghost.value?.text) await accept(ghost.value, ghost.value.text, 0)
}

watch(() => props.document, value => { coordinator?.cancel(); document.value = value })
watch(() => props.readonly, value => {
  coordinator?.cancel(); editor.value?.setEditable(!value, false)
  if (!value) coordinator?.changed(false)
})
watch(error, value => { if (value) emit('error', value) })
onMounted(() => openDocument(props.document))
onUnmounted(() => { coordinator?.dispose(); editor.value?.destroy() })
defineExpose({ flush: persistSection, cancel: () => coordinator?.cancel() })
</script>
<template>
  <div class="document-editor">
    <EditorContent v-if="editor" :editor="editor" class="completion-editor" />
    <ul v-if="items.length" class="completion-candidates" aria-label="候选词">
      <li v-for="(item, index) in items" :key="item.id">
        <button :class="{ selected: index === activeCandidate }" :disabled="accepting"
          @mousedown.prevent @click="acceptCandidate(item)">{{ item.text }}</button>
      </li>
    </ul>
    <div v-if="hint || ghost?.text" class="completion-status" role="status" aria-label="补全状态">
      <span>{{ hint }}</span><button v-if="ghost?.text" class="text-button" :disabled="accepting"
        @mousedown.prevent @click="acceptGhost">接受续写 · Tab</button>
    </div>
    <details v-if="ghost?.evidence_quotes?.length" class="input-footnote">
      <summary>查看续写参考原文</summary>
      <p v-for="(item, index) in ghost.evidence_quotes" :key="index">{{ item.quote }}</p>
    </details>
    <p v-if="error" class="completion-error" role="alert" aria-label="补全错误">{{ error }}</p>
    <div v-if="section?.bindings.length" class="inline-notice">
      <p v-for="binding in section.bindings" :key="binding.request_id">已接受模型续写：{{ binding.text }} · 待医生核对</p>
    </div>
  </div>
</template>

<style scoped>
.completion-error { color: #a23b3b; font: 13px/1.7 var(--font); margin: 8px 0; }
@media print { .completion-error { display: none !important; } }
</style>
