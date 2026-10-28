<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { computed, ref } from 'vue'
import Icon from '../../workstation/Icon.vue'
import NormalizationReview from '../../workstation/NormalizationReview.vue'
import ReasonablenessPanel from '../../workstation/ReasonablenessPanel.vue'
import RoundWorkbench from '../../workstation/RoundWorkbench.vue'
import type { Workspace } from '../../workstation/useWorkspace'
import type { Encounter, Round, User, ReasonablenessRun } from '../../api'
import type { ClinicalDocument, DocumentConfirmation } from '../../completion/types'
import type { DockTab, EditMode, LayoutPreset } from '../../app/types'
import { calculateAge, formatDate } from '../../utils/format'
import LayoutMenu from './LayoutMenu.vue'

const props = defineProps<{
  workspace: Workspace
  user: User | null
  patient?: Encounter
  rounds: Round[]
  currentRound?: Round
  contextLocked: boolean
  contextCollapsed: boolean
  dockCollapsed: boolean
  readerDocument: ClinicalDocument | null
  readerType: string
  historyText: string
  historyTime: string
  editMode: EditMode
  reviewBusy: boolean
  layoutPresets: LayoutPreset[]
  activeLayout: string
  effectiveDockWidth: number
  activeFindingIds?: string[]
  canLocateFindings?: boolean
}>()
const dockTab = defineModel<DockTab>('dockTab', { required: true })
const emit = defineEmits<{
  toggleContext: []
  close: []
  chooseLayout: [preset: LayoutPreset]
  selectRound: [roundId: string]
  openInfo: [type: string]
  workbenchDirty: [value: boolean]
  workbenchBusy: [value: boolean]
  workbenchSaved: [document: ClinicalDocument]
  preview: [confirmation: DocumentConfirmation]
  organize: []
  openDocument: [document: ClinicalDocument]
  reviewBusy: [value: boolean]
  finishEditing: []
  reviewChanged: [run: ReasonablenessRun | null]
  locateFinding: [id: string]
}>()

const workbench = ref<InstanceType<typeof RoundWorkbench>>()
const reviewPanel = ref<InstanceType<typeof ReasonablenessPanel>>()
const hasWorkbench = computed(() => Boolean(props.user && props.patient && props.currentRound))

async function save() {
  await workbench.value?.save()
}
async function generateDocument() {
  if (!workbench.value) throw new Error('录入区尚未就绪，请稍后重试')
  await workbench.value.generateDocument()
}
async function executeReview() {
  return reviewPanel.value?.execute()
}
function openVersions() {
  workbench.value?.openVersions()
}
function printCurrent() {
  workbench.value?.printCurrent()
}
function focusReviewFinding(id: string) { reviewPanel.value?.focusFinding(id) }

defineExpose({ save, generateDocument, executeReview, openVersions, printCurrent, focusReviewFinding })
</script>

