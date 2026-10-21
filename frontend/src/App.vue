<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, json, type Encounter } from './api'
import type { ClinicalDocument, DocumentConfirmation } from './completion/types'
import { useWorkspace } from './workstation/useWorkspace'
import Icon from './workstation/Icon.vue'
import PaperEditor from './workstation/PaperEditor.vue'
import ReasonablenessPanel from './workstation/ReasonablenessPanel.vue'
import NormalizationReview from './workstation/NormalizationReview.vue'
import RoundWorkbench from './workstation/RoundWorkbench.vue'
import InpatientManagement from './workstation/InpatientManagement.vue'
import SystemAdmin from './workstation/SystemAdmin.vue'

const workspace = useWorkspace()
const debugAdminHint = import.meta.env.DEV ? (import.meta.env.VITE_DEBUG_ADMIN_HINT ?? '') : ''
const { ready, user, username, password, config, message, query, patients, total, offset, patient,
  rounds, currentRound, locked, phase, dirty, authBusy, busy, documentDirty, perform } = workspace
const workbench = ref<InstanceType<typeof RoundWorkbench>>()
const centerEditor = ref<InstanceType<typeof PaperEditor>>()
const reviewPanel = ref<InstanceType<typeof ReasonablenessPanel>>()
const editMode = ref<'read' | 'edit' | 'review'>('read')
const reviewBusy = ref(false)
const centerDirty = ref(false)
const centerBusy = ref(false)
const workbenchDirty = ref(false)
const workbenchBusy = ref(false)
const activePage = ref<'writing' | 'inpatients' | 'admin'>('writing')
const readerDocument = ref<ClinicalDocument | null>(null)
const historyDocument = ref<ClinicalDocument | null>(null)
type HistoryItem = { admitted_at: string; department: string; document_type: string; document_label: string;
  revision: number; confirmed_at: number; text: string }
type HistoryBundle = { available: boolean; items: HistoryItem[]; text: string; truncated: boolean }
const patientHistory = ref<HistoryBundle | null>(null)
const readerType = ref('rounds')
const preview = ref<DocumentConfirmation | null>(null)
const dockTab = ref<'write' | 'review'>('write')
const dockCollapsed = ref(sessionStorage.getItem('neuronote-dock-collapsed') === 'true')
const dockWide = ref(sessionStorage.getItem('neuronote-dock-wide') === 'true')
const contextCollapsed = ref(sessionStorage.getItem('neuronote-context-collapsed') === 'true')
const fontSize = ref(sessionStorage.getItem('neuronote-font') ?? '15')
const infoDialog = ref<HTMLDialogElement>()
const infoType = ref('about')
const connection = ref('正在检查')
const showToast = ref(false)
const reauthDialog = ref<HTMLDialogElement>()
const reauthOpen = ref(false)
let toastTimer: ReturnType<typeof setTimeout> | undefined
let readerGeneration = 0
const typeNames: Record<string, string> = { rounds: '日常病程记录', admission: '入院记录', transfer: '转科记录', discharge: '出院记录' }
const readerTitle = computed(() => typeNames[readerType.value] ?? '日常病程记录')
const historyText = computed(() => patientHistory.value?.text
  || historyDocument.value?.sections.map(s => s.title + '：' + (s.text || '［未记录］')).join('\n') || '')
