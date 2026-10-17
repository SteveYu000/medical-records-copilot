<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { analyzeImaging, api, json, type Round } from '../api'
import AudioPlayback from '../audio/AudioPlayback.vue'
import type { ClinicalDocument, DocumentConfirmation, Fact, FactsView, SectionId, Snapshot } from '../completion/types'
import DocumentEditor from './DocumentEditor.vue'
import RecordingPanel from './RecordingPanel.vue'
import KnowledgePanel from './KnowledgePanel.vue'
import Icon from './Icon.vue'
import type { useWorkspace } from './useWorkspace'

const props = defineProps<{ workspace: ReturnType<typeof useWorkspace>; active?: boolean; externalEditing?: boolean; historyText?: string; historyTime?: string }>()
const emit = defineEmits<{ dirty: [value: boolean]; busy: [value: boolean]; saved: [value: ClinicalDocument];
  preview: [value: DocumentConfirmation]; 'new-record': []; 'open-round': [id: string] }>()
const { patient, currentRound, user, config, review, phase, message } = props.workspace
type Stage = 'input' | 'facts' | 'draft' | 'export'
type DocumentItem = { id: string; document_type: string; revision: number; updated_at: number; round_id: string | null }
const stages: Stage[] = ['input', 'facts', 'draft', 'export']
const stage = ref<Stage>('input')
const inputText = ref(currentRound.value?.input_text ?? '')
const localTime = (value: number) => {
  const date = new Date(value * 1000)
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}
const occurredAt = ref(localTime(currentRound.value?.occurred_at ?? currentRound.value?.created_at ?? Date.now() / 1000))
const inputDirty = ref(false)
const docDirty = ref(false)
const selectionDirty = ref(false)
const facts = ref<FactsView>({ items: [], version: 0, snapshot: null })
const selectedFacts = ref<string[]>([])
const document = ref<ClinicalDocument | null>(null)
const documentSnapshot = ref<Snapshot | null>(null)
const documents = ref<DocumentItem[]>([])
const termVersion = ref(0)
const busy = ref(false)
watch(busy, value => emit('busy', value), { flush: 'sync' })
onUnmounted(() => emit('busy', false))
const saveStatus = ref('正在加载')
const acknowledgment = ref(false)
const supplement = ref('')
const supplementSection = ref<SectionId>('objective')
const editor = ref<InstanceType<typeof DocumentEditor>>()
const expandedSource = ref('')
const versionsDialog = ref<HTMLDialogElement>()
const libraryDocument = ref<ClinicalDocument | null>(null)
const libraryConfirmations = ref<DocumentConfirmation[]>([])
const readonlyVersion = ref('')
const imagingFile = ref<File | null>(null)
const imagingKind = ref('ct')
const imagingResult = ref('')
const imagingError = ref('')
const documentEpoch = ref(0)
const pendingNote = computed({
  get: () => document.value?.pending_note ?? '',
  set: value => { if (document.value) { document.value.pending_note = value; markDocumentDirty(true) } },
})
const canWrite = computed(() => currentRound.value?.status === 'open' && currentRound.value.owner_id === user.value?.id)
const blocked = computed(() => busy.value || props.workspace.busy.value || props.externalEditing || phase.value !== 'idle' || props.workspace.dirty.value)
const currentFacts = computed(() => facts.value.items.filter(f => f.status !== 'rejected'
  && f.source.round_id === currentRound.value?.id
  && (f.source.kind !== 'round_input' || f.source.input_revision === currentRound.value?.input_revision)))
const confirmation = computed(() => !docDirty.value ? document.value?.confirmation : null)
const staleSources = computed(() => inputDirty.value || selectionDirty.value || Boolean(documentSnapshot.value && (
  documentSnapshot.value.facts.some(f => f.source.kind === 'round_input'
    && f.source.input_revision !== currentRound.value?.input_revision)
  || documentSnapshot.value.facts.length !== selectedFacts.value.length
  || documentSnapshot.value.facts.some(f => !selectedFacts.value.includes(f.id)))))
const pupilProvided = computed(() => documentSnapshot.value?.facts.some(f => f.statement.includes('瞳孔')) ?? false)
const previewText = computed(() => confirmation.value?.text ?? (document.value?.sections
  .map(s => s.title + '\n' + (s.text || '［本次未记录］')).join('\n\n') ?? ''))
const nextLabel = computed(() => ({ input: '整理本次记录', facts: '以确认事实生成草稿',
  draft: '核对并确认版本', export: confirmation.value ? '继续编辑新草稿' : '确认此版本' })[stage.value])
