<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import Icon from '../../workstation/Icon.vue'
import type { Encounter, User } from '../../api'
import { DOCUMENT_TYPE_NAMES, DOCUMENT_TYPES } from '../../app/constants'
import { calculateAge } from '../../utils/format'

defineProps<{
  user: User | null
  locked: boolean
  total: number
  patients: Encounter[]
  selectedId?: string
  busy: boolean
  offset: number
  documentType: string
  workbenchReady: boolean
}>()
const query = defineModel<string>('query', { required: true })
const emit = defineEmits<{
  search: []
  selectPatient: [patient: Encounter]
  page: [delta: number]
  selectDocument: [type: string]
  openVersions: []
  openPreferences: []
  toggle: []
}>()
</script>

<template>
  <aside id="patient-navigation" class="patient-navigation" aria-label="患者与病历目录">
    <button type="button" class="sidebar-collapse" title="收起患者导航" aria-label="收起患者导航" @click="emit('toggle')">
      <Icon name="chevron-left" />
    </button>
    <div class="panel-title">患者导航<span>授权患者 · {{ total }} 人</span></div>
    <form class="patient-search" @submit.prevent="emit('search')">
      <input v-model="query" aria-label="检索姓名、住院号或床位" placeholder="姓名 / 住院号 / 床位" maxlength="80"
        :disabled="!user || busy">
      <button aria-label="查询患者" :disabled="!user || busy"><Icon name="search" /></button>
    </form>
    <div id="case-grid" class="patient-list">
      <button v-for="item in patients" :key="item.id" class="patient-card"
        :class="{ selected: selectedId === item.id }" :aria-pressed="selectedId === item.id"
        :aria-label="'选择 ' + item.name" :disabled="locked" @click="emit('selectPatient', item)">
        <span class="patient-bed">{{ item.bed }}<small>床</small></span>
        <span><strong>{{ item.name }}</strong><small>{{ item.sex }} · {{ calculateAge(item.birth_date) }} / {{ item.department }}</small></span>
      </button>
    </div>
    <p v-if="user && !patients.length" class="navigation-empty">未找到授权患者</p>
    <div v-if="total > 20" class="patient-pagination">
      <button :disabled="busy || offset === 0" @click="emit('page', -1)">上一页</button>
      <button :disabled="busy || offset + 20 >= total" @click="emit('page', 1)">下一页</button>
    </div>
    <div class="panel-title document-heading">病历目录</div>
    <nav class="document-tree">
      <div class="tree-root">住院病历</div>
      <button v-for="type in DOCUMENT_TYPES" :key="type" :class="{ active: documentType === type }"
        :disabled="!selectedId || busy" @click="emit('selectDocument', type)">
        <Icon name="files" />{{ type === 'rounds' ? '病程记录' : DOCUMENT_TYPE_NAMES[type] }}
      </button>
      <button :disabled="!workbenchReady || busy" @click="emit('openVersions')"><Icon name="clock" />助手确认版本</button>
    </nav>
    <div class="navigation-bottom">
      <p>资料时间与来源<br>在核对时分别查看</p>
      <button class="text-button" @click="emit('openPreferences')"><Icon name="sliders" />正文阅读字号</button>
    </div>
  </aside>
</template>

<style scoped>
.patient-navigation { position: relative; }
.patient-navigation .panel-title { padding-right: 38px; }
.sidebar-collapse {
  position: absolute; z-index: 3; top: 7px; right: 6px; width: 24px; height: 24px; padding: 0;
  display: flex; align-items: center; justify-content: center;
  border: 1px solid #c7d6ea; border-radius: 6px; background: #fff; color: #5c7192; cursor: pointer;
}
.sidebar-collapse:hover { color: #1950f5; border-color: #aebfe0; background: #f3f7ff; }
.sidebar-collapse svg { width: 14px; height: 14px; }
@media (max-width: 950px) { .sidebar-collapse { display: none; } }
</style>
