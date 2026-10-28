<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, json, type Encounter, type Round, type ReasonablenessRun } from './api'
import type { ClinicalDocument, DocumentConfirmation } from './completion/types'
import { useWorkspace } from './workstation/useWorkspace'
import { useClinicalReader } from './composables/useClinicalReader'
import { useDockLayout } from './composables/useDockLayout'
import { usePaneLayout } from './composables/usePaneLayout'
import { useReadingPreferences } from './composables/useReadingPreferences'
import { DOCK_MIN_WIDTH, LAYOUT_STORAGE, SIDEBAR_MAX_WIDTH, SIDEBAR_MIN_WIDTH } from './app/constants'
import type { DockTab, DocumentStatus, EditMode, WorkspacePage } from './app/types'
import AppHeader from './components/layout/AppHeader.vue'
import WorkRibbon from './components/layout/WorkRibbon.vue'
import PatientSidebar from './components/layout/PatientSidebar.vue'
import DocumentPane from './components/layout/DocumentPane.vue'
import AssistantDock from './components/layout/AssistantDock.vue'
import DockResizer from './components/layout/DockResizer.vue'
import SidebarResizer from './components/layout/SidebarResizer.vue'
import Icon from './workstation/Icon.vue'
import LoginOverlay from './components/dialogs/LoginOverlay.vue'
import AccountDialog from './components/dialogs/AccountDialog.vue'
import InfoDialog from './components/dialogs/InfoDialog.vue'
import AppToast from './components/AppToast.vue'
import InpatientManagement from './workstation/InpatientManagement.vue'
import SystemAdmin from './workstation/SystemAdmin.vue'

const workspace = useWorkspace()
const {
  ready, user, username, password, config, message, query, patients, total, offset, patient,
  rounds, currentRound, locked, phase, dirty, authBusy, busy, documentDirty, perform,
} = workspace
const debugAdminHint = import.meta.env.DEV ? (import.meta.env.VITE_DEBUG_ADMIN_HINT ?? '') : ''

const assistant = ref<InstanceType<typeof AssistantDock>>()
const documentPane = ref<InstanceType<typeof DocumentPane>>()
const editMode = ref<EditMode>('read')
const reviewBusy = ref(false)
const reviewRun = ref<ReasonablenessRun | null>(null)
const activeFindingIds = ref<string[]>([])
const centerDirty = ref(false)
const centerBusy = ref(false)
const workbenchDirty = ref(false)
const workbenchBusy = ref(false)
const activePage = ref<WorkspacePage>('writing')
const dockTab = ref<DockTab>('write')
const accountOpen = ref(false)
const infoOpen = ref(false)
const infoType = ref('about')
const connection = ref('正在检查')

const {
  dockCollapsed, dockWide, contextCollapsed, maxDockWidth, effectiveDockWidth,
  layoutPresets, activeLayout, frameStyle: dockFrameStyle,
  applyWidth, persistWidth, nudgeWidth, setWidthLimit, resetWidth, chooseLayout,
  toggleDock, revealDock, toggleContext,
} = useDockLayout()
const {
  sidebarCollapsed, effectiveSidebarWidth, sidebarStyle,
  applySidebarWidth, persistSidebarWidth, nudgeSidebarWidth, setSidebarWidthLimit,
  resetSidebarWidth, toggleSidebar,
} = usePaneLayout()
const frameStyle = computed(() => ({ ...dockFrameStyle.value, ...sidebarStyle.value }))
const { fontSize, canDecrease, canIncrease, setFont, adjustFont } = useReadingPreferences()
const reader = useClinicalReader(workspace)
const {
  type: readerType, document: readerDocument, preview,
  title: readerTitle, historyText, historyTime,
} = reader
const currentReview = computed(() => reviewRun.value?.document_id === readerDocument.value?.id
  && reviewRun.value?.state_version === readerDocument.value?.revision ? reviewRun.value : null)