const historyTime = computed(() => {
  const first = patientHistory.value?.items[0]
  if (first) {
    const when = first.admitted_at ? first.admitted_at.slice(0, 10) : workspace.date(first.confirmed_at)
    return `最近一次：${when} · ${first.department} · ${first.document_label || typeNames[first.document_type] || first.document_type}`
  }
  return historyDocument.value ? '保存于 ' + workspace.date(historyDocument.value.updated_at ?? 0) : ''
})
const contextLocked = computed(() => locked.value || authBusy.value || centerBusy.value || workbenchBusy.value)
watch([centerDirty, workbenchDirty], ([center, assistant]) => { documentDirty.value = center || assistant }, { flush: 'sync' })
const date = (value: number) => new Date(value * 1000).toLocaleString('zh-CN')
function age(birth: string) {
  const born = new Date(birth)
  if (!Number.isFinite(born.getTime())) return '年龄未提供'
  const now = new Date()
  let years = now.getFullYear() - born.getFullYear()
  if (now.getMonth() < born.getMonth() || (now.getMonth() === born.getMonth() && now.getDate() < born.getDate())) years--
  return Math.max(0, years) + ' 岁'
}
async function loadReader() {
  const generation = ++readerGeneration
  readerDocument.value = null; historyDocument.value = null; patientHistory.value = null
  if (!patient.value) return
  const encounterId = patient.value.id
  const type = readerType.value
  const list = await api<{ id: string; document_type: string; round_id: string | null; updated_at: number }[]>('/encounters/' + encounterId + '/documents')
  if (generation !== readerGeneration || patient.value?.id !== encounterId) return
  const roundTime = (id: string | null, fallback: number) => {
    const item = rounds.value.find(r => r.id === id)
    return item?.occurred_at ?? item?.created_at ?? fallback
  }
  const cutoff = currentRound.value?.occurred_at ?? currentRound.value?.created_at ?? Infinity
  const history = list.filter(d => d.document_type === 'rounds' && d.round_id !== currentRound.value?.id
    && roundTime(d.round_id, d.updated_at) <= cutoff)
    .sort((a, b) => roundTime(b.round_id, b.updated_at) - roundTime(a.round_id, a.updated_at))[0]
  const draft = list.find(d => d.document_type === type && d.round_id === currentRound.value?.id)
  const latest = draft ?? (type === 'rounds' ? history : list.find(d => d.document_type === type))
  const [loaded, previous, prior] = await Promise.all([
    latest ? api<ClinicalDocument>('/documents/' + latest.id) : Promise.resolve(null),
    history && history.id !== latest?.id ? api<ClinicalDocument>('/documents/' + history.id) : Promise.resolve(null),
    api<HistoryBundle>('/encounters/' + encounterId + '/history?limit=3').catch(() => null),
  ])
  if (generation === readerGeneration && patient.value?.id === encounterId) {
    readerDocument.value = loaded
    historyDocument.value = history?.id === latest?.id ? loaded : previous
    patientHistory.value = prior
  }
}
function onWorkbenchSaved(doc: ClinicalDocument) {
  if (doc.encounter_id !== patient.value?.id) return
  if (doc.document_type === readerType.value && (doc.round_id === currentRound.value?.id || doc.id === readerDocument.value?.id)) {
    readerGeneration++
    // Keep the paper's local editing state separate from the saved revision.
    readerDocument.value = JSON.parse(JSON.stringify(doc)) as ClinicalDocument
  }
  if (doc.id === historyDocument.value?.id) historyDocument.value = JSON.parse(JSON.stringify(doc)) as ClinicalDocument
  editMode.value = 'read'
}
async function saveEditors() {
  await centerEditor.value?.save()
  await workbench.value?.save()
}
async function saveWorkspace() {
  if (!workbench.value) throw new Error('暂无可保存的本次记录，请先新建记录')
  await saveEditors()
  message.value = '当前输入与病历草稿已保存到服务器'
}
async function choosePatient(value: Encounter) {
  if (phase.value !== 'idle' || dirty.value) throw new Error('请先停止并提交录音，保存转写修订后再切换患者')
  await saveEditors()
  editMode.value = 'read'; dockTab.value = 'write'
  preview.value = null; readerDocument.value = null; historyDocument.value = null; patientHistory.value = null; readerGeneration++
  await workspace.selectPatient(value)
  sessionStorage.setItem('neuronote-patient-' + user.value!.id, value.id)
  await loadReader()
}
async function choosePage(page: 'writing' | 'inpatients' | 'admin') {
  if (activePage.value === page) return
  if (phase.value !== 'idle' || dirty.value) throw new Error('请先提交录音并保存转写修订后再切换页面')
  if (page !== 'writing') await saveEditors()
  if (page !== 'writing') editMode.value = 'read'
  activePage.value = page
}
async function openInpatient(value: Encounter) {
  if (patient.value?.id !== value.id) await choosePatient(value)
  await chooseDocument('rounds')
  activePage.value = 'writing'
  dockTab.value = 'write'
  dockCollapsed.value = false
  sessionStorage.setItem('neuronote-dock-collapsed', 'false')
  await nextTick()
  document.getElementById('main')?.focus({ preventScroll: true })
}
async function chooseRound(id: string) {
  if (phase.value !== 'idle' || dirty.value) throw new Error('请先提交录音并保存转写修订后再切换查房')
  await saveEditors()
  editMode.value = 'read'; dockTab.value = 'write'
  let item = rounds.value.find(r => r.id === id)
  if (!item) item = await api('/rounds/' + id)
  if (!item || item.encounter_id !== patient.value?.id) throw new Error('查房上下文不匹配')
  preview.value = null
  await workspace.selectRound(item)
  await loadReader()
}
async function newRecord() {
  if (phase.value !== 'idle' || dirty.value) throw new Error('请先提交录音并保存转写修订后再新建记录')
  await saveEditors()
  preview.value = null
  await workspace.newRound()
  editMode.value = 'read'; dockTab.value = 'write'
  await ensureDocument()
  await loadReader()
  dockCollapsed.value = false
}
async function chooseDocument(type: string) {
  await saveEditors()
  editMode.value = 'read'
  readerType.value = type; preview.value = null
  await loadReader()
}
async function login() {
  await workspace.login()
  if (user.value) { reauthDialog.value?.close(); reauthOpen.value = false }
}
async function logout() {
  if (phase.value !== 'idle' || dirty.value) throw new Error('请先提交录音并保存转写修订后再退出')
  await saveEditors()
  await workspace.logout()
  activePage.value = 'writing'
  editMode.value = 'read'
  readerDocument.value = null; historyDocument.value = null; patientHistory.value = null; preview.value = null; reauthDialog.value?.close(); reauthOpen.value = false
}
function openReauth() {
  if (!user.value) return
  username.value = user.value.username; reauthOpen.value = true
  nextTick(() => reauthDialog.value?.showModal())
}
async function openInfo(type: string) {
  infoType.value = type
  infoDialog.value?.showModal()
  if (type === 'connection') {
    connection.value = '正在检查'
    try {
      await api('/health/ready')
      connection.value = '服务连接正常'
    } catch (error) { connection.value = (error as Error).message }
  }
}
const centerEditable = computed(() => {
  const doc = readerDocument.value
  const round = currentRound.value
  if (!doc || !round || !user.value || doc.confirmation || editMode.value !== 'edit') return false
  return doc.round_id === round.id && round.status === 'open' && round.owner_id === user.value.id
})
function onCenterSaved(doc: ClinicalDocument) {
  readerDocument.value = doc
  message.value = '本次病历已保存为新的修订版本'
}
async function ensureDocument() {
  const round = currentRound.value
  if (!round || !patient.value || round.status !== 'open' || round.owner_id !== user.value?.id) {
    throw new Error('请先新建病历，再录入或编辑本次记录')
  }
  if (readerDocument.value?.round_id === round.id && readerDocument.value.document_type === readerType.value) return
  readerDocument.value = await api<ClinicalDocument>('/encounters/' + patient.value.id + '/documents', json('POST', {
    document_type: readerType.value, round_id: round.id, client_key: round.id + '/' + readerType.value,
  }))
}
async function organizeInput() {
  await saveEditors()
  await ensureDocument()
  await nextTick()
  if (!workbench.value) throw new Error('录入区尚未就绪，请稍后重试')
  await workbench.value.generateDocument()
  preview.value = null; editMode.value = 'read'
}
async function enterEdit() {
  if (editMode.value === 'edit') { await finishAndReview(); return }
  await saveEditors()
  await ensureDocument()
  const doc = readerDocument.value!
  if (doc.confirmation) {
    readerDocument.value = await api<ClinicalDocument>('/documents/' + doc.id, json('PUT', {
      expected_revision: doc.revision, snapshot_id: doc.snapshot_id, pending_note: doc.pending_note ?? '',
      sections: doc.sections.map(section => ({ id: section.id, editor_json: section.editor_json, bindings: section.bindings })),
    }))
  }
  preview.value = null; editMode.value = 'edit'; dockTab.value = 'write'; dockCollapsed.value = false
  message.value = '已进入编辑模式，正文自动补全已启用'
  await nextTick()
  document.querySelector<HTMLElement>('.paper-editor [contenteditable="true"]')?.focus()
}
async function finishAndReview() {
  await saveEditors()
  const doc = readerDocument.value
  if (!doc || !doc.sections.some(section => section.text.trim())) throw new Error('请先填写或整理生成病历正文')
  if (doc.generation && doc.generation.input_revision !== currentRound.value?.input_revision) {
    throw new Error('本次输入已改变，请先整理本次记录，再完成并审查')
  }
  editMode.value = 'review'; dockTab.value = 'review'; dockCollapsed.value = false
  await nextTick()
  const reviewed = await reviewPanel.value?.execute()
  message.value = reviewed ? '病历已保存并完成审查，请核对提示后完成本次编辑' : '病历已保存，可在右侧重试审查'
}
async function finishEditing() {
  if (editMode.value !== 'review' || !readerDocument.value) throw new Error('请先完成并审查当前病历')
  await saveEditors()
  const doc = readerDocument.value!
  const confirmed = await api<DocumentConfirmation>('/documents/' + doc.id + '/confirm', json('POST', {
    expected_revision: doc.revision, acknowledged: true,
  }))
  readerDocument.value = { ...doc, confirmation: confirmed }
  editMode.value = 'read'
  message.value = '本次编辑已完成，确认版已保存'
}
async function openSavedDocument(doc: ClinicalDocument) {
  await saveEditors()
  editMode.value = 'read'; readerType.value = doc.document_type; preview.value = null
  if (doc.round_id && doc.round_id !== currentRound.value?.id) await chooseRound(doc.round_id)
  readerDocument.value = await api<ClinicalDocument>('/documents/' + doc.id)
}
function showPreview(value: DocumentConfirmation) {
  if (value.patient_context.encounter_id !== patient.value?.id) { message.value = '确认版不属于当前患者'; return }
  preview.value = value
  message.value = '左侧显示服务器确认版，尚未写回医院'
}
function printDocument() {
  if (preview.value) { window.print(); return }
  workbench.value?.printCurrent()
  if (!workbench.value) message.value = '请先创建病历并确认版本'
}
function setFont() { sessionStorage.setItem('neuronote-font', fontSize.value) }
function toggleDock() {
  dockCollapsed.value = !dockCollapsed.value
  sessionStorage.setItem('neuronote-dock-collapsed', String(dockCollapsed.value))
}
function toggleWidth() {
  dockWide.value = !dockWide.value
  sessionStorage.setItem('neuronote-dock-wide', String(dockWide.value))
}
function toggleContext() {
  contextCollapsed.value = !contextCollapsed.value
  sessionStorage.setItem('neuronote-context-collapsed', String(contextCollapsed.value))
}
function saveShortcut(event: KeyboardEvent) {
  if (activePage.value !== 'writing') return
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
    event.preventDefault()
    if (user.value && !busy.value) void perform(saveWorkspace)
  }
}
watch(message, value => {
  if (!value) { showToast.value = false; return }
  showToast.value = true; clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { showToast.value = false }, 6500)
})
watch([ready, user], async ([isReady, loggedIn]) => {
  if (!isReady || !loggedIn || patient.value || !patients.value.length) return
  const id = sessionStorage.getItem('neuronote-patient-' + loggedIn.id)
  const selected = patients.value.find(p => p.id === id) ?? patients.value[0]!
  await perform(() => choosePatient(selected))
})
watch(patients, async list => {
  if (ready.value && user.value && !patient.value && list.length && !busy.value) {
    const id = sessionStorage.getItem('neuronote-patient-' + user.value.id)
    await perform(() => choosePatient(list.find(p => p.id === id) ?? list[0]!))
  }
})
onMounted(() => window.addEventListener('keydown', saveShortcut))
onUnmounted(() => { clearTimeout(toastTimer); window.removeEventListener('keydown', saveShortcut) })
</script>

