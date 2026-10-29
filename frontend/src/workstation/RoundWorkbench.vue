<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { analyzeImaging, api, json, type Round } from '../api'
import type { ClinicalDocument, DocumentConfirmation } from '../completion/types'
import RecordingPanel from './RecordingPanel.vue'
import NormalizationReview from './NormalizationReview.vue'
import Icon from './Icon.vue'
import { randomUuid } from '../utils/uuid'
import type { useWorkspace } from './useWorkspace'

const props = defineProps<{ workspace: ReturnType<typeof useWorkspace>; document: ClinicalDocument | null;
  documentType: string; historyText?: string; historyTime?: string }>()
const emit = defineEmits<{ dirty: [value: boolean]; busy: [value: boolean]; saved: [value: ClinicalDocument];
  preview: [value: DocumentConfirmation]; organize: []; 'open-document': [value: ClinicalDocument] }>()
const { patient, currentRound, user, config, phase, message } = props.workspace
type DocumentItem = { id: string; document_type: string; revision: number; updated_at: number; round_id: string | null }
const inputText = ref(currentRound.value?.input_text ?? '')
const localTime = (value: number) => {
  const date = new Date(value * 1000)
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}
const occurredAt = ref(localTime(currentRound.value?.occurred_at ?? currentRound.value?.created_at ?? Date.now() / 1000))
const inputDirty = ref(false)
const busy = ref(false)
const saveStatus = ref('已保存到服务器')
const versionsDialog = ref<HTMLDialogElement>()
const documents = ref<DocumentItem[]>([])
const libraryDocument = ref<ClinicalDocument | null>(null)
const libraryConfirmations = ref<DocumentConfirmation[]>([])
const readonlyVersion = ref('')
const imagingFile = ref<File | null>(null)
const imagingKind = ref('ct')
const imagingResult = ref('')
const imagingError = ref('')
let generationRequest: { context: string; key: string } | null = null
const typeNames: Record<string, string> = { rounds: '日常病程记录', admission: '入院记录', discharge: '出院记录', transfer: '转科记录' }
const date = (value: number) => new Date(value * 1000).toLocaleString('zh-CN')
const canWrite = computed(() => currentRound.value?.status === 'open' && currentRound.value.owner_id === user.value?.id)
const blocked = computed(() => busy.value || props.workspace.busy.value || phase.value !== 'idle' || props.workspace.dirty.value)
watch(busy, value => emit('busy', value), { flush: 'sync' })
watch(inputDirty, value => emit('dirty', value), { flush: 'sync' })
function markInputDirty() { inputDirty.value = true; saveStatus.value = '有未保存修改' }
async function action(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; message.value = ''
  try { await task() } catch (error) { message.value = (error as Error).message; saveStatus.value = '操作未完成' }
  finally { busy.value = false }
}
async function saveInput() {
  if (!inputDirty.value || !currentRound.value) return
  if (!occurredAt.value || !Number.isFinite(new Date(occurredAt.value).getTime())) throw new Error('请提供有效的查房时间')
  const saved = await api<Round>('/rounds/' + currentRound.value.id + '/input', json('PUT', {
    expected_revision: currentRound.value.input_revision, text: inputText.value,
    occurred_at: new Date(occurredAt.value).toISOString(),
  }))
  currentRound.value = saved
  props.workspace.rounds.value = props.workspace.rounds.value.map(round => round.id === saved.id ? saved : round)
  inputDirty.value = false; saveStatus.value = '已保存到服务器'
}
async function saveAll() {
  if (busy.value) throw new Error('正在处理，请稍后再保存')
  busy.value = true
  try { await saveInput() } finally { busy.value = false }
}
async function generateDocument() {
  if (busy.value || !canWrite.value) throw new Error('当前记录不能整理，请新建病历后重试')
  busy.value = true; saveStatus.value = '正在抽取事实、核对术语并规范病历…'
  try {
    await saveInput()
    const doc = props.document
    if (!doc || doc.round_id !== currentRound.value?.id || doc.document_type !== props.documentType) {
      throw new Error('病历尚未就绪，请稍后重试')
    }
    const context = [doc.id, doc.revision, currentRound.value!.input_revision].join('/')
    if (generationRequest?.context !== context) generationRequest = { context, key: randomUuid() }
    const result = await api<{ document: ClinicalDocument; generation: { fact_count: number; warnings: string[] } }>(
      '/documents/' + doc.id + '/organize', json('POST', {
        expected_revision: doc.revision, expected_input_revision: currentRound.value!.input_revision,
        request_key: generationRequest.key,
      }), 300000)
    generationRequest = null
    emit('saved', result.document)
    saveStatus.value = '草稿已生成并保存'
    message.value = `已整理 ${result.generation.fact_count} 条来源记录并生成${typeNames[props.documentType]}草稿，请核对术语与正文。`
      + result.generation.warnings.join('')
    return result.document
  } catch (error) { saveStatus.value = '整理未完成，可重试'; throw error }
  finally { busy.value = false }
}
function onImagingFile(event: Event) {
  imagingFile.value = (event.target as HTMLInputElement).files?.[0] ?? null; imagingError.value = ''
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
  markInputDirty(); message.value = '影像结论已填入本次输入，请核对后整理。'
}
function download(value: DocumentConfirmation) {
  const anchor = window.document.createElement('a')
  anchor.href = '/api/documents/' + value.document_id + '/confirmations/' + value.id + '/export'
  anchor.download = 'NeuroNote_' + value.id + '_v' + value.revision + '.txt'
  window.document.body.append(anchor); anchor.click(); anchor.remove()
}
function print(value: DocumentConfirmation) { emit('preview', value); nextTick(() => window.print()) }
async function openVersions() {
  documents.value = await api<DocumentItem[]>('/encounters/' + patient.value!.id + '/documents')
  libraryDocument.value = null; libraryConfirmations.value = []; readonlyVersion.value = ''
  versionsDialog.value?.showModal()
}
async function inspectDocument(id: string) {
  libraryDocument.value = await api<ClinicalDocument>('/documents/' + id)
  libraryConfirmations.value = await api<DocumentConfirmation[]>('/documents/' + id + '/confirmations')
  readonlyVersion.value = libraryDocument.value.sections.map(section => section.title + '\n' + section.text).join('\n\n')
}
async function inspectRevision(number: number) {
  const revision = await api<{ sections: { title: string; text: string }[]; pending_note: string }>(
    '/documents/' + libraryDocument.value!.id + '/revisions/' + number)
  readonlyVersion.value = revision.sections.map(section => section.title + '\n' + section.text).join('\n\n')
    + '\n\n未处理事项：' + (revision.pending_note || '无另行说明')
}
function continueDocument() {
  if (!libraryDocument.value) return
  versionsDialog.value?.close(); emit('open-document', libraryDocument.value)
}
defineExpose({ save: saveAll, generateDocument, openVersions,
  printCurrent: () => { if (props.document?.confirmation) print(props.document.confirmation); else message.value = '请完成本次编辑后打印确认版' } })