watch([() => readerDocument.value?.id, () => readerDocument.value?.revision], () => {
  reviewRun.value = null; activeFindingIds.value = []
})
async function focusReviewFindings(ids: string[]) {
  const valid = ids.filter(id => currentReview.value?.findings.some(item => item.id === id))
  if (!valid.length) return
  activeFindingIds.value = valid
  dockTab.value = 'review'; revealDock()
  await nextTick()
  if (activeFindingIds.value.join('|') === valid.join('|')) assistant.value?.focusReviewFinding(valid[0]!)
}

const workbenchReady = computed(() => Boolean(user.value && patient.value && currentRound.value))
const contextLocked = computed(() => locked.value || authBusy.value || centerBusy.value || workbenchBusy.value)
const centerEditable = computed(() => {
  const document = readerDocument.value
  const round = currentRound.value
  if (!document || !round || !user.value || document.confirmation || editMode.value !== 'edit') return false
  return document.round_id === round.id && round.status === 'open' && round.owner_id === user.value.id
})
const canLocateFindings = computed(() => Boolean(currentReview.value && !centerEditable.value && !preview.value))
async function locateReviewFinding(id: string) {
  if (!canLocateFindings.value || !currentReview.value?.findings.some(item => item.id === id)) return
  activeFindingIds.value = [id]
  await nextTick()
  if (canLocateFindings.value && activeFindingIds.value[0] === id) documentPane.value?.focusFinding(id)
}
const readerStatus = computed<DocumentStatus>(() => {
  if (preview.value) return { tone: 'mint', label: '助手确认版 · 仅预览' }
  const document = readerDocument.value
  if (!document) return { tone: 'neutral', label: '模板结构 · 未填写' }
  if (document.confirmation) return { tone: 'mint', label: '已确认版 · 只读留痕' }
  if (centerEditable.value) return { tone: 'blue', label: '当前草稿 · 可编辑' }
  return { tone: 'neutral', label: '已保存资料 · 只读参考' }
})
const readerMeta = computed(() => {
  const document = readerDocument.value
  if (!document) return ''
  const version = `v${document.revision}`
  return document.updated_at ? `${version} · ${new Date(document.updated_at * 1000).toLocaleString('zh-CN')}` : version
})
const documentReadonly = computed(() =>
  workbenchBusy.value || busy.value || phase.value !== 'idle' || dirty.value || activePage.value !== 'writing')

watch([centerDirty, workbenchDirty], ([center, helper]) => {
  documentDirty.value = center || helper
}, { flush: 'sync' })

