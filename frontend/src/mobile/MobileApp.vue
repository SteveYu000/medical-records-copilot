<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  api, json, decideReasonablenessFinding, decideReasonablenessQuestion, analyzeImaging, createEncounter,
  type Encounter, type Round, type ReasonablenessRun, type ReasonablenessFinding, type ExamQuestion,
} from '../api'
import type { ClinicalDocument, SectionId } from '../completion/types'
import { useWorkspace } from '../workstation/useWorkspace'
import Icon from '../workstation/Icon.vue'
import LicenseLinks from '../components/LicenseLinks.vue'
import { randomUuid } from '../utils/uuid'

type Screen = 'patients' | 'capture' | 'edit' | 'review' | 'drafts' | 'me'
interface DocItem { id: string; document_type: string; revision: number; updated_at: number; round_id: string | null }
interface HistoryItem { admitted_at: string; department: string; document_label: string; confirmed_at: number; text: string }
interface HistoryBundle { available: boolean; items: HistoryItem[]; text: string; truncated: boolean }
interface SectionDraft { id: SectionId; title: string; text: string }

const ws = useWorkspace()
const screen = ref<Screen>('patients')
const busy = ref(false)
const localError = ref('')
const localInfo = ref('')
const note = ref('')
const documents = ref<DocItem[]>([])
const doc = ref<ClinicalDocument | null>(null)
const sections = ref<SectionDraft[]>([])
const pendingNote = ref('')
const run = ref<ReasonablenessRun | null>(null)
const history = ref<HistoryBundle | null>(null)
const imagingFile = ref<File | null>(null)
const imagingKind = ref('ct')
const imagingResult = ref('')
const imagingBusy = ref(false)
const search = ref('')
const filter = ref<'全部' | '姓名' | '床号'>('全部')
const filters = ['全部', '姓名', '床号'] as const
const supplementTarget = ref('')
const supplementText = ref('')
const createOpen = ref(false)
const newPatient = ref({ name: '', sex: '男', birth_date: '', hospital_no: '', department: '', ward: '', bed: '' })
const now = ref(new Date())
let clockTimer: ReturnType<typeof setInterval> | undefined

const notice = computed(() => localError.value || ws.message.value)
const initials = computed(() => (ws.user.value?.name || '医').slice(-2))
const today = computed(() => now.value.toLocaleDateString('zh-CN', { month: 'long', day: 'numeric', weekday: 'short' }))
const clock = computed(() => now.value.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }))
const patient = computed(() => ws.patient.value)
const round = computed(() => ws.currentRound.value)
const transcriptText = computed(() => ws.review.value?.text || ws.draft.value || ws.transcript.value?.text || '')
const navActive = computed(() => screen.value === 'patients' ? 'patients'
  : screen.value === 'capture' ? 'capture'
    : screen.value === 'me' ? 'me' : 'drafts')
const filteredPatients = computed(() => {
  const keyword = search.value.trim()
  if (!keyword) return ws.patients.value
  return ws.patients.value.filter(item => filter.value === '床号'
    ? item.bed.includes(keyword)
    : filter.value === '姓名'
      ? item.name.includes(keyword)
      : (item.name + item.bed + item.hospital_no).includes(keyword))
})
const readOnly = computed(() => Boolean(doc.value?.confirmation))
const exam = computed(() => run.value?.exam_comparison ?? null)

function errorText(error: unknown) { return (error as Error).message || '操作未完成' }
function onRoundChange(event: Event) { void chooseRound((event.target as HTMLSelectElement).value) }
function clearNotice() { localError.value = ''; localInfo.value = ''; ws.message.value = '' }
function age(birth: string) {
  const born = new Date(birth)
  if (!Number.isFinite(born.getTime())) return '年龄未提供'
  const current = new Date()
  let years = current.getFullYear() - born.getFullYear()
  if (current.getMonth() < born.getMonth()
    || (current.getMonth() === born.getMonth() && current.getDate() < born.getDate())) years--
  return Math.max(0, years) + ' 岁'
}
function when(timestamp?: number | null) {
  if (!timestamp) return '未记录时间'
  return new Date(timestamp * 1000).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}
