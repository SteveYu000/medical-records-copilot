<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, shallowRef } from 'vue'
import { Editor, EditorContent } from '@tiptap/vue-3'
import StarterKit from '@tiptap/starter-kit'
import { closeHistory, isHistoryTransaction } from '@tiptap/pm/history'
import { api, json } from '../api'
import AudioPlayback from '../audio/AudioPlayback.vue'
import { CompletionCoordinator } from './coordinator'
import { GhostExtension, ghostKey } from './ghost'
import type { Candidate, ClinicalDocument, CompletionResult, Fact, FactsView, SectionId } from './types'

const props = defineProps<{ encounterId: string; roundId?: string; confirmedRevisionId?: string | null; provider: string }>()
const emit = defineEmits<{ dirty: [value: boolean] }>()
const facts = ref<FactsView>({ items: [], version: 0, snapshot: null })
const selectedFacts = ref<string[]>([])
const statement = ref('')
const factSection = ref<SectionId>('objective')
const concept = ref('意识状态')
const subject = ref('patient')
const temporal = ref('current')
const polarity = ref('unknown')
const certainty = ref('certain')
const eventState = ref('observed')
const busy = ref(false)
const error = ref('')
const hint = ref('')
const documentType = ref('rounds')
const documents = ref<{ id: string; document_type: string; revision: number }[]>([])
const document = ref<ClinicalDocument | null>(null)
const sectionId = ref<SectionId>('subjective')
const termVersion = ref(0)
const dirty = ref(false)
const editor = shallowRef<Editor>()
const ghost = ref<CompletionResult | null>(null)
const candidateResult = ref<CompletionResult | null>(null)
const activeCandidate = ref(-1)
const accepting = ref(false)
const playedFact = ref<Fact>()
const sectionNames: Record<SectionId, string> = { subjective: '主诉与症状', objective: '查体', assessment: '评估',
  plan: '计划', history: '既往史', course: '病程摘要' }
const section = computed(() => document.value?.sections.find(s => s.id === sectionId.value))
const items = computed(() => candidateResult.value?.candidates ?? [])
let coordinator: CompletionCoordinator | undefined
let loading = false
let accepted: { id: string; candidateId: string; text: string }[] = []