<template>
  <aside id="workspace-dialog" class="assistant-dock"
    :class="{ 'context-collapsed': props.contextCollapsed }" :hidden="props.dockCollapsed" aria-labelledby="workspace-title">
    <div class="dock-heading">
      <button class="brand" aria-label="查看智写病历·神外明证品牌说明" @click="emit('openInfo', 'about')">
        <img src="/brand.png" alt="智写病历·神外明证 NeuroNote Evidence 明证医工队">
      </button>
      <div class="dock-heading-text">
        <h1 id="workspace-title">病历书写助手</h1>
        <span v-if="!props.contextCollapsed">当前患者资料 · 服务器保存</span>
        <span v-else class="dock-context-summary">{{ props.patient ? props.patient.name + ' · ' + props.patient.bed + ' 床' : '登录后查看授权患者' }}</span>
      </div>
      <div class="dock-window-controls">
        <button id="toggle-patient-context" class="round-control"
          :aria-label="props.contextCollapsed ? '展开品牌与患者信息' : '收起品牌与患者信息'"
          :aria-expanded="!props.contextCollapsed" aria-controls="dock-patient-context"
          @click="emit('toggleContext')"><Icon :name="props.contextCollapsed ? 'chevron-down' : 'chevron-up'" /></button>
        <LayoutMenu :presets="props.layoutPresets" :active="props.activeLayout" :current-width="props.effectiveDockWidth"
          @choose="emit('chooseLayout', $event)" />
        <button id="close-workspace" class="round-control" aria-label="收起助手" @click="emit('close')"><Icon name="x" /></button>
      </div>
    </div>
    <div id="dock-patient-context" class="workspace-context" :aria-hidden="props.contextCollapsed" :inert="props.contextCollapsed">
      <div>
        <strong id="work-name">{{ props.patient?.name || '请选择患者' }}</strong>
        <span id="work-meta">{{ props.patient
          ? props.patient.sex + ' · ' + calculateAge(props.patient.birth_date) + ' · ' + props.patient.bed + ' 床 / ' + props.patient.department
          : '登录后查看授权患者' }}</span>
      </div>
      <div id="work-ids" class="context-ids">{{ props.patient ? props.patient.hospital_no + ' · 就诊 ' + props.patient.id.slice(0, 8) : '患者上下文未绑定' }}</div>
      <div class="context-label">{{ props.patient ? '当前患者已绑定' : '等待患者上下文' }}<span>本地测试环境</span></div>
      <label v-if="props.rounds.length" class="round-picker">本次查房
        <select :value="props.currentRound?.id" :disabled="props.contextLocked"
          @change="emit('selectRound', ($event.target as HTMLSelectElement).value)">
          <option v-for="item in props.rounds" :key="item.id" :value="item.id">{{ formatDate(item.occurred_at ?? item.created_at) }} · {{ item.status === 'open' ? '进行中' : '已结束' }}{{ item.owner_id !== props.user?.id ? ' · 只读' : '' }}</option>
        </select>
      </label>
    </div>
    <div class="dock-tabs" role="tablist" aria-label="右侧面板">
      <button role="tab" id="dock-tab-write" aria-controls="dock-panel-write" :aria-selected="dockTab === 'write'"
        @click="dockTab = 'write'">病历书写</button>
      <button role="tab" id="dock-tab-review" aria-controls="dock-panel-review" :aria-selected="dockTab === 'review'"
        @click="dockTab = 'review'">审查病历</button>
    </div>
    <div v-show="dockTab === 'write'" id="dock-panel-write" class="dock-write" role="tabpanel" aria-labelledby="dock-tab-write">
      <RoundWorkbench v-if="hasWorkbench" ref="workbench"
        :key="(props.user?.id ?? '') + '/' + (props.patient?.id ?? '') + '/' + (props.currentRound?.id ?? '') + '/' + props.readerType"
        :workspace="props.workspace" :document="props.readerDocument" :document-type="props.readerType"
        :history-text="props.historyText" :history-time="props.historyTime"
        @dirty="emit('workbenchDirty', $event)" @busy="emit('workbenchBusy', $event)" @saved="emit('workbenchSaved', $event)"
        @preview="emit('preview', $event)" @organize="emit('organize')" @open-document="emit('openDocument', $event)" />
      <template v-else>
        <div class="work-content"><section class="stage"><h2>本次查房输入</h2>
          <p class="section-description">{{ props.patient ? '点击顶部“新建病历”后开始录入。' : '登录并选择授权患者后开始查房记录。' }}</p>
          <label class="field-label">本次查房时间</label><input type="datetime-local" disabled>
          <label class="field-label">口述整理或手工输入</label><textarea rows="10" disabled></textarea></section></div>
        <div class="work-footer"><div><span class="save-mark"></span>尚未创建病历</div>
          <button class="button button-primary" disabled>整理本次记录</button></div>
      </template>
    </div>
    <div v-show="dockTab === 'review'" id="dock-panel-review" class="dock-review" role="tabpanel" aria-labelledby="dock-tab-review">
      <div class="review-content">
        <NormalizationReview v-if="props.readerDocument?.generation?.normalization?.mode" class="review-normalization"
          :report="props.readerDocument.generation.normalization" :warnings="props.readerDocument.generation.warnings" />
        <ReasonablenessPanel :key="(props.readerDocument?.id ?? 'none') + '/' + (props.readerDocument?.revision ?? '')"
          ref="reviewPanel" :document-id="props.readerDocument?.id" :document="props.readerDocument"
          :active-finding-ids="props.activeFindingIds" @review-changed="emit('reviewChanged', $event)"
          :can-locate-findings="props.canLocateFindings" @locate-finding="emit('locateFinding', $event)"
          @busy="emit('reviewBusy', $event)" />
      </div>
      <div class="work-footer"><div>
        <span class="save-mark" :class="{ saved: Boolean(props.readerDocument?.confirmation) }"></span>
        <span>{{ props.readerDocument?.confirmation ? '本次编辑已完成' : props.reviewBusy ? '正在审查…' : props.editMode === 'review' ? '请核对审查提示' : '请先完成并审查' }}</span>
      </div>
        <button id="finish-editing" class="button button-primary"
          :disabled="props.editMode !== 'review' || !props.readerDocument || props.contextLocked || props.reviewBusy"
          @click="emit('finishEditing')">完成本次编辑</button>
      </div>
    </div>
  </aside>
</template>