function typeName(type: string) {
  return ({ rounds: '日常病程记录', admission: '入院记录', transfer: '转科记录', discharge: '出院记录' } as Record<string, string>)[type] || '病历'
}
function plain(text: string) {
  return { type: 'doc', content: text ? [{ type: 'paragraph', content: [{ type: 'text', text }] }] : [{ type: 'paragraph' }] }
}
function syncSections(value: ClinicalDocument) {
  sections.value = value.sections.map(item => ({ id: item.id, title: item.title, text: item.text }))
  pendingNote.value = value.pending_note || ''
}

async function doLogin() {
  clearNotice(); busy.value = true
  try { await ws.login(); if (ws.user.value) screen.value = 'patients' }
  catch (error) { localError.value = errorText(error) } finally { busy.value = false }
}
async function doLogout() {
  try { await ws.logout(); screen.value = 'patients'; documents.value = []; doc.value = null } catch (error) { localError.value = errorText(error) }
}

async function loadDocuments() {
  if (!patient.value) return
  documents.value = await api<DocItem[]>('/encounters/' + patient.value.id + '/documents')
}
async function loadHistory() {
  if (!patient.value) return
  history.value = await api<HistoryBundle>('/encounters/' + patient.value.id + '/history?limit=3').catch(() => null)
}
async function openPatient(item: Encounter) {
  clearNotice(); busy.value = true
  try {
    await ws.selectPatient(item)
    note.value = ws.currentRound.value?.input_text || ''
    run.value = null; doc.value = null; sections.value = []
    await Promise.all([loadDocuments(), loadHistory()])
    screen.value = 'capture'
  } catch (error) { localError.value = errorText(error) } finally { busy.value = false }
}
async function refreshPatients() {
  clearNotice(); busy.value = true
  try { await ws.loadPatients(true) } catch (error) { localError.value = errorText(error) } finally { busy.value = false }
}
async function startRound() {
  clearNotice(); busy.value = true
  try {
    await ws.newRound()
    note.value = ''; doc.value = null; sections.value = []; run.value = null
    screen.value = 'capture'
  } catch (error) { localError.value = errorText(error) } finally { busy.value = false }
}
async function chooseRound(id: string) {
  const item = ws.rounds.value.find(value => value.id === id)
  if (!item) return
  clearNotice(); busy.value = true
  try {
    await ws.selectRound(item)
    note.value = ws.currentRound.value?.input_text || ''
    doc.value = null; sections.value = []; run.value = null
  } catch (error) { localError.value = errorText(error) } finally { busy.value = false }
}
async function goCapture() {
  if (!patient.value) { openCreatePatient(); return }
  if (ws.rounds.value.length && !ws.currentRound.value) await chooseRound(ws.rounds.value[0].id)
  note.value = ws.currentRound.value?.input_text || ''
  screen.value = 'capture'
}
function openCreatePatient() {
  clearNotice()
  newPatient.value = { name: '', sex: '男', birth_date: '', hospital_no: '',
    department: ws.user.value?.department || '', ward: '', bed: '' }
  createOpen.value = true
}
async function submitCreatePatient() {
  const form = newPatient.value
  if (!form.name.trim()) { localError.value = '请输入患者姓名'; return }
  clearNotice(); busy.value = true
  try {
    const created = await createEncounter({
      name: form.name.trim(), sex: form.sex, birth_date: form.birth_date,
      hospital_no: form.hospital_no.trim(), department: form.department.trim(),
      ward: form.ward.trim(), bed: form.bed.trim(),
    })
    createOpen.value = false
    await ws.loadPatients(true)
    await openPatient(created)
    screen.value = 'capture'
  } catch (error) { localError.value = errorText(error) } finally { busy.value = false }
}