function markDirty(value: boolean) { dirty.value = value; emit('dirty', value) }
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
async function action(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; error.value = ''; coordinator?.cancel()
  try { await task() } catch (caught) { error.value = (caught as Error).message }
  finally { busy.value = false }
}
async function loadFacts() {
  facts.value = await api<FactsView>(`/encounters/${props.encounterId}/facts`)
  selectedFacts.value = facts.value.snapshot?.facts.map(f => f.id) ?? []
}
async function addFact() {
  const added = await api<Fact>(`/encounters/${props.encounterId}/facts`, json('POST', {
    statement: statement.value, section: factSection.value, concept: concept.value, subject: subject.value,
    temporal: temporal.value, polarity: polarity.value, certainty: certainty.value, event_state: eventState.value,
  }))
  facts.value.items.unshift(added); statement.value = ''
}
async function decideFact(fact: Fact, status: string) {
  const decided = await api<Fact>(`/facts/${fact.id}/decision`, json('POST', { status }))
  Object.assign(fact, decided)
  if (status === 'confirmed' && !selectedFacts.value.includes(fact.id)) selectedFacts.value.push(fact.id)
}
async function extract() {
  await api(`/rounds/${props.roundId}/fact-extractions`, json('POST', { revision_id: props.confirmedRevisionId }))
  await loadFacts()
}
async function publishFacts() {
  await api('/fact-snapshots', json('POST', { encounter_id: props.encounterId,
    expected_version: facts.value.version, fact_ids: selectedFacts.value }))
  await loadFacts()
  hint.value = '已发布事实快照。请绑定最新快照并保存病历后测试续写。'
}
async function listDocuments() {
  documents.value = await api(`/encounters/${props.encounterId}/documents`)
}
async function createDocument() {
  const created = await api<ClinicalDocument>(`/encounters/${props.encounterId}/documents`,
    json('POST', { document_type: documentType.value, client_key: crypto.randomUUID() }))
  openDocument(created); await listDocuments()
}
async function loadDocument(id: string) {
  openDocument(await api<ClinicalDocument>(`/documents/${id}`))
}
function openDocument(value: ClinicalDocument) {
  coordinator?.dispose(); editor.value?.destroy(); editor.value = undefined
  document.value = value; sectionId.value = value.sections[0]!.id
  accepted = []; markDirty(false)
  coordinator = new CompletionCoordinator(value.id, {
    context: () => {
      const instance = editor.value
      const doc = document.value
      if (!instance || !doc || !instance.isFocused || !instance.state.selection.empty) return null
      const { from } = instance.state.selection
      // The text around the caret is bounded and uses the current unsaved editor state.
      const prefix = instance.state.doc.textBetween(0, from, '\n').slice(-8000)
      const suffix = instance.state.doc.textBetween(from, instance.state.doc.content.size, '\n').slice(0, 1000)
      return { document_revision: doc.revision, section_id: sectionId.value, prefix, suffix, cursor: from,
        snapshot_id: doc.snapshot_id, term_version: termVersion.value }
    },
    candidates: (value, ranked) => {
      // Navigation freezes the visible order, even if the model finishes afterwards.
      if (ranked && activeCandidate.value >= 0) return
      candidateResult.value = value; if (!ranked) activeCandidate.value = -1
    },
    ghost: value => {
      if (!value?.text) { clearGhost(); return }
      ghost.value = value
      editor.value?.view.dispatch(editor.value.state.tr.setMeta(ghostKey, { position: value.cursor, text: value.text }))
    },
    status: value => { hint.value = value },
    error: caught => { error.value = caught.message; hint.value = '' },
  })
  editor.value = new Editor({
    injectCSS: false,
    extensions: [StarterKit.configure({ blockquote: false, bold: false, bulletList: false, code: false,
      codeBlock: false, dropcursor: false, gapcursor: false, heading: false, horizontalRule: false,
      italic: false, link: false, listItem: false, listKeymap: false, orderedList: false, strike: false,
      underline: false, trailingNode: false }), GhostExtension],
    content: section.value!.editor_json,
    editorProps: {
      attributes: { role: 'textbox', 'aria-label': '病历测试编辑器', 'aria-multiline': 'true' },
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
      if (loading) return
      persistSection(); markDirty(true)
      accepted = accepted.filter(item => {
        if (instance.getText().includes(item.text)) return true
        void sendFeedback(item.id, isHistoryTransaction(transaction) ? 'undone' : 'modified', item.candidateId).catch(() => {})
        if (section.value && isHistoryTransaction(transaction)) section.value.bindings = section.value.bindings.filter(b => b.request_id !== item.id)
        return false
      })
      coordinator?.changed(true)
    },
    onSelectionUpdate() { if (!loading && !accepting.value) coordinator?.changed(false) },
    onFocus() { coordinator?.changed(false) },
  })
}

