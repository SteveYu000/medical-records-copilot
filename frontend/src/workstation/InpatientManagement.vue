<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api, type Encounter } from '../api'
import Icon from './Icon.vue'

const props = defineProps<{ selectedId?: string; locked: boolean }>()
const emit = defineEmits<{ 'open-patient': [patient: Encounter] }>()
const query = ref('')
const appliedQuery = ref('')
const patients = ref<Encounter[]>([])
const total = ref(0)
const offset = ref(0)
const limit = ref(20)
const loading = ref(false)
const error = ref('')
let generation = 0
const pageNumber = computed(() => Math.floor(offset.value / limit.value) + 1)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / limit.value)))
const disabled = computed(() => props.locked || loading.value)

async function load(nextOffset = offset.value) {
  const request = ++generation
  loading.value = true; error.value = ''
  try {
    const params = new URLSearchParams({ q: appliedQuery.value, offset: String(nextOffset), limit: String(limit.value) })
    const result = await api<{ items: Encounter[]; total: number }>('/encounters?' + params)
    if (request !== generation) return
    if (result.total > 0 && nextOffset >= result.total) {
      await load(Math.floor((result.total - 1) / limit.value) * limit.value)
      return
    }
    patients.value = result.items; total.value = result.total; offset.value = nextOffset
  } catch (reason) {
    if (request !== generation) return
    patients.value = []; total.value = 0; offset.value = 0
    error.value = (reason as Error).message
  } finally {
    if (request === generation) loading.value = false
  }
}
function search() { appliedQuery.value = query.value.trim(); void load(0) }
function reset() { query.value = ''; appliedQuery.value = ''; void load(0) }
function open(patient: Encounter) { if (!disabled.value) emit('open-patient', patient) }
function age(birth: string) {
  const born = new Date(birth)
  if (!Number.isFinite(born.getTime())) return '年龄未提供'
  const now = new Date()
  let years = now.getFullYear() - born.getFullYear()
  if (now.getMonth() < born.getMonth() || (now.getMonth() === born.getMonth() && now.getDate() < born.getDate())) years--
  return Math.max(0, years) + ' 岁'
}
function admitted(value: string) {
  const date = new Date(value)
  return Number.isFinite(date.getTime()) ? date.toLocaleDateString('zh-CN') : '—'
}
onMounted(() => void load(0))
onUnmounted(() => { generation++ })
</script>

<template>
  <main class="inpatient-management" aria-labelledby="inpatient-title">
    <div class="inpatient-heading"><div><h1 id="inpatient-title">住院管理</h1><p>查看在院患者，选择患者进入病历书写。</p></div>
      <span class="badge badge-blue">全部在院患者 · {{ total }} 人</span></div>
    <section class="inpatient-panel" aria-label="在院患者">
      <div class="inpatient-toolbar">
        <form class="inpatient-search" role="search" aria-label="住院患者检索" @submit.prevent="search">
          <label for="inpatient-query">患者检索</label>
          <div class="inpatient-query"><Icon name="search" /><input id="inpatient-query" v-model="query" type="search" maxlength="80"
            placeholder="姓名 / 住院号 / 床位" :disabled="disabled"></div>
          <button type="submit" class="button button-primary" :disabled="disabled">检索</button>
          <button type="button" class="button button-secondary" :disabled="disabled" @click="reset">清除</button>
        </form>
        <button class="button button-secondary" :disabled="disabled" @click="load()">刷新列表</button>
      </div>
      <div v-if="error" class="inpatient-error" role="alert"><span>患者列表加载失败：{{ error }}</span>
        <button class="text-button" :disabled="disabled" @click="load()">重试加载</button></div>
      <div class="inpatient-table-scroll" :aria-busy="loading">
        <table aria-label="住院患者列表" class="inpatient-table">
          <thead><tr><th scope="col">床位</th><th scope="col">姓名</th><th scope="col">性别 / 年龄</th><th scope="col">住院号</th>
            <th scope="col">科室</th><th scope="col">病区</th><th scope="col">入院日期</th><th scope="col">操作</th></tr></thead>
          <tbody>
            <tr v-if="loading"><td colspan="8" class="inpatient-empty" role="status">正在加载患者列表…</td></tr>
            <template v-else-if="!error">
              <tr v-for="item in patients" :key="item.id" :class="{ selected: selectedId === item.id, locked: disabled }" @click="open(item)">
                <td class="inpatient-bed">{{ item.bed || '—' }}</td><td><button class="inpatient-name" :disabled="disabled" :aria-label="'打开 ' + item.name + ' 的病历'" @click.stop="open(item)">{{ item.name }}</button>
                  <span v-if="selectedId === item.id" class="inpatient-current">当前患者</span></td>
                <td>{{ item.sex }} / {{ age(item.birth_date) }}</td><td>{{ item.hospital_no }}</td><td>{{ item.department }}</td><td>{{ item.ward || '—' }}</td>
                <td>{{ admitted(item.admitted_at) }}</td><td><button class="text-button" :disabled="disabled" :aria-label="'为 ' + item.name + ' 书写病历'" @click.stop="open(item)">病历书写</button></td>
              </tr>
              <tr v-if="!patients.length"><td colspan="8" class="inpatient-empty">{{ appliedQuery ? '未找到匹配的在院患者，请调整检索条件。' : '暂无可访问的在院患者。' }}</td></tr>
            </template>
          </tbody>
        </table>
      </div>
      <footer class="inpatient-pagination">
        <span role="status" aria-label="患者列表统计">共 {{ total }} 位患者<span v-if="patients.length && !loading">，当前 {{ offset + 1 }}–{{ offset + patients.length }} 位</span></span>
        <div><label>每页<select v-model.number="limit" aria-label="每页患者数" :disabled="disabled" @change="load(0)"><option :value="20">20 位</option><option :value="50">50 位</option><option :value="100">100 位</option></select></label>
          <button class="button button-secondary" :disabled="disabled || offset === 0" @click="load(Math.max(0, offset - limit))">上一页</button>
          <span>第 {{ pageNumber }} / {{ pageCount }} 页</span>
          <button class="button button-secondary" :disabled="disabled || offset + limit >= total" @click="load(offset + limit)">下一页</button></div>
      </footer>
    </section>
    <p class="inpatient-scope">患者范围依据当前账号权限；管理员可查看全院在院患者。</p>
  </main>
</template>