async function saveInput() {
  const current = ws.currentRound.value
  if (!current) return null
  if (note.value === current.input_text) return current
  const occurred = current.occurred_at ? new Date(current.occurred_at * 1000).toISOString() : new Date().toISOString()
  const saved = await api<Round>('/rounds/' + current.id + '/input', json('PUT', {
    expected_revision: current.input_revision, text: note.value, occurred_at: occurred,
  }))
  ws.currentRound.value = saved
  ws.rounds.value = ws.rounds.value.map(item => item.id === saved.id ? saved : item)
  return saved
}
async function ensureDocument() {
  if (!patient.value || !ws.currentRound.value) throw new Error('请先选择患者并新建本次查房')
  if (doc.value && doc.value.round_id === ws.currentRound.value.id && doc.value.document_type === 'rounds') return doc.value
  const existing = documents.value.find(item => item.round_id === ws.currentRound.value!.id && item.document_type === 'rounds')
  if (existing) {
    doc.value = await api<ClinicalDocument>('/documents/' + existing.id)
    syncSections(doc.value)
    return doc.value
  }
  doc.value = await api<ClinicalDocument>('/encounters/' + patient.value.id + '/documents', json('POST', {
    document_type: 'rounds', round_id: ws.currentRound.value.id, client_key: ws.currentRound.value.id + '/rounds',
  }))
  syncSections(doc.value)
  await loadDocuments()
  return doc.value
}
async function organize() {
  if (!note.value.trim()) { localError.value = '请先输入或转写本次查房内容'; return }
  clearNotice(); busy.value = true
  try {
    const saved = await saveInput()
    const target = await ensureDocument()
    const result = await api<{ document: ClinicalDocument; generation: { fact_count: number; warnings: string[] } }>(
      '/documents/' + target.id + '/organize', json('POST', {
        expected_revision: target.revision,
        expected_input_revision: saved!.input_revision,
        request_key: randomUuid(),
      }), 150000)
    doc.value = result.document; syncSections(result.document)
    localInfo.value = '已整理为草稿，抽取 ' + result.generation.fact_count + ' 条事实，请核对。'
    screen.value = 'edit'
  } catch (error) { localError.value = errorText(error) } finally { busy.value = false }
}
async function saveDraft() {
  if (!doc.value || readOnly.value) return doc.value
  const original = new Map(doc.value.sections.map(item => [item.id, item]))
  const payload = sections.value.map(item => {
    const previous = original.get(item.id)
    const unchanged = previous?.text === item.text
    return { id: item.id, editor_json: plain(item.text), bindings: unchanged ? previous?.bindings ?? [] : [] }
  })
  const saved = await api<ClinicalDocument>('/documents/' + doc.value.id, json('PUT', {
    expected_revision: doc.value.revision, snapshot_id: doc.value.snapshot_id,
    pending_note: pendingNote.value, sections: payload,
  }))
  doc.value = saved; syncSections(saved); await loadDocuments()
  return saved
}
async function saveOnly() {
  clearNotice(); busy.value = true
  try { await saveDraft(); localInfo.value = '草稿已保存到服务器' } catch (error) { localError.value = errorText(error) } finally { busy.value = false }
}
async function runReview() {
  clearNotice(); busy.value = true
  try {
    const saved = await saveDraft()
    if (!saved || !saved.sections.some(item => item.text.trim())) throw new Error('请先填写或整理生成病历正文')
    run.value = await api<ReasonablenessRun>('/documents/' + saved.id + '/reasonableness', { method: 'POST' }, 150000)
    screen.value = 'review'
  } catch (error) { localError.value = errorText(error) } finally { busy.value = false }
}
async function loadReview() {
  if (!doc.value) return
  try { run.value = await api<ReasonablenessRun>('/documents/' + doc.value.id + '/reasonableness') }
  catch { run.value = null }
}
async function decideFinding(item: ReasonablenessFinding, status: string) {
  try {
    const saved = await decideReasonablenessFinding(item.id, status)
    item.review_status = saved.review_status
  } catch (error) { localError.value = errorText(error) }
}
async function decideQuestion(question: ExamQuestion, status: string, text?: string) {
  if (!run.value) return
  try {
    run.value.exam_comparison = await decideReasonablenessQuestion(run.value.id, question.target, status, text)
    supplementTarget.value = ''; supplementText.value = ''
  } catch (error) { localError.value = errorText(error) }
}
function startSupplement(question: ExamQuestion) {
  supplementTarget.value = question.target
  supplementText.value = question.note || ''
}
async function saveSupplement(question: ExamQuestion) {
  const text = supplementText.value.trim()
  if (text) await decideQuestion(question, 'supplemented', text)
}
async function confirmDocument() {
  if (!doc.value) return
  clearNotice(); busy.value = true
  try {
    await saveDraft()
    await api('/documents/' + doc.value.id + '/confirm', json('POST', {
      expected_revision: doc.value.revision, acknowledged: true,
    }))
    await loadDocuments()
    localInfo.value = '本次病历已确认并保存'
    screen.value = 'drafts'
  } catch (error) { localError.value = errorText(error) } finally { busy.value = false }
}
async function openSaved(item: DocItem) {
  clearNotice(); busy.value = true
  try {
    const loaded = await api<ClinicalDocument>('/documents/' + item.id)
    if (loaded.round_id && loaded.round_id !== ws.currentRound.value?.id) await chooseRound(loaded.round_id)
    doc.value = loaded; syncSections(loaded); run.value = null; supplementTarget.value = ''
    await loadReview()
    screen.value = 'edit'
  } catch (error) { localError.value = errorText(error) } finally { busy.value = false }
}
function onImagingFile(event: Event) {
  imagingFile.value = (event.target as HTMLInputElement).files?.[0] || null
  imagingResult.value = ''
}
async function analyzeImage() {
  if (!patient.value || !imagingFile.value) { localError.value = '请先选择影像文件'; return }
  clearNotice(); imagingBusy.value = true
  try {
    const result = await analyzeImaging(patient.value.id, imagingFile.value, imagingKind.value)
    imagingResult.value = result.text || '模型未返回文字结论。'
  } catch (error) { localError.value = errorText(error) } finally { imagingBusy.value = false }
}
function useImaging() {
  if (!imagingResult.value) return
  note.value = (note.value ? note.value.trimEnd() + '\n' : '') + imagingResult.value
  localInfo.value = '影像结论已填入查房内容，请核对后整理'
}
async function toggleRecording() {
  clearNotice()
  try {
    if (ws.phase.value === 'recording') await ws.stopRecording()
    else {
      if (!ws.currentRound.value) await ws.newRound()
      await ws.startRecording()
    }
  } catch (error) { localError.value = errorText(error) }
}
function useTranscript() {
  if (!transcriptText.value) return
  note.value = (note.value ? note.value.trimEnd() + '\n' : '') + transcriptText.value
  localInfo.value = '转写内容已填入，请核对后整理'
}
function examValue(value: { status: string; value: string | null; detail: string | null }, side: 'current' | 'previous') {
  if (side === 'current') {
    if (value.status === 'not_recorded') return '本次未记录'
    if (value.status === 'unable_to_assess') return value.value || '无法评估'
    if (value.status === 'unrecognized') return '未识别'
  } else {
    if (value.status === 'no_baseline') return '无历史记录'
    if (value.status === 'unavailable') return '历史未获取'
  }
  return [value.value, value.detail].filter(Boolean).join(' · ') || '—'
}
function statusLabel(status: string) {
  return ({ recorded: '已记录', not_recorded: '本次未记录', unable_to_assess: '无法评估',
    unrecognized: '未识别', no_baseline: '无历史', unavailable: '未获取' } as Record<string, string>)[status] || status
}

