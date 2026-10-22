<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { listAuditActions, listAuditLogs, type AuditLog } from '../api'
import Icon from './Icon.vue'

const logs = ref<AuditLog[]>([])
const total = ref(0)
const offset = ref(0)
const limit = ref(20)
const q = ref('')
const action = ref('')
const since = ref('')
const until = ref('')
const actions = ref<string[]>([])
const loading = ref(false)
const error = ref('')
let generation = 0

const pageNumber = computed(() => Math.floor(offset.value / limit.value) + 1)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / limit.value)))

const actionLabels: Record<string, string> = {
  login: '登录', logout: '退出', user_create: '创建用户', user_update: '更新用户', user_password_reset: '重置密码',
  patient_list: '查询患者', patient_read: '查看患者', recording_start: '开始录音', recording_stop: '停止录音',
  transcription_submit: '提交转写', document_save: '保存病历', document_confirm: '确认病历',
  reasonableness_scored: '病历审查', imaging_analyzed: '影像分析', completion_request: '补全请求',
}
const targetLabels: Record<string, string> = {
  user: '用户', encounter: '住院记录', recording: '录音', document: '病历', document_confirmation: '病历确认版',
  round: '查房', job: '转写任务', transcript: '转写', completion: '补全请求', reasonableness_run: '审查任务',
  reasonableness_finding: '审查发现', term: '术语', suggestion: '修订建议', fact: '事实', fact_snapshot: '事实快照',
  imaging_study: '影像', revision: '修订',
}

function actionLabel(value: string) { return actionLabels[value] ?? value }
function targetLabel(value: string) { return targetLabels[value] ?? value }
function formatTime(value: number) { return value ? new Date(value * 1000).toLocaleString('zh-CN') : '—' }

function epoch(value: string) {
  if (!value) return ''
  const time = new Date(value).getTime()
  return Number.isFinite(time) ? String(Math.floor(time / 1000)) : ''
}

function detailText(details: Record<string, unknown>) {
  const entries = Object.entries(details)
  if (!entries.length) return '—'
  return entries.map(([key, value]) =>
    `${key}=${typeof value === 'string' ? value : JSON.stringify(value)}`).join(' · ')
}

async function loadActions() {
  try {
    actions.value = (await listAuditActions()).items
  } catch {
    actions.value = []
  }
}

async function load(nextOffset = offset.value) {
  const request = ++generation
  loading.value = true; error.value = ''
  try {
    const params = new URLSearchParams({ offset: String(nextOffset), limit: String(limit.value) })
    if (q.value.trim()) params.set('q', q.value.trim())
    if (action.value) params.set('action', action.value)
    if (epoch(since.value)) params.set('since', epoch(since.value))
    if (epoch(until.value)) params.set('until', epoch(until.value))
    const result = await listAuditLogs(params)
    if (request !== generation) return
    if (result.total > 0 && nextOffset >= result.total) {
      await load(Math.floor((result.total - 1) / limit.value) * limit.value)
      return
    }
    logs.value = result.items; total.value = result.total; offset.value = nextOffset
  } catch (reason) {
    if (request === generation) {
      logs.value = []; total.value = 0; offset.value = 0
      error.value = (reason as Error).message
    }
  } finally {
    if (request === generation) loading.value = false
  }
}

function resetFilters() { q.value = ''; action.value = ''; since.value = ''; until.value = ''; void load(0) }

onMounted(() => { void loadActions(); void load(0) })
</script>

