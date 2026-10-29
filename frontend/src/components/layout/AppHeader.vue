<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import Icon from '../../workstation/Icon.vue'
import type { User } from '../../api'
import type { WorkspacePage } from '../../app/types'

defineProps<{
  user: User | null
  page: WorkspacePage
  locked: boolean
}>()
const emit = defineEmits<{
  navigate: [page: WorkspacePage]
  openInfo: [type: string]
  openAccount: []
}>()
</script>

<template>
  <header class="emr-header">
    <div class="emr-name"><Icon name="files" /><strong>住院电子病历工作站</strong><span class="simulation">本地测试环境 · 院内接口待接入</span></div>
    <nav class="emr-tabs" aria-label="工作站导航">
      <button :class="{ active: page === 'inpatients' }" :aria-current="page === 'inpatients' ? 'page' : undefined"
        :disabled="!user || locked" @click="emit('navigate', 'inpatients')">住院管理</button>
      <button :class="{ active: page === 'writing' }" :aria-current="page === 'writing' ? 'page' : undefined"
        :disabled="!user || locked" @click="emit('navigate', 'writing')">病历书写</button>
      <button v-if="user?.role === 'admin'" :class="{ active: page === 'admin' }"
        :aria-current="page === 'admin' ? 'page' : undefined" :disabled="!user || locked"
        @click="emit('navigate', 'admin')">系统管理员界面</button>
    </nav>
    <div class="header-actions">
      <a class="mobile-entry" href="/mobile" target="_blank" rel="noopener">手机端</a>
      <button @click="emit('openInfo', 'connection')">接入状态</button>
      <button @click="emit('openInfo', 'about')">产品说明</button>
      <button v-if="user" class="doctor-name" @click="emit('openAccount')">{{ user.name }} / {{ user.department }}</button>
    </div>
  </header>
</template>
