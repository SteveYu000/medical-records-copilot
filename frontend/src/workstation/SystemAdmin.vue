<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { ref } from 'vue'
import type { RuntimeConfig, User } from '../api'
import Icon from './Icon.vue'
import AdminLogs from './AdminLogs.vue'
import AdminUsers from './AdminUsers.vue'

defineProps<{ user: User; connection: string; config?: RuntimeConfig }>()

const tab = ref<'users' | 'logs' | 'status'>('users')
</script>

<template>
  <main class="inpatient-management" aria-labelledby="admin-title">
    <div class="inpatient-heading">
      <div><h1 id="admin-title">系统管理员界面</h1><p>管理账号、查询使用日志并查看系统运行状态。</p></div>
      <span class="badge badge-blue">管理员 · {{ user.name }}</span>
    </div>
    <nav class="admin-tabs" role="tablist" aria-label="管理员功能">
      <button role="tab" :aria-selected="tab === 'users'" :class="{ active: tab === 'users' }" @click="tab = 'users'">用户管理</button>
      <button role="tab" :aria-selected="tab === 'logs'" :class="{ active: tab === 'logs' }" @click="tab = 'logs'">使用日志</button>
      <button role="tab" :aria-selected="tab === 'status'" :class="{ active: tab === 'status' }" @click="tab = 'status'">系统状态</button>
    </nav>
    <AdminUsers v-if="tab === 'users'" :current-user="user" />
    <AdminLogs v-else-if="tab === 'logs'" />
    <section v-else class="inpatient-panel admin-panel" aria-label="系统状态">
      <article class="admin-card">
        <h2><Icon name="files" />当前账号</h2>
        <dl class="admin-facts">
          <div><dt>姓名</dt><dd>{{ user.name }}</dd></div>
          <div><dt>账号</dt><dd>{{ user.username }}</dd></div>
          <div><dt>科室</dt><dd>{{ user.department }}</dd></div>
          <div><dt>角色</dt><dd>{{ user.role === 'admin' ? '系统管理员' : user.role }}</dd></div>
        </dl>
      </article>
      <article class="admin-card">
        <h2><Icon name="sliders" />系统运行状态</h2>
        <dl class="admin-facts">
          <div><dt>服务连接</dt><dd>{{ connection }}</dd></div>
          <div><dt>语音识别</dt><dd>{{ config?.asr_model || config?.asr_provider || '未配置' }}</dd></div>
          <div><dt>文本模型</dt><dd>{{ config?.text_model_provider === 'http' ? (config?.text_model_protocol || 'http') : '未启用' }}</dd></div>
          <div><dt>录音编码</dt><dd>Opus · 64 kbps · 单声道</dd></div>
        </dl>
      </article>
    </section>
    <p class="inpatient-scope">账号与权限管理只对管理员开放；其他账号不会看到此界面。</p>
  </main>
</template>

<style scoped>
.admin-tabs { display: flex; gap: 0; border-bottom: 1px solid #c5d0df; margin-bottom: 18px; }
.admin-tabs button { padding: 11px 20px; border-bottom: 3px solid transparent; background: transparent; color: #526580; font-size: 14px; }
.admin-tabs button.active { border-bottom-color: var(--blue); color: #203e69; background: #eaf0fc; font-weight: 600; }
.admin-tabs button:hover { color: var(--blue); background: #eef3fc; }
.admin-panel { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 18px; padding: 22px; }
.admin-card { border: 1px solid #d9e2ee; border-radius: 8px; background: #fff; padding: 18px 20px; }
.admin-card h2 { display: flex; align-items: center; gap: 8px; margin: 0 0 14px; font-size: 16px; color: #203e69; }
.admin-card h2 svg { width: 17px; height: 17px; }
.admin-facts { display: grid; gap: 10px; margin: 0; }
.admin-facts div { display: flex; justify-content: space-between; gap: 16px; padding-bottom: 8px; border-bottom: 1px solid #eef2f8; }
.admin-facts div:last-child { border-bottom: 0; padding-bottom: 0; }
.admin-facts dt { color: #5d708b; font-size: 13px; }
.admin-facts dd { margin: 0; font-size: 13px; color: #203e69; text-align: right; }
@media (max-width: 600px) {
  .admin-tabs button { padding: 10px 12px; font-size: 13px; }
}
</style>
