<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import Icon from '../../workstation/Icon.vue'
import type { Encounter } from '../../api'
import type { EditMode, WorkspacePage } from '../../app/types'

defineProps<{
  page: WorkspacePage
  patient?: Encounter
  locked: boolean
  editMode: EditMode
  reviewBusy: boolean
  workbenchReady: boolean
  busy: boolean
  centerBusy: boolean
  workbenchBusy: boolean
  phase: string
}>()
const emit = defineEmits<{
  newRecord: []
  enterEdit: []
  save: []
  print: []
}>()
</script>

<template>
  <div class="emr-ribbon">
    <div v-if="page === 'writing'" class="emr-tools"><div>
      <button id="new-document" :disabled="!patient || locked" @click="emit('newRecord')"><Icon name="file-plus" />新建病历</button>
      <button id="toggle-edit" :class="{ 'editing-action': editMode === 'edit' }"
        :disabled="!patient || locked || reviewBusy" @click="emit('enterEdit')">
        <Icon :name="editMode === 'edit' ? 'check' : 'files'" />{{ editMode === 'edit' ? '完成并审查' : '进入编辑' }}
      </button>
      <button id="save-demo" :disabled="!workbenchReady || busy || centerBusy || workbenchBusy || phase !== 'idle'"
        @click="emit('save')"><Icon name="check" />保存草稿</button>
      <button id="print-paper" :disabled="!patient || busy" @click="emit('print')"><Icon name="files" />打印文书</button>
    </div></div>
    <div v-else-if="page === 'inpatients'" class="emr-tools inpatient-tools">
      <span>住院患者列表</span><span class="ribbon-note">选择患者进入病历书写</span>
    </div>
    <div v-else class="emr-tools"><span>系统管理员</span><span class="ribbon-note">账号与系统运行状态</span></div>
  </div>
</template>
