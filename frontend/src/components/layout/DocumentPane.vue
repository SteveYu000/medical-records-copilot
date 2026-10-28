<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { ref } from 'vue'
import Icon from '../../workstation/Icon.vue'
import PaperEditor from '../../workstation/PaperEditor.vue'
import type { Encounter, Round, ReasonablenessRun } from '../../api'
import type { ClinicalDocument, DocumentConfirmation } from '../../completion/types'
import type { DocumentStatus } from '../../app/types'
import { calculateAge, formatDate } from '../../utils/format'

const props = defineProps<{
  patient?: Encounter
  currentRound?: Round
  title: string
  document: ClinicalDocument | null
  preview: DocumentConfirmation | null
  status: DocumentStatus
  meta: string
  editable: boolean
  readonly: boolean
  fontSize: string
  canDecrease: boolean
  canIncrease: boolean
  message: string
  review?: ReasonablenessRun | null
  activeFindingIds?: string[]
}>()
const emit = defineEmits<{
  fontAdjust: [direction: number]
  dirty: [value: boolean]
  busy: [value: boolean]
  saved: [document: ClinicalDocument]
  findingFocus: [ids: string[]]
}>()

const centerEditor = ref<InstanceType<typeof PaperEditor>>()

async function save() {
  await centerEditor.value?.save()
}
function focusFinding(id: string) { return centerEditor.value?.focusFinding(id) ?? false }

defineExpose({ save, focusFinding })
</script>

<template>
  <main id="main" class="emr-editor" tabindex="-1">
    <div class="document-tab">
      <div>
        <Icon name="files" /><strong id="document-tab-title">{{ props.title }}</strong>
        <span id="emr-patient-tab">{{ props.patient ? props.patient.name + ' / ' + props.patient.bed + '床' : '请选择患者' }}</span>
        <span v-if="props.meta" class="document-meta">{{ props.meta }}</span>
      </div>
      <div class="document-tools">
        <div class="document-zoom" role="group" aria-label="正文阅读字号">
          <button type="button" aria-label="缩小正文字号" :disabled="!props.canDecrease" @click="emit('fontAdjust', -1)">A−</button>
          <span>{{ props.fontSize }}px</span>
          <button type="button" aria-label="放大正文字号" :disabled="!props.canIncrease" @click="emit('fontAdjust', 1)">A+</button>
        </div>
        <span class="document-status" :class="'status-' + props.status.tone"><i></i>{{ props.status.label }}</span>
      </div>
    </div>
    <div class="paper-scroll">
      <article id="medical-paper" class="medical-paper" aria-label="病历文书阅读区">
        <div class="paper-hospital">医院病历模板 · 本地测试</div>
        <h2>{{ props.title }}</h2>
        <div class="paper-meta">
          <span>姓名：{{ props.patient?.name || '未选择' }}</span><span>性别：{{ props.patient?.sex || '—' }}</span>
          <span>年龄：{{ props.patient ? calculateAge(props.patient.birth_date) : '—' }}</span>
          <span>科室：{{ props.patient?.department || '—' }}</span><span>床号：{{ props.patient?.bed || '—' }}</span>
          <span>住院号：{{ props.patient?.hospital_no || '—' }}</span>
        </div>
        <div class="paper-content" :class="'reader-size-' + props.fontSize">
          <template v-if="props.preview">
            <div class="paper-preview-label">助手确认版 v{{ props.preview.revision }} · 预览，未写回医院</div>
            <pre>{{ props.preview.text }}</pre>
          </template>
          <template v-else-if="props.document">
            <PaperEditor :key="props.document.id + '/' + props.document.revision" ref="centerEditor"
              :document="props.document" :title="props.title" :editable="props.editable" :readonly="props.readonly"
              :review="props.review" :active-finding-ids="props.activeFindingIds" @finding-focus="emit('findingFocus', $event)"
              @dirty="emit('dirty', $event)" @busy="emit('busy', $event)" @saved="emit('saved', $event)" />
          </template>
          <template v-else>
            <div class="course-heading">
              <strong>{{ props.currentRound ? formatDate(props.currentRound.created_at) : '尚无保存资料' }}</strong>
              <b>{{ props.title }}</b>
            </div>
            <div class="paper-empty">
              <span class="paper-empty-icon"><Icon name="file-plus" /></span>
              <strong>尚未生成本次病历</strong>
              <p>{{ props.patient ? '在右侧录入本次查房内容，核对无误后整理生成病历。' : '登录并选择授权患者后，病历将在此显示。' }}</p>
              <div class="paper-empty-facts"><span>事实来源可追溯</span><span>建议需主动采纳</span><span>确认版只读留痕</span></div>
            </div>
            <div class="paper-note">未获得院内历史病历。空缺信息不会自动补成患者事实。</div>
          </template>
        </div>
        <div class="paper-signature">医师签名：［未在医院签署］</div>
        <div class="paper-page">1</div>
      </article>
    </div>
    <footer class="emr-status">
      <span>{{ props.message || '本地服务已接入，尚未连接医院 HIS / EMR' }}</span>
      <span>文书阅读区 · 100%</span>
    </footer>
  </main>
</template>