async function saveEditors() {
  await documentPane.value?.save()
  await assistant.value?.save()
}
async function saveWorkspace() {
  if (!workbenchReady.value) throw new Error('暂无可保存的本次记录，请先新建记录')
  await saveEditors()
  message.value = '当前输入与病历草稿已保存到服务器'
}
async function choosePatient(value: Encounter) {
  if (phase.value !== 'idle' || dirty.value) throw new Error('请先停止并提交录音，保存转写修订后再切换患者')
  await saveEditors()
  editMode.value = 'read'
  dockTab.value = 'write'
  reader.reset()
  await workspace.selectPatient(value)
  sessionStorage.setItem(LAYOUT_STORAGE.patient + user.value!.id, value.id)
  await reader.load()
}
async function choosePage(page: WorkspacePage) {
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
  revealDock()
  await nextTick()
  document.getElementById('main')?.focus({ preventScroll: true })
}
async function chooseRound(id: string) {
  if (phase.value !== 'idle' || dirty.value) throw new Error('请先提交录音并保存转写修订后再切换查房')
  await saveEditors()
  editMode.value = 'read'
  dockTab.value = 'write'
  let item = rounds.value.find(round => round.id === id)
  if (!item) item = await api<Round>('/rounds/' + id)
  if (!item || item.encounter_id !== patient.value?.id) throw new Error('查房上下文不匹配')
  reader.clearPreview()
  await workspace.selectRound(item)
  await reader.load()
}
async function newRecord() {
  if (phase.value !== 'idle' || dirty.value) throw new Error('请先提交录音并保存转写修订后再新建记录')
  await saveEditors()
  reader.clearPreview()
  await workspace.newRound()
  editMode.value = 'read'
  dockTab.value = 'write'
  await ensureDocument()
  await reader.load()
  revealDock()
}
async function chooseDocument(type: string) {
  await saveEditors()
  editMode.value = 'read'
  reader.type.value = type
  reader.clearPreview()
  await reader.load()
}
async function ensureDocument() {
  const round = currentRound.value
  if (!round || !patient.value || round.status !== 'open' || round.owner_id !== user.value?.id) {
    throw new Error('请先新建病历，再录入或编辑本次记录')
  }
  if (readerDocument.value?.round_id === round.id && readerDocument.value.document_type === readerType.value) return
  reader.setDocument(await api<ClinicalDocument>('/encounters/' + patient.value.id + '/documents', json('POST', {
    document_type: readerType.value, round_id: round.id, client_key: round.id + '/' + readerType.value,
  })))
}
async function organizeInput() {
  await saveEditors()
  await ensureDocument()
  await nextTick()
  if (!assistant.value) throw new Error('录入区尚未就绪，请稍后重试')
  await assistant.value.generateDocument()
  reader.clearPreview()
  editMode.value = 'read'
}
async function enterEdit() {
  if (editMode.value === 'edit') { await finishAndReview(); return }
  await saveEditors()
  await ensureDocument()
  const doc = readerDocument.value!
  if (doc.confirmation) {
    reader.setDocument(await api<ClinicalDocument>('/documents/' + doc.id, json('PUT', {
      expected_revision: doc.revision, snapshot_id: doc.snapshot_id, pending_note: doc.pending_note ?? '',
      sections: doc.sections.map(section => ({ id: section.id, editor_json: section.editor_json, bindings: section.bindings })),
    })))
  }
  reader.clearPreview()
  editMode.value = 'edit'
  dockTab.value = 'write'
  revealDock()
  message.value = '已进入编辑模式，正文自动补全已启用'
  await nextTick()
  document.querySelector<HTMLElement>('.paper-editor [contenteditable="true"]')?.focus()
}
async function finishAndReview() {
  await saveEditors()
  const document = readerDocument.value
  if (!document || !document.sections.some(section => section.text.trim())) throw new Error('请先填写或整理生成病历正文')
  if (document.generation && document.generation.input_revision !== currentRound.value?.input_revision) {
    throw new Error('本次输入已改变，请先整理本次记录，再完成并审查')
  }
  editMode.value = 'review'
  dockTab.value = 'review'
  revealDock()
  await nextTick()
  const reviewed = await assistant.value?.executeReview()
  message.value = reviewed ? '病历已保存并完成审查，请核对提示后完成本次编辑' : '病历已保存，可在右侧重试审查'
}
async function finishEditing() {
  if (editMode.value !== 'review' || !readerDocument.value) throw new Error('请先完成并审查当前病历')
  await saveEditors()
  const document = readerDocument.value!
  const confirmed = await api<DocumentConfirmation>('/documents/' + document.id + '/confirm', json('POST', {
    expected_revision: document.revision, acknowledged: true,
  }))
  reader.setDocument({ ...document, confirmation: confirmed })
  editMode.value = 'read'
  message.value = '本次编辑已完成，确认版已保存'
}
async function openSavedDocument(document: ClinicalDocument) {
  await saveEditors()
  editMode.value = 'read'
  reader.type.value = document.document_type
  reader.clearPreview()
  if (document.round_id && document.round_id !== currentRound.value?.id) await chooseRound(document.round_id)
  reader.setDocument(await api<ClinicalDocument>('/documents/' + document.id))
}
function onCenterSaved(document: ClinicalDocument) {
  reader.setDocument(document)
  message.value = '本次病历已保存为新的修订版本'
}
function onWorkbenchSaved(document: ClinicalDocument) {
  reader.applySaved(document)
  editMode.value = 'read'
}
function showPreview(value: DocumentConfirmation) {
  if (value.patient_context.encounter_id !== patient.value?.id) { message.value = '确认版不属于当前患者'; return }
  reader.showPreview(value)
  message.value = '左侧显示服务器确认版，尚未写回医院'
}
function printDocument() {
  if (preview.value) { window.print(); return }
  if (workbenchReady.value) assistant.value?.printCurrent()
  else message.value = '请先创建病历并确认版本'
}
async function login() {
  await workspace.login()
  if (user.value) accountOpen.value = false
}
async function logout() {
  if (phase.value !== 'idle' || dirty.value) throw new Error('请先提交录音并保存转写修订后再退出')
  await saveEditors()
  await workspace.logout()
  activePage.value = 'writing'
  editMode.value = 'read'
  reader.reset()
  accountOpen.value = false
}
function openReauth() {
  if (!user.value) return
  username.value = user.value.username
  accountOpen.value = true
}
async function openInfo(type: string) {
  infoType.value = type
  infoOpen.value = true
  if (type === 'connection') {
    connection.value = '正在检查'
    try {
      await api('/health/ready')
      connection.value = '服务连接正常'
    } catch (error) { connection.value = (error as Error).message }
  }
}
function changePatientPage(delta: number) {
  offset.value += delta * 20
  void perform(() => workspace.loadPatients())
}
function openVersions() {
  if (assistant.value) assistant.value.openVersions()
}
function saveShortcut(event: KeyboardEvent) {
  if (activePage.value !== 'writing') return
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
    event.preventDefault()
    if (user.value && !busy.value) void perform(saveWorkspace)
  }
}
watch([ready, user], async ([isReady, loggedIn]) => {
  if (!isReady || !loggedIn || patient.value || !patients.value.length) return
  const id = sessionStorage.getItem(LAYOUT_STORAGE.patient + loggedIn.id)
  const selected = patients.value.find(item => item.id === id) ?? patients.value[0]!
  await perform(() => choosePatient(selected))
})
watch(patients, async list => {
  if (ready.value && user.value && !patient.value && list.length && !busy.value) {
    const id = sessionStorage.getItem(LAYOUT_STORAGE.patient + user.value.id)
    await perform(() => choosePatient(list.find(item => item.id === id) ?? list[0]!))
  }
})
onMounted(() => window.addEventListener('keydown', saveShortcut))
onUnmounted(() => window.removeEventListener('keydown', saveShortcut))
</script>