<template>
  <section class="admin-section" aria-labelledby="admin-logs-title">
    <div class="admin-section-heading">
      <div><h2 id="admin-logs-title">使用日志</h2><p>按用户、操作和时间查询登录及系统操作记录。</p></div>
      <button class="button button-secondary admin-refresh" :disabled="loading" @click="load()"><Icon name="clock" />刷新日志</button>
    </div>
    <div class="inpatient-panel">
      <div class="inpatient-toolbar admin-toolbar">
        <form class="inpatient-search" role="search" aria-label="使用日志检索" @submit.prevent="load(0)">
          <label for="admin-log-query">用户</label>
          <div class="inpatient-query"><Icon name="search" /><input id="admin-log-query" v-model="q" type="search" maxlength="80"
            placeholder="账号 / 姓名" :disabled="loading"></div>
          <select v-model="action" aria-label="操作筛选" :disabled="loading"><option value="">全部操作</option>
            <option v-for="item in actions" :key="item" :value="item">{{ actionLabel(item) }}（{{ item }}）</option></select>
          <label class="admin-time">从<input v-model="since" type="datetime-local" :disabled="loading"></label>
          <label class="admin-time">到<input v-model="until" type="datetime-local" :disabled="loading"></label>
          <button type="submit" class="button button-primary" :disabled="loading">查询</button>
          <button type="button" class="button button-secondary" :disabled="loading" @click="resetFilters">清除</button>
        </form>
      </div>
      <p v-if="error" class="inpatient-error" role="alert">{{ error }}</p>
      <div class="inpatient-table-scroll" :aria-busy="loading">
        <table class="inpatient-table admin-log-table" aria-label="使用日志列表">
          <thead><tr><th scope="col">时间</th><th scope="col">用户</th><th scope="col">操作</th><th scope="col">对象</th><th scope="col">详情</th></tr></thead>
          <tbody>
            <tr v-if="loading"><td colspan="5" class="inpatient-empty" role="status">正在加载日志…</td></tr>
            <template v-else>
              <tr v-for="item in logs" :key="item.id">
                <td>{{ formatTime(item.created_at) }}</td>
                <td><span v-if="item.actor_name || item.actor_username">{{ item.actor_name || item.actor_username }}<small class="admin-log-account">{{ item.actor_username }}</small></span><span v-else class="admin-log-system">系统</span></td>
                <td><span class="admin-log-action">{{ actionLabel(item.action) }}</span><small class="admin-log-raw">{{ item.action }}</small></td>
                <td>{{ targetLabel(item.target_type) }}<small class="admin-log-raw">{{ item.target_id.slice(0, 8) }}</small></td>
                <td><span class="admin-log-details" :title="detailText(item.details)">{{ detailText(item.details) }}</span></td>
              </tr>
              <tr v-if="!logs.length"><td colspan="5" class="inpatient-empty">没有匹配的使用日志。</td></tr>
            </template>
          </tbody>
        </table>
      </div>
      <footer class="inpatient-pagination">
        <span role="status" aria-label="日志列表统计">共 {{ total }} 条日志<span v-if="logs.length && !loading">，当前 {{ offset + 1 }}–{{ offset + logs.length }}</span></span>
        <div><label>每页<select v-model.number="limit" aria-label="每页日志数" :disabled="loading" @change="load(0)"><option :value="20">20</option><option :value="50">50</option><option :value="100">100</option></select></label>
          <button class="button button-secondary" :disabled="loading || offset === 0" @click="load(Math.max(0, offset - limit))">上一页</button>
          <span>第 {{ pageNumber }} / {{ pageCount }} 页</span>
          <button class="button button-secondary" :disabled="loading || offset + limit >= total" @click="load(offset + limit)">下一页</button></div>
      </footer>
    </div>
  </section>
</template>

<style scoped>
.admin-section-heading { display: flex; align-items: center; justify-content: space-between; gap: 20px; margin-bottom: 14px; }
.admin-section-heading h2 { font-size: 20px; color: #203e69; }
.admin-section-heading p { margin-top: 6px; color: var(--muted); font-size: 13px; }
.admin-refresh { display: flex; align-items: center; gap: 7px; white-space: nowrap; }
.admin-refresh svg { width: 16px; height: 16px; }
.admin-toolbar { flex-wrap: wrap; }
.admin-toolbar select { padding: 8px 10px; border: 1px solid #d7dfeb; border-radius: 5px; background: #fff; font-size: 13px; color: #435d7e; }
.admin-time { display: flex; align-items: center; gap: 7px; color: #435d7e; font-size: 13px; white-space: nowrap; }
.admin-time input { border: 1px solid #d7dfeb; border-radius: 5px; padding: 7px 9px; background: #fff; color: #435d7e; font-size: 13px; }
.admin-log-table td { vertical-align: top; }
.admin-log-account, .admin-log-raw { display: block; margin-top: 3px; color: #7a8ca5; font-size: 11px; }
.admin-log-system { color: #7a8ca5; }
.admin-log-action { color: #203e69; font-weight: 500; }
.admin-log-details { display: inline-block; max-width: 420px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; vertical-align: bottom; color: #5d708b; font-size: 12px; }
@media (max-width: 600px) {
  .admin-section-heading { align-items: flex-start; flex-direction: column; gap: 10px; }
  .admin-time { flex-wrap: wrap; }
  .admin-log-details { max-width: 220px; }
}
</style>