function changeSection(id: SectionId) {
  persistSection(); coordinator?.cancel(); accepted = []
  sectionId.value = id
  loading = true
  editor.value?.commands.setContent(section.value!.editor_json, { emitUpdate: false })
  loading = false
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
    // Validate the versions at acceptance too; an input made while this waits cancels insertion.
    await sendFeedback(result.request_id, 'accepted', candidateId)
    if (!coordinator.matches(result) || !editor.value) {
      void sendFeedback(result.request_id, 'undone', candidateId).catch(() => {}); return
    }
    clearGhost()
    const { state, view } = editor.value
    // Isolate this insertion from typing history so one undo removes exactly the accepted suggestion.
    view.dispatch(closeHistory(state.tr).insertText(text, state.selection.from - replaceChars, state.selection.from))
    view.dispatch(closeHistory(view.state.tr))
    accepted.push({ id: result.request_id, candidateId, text })
    if (!candidateId && section.value) {
      section.value.bindings.push({ request_id: result.request_id, text, fact_ids: result.fact_ids ?? [], requires_review: true })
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
async function refreshTerms() {
  termVersion.value = (await api<{ version: number }>('/terminology')).version
}
async function bindLatest() {
  await loadFacts(); await refreshTerms()
  if (document.value) { document.value.snapshot_id = facts.value.snapshot?.id ?? null; markDirty(true) }
}
async function saveDocument() {
  if (!document.value) return
  persistSection()
  const saved = await api<ClinicalDocument>(`/documents/${document.value.id}`, json('PUT', {
    expected_revision: document.value.revision, snapshot_id: document.value.snapshot_id,
    sections: document.value.sections.map(s => ({ id: s.id, editor_json: s.editor_json,
      bindings: s.bindings.map(b => ({ request_id: b.request_id, text: b.text, fact_ids: b.fact_ids, requires_review: true })) })),
  }))
  document.value = saved; markDirty(false); hint.value = '病历草稿已保存，仍需医生核对。'; await listDocuments()
}
onMounted(() => void action(async () => { await loadFacts(); await refreshTerms(); await listDocuments() }))
onUnmounted(() => { coordinator?.dispose(); editor.value?.destroy(); emit('dirty', false) })
</script>

<template>
  <fieldset>
    <legend>自动补全测试台</legend>
    <p>{{ props.provider === 'template' ? '事实模板模式：用于测试，不调用文本大模型。' : '文本模型模式：输出需通过事实与词表校验。' }}</p>
    <p>候选词最多等待 3 秒；续写可继续等待，开始输入即停止。测试编辑器只支持纯文本段落。</p>
    <p role="alert">{{ error }}</p>
    <details open>
      <summary>事实确认与快照（转写确认不会自动确认事实）</summary>
      <button :disabled="busy || !props.roundId || !props.confirmedRevisionId" @click="action(extract)">从已确认转写抽取待核对事实</button>
      <button :disabled="busy" @click="action(loadFacts)">刷新事实</button>
      <form @submit.prevent="action(addFact)">
        <label>事实原文 <input v-model="statement" maxlength="500" required aria-label="事实原文"></label>
        <label>事实章节 <select v-model="factSection"><option v-for="(title, id) in sectionNames" :key="id" :value="id">{{ title }}</option></select></label>
        <label>概念 <input v-model="concept" maxlength="80" required></label>
        <label>主体 <select v-model="subject"><option value="patient">患者</option><option value="family">家属</option><option value="other">其他</option></select></label>
        <label>时间 <select v-model="temporal"><option value="current">本次/当前</option><option value="history">既往</option><option value="future">未来</option></select></label>
        <label>极性 <select v-model="polarity"><option value="unknown">未分类</option><option value="positive">阳性/存在</option><option value="negative">阴性/不存在</option></select></label>
        <label>确定性 <select v-model="certainty"><option value="certain">明确</option><option value="suspected">疑似</option><option value="unknown">未知</option></select></label>
        <label>事件状态 <select v-model="eventState"><option value="observed">已观察/陈述</option><option value="planned">计划</option><option value="in_progress">进行中</option><option value="completed">已完成</option><option value="result">结果</option></select></label>
        <button :disabled="busy">添加待确认事实</button>
      </form>
      <ul class="facts-list"><li v-for="fact in facts.items" :key="fact.id">
        <label><input v-model="selectedFacts" type="checkbox" :value="fact.id" :disabled="fact.status !== 'confirmed'">选入快照</label>
        {{ fact.statement }} [{{ sectionNames[fact.section] }} / {{ fact.subject }} / {{ fact.temporal }} / {{ fact.event_state }} / {{ fact.status }}]
        <span v-if="fact.is_demo">（演示转写来源）</span>
        <button v-if="fact.status === 'pending'" :disabled="busy" @click="action(() => decideFact(fact, 'confirmed'))">确认事实</button>
        <button v-if="fact.status === 'pending'" :disabled="busy" @click="action(() => decideFact(fact, 'rejected'))">拒绝事实</button>
        <button v-if="fact.source.recording_id" @click="playedFact = fact">回听来源</button>
      </li></ul>
      <AudioPlayback v-if="playedFact?.source.recording_id" :key="playedFact.id" :recording-id="playedFact.source.recording_id" />
      <p>当前快照 v{{ facts.version }} / {{ facts.snapshot?.facts.length ?? 0 }} 条事实</p>
      <button :disabled="busy" @click="action(publishFacts)">发布事实快照</button>
    </details>
    <hr>
    <label>文书类型 <select v-model="documentType"><option value="rounds">查房记录</option><option value="admission">入院记录</option><option value="transfer">转科记录</option><option value="discharge">出院记录</option></select></label>
    <button :disabled="busy || dirty" @click="action(createDocument)">新建病历草稿</button>
    <label>已有草稿 <select aria-label="已有草稿" :value="document?.id ?? ''" :disabled="busy || dirty" @change="action(() => loadDocument(($event.target as HTMLSelectElement).value))">
      <option disabled value="">请选择</option><option v-for="doc in documents" :key="doc.id" :value="doc.id">{{ doc.document_type }} / v{{ doc.revision }} / {{ doc.id.slice(0, 8) }}</option>
    </select></label>
    <template v-if="document">
      <p>草稿 v{{ document.revision }} / 绑定快照 {{ document.snapshot_id?.slice(0, 8) ?? '无' }} / {{ dirty ? '有未保存修改' : '已保存' }}</p>
      <button :disabled="busy" @click="action(bindLatest)">绑定最新快照与词表</button>
      <button :disabled="busy" @click="action(saveDocument)">保存病历草稿</button>
      <button :disabled="busy" @click="action(() => loadDocument(document!.id))">重新加载并丢弃草稿修改</button>
      <label>编辑章节 <select aria-label="编辑章节" :value="sectionId" @change="changeSection(($event.target as HTMLSelectElement).value as SectionId)">
        <option v-for="part in document.sections" :key="part.id" :value="part.id">{{ part.title }}</option>
      </select></label>
      <EditorContent v-if="editor" :editor="editor" class="completion-editor" />
      <ul v-if="items.length" class="completion-candidates" aria-label="候选词">
        <li v-for="(item, index) in items" :key="item.id">
          <button :class="{ selected: index === activeCandidate }" :disabled="accepting" @mousedown.prevent @click="acceptCandidate(item)">{{ item.text }}</button>
          <small v-if="item.mutual_group"> 需医生明确选择</small>
        </li>
      </ul>
      <p role="status" aria-label="补全状态">{{ hint }}</p>
      <p v-if="ghost?.text">续写预览：{{ ghost.text }} <button :disabled="accepting" @mousedown.prevent @click="acceptGhost">接受续写</button></p>
      <p>↑↓ 选择候选，Enter 接受；候选框关闭时 Tab 接受灰色续写。Esc 关闭建议；Ctrl/Cmd+Z 撤销。</p>
      <ul><li v-for="binding in section?.bindings" :key="binding.request_id">已接受文本“{{ binding.text }}” / 来源事实 {{ binding.fact_ids.join('、') }} / 需医生核对</li></ul>
    </template>
  </fieldset>
</template>

<style>
.completion-editor .tiptap { border: 1px solid #999; background: white; min-height: 130px; padding: 8px; white-space: pre-wrap; }
.completion-editor .tiptap p { margin: 0 0 6px; }
.completion-ghost { color: #777; user-select: none; pointer-events: none; }
.completion-candidates { padding-left: 20px; }
.completion-candidates .selected { outline: 2px solid #444; }
.facts-list { max-height: 330px; overflow: auto; }
</style>