</script>

<template>
  <div class="work-content">
    <section id="stage-input" class="stage" aria-label="本次记录录入">
      <div class="section-heading"><h2>本次查房输入</h2><span class="badge badge-neutral">文本 / 录音</span></div>
      <label class="field-label" for="round-time">本次查房时间</label>
      <input id="round-time" v-model="occurredAt" type="datetime-local" required :disabled="blocked || !canWrite" @input="markInputDirty">
      <details class="recording-details" :open="phase !== 'idle' || Boolean(workspace.currentRecording.value)">
        <summary>录音、回听与转写核对<span class="badge badge-neutral">{{ workspace.recordings.value.length }} 段</span></summary>
        <RecordingPanel :workspace="workspace" />
        <p class="input-footnote">保存并确认转写后，“整理本次记录”会一并使用本次录音内容。</p>
      </details>
      <div class="input-footnote"><Icon name="mic" />录音与异步转写已接入。切到后台会结束录音段。</div>
      <p v-if="config?.asr_provider === 'demo'" class="inline-notice">当前为演示转写，输出不代表实际识别结果；真实识别需配置 ASR。</p>
      <label class="field-label" for="round-input">口述整理或手工输入<span>保留实际观察、时间和计划</span></label>
      <textarea id="round-input" v-model="inputText" rows="10" maxlength="15000" :disabled="blocked || !canWrite"
        placeholder="输入本次查房内容，或在上方录音后核对转写" @input="markInputDirty"></textarea>
      <p v-if="document?.round_id === currentRound?.id && document?.generation" class="inline-notice">已生成草稿 · {{ document.generation.fact_count }} 条来源事实，待医生核对。</p>
      <NormalizationReview v-if="document?.round_id === currentRound?.id && document?.generation?.normalization?.mode"
        :report="document.generation.normalization" :warnings="document.generation.warnings" />
      <details class="imaging-details">
        <summary>影像输入 · 多模态影像模型<span class="badge badge-neutral">{{ imagingResult ? '已生成结论' : '未使用' }}</span></summary>
        <label class="field-label" for="imaging-file">影像文件（CT / MRI / X 光）</label>
        <input id="imaging-file" type="file" accept="image/*" :disabled="blocked || !canWrite" @change="onImagingFile">
        <label class="field-label">检查类型<select v-model="imagingKind" :disabled="blocked || !canWrite"><option value="ct">CT</option><option value="mri">MRI</option><option value="xray">X 光</option></select></label>
        <button class="button button-secondary" :disabled="blocked || !canWrite || !imagingFile" @click="action(runImaging)">调用影像模型分析</button>
        <p v-if="imagingError" class="imaging-error" role="alert">{{ imagingError }}</p>
        <div v-if="imagingResult" class="imaging-result"><pre>{{ imagingResult }}</pre>
          <button class="text-button" :disabled="blocked || !canWrite" @click="useImaging">填入本次输入</button></div>
        <div class="inline-notice">影像结论仅供参考，请核对后再整理病历。</div>
      </details>
      <aside class="reference-panel history-reference">
        <div class="small-label">患者历史病历 · 仅作对照</div><h3>历史资料</h3>
        <p id="history-time">{{ historyTime || '暂无可用历史病历' }}</p>
        <div id="history-text">{{ historyText || '尚未保存历史病历。不会自动填入患者病情。' }}</div>
      </aside>
    </section>
  </div>
  <div class="work-footer"><div><span class="save-mark" :class="{ saved: !inputDirty }"></span><span id="save-status">{{ saveStatus }}</span></div>
    <button id="next-step" class="button button-primary" :disabled="blocked || !canWrite" @click="emit('organize')">{{ busy ? '正在整理…' : '整理本次记录' }}</button>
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
      <button v-if="libraryDocument.round_id" class="button button-secondary" :disabled="busy" @click="continueDocument">查看此病历</button>
      <ul class="version-list"><li v-for="item in libraryConfirmations" :key="item.id"><span>确认版 v{{ item.revision }} · {{ date(item.created_at) }}</span>
        <button class="text-button" @click="readonlyVersion = item.text">查看历史确认版</button><button class="text-button" @click="download(item)">下载</button></li></ul>
      <ul class="version-list"><li v-for="item in libraryDocument.history" :key="item.number"><span>保存修订 v{{ item.number }}</span>
        <button class="text-button" :disabled="busy" @click="action(() => inspectRevision(item.number))">只读查看</button></li></ul>
      <pre class="document-preview">{{ readonlyVersion }}</pre>
    </div>
  </dialog>
</template>