onMounted(() => {
  clockTimer = setInterval(() => { now.value = new Date() }, 30000)
  document.title = '智写病历·神外明证 · 医生手机端'
})
onUnmounted(() => { if (clockTimer) clearInterval(clockTimer) })
</script>

<template>
<div class="mn-app">
  <div class="mn-shell">
    <div class="mn-statusbar"><span>{{ clock }}</span><span>智写病历</span><span>5G</span></div>

    <header v-if="ws.user.value" class="mn-header">
      <div class="mn-brand">
        <img src="/brand-mobile.png" alt="智写病历·神外明证" width="384" height="256" decoding="async">
        <div><b>智写病历·神外明证</b><small>{{ patient ? patient.name + ' · ' + patient.bed + ' 床' : '医生手机端' }}</small></div>
      </div>
      <button class="mn-avatar" :aria-label="'我的，' + (ws.user.value?.name || '')" @click="screen = 'me'">{{ initials }}</button>
    </header>

    <main class="mn-main">
      <section v-if="!ws.ready.value" class="mn-empty"><span class="mn-spinner"></span>正在连接本地服务…</section>

      <section v-else-if="!ws.user.value" class="mn-login">
        <img src="/brand-mobile.png" alt="智写病历·神外明证" width="384" height="256" decoding="async">
        <h1>智写病历·神外明证</h1>
        <p>医生手机端 · 住院病历工作台</p>
        <label>账号<input v-model="ws.username.value" autocomplete="username" @keyup.enter="doLogin"></label>
        <label>密码<input v-model="ws.password.value" type="password" autocomplete="current-password" @keyup.enter="doLogin"></label>
        <button class="mn-primary" :disabled="busy || ws.authBusy.value" @click="doLogin">{{ busy || ws.authBusy.value ? '正在登录…' : '登录' }}</button>
        <p class="mn-foot">测试账号 doctor · 密码 demo-change-me</p>
        <p v-if="notice" class="mn-error" role="alert">{{ notice }}</p>
        <LicenseLinks />
      </section>

      <template v-else>
        <section v-if="screen === 'patients'" class="mn-page">
          <div class="mn-row"><h2>我的患者</h2>
            <button class="mn-ghost" @click="openCreatePatient">＋ 新建患者</button></div>
          <p class="mn-sub">授权患者 {{ ws.total.value }} 人 · {{ today }} · 选择患者开始本次查房</p>
          <label class="mn-search"><Icon name="search" /><input v-model="search" aria-label="搜索患者" placeholder="搜索姓名、床号、住院号"></label>
          <div class="mn-chips">
            <button v-for="value in filters" :key="value" class="mn-chip"
                    :class="{ active: filter === value }" @click="filter = value">{{ value }}</button>
            <button class="mn-chip" @click="refreshPatients">刷新</button>
          </div>
          <div v-if="filteredPatients.length" class="mn-patient-list">
            <button v-for="item in filteredPatients" :key="item.id" class="mn-patient" @click="openPatient(item)">
              <span class="mn-bed">{{ item.bed }}<small>床</small></span>
              <span class="mn-grow">
                <b>{{ item.name }}</b>
                <small>{{ item.sex }} · {{ age(item.birth_date) }} · {{ item.department }}</small>
                <em>{{ item.hospital_no }} · {{ item.ward || '病区未填' }}</em>
              </span>
              <span class="mn-chevron">›</span>
            </button>
          </div>
          <div v-else class="mn-empty">没有匹配的授权患者</div>
          <p v-if="notice" class="mn-error" role="alert">{{ notice }}</p>
        </section>

        <section v-else-if="screen === 'capture'" class="mn-page">
          <div class="mn-row">
            <button class="mn-back" @click="screen = 'patients'">‹ 返回</button>
            <span class="mn-badge" :class="{ green: round }">{{ round ? '本次查房' : '未开始' }}</span>
          </div>
          <h2>{{ patient?.name }}<small class="mn-sub"> · {{ patient?.bed }} 床 · {{ patient?.department }}</small></h2>
          <p class="mn-sub">记录观察、查体与诊疗计划，整理后进入病历核对。</p>

          <div v-if="ws.rounds.value.length" class="mn-card mn-round-picker">
            <label>选择查房<select :value="round?.id || ''" @change="onRoundChange">
              <option v-for="item in ws.rounds.value" :key="item.id" :value="item.id">{{ when(item.occurred_at || item.created_at) }} · {{ item.status === 'open' ? '进行中' : '已关闭' }}</option>
            </select></label>
            <button class="mn-ghost" :disabled="busy" @click="startRound">＋ 新建查房</button>
          </div>
          <div v-else class="mn-card mn-center">
            <h3>尚未创建本次查房</h3>
            <p class="mn-sub">新建后可录音或手动录入。</p>
            <button class="mn-primary" :disabled="busy" @click="startRound">新建本次查房</button>
          </div>

          <div v-if="round" class="mn-card mn-record">
            <div class="mn-row"><h3>语音记录</h3><span class="mn-sub">{{ ws.status[ws.phase.value] || ws.phase.value }}</span></div>
            <button class="mn-mic" :class="{ recording: ws.phase.value === 'recording' }" :disabled="busy || !ws.config.value"
                    :aria-label="ws.phase.value === 'recording' ? '结束录音' : '开始录音'" @click="toggleRecording">
              <Icon :name="ws.phase.value === 'recording' ? 'x' : 'mic'" />
            </button>
            <p class="mn-center mn-sub">{{ ws.phase.value === 'recording' ? '点击结束录音' : '点击开始，转写会自动上传' }}</p>
            <p v-if="ws.phase.value !== 'idle'" class="mn-center mn-timer">{{ ws.time(ws.elapsed.value) }}</p>
            <div v-if="transcriptText" class="mn-transcript">
              <div class="mn-row"><b>转写内容</b><button class="mn-inline" @click="useTranscript">填入查房内容</button></div>
              <p>{{ transcriptText }}</p>
            </div>
          </div>

          <div v-if="round" class="mn-card">
            <div class="mn-row"><h3>查房内容</h3><span class="mn-sub">可手动补充</span></div>
            <textarea v-model="note" rows="7" maxlength="15000" placeholder="输入本次查房内容，或通过语音记录…" @input="clearNotice"></textarea>
            <div class="mn-actions">
              <button class="mn-secondary" :disabled="busy" @click="saveOnly">保存草稿</button>
              <button class="mn-primary" :disabled="busy" @click="organize">{{ busy ? '正在整理…' : '整理本次记录' }}</button>
            </div>
          </div>

          <details v-if="history?.text" class="mn-card mn-history">
            <summary>既往病历 · 仅作对照<small>{{ history.items.length }} 条</small></summary>
            <p class="mn-sub">{{ history.items[0]?.document_label }} · {{ history.items[0]?.admitted_at?.slice(0, 10) }}</p>
            <pre>{{ history.text }}</pre>
          </details>

          <details v-if="round" class="mn-card mn-history">
            <summary>影像 / 检查资料<small>{{ imagingResult ? '已生成结论' : '可选' }}</small></summary>
            <label class="mn-section"><span>检查类型</span>
              <select v-model="imagingKind"><option value="ct">CT</option><option value="mri">MRI</option><option value="xray">X 光</option></select>
            </label>
            <input type="file" accept="image/*" aria-label="选择影像文件" @change="onImagingFile">
            <button class="mn-secondary full" :disabled="imagingBusy || !imagingFile" @click="analyzeImage">
              {{ imagingBusy ? '正在分析…' : '调用影像模型分析' }}</button>
            <pre v-if="imagingResult">{{ imagingResult }}</pre>
            <button v-if="imagingResult" class="mn-inline" @click="useImaging">填入查房内容</button>
          </details>

          <p v-if="localInfo" class="mn-info">{{ localInfo }}</p>
          <p v-if="notice" class="mn-error" role="alert">{{ notice }}</p>
        </section>

        <section v-else-if="screen === 'edit'" class="mn-page">
          <div class="mn-row">
            <button class="mn-back" @click="screen = round ? 'capture' : 'drafts'">‹ 返回</button>
            <span class="mn-badge" :class="{ green: doc?.confirmation }">{{ doc?.confirmation ? '已确认 v' + doc.confirmation.revision : '待医生核对' }}</span>
          </div>
          <h2>{{ typeName(doc?.document_type || 'rounds') }}</h2>
          <p class="mn-sub">{{ doc ? '修订 v' + doc.revision + ' · ' + when(doc.updated_at) : '正在加载' }}</p>

          <div v-if="doc" class="mn-card">
            <label v-for="item in sections" :key="item.id" class="mn-section">
              <span>{{ item.title }}</span>
              <textarea v-model="item.text" rows="4" :disabled="readOnly" :aria-label="item.title" placeholder="本次未记录"></textarea>
            </label>
            <label class="mn-section"><span>未处理事项</span>
              <textarea v-model="pendingNote" rows="2" :disabled="readOnly" placeholder="无另行说明"></textarea>
            </label>
            <p v-if="readOnly" class="mn-foot">确认版只读；如需修改请先保存为新修订。</p>
          </div>
          <div v-else class="mn-empty"><span class="mn-spinner"></span>正在加载病历…</div>

          <p v-if="localInfo" class="mn-info">{{ localInfo }}</p>
          <p v-if="notice" class="mn-error" role="alert">{{ notice }}</p>
        </section>

        <section v-else-if="screen === 'review'" class="mn-page">
          <div class="mn-row">
            <button class="mn-back" @click="screen = 'edit'">‹ 返回病历</button>
            <span class="mn-badge" :class="{ green: run && run.total_score >= 85 }">{{ run ? run.grade : '审查' }}</span>
          </div>
          <h2>病历审查</h2>
          <p class="mn-sub">{{ typeName(doc?.document_type || 'rounds') }} · 本次内容</p>

          <div v-if="run" class="mn-card mn-score">
            <div><b>{{ run.total_score }}</b><small>合理度</small></div>
            <div class="mn-grow"><strong>{{ run.grade }} · {{ run.findings.length }} 项提示</strong>
              <p v-if="run.degraded" class="mn-sub">{{ run.degrade_reason || '部分证据缺失，已降级审查' }}</p>
              <p v-else class="mn-sub">审查结果需医生核对，不替代临床判断。</p></div>
          </div>

          <div v-if="run?.findings.length" class="mn-card">
            <h3>信息完整性</h3>
            <article v-for="item in run.findings" :key="item.id" class="mn-finding" :class="'sev-' + item.severity">
              <div class="mn-row"><span class="mn-badge" :class="{ green: item.review_status !== 'open' }">{{ item.severity === 'red' ? '需关注' : item.severity === 'yellow' ? '待核对' : '提示' }}</span>
                <span class="mn-sub">{{ item.review_status === 'open' ? '待处理' : '已标注' }}</span></div>
              <b>{{ item.message }}</b>
              <p v-if="item.suggestion" class="mn-sub">{{ item.suggestion }}</p>
              <div v-if="item.review_status === 'open'" class="mn-actions">
                <button class="mn-inline" @click="decideFinding(item, 'acknowledged')">已知情</button>
                <button class="mn-inline" @click="decideFinding(item, 'not_applicable')">不适用</button>
              </div>
            </article>
          </div>

          <div v-if="exam?.items.length" class="mn-card">
            <div class="mn-row"><h3>神外关键查体对照</h3><span class="mn-sub">{{ exam.status === 'ready' ? '上次 vs 本次' : '部分降级' }}</span></div>
            <div class="mn-exam" v-for="item in exam.items" :key="item.key">
              <b>{{ item.label }}</b>
              <span><small>上次</small>{{ examValue(item.previous, 'previous') }}</span>
              <span><small>本次</small>{{ examValue(item.current, 'current') }}</span>
              <em :title="statusLabel(item.current.status)">{{ item.trend }}</em>
            </div>
            <div v-if="exam.questions.length" class="mn-questions">
              <h4>需要核对（最多 3 条）</h4>
              <article v-for="question in exam.questions" :key="question.target" class="mn-question">
                <p>{{ question.question }}</p>
                <div v-if="question.status === 'open'" class="mn-actions">
                  <button class="mn-inline" @click="startSupplement(question)">补充</button>
                  <button class="mn-inline" @click="decideQuestion(question, 'deferred')">暂不处理</button>
                </div>
                <p v-else class="mn-sub">已{{ question.status === 'deferred' ? '暂不处理' : '补充' }}<template v-if="question.note">：{{ question.note }}</template>
                  <button class="mn-inline" @click="decideQuestion(question, 'open')">重新打开</button></p>
                <div v-if="supplementTarget === question.target" class="mn-supplement">
                  <textarea v-model="supplementText" rows="2" placeholder="记录补充说明（不会自动改写病历）"></textarea>
                  <div class="mn-actions">
                    <button class="mn-inline" @click="saveSupplement(question)">保存补充</button>
                    <button class="mn-inline" @click="supplementTarget = ''">取消</button>
                  </div>
                </div>
              </article>
            </div>
          </div>

          <div v-if="run" class="mn-actions sticky">
            <button class="mn-secondary" :disabled="busy" @click="screen = 'edit'">继续核对</button>
            <button class="mn-primary" :disabled="busy || Boolean(doc?.confirmation)" @click="confirmDocument">{{ doc?.confirmation ? '已确认' : '确认并签署' }}</button>
          </div>
          <p class="mn-foot center">最终签署在院内电子病历系统完成</p>
          <p v-if="notice" class="mn-error" role="alert">{{ notice }}</p>
        </section>

        <section v-else-if="screen === 'drafts'" class="mn-page">
          <div class="mn-row"><h2>我的病历</h2><span class="mn-sub">{{ documents.length }} 份</span></div>
          <p class="mn-sub">集中查看草稿与确认状态</p>
          <div v-if="documents.length" class="mn-doc-list">
            <button v-for="item in documents" :key="item.id" class="mn-patient" @click="openSaved(item)">
              <span class="mn-doc-icon"><Icon name="files" /></span>
              <span class="mn-grow"><b>{{ typeName(item.document_type) }}</b>
                <small>{{ patient?.name || '患者' }} · 修订 v{{ item.revision }}</small>
                <em>{{ when(item.updated_at) }} · 点击继续核对</em></span>
              <span class="mn-chevron">›</span>
            </button>
          </div>
          <div v-else class="mn-empty">当前患者还没有病历草稿<br><span class="mn-sub">从“查房”录入后整理生成</span></div>
          <p v-if="notice" class="mn-error" role="alert">{{ notice }}</p>
        </section>

        <section v-else class="mn-page mn-me">
          <div class="mn-brand-panel">
            <img src="/brand-mobile.png" alt="智写病历·神外明证 NeuroNote Evidence" width="384" height="256" decoding="async">
          </div>
          <h2>医生工作台</h2>
          <div class="mn-card"><h3>{{ ws.user.value?.name }}</h3><p class="mn-sub">{{ ws.user.value?.department }} · {{ ws.user.value?.role === 'admin' ? '管理员' : '医生' }}</p></div>
          <div class="mn-card">
            <div class="mn-row"><span>当前患者</span><span class="mn-sub">{{ patient ? patient.name + ' · ' + patient.bed + ' 床' : '未选择' }}</span></div>
            <hr>
            <div class="mn-row"><span>语音识别</span><span class="mn-sub">{{ ws.config.value?.asr_provider || '未配置' }}</span></div>
            <hr>
            <div class="mn-row"><span>版本</span><span class="mn-sub">手机端 · 本地测试环境</span></div>
          </div>
          <button class="mn-secondary full" @click="refreshPatients">刷新授权患者</button>
          <button class="mn-secondary full" @click="doLogout"><Icon name="log-out" />退出登录</button>
          <LicenseLinks />
          <p v-if="notice" class="mn-error" role="alert">{{ notice }}</p>
        </section>
      </template>
    </main>

    <footer v-if="ws.user.value" class="mn-footer">
      <div v-if="screen === 'edit' && doc && !readOnly" class="mn-edit-actions">
        <div class="mn-actions">
          <button class="mn-secondary" :disabled="busy" @click="saveOnly">保存草稿</button>
          <button class="mn-primary" :disabled="busy" @click="runReview">{{ busy ? '正在审查…' : '完成并审查' }}</button>
        </div>
      </div>
      <nav class="mn-nav" aria-label="手机端导航">
        <button :class="{ active: navActive === 'patients' }" @click="screen = 'patients'"><Icon name="files" />患者</button>
        <button :class="{ active: navActive === 'capture' }" @click="goCapture"><Icon name="clipboard" />查房</button>
        <button :class="{ active: navActive === 'drafts' }" @click="screen = 'drafts'"><Icon name="file-plus" />病历</button>
        <button :class="{ active: navActive === 'me' }" @click="screen = 'me'"><Icon name="user" />我的</button>
      </nav>
    </footer>

    <div v-if="createOpen" class="mn-mask" @click.self="createOpen = false">
      <section class="mn-sheet" role="dialog" aria-modal="true" aria-labelledby="create-patient-title">
        <div class="mn-row"><h3 id="create-patient-title">新建本地测试患者</h3>
          <button class="mn-inline" @click="createOpen = false">关闭</button></div>
        <p class="mn-sub">仅当前账号可见；生产环境患者由医院系统同步，不能手工新建。</p>
        <label class="mn-section"><span>姓名 *</span>
          <input v-model="newPatient.name" maxlength="80" autocomplete="off" placeholder="患者姓名"></label>
        <div class="mn-grid2">
          <label class="mn-section"><span>性别</span>
            <select v-model="newPatient.sex"><option>男</option><option>女</option><option>未知</option></select></label>
          <label class="mn-section"><span>出生日期</span>
            <input v-model="newPatient.birth_date" type="date"></label>
        </div>
        <label class="mn-section"><span>住院号</span>
          <input v-model="newPatient.hospital_no" maxlength="80" placeholder="留空自动生成"></label>
        <div class="mn-grid2">
          <label class="mn-section"><span>科室</span>
            <input v-model="newPatient.department" maxlength="80" placeholder="默认当前科室"></label>
          <label class="mn-section"><span>床位</span>
            <input v-model="newPatient.bed" maxlength="20" placeholder="如 18"></label>
        </div>
        <label class="mn-section"><span>病区</span>
          <input v-model="newPatient.ward" maxlength="80" placeholder="如 神外一病区"></label>
        <p v-if="notice" class="mn-error" role="alert">{{ notice }}</p>
        <div class="mn-actions">
          <button class="mn-secondary" @click="createOpen = false">取消</button>
          <button class="mn-primary" :disabled="busy" @click="submitCreatePatient">
            {{ busy ? '正在创建…' : '创建并开始查房' }}</button>
        </div>
      </section>
    </div>
  </div>
</div>
</template>

<style scoped src="./mobile.css"></style>