<template>
  <a class="skip-link" :href="activePage === 'writing' ? '#round-input' : activePage === 'inpatients' ? '#inpatient-query' : '#admin-title'">{{ activePage === 'writing' ? '跳至助手录入区' : activePage === 'inpatients' ? '跳至患者检索区' : '跳至管理员信息' }}</a>
  <div class="workstation-frame" :class="{ 'dock-wide': dockWide, 'dock-collapsed': dockCollapsed, 'sidebar-collapsed': sidebarCollapsed, 'assistant-hidden': activePage !== 'writing' }" :style="frameStyle">
    <div class="emr-main">
      <AppHeader :user="user" :page="activePage" :locked="contextLocked"
        @navigate="perform(() => choosePage($event))" @open-info="openInfo" @open-account="openReauth" />
      <WorkRibbon :page="activePage" :patient="patient" :locked="contextLocked" :edit-mode="editMode"
        :review-busy="reviewBusy" :workbench-ready="workbenchReady" :busy="busy" :center-busy="centerBusy"
        :workbench-busy="workbenchBusy" :phase="phase"
        @new-record="perform(newRecord)" @enter-edit="perform(enterEdit)" @save="perform(saveWorkspace)" @print="printDocument" />
      <SystemAdmin v-if="user && activePage === 'admin'" :user="user" :connection="connection" :config="config" />
      <InpatientManagement v-if="user && activePage === 'inpatients'" :selected-id="patient?.id" :locked="contextLocked"
        @open-patient="perform(() => openInpatient($event))" />
      <div v-show="activePage === 'writing'" id="clinical-layout" class="clinical-layout"
        :class="{ 'sidebar-collapsed': sidebarCollapsed }">
        <PatientSidebar v-model:query="query" :user="user" :locked="contextLocked" :total="total" :patients="patients"
          :selected-id="patient?.id" :busy="busy" :offset="offset" :document-type="readerType"
          :workbench-ready="workbenchReady"
          @search="perform(() => workspace.loadPatients(true))" @select-patient="perform(() => choosePatient($event))"
          @page="changePatientPage" @select-document="perform(() => chooseDocument($event))"
          @open-versions="perform(async () => openVersions())" @open-preferences="openInfo('preferences')"
          @toggle="toggleSidebar" />
        <SidebarResizer v-if="!sidebarCollapsed" :width="effectiveSidebarWidth"
          :min="SIDEBAR_MIN_WIDTH" :max="SIDEBAR_MAX_WIDTH"
          @resize="applySidebarWidth" @commit="persistSidebarWidth" @reset="resetSidebarWidth"
          @nudge="nudgeSidebarWidth" @limit="setSidebarWidthLimit" />
        <button v-show="sidebarCollapsed" type="button" class="sidebar-reopen" aria-label="展开患者导航"
          @click="toggleSidebar"><Icon name="chevron-right" /><span>患者导航</span></button>
        <DocumentPane ref="documentPane" v-show="activePage === 'writing'" :patient="patient" :current-round="currentRound"
          :title="readerTitle" :document="readerDocument" :preview="preview" :status="readerStatus" :meta="readerMeta"
          :editable="centerEditable" :readonly="documentReadonly" :font-size="fontSize" :can-decrease="canDecrease"
          :can-increase="canIncrease" :message="message"
          :review="currentReview" :active-finding-ids="activeFindingIds" @finding-focus="focusReviewFindings"
          @font-adjust="adjustFont" @dirty="centerDirty = $event" @busy="centerBusy = $event" @saved="onCenterSaved" />
      </div>
    </div>
    <DockResizer v-if="activePage === 'writing' && !dockCollapsed" :width="effectiveDockWidth" :min="DOCK_MIN_WIDTH"
      :max="maxDockWidth" @resize="applyWidth" @commit="persistWidth"
      @reset="resetWidth" @nudge="nudgeWidth" @limit="setWidthLimit" />
    <AssistantDock ref="assistant" v-show="activePage === 'writing'" v-model:dock-tab="dockTab"
      :workspace="workspace" :user="user" :patient="patient" :rounds="rounds" :current-round="currentRound"
      :context-locked="contextLocked" :context-collapsed="contextCollapsed" :dock-collapsed="dockCollapsed"
      :reader-document="readerDocument" :reader-type="readerType" :history-text="historyText"
      :history-time="historyTime" :edit-mode="editMode" :review-busy="reviewBusy"
      :layout-presets="layoutPresets" :active-layout="activeLayout" :effective-dock-width="effectiveDockWidth"
      :active-finding-ids="activeFindingIds" @review-changed="reviewRun = $event"
      :can-locate-findings="canLocateFindings" @locate-finding="locateReviewFinding"
      @toggle-context="toggleContext" @close="toggleDock" @choose-layout="chooseLayout"
      @select-round="perform(() => chooseRound($event))" @open-info="openInfo"
      @workbench-dirty="workbenchDirty = $event" @workbench-busy="workbenchBusy = $event"
      @workbench-saved="onWorkbenchSaved" @preview="showPreview" @organize="perform(organizeInput)"
      @open-document="perform(() => openSavedDocument($event))" @review-busy="reviewBusy = $event"
      @finish-editing="perform(finishEditing)" />
    <button v-show="activePage === 'writing'" id="reopen-dock" class="dock-reopen" :hidden="!dockCollapsed"
      aria-label="展开病历书写助手" @click="toggleDock"><img src="/brand.png" alt="智写病历·神外明证"><span>展开助手</span></button>
  </div>
  <LoginOverlay v-if="!user" v-model:username="username" v-model:password="password" :auth-busy="authBusy"
    :message="message" :debug-admin-hint="debugAdminHint" @submit="login" />
  <AccountDialog v-if="user" v-model:open="accountOpen" v-model:username="username" v-model:password="password"
    :auth-busy="authBusy" :locked="contextLocked" @submit="login" @logout="perform(logout)" />
  <InfoDialog v-model:open="infoOpen" :font-size="fontSize" :type="infoType" :connection="connection"
    :config="config" :user="user" @update:font-size="setFont" />
  <AppToast :message="message" />
</template>