<template>
  <a class="skip-link" :href="activePage === 'writing' ? '#round-input' : activePage === 'inpatients' ? '#inpatient-query' : '#admin-title'">{{ activePage === 'writing' ? '跳至助手录入区' : activePage === 'inpatients' ? '跳至患者检索区' : '跳至管理员信息' }}</a>
  <div class="workstation-frame" :class="{ 'dock-wide': dockWide, 'dock-collapsed': dockCollapsed, 'assistant-hidden': activePage !== 'writing' }">
  <div class="emr-main">
  <header class="emr-header"><div class="emr-name"><Icon name="files" /><strong>住院电子病历工作站</strong><span class="simulation">本地测试环境 · 院内接口待接入</span></div>
    <nav class="emr-tabs" aria-label="工作站导航">
      <button :class="{ active: activePage === 'inpatients' }" :aria-current="activePage === 'inpatients' ? 'page' : undefined" :disabled="!user || contextLocked" @click="perform(() => choosePage('inpatients'))">住院管理</button>
      <button :class="{ active: activePage === 'writing' }" :aria-current="activePage === 'writing' ? 'page' : undefined" :disabled="!user || contextLocked" @click="perform(() => choosePage('writing'))">病历书写</button>
      <button v-if="user?.role === 'admin'" :class="{ active: activePage === 'admin' }" :aria-current="activePage === 'admin' ? 'page' : undefined" :disabled="!user || contextLocked" @click="perform(() => choosePage('admin'))">系统管理员界面</button></nav>
    <div class="header-actions"><a class="mobile-entry" href="/mobile" target="_blank" rel="noopener">手机端</a><button @click="openInfo('connection')">接入状态</button><button @click="openInfo('about')">产品说明</button>
      <button v-if="user" class="doctor-name" @click="openReauth">{{ user.name }} / {{ user.department }}</button></div>
  </header>
  <div class="emr-ribbon">
    <div v-if="activePage === 'writing'" class="emr-tools"><div>
      <button id="new-document" :disabled="!patient || contextLocked" @click="perform(newRecord)"><Icon name="file-plus" />新建病历</button>
      <button id="toggle-edit" :class="{ 'editing-action': editMode === 'edit' }" :disabled="!patient || contextLocked || reviewBusy" @click="perform(enterEdit)"><Icon :name="editMode === 'edit' ? 'check' : 'files'" />{{ editMode === 'edit' ? '完成并审查' : '进入编辑' }}</button>
      <button id="save-demo" :disabled="!workbench || busy || centerBusy || workbenchBusy || phase !== 'idle'" @click="perform(saveWorkspace)"><Icon name="check" />保存草稿</button>
      <button id="print-paper" :disabled="!patient || busy" @click="printDocument"><Icon name="files" />打印文书</button></div></div>
    <div v-else-if="activePage === 'inpatients'" class="emr-tools inpatient-tools"><span>住院患者列表</span><span class="ribbon-note">选择患者进入病历书写</span></div>
    <div v-else class="emr-tools"><span>系统管理员</span><span class="ribbon-note">账号与系统运行状态</span></div>
  </div>
  <SystemAdmin v-if="user && activePage === 'admin'" :user="user" :connection="connection" :config="config" />
  <InpatientManagement v-if="user && activePage === 'inpatients'" :selected-id="patient?.id" :locked="contextLocked"
    @open-patient="perform(() => openInpatient($event))" />
  <div v-show="activePage === 'writing'" id="clinical-layout" class="clinical-layout">
    <aside class="patient-navigation" aria-label="患者与病历目录">
      <div class="panel-title">患者导航<span>授权患者 · {{ total }} 人</span></div>
      <form class="patient-search" @submit.prevent="perform(() => workspace.loadPatients(true))">
        <input v-model="query" aria-label="检索姓名、住院号或床位" placeholder="姓名 / 住院号 / 床位" maxlength="80" :disabled="!user || busy">
        <button aria-label="查询患者" :disabled="!user || busy"><Icon name="search" /></button>
      </form>
      <div id="case-grid" class="patient-list">
        <button v-for="item in patients" :key="item.id" class="patient-card" :class="{ selected: patient?.id === item.id }" :aria-pressed="patient?.id === item.id"
          :aria-label="'选择 ' + item.name" :disabled="contextLocked" @click="perform(() => choosePatient(item))">
          <span class="patient-bed">{{ item.bed }}<small>床</small></span><span><strong>{{ item.name }}</strong><small>{{ item.sex }} · {{ age(item.birth_date) }} / {{ item.department }}</small></span>
        </button>
      </div>
      <p v-if="user && !patients.length" class="navigation-empty">未找到授权患者</p>
      <div v-if="total > 20" class="patient-pagination"><button :disabled="busy || offset === 0" @click="offset -= 20; perform(() => workspace.loadPatients())">上一页</button>
        <button :disabled="busy || offset + 20 >= total" @click="offset += 20; perform(() => workspace.loadPatients())">下一页</button></div>
      <div class="panel-title document-heading">病历目录</div>
      <nav class="document-tree"><div class="tree-root">住院病历</div>
        <button v-for="type in ['admission','rounds','discharge','transfer']" :key="type" :class="{ active: readerType === type }" :disabled="!patient || busy"
          @click="perform(() => chooseDocument(type))"><Icon name="files" />{{ type === 'rounds' ? '病程记录' : typeNames[type] }}</button>
        <button :disabled="!workbench || busy" @click="perform(() => workbench!.openVersions())"><Icon name="clock" />助手确认版本</button>
      </nav>
      <div class="navigation-bottom"><p>资料时间与来源<br>在核对时分别查看</p><button class="text-button" @click="openInfo('preferences')"><Icon name="sliders" />正文阅读字号</button></div>
    </aside>
    <main id="main" class="emr-editor" tabindex="-1"><div class="document-tab"><div><Icon name="files" /><strong id="document-tab-title">{{ readerTitle }}</strong>
      <span id="emr-patient-tab">{{ patient ? patient.name + ' / ' + patient.bed + '床' : '请选择患者' }}</span></div>
      <span class="document-origin">{{ preview ? '助手确认版 · 仅预览' : readerDocument ? (centerEditable ? '当前草稿 · 可编辑' : '已保存资料 · 只读参考') : '模板结构 · 未填写' }}</span></div>
      <div class="paper-scroll"><article id="medical-paper" class="medical-paper" aria-label="病历文书阅读区">
        <div class="paper-hospital">医院病历模板 · 本地测试</div><h2>{{ readerTitle }}</h2>
        <div class="paper-meta"><span>姓名：{{ patient?.name || '未选择' }}</span><span>性别：{{ patient?.sex || '—' }}</span><span>年龄：{{ patient ? age(patient.birth_date) : '—' }}</span>
          <span>科室：{{ patient?.department || '—' }}</span><span>床号：{{ patient?.bed || '—' }}</span><span>住院号：{{ patient?.hospital_no || '—' }}</span></div>
        <div class="paper-content" :class="'reader-size-' + fontSize">
          <template v-if="preview"><div class="paper-preview-label">助手确认版 v{{ preview.revision }} · 预览，未写回医院</div><pre>{{ preview.text }}</pre></template>
          <template v-else-if="readerDocument">
            <PaperEditor :key="readerDocument.id + '/' + readerDocument.revision" ref="centerEditor" :document="readerDocument"
              :title="readerTitle" :editable="centerEditable" :readonly="workbenchBusy || busy || phase !== 'idle' || dirty || activePage !== 'writing'"
              @dirty="centerDirty = $event" @busy="centerBusy = $event" @saved="onCenterSaved" />
          </template>
          <template v-else><div class="course-heading"><strong>{{ currentRound ? date(currentRound.created_at) : '尚无保存资料' }}</strong><b>{{ readerTitle }}</b></div>
            <p><strong>病情记录：</strong>［尚未提供］</p><p><strong>查体：</strong>［尚未提供］</p><p><strong>诊疗计划：</strong>［尚未提供］</p>
            <p><strong>本次查房：</strong>请在右侧录入并核对本次事实。</p><div class="paper-note">未获得院内历史病历。空缺信息不会自动补成患者事实。</div>
          </template>
        </div><div class="paper-signature">医师签名：［未在医院签署］</div><div class="paper-page">1</div>
      </article></div>
      <footer class="emr-status"><span>{{ message || '本地服务已接入，尚未连接医院 HIS / EMR' }}</span><span>文书阅读区 · 100%</span></footer>
    </main>
  </div>
  </div>
    <aside v-show="activePage === 'writing'" id="workspace-dialog" class="assistant-dock" :class="{ 'context-collapsed': contextCollapsed }" :hidden="dockCollapsed" aria-labelledby="workspace-title">
      <div class="dock-heading"><button class="brand" aria-label="查看智写病历·神外明证品牌说明" @click="openInfo('about')">
        <img src="/brand.png" alt="智写病历·神外明证 NeuroNote Evidence 明证医工队"></button>
        <div class="dock-heading-text"><h1 id="workspace-title">病历书写助手</h1>
          <span v-if="!contextCollapsed">当前患者资料 · 服务器保存</span>
          <span v-else class="dock-context-summary">{{ patient ? patient.name + ' · ' + patient.bed + ' 床' : '登录后查看授权患者' }}</span></div>
        <div class="dock-window-controls"><button id="toggle-patient-context" class="round-control" :aria-label="contextCollapsed ? '展开品牌与患者信息' : '收起品牌与患者信息'" :aria-expanded="!contextCollapsed" aria-controls="dock-patient-context" @click="toggleContext"><Icon :name="contextCollapsed ? 'chevron-down' : 'chevron-up'" /></button>
          <button id="expand-dock" class="round-control" :aria-label="dockWide ? '恢复助手宽度' : '加宽助手'" @click="toggleWidth"><Icon name="layout" /></button>
          <button id="close-workspace" class="round-control" aria-label="收起助手" @click="toggleDock"><Icon name="x" /></button></div>
      </div>
      <div id="dock-patient-context" class="workspace-context" :aria-hidden="contextCollapsed" :inert="contextCollapsed"><div><strong id="work-name">{{ patient?.name || '请选择患者' }}</strong>
        <span id="work-meta">{{ patient ? patient.sex + ' · ' + age(patient.birth_date) + ' · ' + patient.bed + ' 床 / ' + patient.department : '登录后查看授权患者' }}</span></div>
        <div id="work-ids" class="context-ids">{{ patient ? patient.hospital_no + ' · 就诊 ' + patient.id.slice(0, 8) : '患者上下文未绑定' }}</div>
        <div class="context-label">{{ patient ? '当前患者已绑定' : '等待患者上下文' }}<span>本地测试环境</span></div>
        <label v-if="rounds.length" class="round-picker">本次查房<select :value="currentRound?.id" :disabled="contextLocked" @change="perform(() => chooseRound(($event.target as HTMLSelectElement).value))">
          <option v-for="item in rounds" :key="item.id" :value="item.id">{{ date(item.occurred_at ?? item.created_at) }} · {{ item.status === 'open' ? '进行中' : '已结束' }}{{ item.owner_id !== user?.id ? ' · 只读' : '' }}</option></select></label>
      </div>
      <div class="dock-tabs" role="tablist" aria-label="右侧面板">
        <button role="tab" id="dock-tab-write" aria-controls="dock-panel-write" :aria-selected="dockTab === 'write'" @click="dockTab = 'write'">病历书写</button>
        <button role="tab" id="dock-tab-review" aria-controls="dock-panel-review" :aria-selected="dockTab === 'review'" @click="dockTab = 'review'">审查病历</button>
      </div>
      <div v-show="dockTab === 'write'" id="dock-panel-write" class="dock-write" role="tabpanel" aria-labelledby="dock-tab-write">
        <RoundWorkbench v-if="user && patient && currentRound" :key="user.id + '/' + patient.id + '/' + currentRound.id + '/' + readerType" ref="workbench" :workspace="workspace"
          :document="readerDocument" :document-type="readerType"
          :history-text="historyText" :history-time="historyTime" @dirty="workbenchDirty = $event" @busy="workbenchBusy = $event" @saved="onWorkbenchSaved" @preview="showPreview"
          @organize="perform(organizeInput)" @open-document="perform(() => openSavedDocument($event))" />
        <template v-else>
          <div class="work-content"><section class="stage"><h2>本次查房输入</h2><p class="section-description">{{ patient ? '点击顶部“新建病历”后开始录入。' : '登录并选择授权患者后开始查房记录。' }}</p>
            <label class="field-label">本次查房时间</label><input type="datetime-local" disabled><label class="field-label">口述整理或手工输入</label><textarea rows="10" disabled></textarea></section></div>
          <div class="work-footer"><div><span class="save-mark"></span>尚未创建病历</div><button class="button button-primary" disabled>整理本次记录</button></div>
        </template>
      </div>
      <div v-show="dockTab === 'review'" id="dock-panel-review" class="dock-review" role="tabpanel" aria-labelledby="dock-tab-review">
        <div class="review-content">
          <NormalizationReview v-if="readerDocument?.generation?.normalization?.mode" class="review-normalization"
            :report="readerDocument.generation.normalization" :warnings="readerDocument.generation.warnings" />
          <ReasonablenessPanel :key="(readerDocument?.id ?? 'none') + '/' + readerDocument?.revision" ref="reviewPanel" :document-id="readerDocument?.id" :document="readerDocument" @busy="reviewBusy = $event" />
        </div>
        <div class="work-footer"><div><span class="save-mark" :class="{ saved: Boolean(readerDocument?.confirmation) }"></span><span>{{ readerDocument?.confirmation ? '本次编辑已完成' : reviewBusy ? '正在审查…' : editMode === 'review' ? '请核对审查提示' : '请先完成并审查' }}</span></div>
          <button id="finish-editing" class="button button-primary" :disabled="editMode !== 'review' || !readerDocument || contextLocked || reviewBusy" @click="perform(finishEditing)">完成本次编辑</button></div>
      </div>
    </aside>
    <button v-show="activePage === 'writing'" id="reopen-dock" class="dock-reopen" :hidden="!dockCollapsed" aria-label="展开病历书写助手" @click="toggleDock"><img src="/brand.png" alt="智写病历·神外明证"><span>展开助手</span></button>
  </div>
  <div v-if="!user" class="auth-backdrop"><section class="auth-card" aria-labelledby="login-title">
    <img src="/brand.png" alt="智写病历·神外明证"><h2 id="login-title">登录病历工作站</h2><p>使用授权账号访问患者与查房记录。</p>
    <form @submit.prevent="login"><label>账号<input v-model="username" autocomplete="username" required :disabled="authBusy"></label>
      <label>密码<input v-model="password" type="password" autocomplete="current-password" required :disabled="authBusy"></label>
      <button class="button button-primary" :disabled="authBusy">{{ authBusy ? '正在登录' : '登录' }}</button></form>
    <p class="input-footnote">调试账号 doctor · 密码 demo-change-me</p>
 <p v-if="debugAdminHint" class="input-footnote">调试模式 · {{ debugAdminHint }}</p>
    <p v-if="message" role="alert">{{ message }}</p>
  </section></div>
  <dialog ref="reauthDialog" class="info-dialog" @close="reauthOpen = false">
    <template v-if="reauthOpen"><div class="info-heading"><h2>账号与登录会话</h2><button class="round-control" aria-label="关闭账号窗口" @click="reauthDialog?.close()"><Icon name="x" /></button></div>
      <form class="auth-form" @submit.prevent="login"><label>账号<input v-model="username" readonly autocomplete="username"></label><label>密码<input v-model="password" type="password" required autocomplete="current-password"></label>
        <button class="button button-primary" :disabled="authBusy">续登录</button><button type="button" class="button button-secondary" :disabled="contextLocked" @click="perform(logout)">退出登录</button></form></template>
  </dialog>
  <dialog ref="infoDialog" class="info-dialog" aria-labelledby="info-title">
    <div class="info-heading"><h2 id="info-title">{{ infoType === 'connection' ? '接口与当前环境' : infoType === 'preferences' ? '正文阅读字号' : '智写病历·神外明证' }}</h2>
      <button class="round-control" aria-label="关闭说明" @click="infoDialog?.close()"><Icon name="x" /></button></div>
    <template v-if="infoType === 'connection'"><p>{{ connection }}</p><div class="info-row"><span>身份与患者权限</span><span class="badge badge-blue">{{ user ? '已登录授权账号' : '等待登录' }}</span></div>
      <div class="info-row"><span>录音编码</span><span class="badge badge-mint">WASM libopus · 64 kbps · 语音优化</span></div><div class="info-row"><span>语音转写</span><span class="badge badge-neutral">{{ config?.asr_provider === 'demo' ? '演示输出' : config?.asr_model || config?.asr_provider || '未连接' }}{{ config?.asr_provider === 'qwen_flash' ? ' · API' : '' }}</span></div>
      <div class="info-row"><span>自动补全</span><span class="badge badge-neutral">{{ config?.text_model_provider === 'http' && config?.text_model_protocol === 'responses' ? 'Responses 文本模型' : '未配置文本模型' }}</span></div>
      <div class="info-row"><span>医院 HIS / EMR</span><span class="badge badge-amber">尚未接入</span></div><p>草稿与确认版保存于当前服务。医院签名与写回需要接入院内接口。</p></template>
    <template v-else-if="infoType === 'preferences'"><p>仅调整阅读区字号，不改变病历内容。</p><label class="settings-row">正文阅读字号<select v-model="fontSize" aria-label="正文阅读字号" @change="setFont">
      <option value="15">标准 · 15 px</option><option value="17">舒适 · 17 px</option><option value="19">大字 · 19 px</option></select></label></template>
    <template v-else><img src="/brand.png" alt="智写病历·神外明证 NeuroNote Evidence 明证医工队"><p>将本次录入、录音核对、确认事实、辅助书写和版本导出放在同一工作站。</p>
      <p>当前采用本地服务与测试患者，确认版不等同于医院签署病历。远程文本模型统一使用 OpenAI Responses 格式。</p></template>
  </dialog>
  <div v-if="showToast && message" id="toast" class="toast" role="status" aria-label="操作提示" aria-live="polite">{{ message }}</div>
</template>