const sectionNames: Record<SectionId, string> = { subjective: '主诉与症状', objective: '查体',
  assessment: '评估', plan: '计划', history: '既往史', course: '病程摘要' }
const eventStates: Record<string, string> = { observed: '本次观察 / 陈述', planned: '计划', in_progress: '进行中',
  completed: '已执行未见结果', result: '结果', cancelled: '取消', ordered: '已下医嘱（系统）' }
const typeNames: Record<string, string> = { rounds: '日常病程记录', admission: '入院记录', discharge: '出院记录', transfer: '转科记录' }
const date = (value: number) => new Date(value * 1000).toLocaleString('zh-CN')

function reportDirty() {
  emit('dirty', inputDirty.value || docDirty.value || selectionDirty.value)
  saveStatus.value = inputDirty.value || docDirty.value || selectionDirty.value ? '有未保存修改' : '已保存到服务器'
}
function markInputDirty() { inputDirty.value = true; acknowledgment.value = false; reportDirty() }
function markDocumentDirty(value: boolean) {
  docDirty.value = value
  acknowledgment.value = false
  if (value && document.value) document.value.confirmation = null
  reportDirty()
}
async function action(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; message.value = ''; editor.value?.cancel()
  try { await task() } catch (error) { message.value = (error as Error).message; saveStatus.value = '操作未完成' }
  finally { busy.value = false }
}
async function loadFacts(reset = true) {
  const loaded = await api<FactsView>('/encounters/' + patient.value!.id + '/facts')
  facts.value = loaded
  const allowed = new Set(currentFacts.value.filter(f => f.status === 'confirmed').map(f => f.id))
  if (reset) selectedFacts.value = (loaded.snapshot?.facts.map(f => f.id) ?? []).filter(id => allowed.has(id))
  else selectedFacts.value = selectedFacts.value.filter(id => allowed.has(id))
}
async function loadDocuments() {
  documents.value = await api<DocumentItem[]>('/encounters/' + patient.value!.id + '/documents')
}
async function openDocument(value: ClinicalDocument) {
  document.value = value; docDirty.value = false; acknowledgment.value = false
  documentEpoch.value++
  documentSnapshot.value = value.snapshot_id ? await api<Snapshot>('/fact-snapshots/' + value.snapshot_id) : null
  const allowed = new Set(currentFacts.value.map(f => f.id))
  selectedFacts.value = documentSnapshot.value?.facts.map(f => f.id).filter(id => allowed.has(id)) ?? selectedFacts.value
  reportDirty()
}
async function saveInput() {
  if (!inputDirty.value || !currentRound.value) return
  if (!occurredAt.value || !Number.isFinite(new Date(occurredAt.value).getTime())) throw new Error('请提供有效的查房时间')
  const saved = await api<Round>('/rounds/' + currentRound.value.id + '/input', json('PUT', {
    expected_revision: currentRound.value.input_revision, text: inputText.value,
    occurred_at: new Date(occurredAt.value).toISOString(),
  }))
  currentRound.value = saved
  props.workspace.rounds.value = props.workspace.rounds.value.map(r => r.id === saved.id ? saved : r)
  inputDirty.value = false; selectedFacts.value = []; selectionDirty.value = false; acknowledgment.value = false; reportDirty()
}
async function saveDocument() {
  if (!document.value || !docDirty.value) return
  editor.value?.flush()
  const doc = document.value
  const saved = await api<ClinicalDocument>('/documents/' + doc.id, json('PUT', {
    expected_revision: doc.revision, snapshot_id: doc.snapshot_id, pending_note: doc.pending_note ?? '',
    sections: doc.sections.map(s => ({ id: s.id, editor_json: s.editor_json,
      bindings: s.bindings.map(b => ({ request_id: b.request_id, text: b.text, fact_ids: b.fact_ids, requires_review: true })) })),
  }))
  document.value = saved; docDirty.value = false; reportDirty()
  emit('saved', saved)
  await loadDocuments()
}
async function saveAll() {
  if (busy.value) throw new Error('正在处理，请稍后再保存')
  busy.value = true; editor.value?.cancel()
  try { await saveInput(); await publishSelection(); await saveDocument(); reportDirty() }
  finally { busy.value = false }
}
async function organize() {
  if (!currentRound.value) { emit('new-record'); return }
  await saveInput()
  await api('/rounds/' + currentRound.value.id + '/input-extractions',
    json('POST', { expected_revision: currentRound.value.input_revision }))
  await loadFacts()
  switchStage('facts')
  message.value = '已保留逐行原文。章节和事件状态为规则建议，请逐项核对。'
}
function factBody(fact: Fact) {
  return { statement: fact.statement, section: fact.section, concept: fact.concept, subject: fact.subject,
    temporal: fact.temporal, polarity: fact.polarity, certainty: fact.certainty, event_state: fact.event_state,
    round_id: fact.source.round_id ?? null }
}
async function updateFact(fact: Fact, field: string, value: string) {
  const body = { ...factBody(fact), [field]: value }
  if (field === 'event_state' && value === 'planned') { body.temporal = 'future'; body.section = 'plan' }
  const saved = await api<Fact>('/facts/' + fact.id, json('PUT', body))
  Object.assign(fact, saved); acknowledgment.value = false
}
async function selectFact(fact: Fact, checked: boolean) {
  if (checked && fact.status === 'pending') {
    const saved = await api<Fact>('/facts/' + fact.id + '/decision', json('POST', { status: 'confirmed' }))
    Object.assign(fact, saved)
  }
  selectedFacts.value = selectedFacts.value.filter(id => id !== fact.id)
  if (checked) selectedFacts.value.push(fact.id)
  acknowledgment.value = false; selectionDirty.value = true; reportDirty()
}
async function toggleFact(fact: Fact, event: Event) {
  const input = event.target as HTMLInputElement
  const checked = input.checked
  await action(() => selectFact(fact, checked))
  input.checked = selectedFacts.value.includes(fact.id)
}
async function publishSelection() {
  if (!selectionDirty.value) return
  const snapshot = await api<Snapshot>('/fact-snapshots', json('POST', {
    encounter_id: patient.value!.id, expected_version: facts.value.version, fact_ids: selectedFacts.value,
  }))
  facts.value.snapshot = snapshot; facts.value.version = snapshot.version
  selectionDirty.value = false; reportDirty()
}
async function rejectFact(fact: Fact) {
  await api('/facts/' + fact.id + '/decision', json('POST', { status: 'rejected' }))
  await loadFacts(false)
}
async function addSupplement() {
  if (!supplement.value.trim() || !currentRound.value) throw new Error('请先填写本次核实内容')
  await saveInput()
  const added = await api<Fact>('/encounters/' + patient.value!.id + '/facts', json('POST', {
    statement: supplement.value.trim(), section: supplementSection.value, concept: '人工补充',
    subject: 'patient', temporal: supplementSection.value === 'plan' ? 'future' : 'current',
    polarity: 'unknown', certainty: 'certain', event_state: supplementSection.value === 'plan' ? 'planned' : 'observed',
    round_id: currentRound.value.id,
  }))
  facts.value.items.unshift(added); supplement.value = ''
  message.value = '已保存人工来源，请核对后勾选。'
}
async function extractTranscript() {
  if (!review.value?.confirmation || !currentRound.value) throw new Error('请先保存并确认转写修订')
  await saveInput()
  await api('/rounds/' + currentRound.value.id + '/fact-extractions',
    json('POST', { revision_id: review.value.revision_id }))
  await loadFacts(false); switchStage('facts')
}
function onImagingFile(event: Event) {
  const input = event.target as HTMLInputElement
  imagingFile.value = input.files?.[0] ?? null; imagingError.value = ''
}
async function runImaging() {
  if (!imagingFile.value) throw new Error('请先选择影像文件')
  imagingError.value = ''
  try {
    const result = await analyzeImaging(patient.value!.id, imagingFile.value, imagingKind.value)
    imagingResult.value = result.text || '模型未返回文字结论。'
  } catch (caught) { imagingError.value = (caught as Error).message }
}
function useImaging() {
  if (!imagingResult.value) return
  inputText.value = (inputText.value ? inputText.value.replace(/\s*$/, '') + '\n' : '') + imagingResult.value
  markInputDirty(); message.value = '影像结论已填入本次输入，请核对后整理事实。'
}
async function generate() {
  if (inputDirty.value) throw new Error('本次输入已修改，请先重新整理和核对')
  if (!selectedFacts.value.length) throw new Error('请至少核对并选择一条事实')
  if (document.value?.sections.some(s => s.text.trim())) {
    // Save the current text as an immutable revision before intentional regeneration.
    if (!window.confirm('重新整理将替换当前草稿，已保存修订和确认版会保留。继续生成？')) return
    await saveDocument()
  }
  const snapshot = await api<Snapshot>('/fact-snapshots', json('POST', {
    encounter_id: patient.value!.id, expected_version: facts.value.version, fact_ids: selectedFacts.value,
  }))
  facts.value.snapshot = snapshot; facts.value.version = snapshot.version
  selectionDirty.value = false
  if (!document.value) {
    document.value = await api<ClinicalDocument>('/encounters/' + patient.value!.id + '/documents', json('POST', {
      document_type: 'rounds', client_key: crypto.randomUUID(), round_id: currentRound.value!.id,
    }))
  }
  const saved = await api<ClinicalDocument>('/documents/' + document.value.id + '/generate',
    json('POST', { expected_revision: document.value.revision, snapshot_id: snapshot.id }))
  await openDocument(saved); await loadDocuments(); switchStage('draft')
  emit('saved', saved)
  message.value = '已从确认事实整理原文草稿，未提供的信息保持空缺。'
}
function switchStage(next: Stage) {
  if ((next === 'draft' || next === 'export') && !document.value) {
    message.value = '请先核对事实并生成草稿'; return
  }
  editor.value?.flush(); editor.value?.cancel()
  acknowledgment.value = false; stage.value = next
  if (currentRound.value) sessionStorage.setItem('neuronote-stage-' + currentRound.value.id, next)
  nextTick(() => window.document.querySelector('.work-content')?.scrollTo({ top: 0 }))
}
async function nextStep() {
  if (stage.value === 'input') await organize()
  else if (stage.value === 'facts') await generate()
  else if (stage.value === 'draft') {
    if (staleSources.value) throw new Error('本次输入已修改，请先重新整理并核对事实')
    await saveDocument(); switchStage('export')
  } else if (confirmation.value) switchStage('draft')
  else {
    if (staleSources.value) throw new Error('事实来源已改变，请重新整理并核对')
    await saveDocument()
    if (!document.value || !acknowledgment.value) throw new Error('请先勾选核对声明')
    const confirmed = await api<DocumentConfirmation>('/documents/' + document.value.id + '/confirm',
      json('POST', { expected_revision: document.value.revision, acknowledged: true }))
    document.value.confirmation = confirmed
    saveStatus.value = '此版本已确认'; emit('saved', document.value)
    message.value = '确认版已保存到服务器，可预览、下载和打印。'
  }
}
async function finishRound() {
  await saveInput(); await publishSelection(); await saveDocument()
  await props.workspace.completeRound()
  message.value = '本次查房已结束。历史资料和确认版可查看，继续录入请新建记录。'
}
function previousStep() { switchStage(stages[Math.max(0, stages.indexOf(stage.value) - 1)]!) }
function download(value: DocumentConfirmation) {
  const anchor = window.document.createElement('a')
  anchor.href = '/api/documents/' + value.document_id + '/confirmations/' + value.id + '/export'
  anchor.download = 'NeuroNote_' + value.id + '_v' + value.revision + '.txt'
  window.document.body.append(anchor); anchor.click(); anchor.remove()
}
function print(value: DocumentConfirmation) {
  emit('preview', value)
  nextTick(() => window.print())
}
async function openVersions() {
  await loadDocuments()
  libraryDocument.value = null; libraryConfirmations.value = []; readonlyVersion.value = ''
  versionsDialog.value?.showModal()
}
async function inspectDocument(id: string) {
  libraryDocument.value = await api<ClinicalDocument>('/documents/' + id)
  libraryConfirmations.value = await api<DocumentConfirmation[]>('/documents/' + id + '/confirmations')
  readonlyVersion.value = libraryDocument.value.sections.map(s => s.title + '\n' + s.text).join('\n\n')
}
async function inspectRevision(number: number) {
  const revision = await api<{ sections: { title: string; text: string }[]; pending_note: string }>(
    '/documents/' + libraryDocument.value!.id + '/revisions/' + number)
  readonlyVersion.value = revision.sections.map(s => s.title + '\n' + s.text).join('\n\n')
    + '\n\n未处理事项：' + (revision.pending_note || '无另行说明')
}
async function continueDocument() {
  if (!libraryDocument.value) return
  versionsDialog.value?.close()
  if (libraryDocument.value.round_id && libraryDocument.value.round_id !== currentRound.value?.id) {
    emit('open-round', libraryDocument.value.round_id); return
  }
  await saveInput(); await publishSelection(); await saveDocument()
  await openDocument(libraryDocument.value); switchStage('draft')
}
onMounted(() => void action(async () => {
  await Promise.all([loadFacts(), loadDocuments(), api<{ version: number }>('/terminology').then(v => { termVersion.value = v.version })])
  const item = documents.value.find(d => d.round_id === currentRound.value?.id)
  if (item) await openDocument(await api<ClinicalDocument>('/documents/' + item.id))
  const previous = sessionStorage.getItem('neuronote-stage-' + currentRound.value?.id)
  if (previous && stages.includes(previous as Stage) && (document.value || ['input', 'facts'].includes(previous))) {
    stage.value = previous as Stage
  }
  reportDirty()
}))
function syncDocument(value: ClinicalDocument) {
  if (value.encounter_id !== patient.value?.id || value.round_id !== currentRound.value?.id) return
  // The center edits the same revision; keep unsaved round input and fact selection intact.
  document.value = JSON.parse(JSON.stringify(value)) as ClinicalDocument
  docDirty.value = false; acknowledgment.value = false; documentEpoch.value++
  reportDirty()
}
defineExpose({ save: saveAll, openVersions, syncDocument,
  downloadCurrent: () => confirmation.value && download(confirmation.value),
  printCurrent: () => { if (confirmation.value) print(confirmation.value); else message.value = '请先确认当前版本后打印' } })
</script>

<template>
  <div class="dock-actions">
    <button id="new-record" :disabled="blocked" @click="emit('new-record')"><Icon name="file-plus" />新建本次记录</button>
    <button :disabled="blocked" @click="action(openVersions)"><Icon name="clock" />确认版本</button>
  </div>
  <div class="work-steps" role="tablist" aria-label="查房记录阶段">
    <button v-for="(item, index) in stages" :key="item" role="tab" :aria-selected="stage === item"
      :aria-controls="'stage-' + item" :disabled="blocked" @click="switchStage(item)">
      <span>{{ String(index + 1).padStart(2, '0') }}</span>{{ ['录入','核对','编辑','确认'][index] }}
    </button>
  </div>
  <div class="work-content">
    <p v-if="externalEditing" class="inline-notice">请先保存或放弃中间正文区的修改，再操作助手草稿。</p>
    <section id="stage-input" class="stage" role="tabpanel" :hidden="stage !== 'input'">
      <div class="stage-grid"><div>
        <div class="section-heading"><h2>本次查房输入</h2><span class="badge badge-neutral">文本 / 录音</span></div>
        <label class="field-label" for="round-time">本次查房时间</label>
        <input id="round-time" v-model="occurredAt" type="datetime-local" required :disabled="blocked || !canWrite" @input="markInputDirty">
        <label class="field-label" for="round-input">口述整理或手工输入<span>每行一条记录，方便逐项核对</span></label>
        <textarea id="round-input" v-model="inputText" rows="10" maxlength="15000" :disabled="blocked || !canWrite"
          placeholder="输入本次查房内容，或在下方录音后核对转写" @input="markInputDirty"></textarea>
        <div class="input-footnote"><Icon name="mic" />录音与异步转写已接入。切到后台会结束录音段。</div>
        <details class="recording-details" :open="phase !== 'idle' || Boolean(props.workspace.currentRecording.value)">
          <summary>录音、回听与转写核对<span class="badge badge-neutral">{{ props.workspace.recordings.value.length }} 段</span></summary>
          <RecordingPanel :workspace="workspace" />
          <button class="button button-secondary" :disabled="blocked || !review?.confirmation" @click="action(extractTranscript)">从已确认转写提取事实</button>
        </details>
        <p v-if="config?.asr_provider === 'demo'" class="inline-notice">当前为演示转写，输出不代表实际识别结果；真实识别需配置 ASR。</p>
        <details class="imaging-details">
          <summary>影像输入 · 多模态影像模型<span class="badge badge-neutral">{{ imagingResult ? '已生成结论' : '未使用' }}</span></summary>
          <label class="field-label" for="imaging-file">影像文件（CT / MRI / X 光）<span>RADAR 等多模态影像模型</span></label>
          <input id="imaging-file" type="file" accept="image/*,.nii,.nii.gz,.dcm" :disabled="blocked || !canWrite" @change="onImagingFile">
          <label class="field-label">检查类型
            <select v-model="imagingKind" :disabled="blocked || !canWrite"><option value="ct">CT</option><option value="mri">MRI</option><option value="xray">X 光</option></select></label>
          <button class="button button-secondary" :disabled="blocked || !canWrite || !imagingFile" @click="action(runImaging)">调用影像模型分析</button>
          <p v-if="imagingError" class="imaging-error" role="alert">{{ imagingError }}</p>
          <div v-if="imagingResult" class="imaging-result">
            <pre>{{ imagingResult }}</pre>
            <button class="text-button" :disabled="blocked || !canWrite" @click="useImaging">填入本次输入</button>
          </div>
          <div class="inline-notice">影像结论来自多模态模型，仅供参考；核对后才写入本次输入，不自动成为事实。</div>
        </details>
      </div><aside class="reference-panel history-reference">
        <div class="small-label">上次病程 · 仅作对照</div><h3>上次资料</h3>
        <p id="history-time">{{ historyTime || '暂无可用历史病历' }}</p>
        <div id="history-text">{{ historyText || '尚未保存历史病历。不会自动填入患者病情。' }}</div>
        <div class="inline-notice">历史资料只作对照，不自动成为本次观察。</div>
      </aside></div>
    </section>
    <section id="stage-facts" class="stage" role="tabpanel" :hidden="stage !== 'facts'">
      <div class="section-heading"><div><h2>核对本次事实</h2><p class="section-description">核对原文、章节和事件状态后，勾选进入草稿的事实。</p></div>
        <span class="badge badge-blue">{{ selectedFacts.length }} / {{ currentFacts.length }} 已核对</span></div>
      <div class="inline-notice compact">原文逐条保留。规则分类仅作建议；未确认内容不会自动进入草稿。</div>
      <div v-if="!currentFacts.length" class="empty-versions">暂无本次事实，请先整理输入或提取已确认转写。</div>
      <div id="facts-list">
        <div v-for="(fact, index) in currentFacts" :key="fact.id" class="fact-row">
          <div class="fact-main"><label><input type="checkbox" :checked="selectedFacts.includes(fact.id)" :disabled="blocked || !canWrite"
            @change="toggleFact(fact, $event)"><span>{{ fact.statement }}</span></label></div>
          <div class="fact-meta"><span>{{ fact.source.kind === 'round_input' ? '本次输入第 ' + fact.source.line + ' 条' : fact.source.kind === 'manual' ? '人工补充' : '已确认转写' }}{{ fact.is_demo ? ' · 演示输出' : '' }}</span>
            <select :aria-label="'第 ' + (index + 1) + ' 条事实的事件状态'" :value="fact.event_state" :disabled="blocked || fact.status !== 'pending'"
              @change="action(() => updateFact(fact, 'event_state', ($event.target as HTMLSelectElement).value))">
              <option v-for="(label, key) in eventStates" :key="key" :value="key" :disabled="key === 'ordered'">{{ label }}</option>
            </select>
            <button class="text-button" @click="expandedSource = expandedSource === fact.id ? '' : fact.id">查看原文</button>
          </div>
          <details class="fact-qualifiers"><summary>章节与限定信息 · {{ sectionNames[fact.section] }}</summary>
            <div class="qualifier-fields">
              <label>章节<select :value="fact.section" :disabled="blocked || fact.status !== 'pending'"
                @change="action(() => updateFact(fact, 'section', ($event.target as HTMLSelectElement).value))">
                <option v-for="(label, key) in sectionNames" :key="key" :value="key">{{ label }}</option></select></label>
              <label>主体<select :value="fact.subject" :disabled="blocked || fact.status !== 'pending'" @change="action(() => updateFact(fact, 'subject', ($event.target as HTMLSelectElement).value))">
                <option value="patient">患者</option><option value="family">家属</option><option value="other">其他</option></select></label>
              <label>时间<select :value="fact.temporal" :disabled="blocked || fact.status !== 'pending'" @change="action(() => updateFact(fact, 'temporal', ($event.target as HTMLSelectElement).value))">
                <option value="current">本次</option><option value="history">既往</option><option value="future">未来</option></select></label>
              <label>确定性<select :value="fact.certainty" :disabled="blocked || fact.status !== 'pending'" @change="action(() => updateFact(fact, 'certainty', ($event.target as HTMLSelectElement).value))">
                <option value="certain">明确</option><option value="suspected">疑似</option><option value="unknown">未知 / 无法评估</option></select></label>
              <label>极性<select :value="fact.polarity" :disabled="blocked || fact.status !== 'pending'" @change="action(() => updateFact(fact, 'polarity', ($event.target as HTMLSelectElement).value))">
                <option value="unknown">未分类 / 混合表述</option><option value="positive">存在 / 阳性</option><option value="negative">不存在 / 阴性</option></select></label>
            </div>
            <label v-if="fact.status === 'pending'">修订事实表述<textarea :value="fact.statement" rows="2" maxlength="500" :disabled="blocked"
              @change="action(() => updateFact(fact, 'statement', ($event.target as HTMLTextAreaElement).value))"></textarea></label>
            <button v-if="fact.status === 'pending'" class="text-button" :disabled="blocked" @click="action(() => rejectFact(fact))">拒绝此事实</button>
            <small v-else class="muted">已确认事实保持只读。需更正时请添加人工事实，并取消选择旧事实。</small>
          </details>
          <div v-if="expandedSource === fact.id" class="fact-source">{{ fact.source.text || fact.statement }}<br>{{ patient?.name }} · {{ date(fact.source.occurred_at ?? currentRound?.created_at ?? 0) }}
            <AudioPlayback v-if="fact.source.recording_id" :key="fact.id" :recording-id="fact.source.recording_id" />
          </div>
        </div>
      </div>
      <div class="missing-fact"><div><span class="badge badge-amber">人工补充</span><h3>补充本次核实信息</h3>
        <p>瞳孔等未提供信息可保留空缺。计划、既往资料和当前结果需要分别核对。</p></div>
        <div class="clarify-fields"><label for="pupil-input">本次人工补充</label><textarea id="pupil-input" v-model="supplement" rows="2" maxlength="500" :disabled="blocked || !canWrite" placeholder="填写核实后的事实，或明确记载无法评估及原因"></textarea>
          <label>事实章节<select v-model="supplementSection"><option v-for="(label, key) in sectionNames" :key="key" :value="key">{{ label }}</option></select></label>
          <button class="text-button" :disabled="blocked || !canWrite || !supplement.trim()" @click="action(addSupplement)">添加为人工来源</button>
        </div>
      </div>
    </section>
    <section id="stage-draft" class="stage" role="tabpanel" :hidden="stage !== 'draft'">
      <div class="stage-grid editor-grid"><div>
        <div class="section-heading"><h2>{{ typeNames[document?.document_type ?? 'rounds'] }}</h2><span class="badge" :class="confirmation ? 'badge-mint' : 'badge-amber'">{{ confirmation ? '此版本已确认' : '待医生确认' }}</span></div>
        <label class="field-label">本次病历草稿<button class="text-button" :disabled="blocked" @click="editor?.undo()">撤销本次编辑</button></label>
        <DocumentEditor v-if="document" :key="document.id + '/' + documentEpoch" ref="editor" :document="document" :term-version="termVersion"
          :active="active !== false && stage === 'draft' && !blocked" :readonly="blocked || !canWrite"
          @dirty="markDocumentDirty" @error="message = $event" />
        <div class="draft-toolbar"><span class="muted">草稿 v{{ document?.revision ?? 0 }} · {{ docDirty ? '未保存' : '已保存' }}</span>
          <button class="text-button" :disabled="blocked || !docDirty" @click="action(saveDocument)">保存病历草稿</button></div>
        <p class="input-footnote">{{ config?.text_model_provider === 'template' ? '事实模板模式' : '文本模型模式' }} · 候选词最多 3 秒；灰色续写在继续输入时停止。</p>
      </div><aside class="reference-panel"><div class="section-heading"><h3>记录核对</h3><Icon class="mint-icon" name="bookmark" /></div>
        <div class="review-item"><span class="badge badge-amber">记录缺项</span><h3>{{ pupilProvided ? '已提供瞳孔相关来源' : '本次未记录瞳孔信息' }}</h3>
          <p>核对全文及来源；不会用历史正常值或推测补齐本次查体。</p><button class="text-button" @click="switchStage('facts')">返回事实核对</button></div>
        <div class="review-item"><span class="badge badge-mint">事件状态</span><h3>计划与结果分别整理</h3><p>已确认原文按章节整理，保留计划和执行状态。</p>
          <button class="text-button" @click="switchStage('facts')">查看确认来源</button></div>
        <label class="field-label" for="defer-reason">未处理事项说明（可选）</label><textarea id="defer-reason" v-model="pendingNote" rows="3" maxlength="2000" :disabled="blocked || !canWrite" placeholder="记录暂不处理或尚未获得信息的原因"></textarea>
        <small class="muted">助手草稿仍需医生核对，确认不等于医院签名。</small>
        <KnowledgePanel :encounter-id="patient?.id" auto-load />
      </aside></div>
    </section>
    <section id="stage-export" class="stage" role="tabpanel" :hidden="stage !== 'export'">
      <div class="stage-grid"><div><div class="section-heading"><h2>确认前核对</h2><span class="badge" :class="confirmation ? 'badge-mint' : 'badge-neutral'">{{ confirmation ? '已确认 v' + confirmation.revision : '草稿预览' }}</span></div>
        <pre id="confirmation-preview" class="document-preview">{{ previewText }}</pre></div>
        <aside class="reference-panel"><div class="small-label">YOUR FINAL REVIEW</div><h3>确认本次版本</h3>
          <dl class="confirmation-details"><dt>当前患者</dt><dd>{{ patient?.name }} / {{ patient?.hospital_no }}</dd><dt>查房时间</dt><dd>{{ occurredAt.replace('T',' ') }}</dd>
            <dt>未处理事项</dt><dd>{{ pendingNote || (!pupilProvided ? '本次未记录瞳孔信息，请核对后决定保留。' : '无另行说明，请核对全文。') }}</dd></dl>
          <label v-if="!confirmation" class="acknowledgment"><input id="confirmation-ack" v-model="acknowledgment" type="checkbox" :disabled="blocked || staleSources">
            <span>我已核对患者、当前文本和未处理事项，确认保存此版本。</span></label>
          <div v-if="confirmation" id="export-actions"><button class="button button-secondary" @click="emit('preview', confirmation)">在左侧预览确认版</button>
            <button class="button button-primary" @click="download(confirmation)">下载确认版文本</button><button class="button button-secondary" @click="print(confirmation)">打印 / 保存 PDF</button>
            <button class="button button-secondary" :disabled="blocked || !canWrite" @click="action(finishRound)">完成查房</button></div>
          <p class="input-footnote">确认版保存到服务器。文件导出到本机，尚未写回医院系统。</p>
        </aside></div>
    </section>
    <p v-if="staleSources && document" class="inline-notice">本次输入或所选事实已修改，请重新整理和核对草稿来源。</p>
  </div>
  <div class="work-footer"><div><span class="save-mark" :class="{ saved: !inputDirty && !docDirty }"></span><span id="save-status">{{ saveStatus }}</span></div>
    <div class="footer-actions"><button v-if="stage !== 'input'" class="button button-secondary" :disabled="blocked" @click="previousStep">上一步</button>
      <button id="next-step" class="button button-primary" :disabled="blocked || !canWrite || (stage === 'export' && !confirmation && !acknowledgment)" @click="action(nextStep)">{{ nextLabel }}</button></div>
  </div>
  <dialog ref="versionsDialog" class="info-dialog" aria-labelledby="versions-title">
    <div class="info-heading"><h2 id="versions-title">记录与确认版本</h2><button class="round-control" aria-label="关闭版本窗口" @click="versionsDialog?.close()"><Icon name="x" /></button></div>
    <p>当前患者：{{ patient?.name }} / {{ patient?.hospital_no }}。历史修订和确认版均为只读。</p>
    <div class="records-page"><article v-for="item in documents" :key="item.id" class="library-record">
      <div class="library-record-top"><div><h2>{{ typeNames[item.document_type] }} · v{{ item.revision }}</h2><p>{{ date(item.updated_at) }}</p></div>
        <button class="button button-secondary" :disabled="busy" @click="action(() => inspectDocument(item.id))">查看版本</button></div>
    </article></div>
    <p v-if="!documents.length">此患者尚无保存的病历草稿。</p>
    <div v-if="libraryDocument" class="version-detail">
      <button v-if="libraryDocument.round_id" class="button button-secondary" :disabled="busy" @click="action(continueDocument)">继续此草稿</button>
      <ul class="version-list"><li v-for="item in libraryConfirmations" :key="item.id"><span>确认版 v{{ item.revision }} · {{ date(item.created_at) }}</span>
        <button class="text-button" @click="readonlyVersion = item.text">查看历史确认版</button>
        <button class="text-button" @click="download(item)">下载</button></li></ul>
      <ul class="version-list"><li v-for="item in libraryDocument.history" :key="item.number"><span>保存修订 v{{ item.number }}</span>
        <button class="text-button" :disabled="busy" @click="action(() => inspectRevision(item.number))">只读查看</button></li></ul>
      <pre class="document-preview">{{ readonlyVersion }}</pre>
    </div>
  </dialog>
</template>
