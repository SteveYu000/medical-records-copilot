<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { listAdminUsers, createAdminUser, updateAdminUser, resetAdminPassword,
  type AdminUser, type AdminUserUpdate, type User } from '../api'
import Icon from './Icon.vue'

const props = defineProps<{ currentUser: User }>()

const users = ref<AdminUser[]>([])
const total = ref(0)
const offset = ref(0)
const limit = ref(20)
const q = ref('')
const role = ref<'' | 'doctor' | 'admin'>('')
const active = ref<'' | 'true' | 'false'>('')
const loading = ref(false)
const error = ref('')
const notice = ref('')
let generation = 0

const pageNumber = computed(() => Math.floor(offset.value / limit.value) + 1)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / limit.value)))

const formDialog = ref<HTMLDialogElement>()
const editing = ref<AdminUser | null>(null)
const form = ref({ username: '', name: '', department: '', role: 'doctor' as 'doctor' | 'admin', password: '', active: true })
const formError = ref('')
const saving = ref(false)

const passwordDialog = ref<HTMLDialogElement>()
const passwordTarget = ref<AdminUser | null>(null)
const newPassword = ref('')
const passwordError = ref('')
const resetting = ref(false)
const toggling = ref<string | null>(null)

async function load(nextOffset = offset.value) {
  const request = ++generation
  loading.value = true; error.value = ''
  try {
    const params = new URLSearchParams({ offset: String(nextOffset), limit: String(limit.value) })
    if (q.value.trim()) params.set('q', q.value.trim())
    if (role.value) params.set('role', role.value)
    if (active.value) params.set('active', active.value)
    const result = await listAdminUsers(params)
    if (request !== generation) return
    if (result.total > 0 && nextOffset >= result.total) {
      await load(Math.floor((result.total - 1) / limit.value) * limit.value)
      return
    }
    users.value = result.items; total.value = result.total; offset.value = nextOffset
  } catch (reason) {
    if (request === generation) {
      users.value = []; total.value = 0; offset.value = 0
      error.value = (reason as Error).message
    }
  } finally {
    if (request === generation) loading.value = false
  }
}

function search() { void load(0) }
function resetFilters() { q.value = ''; role.value = ''; active.value = ''; void load(0) }

function openCreate() {
  editing.value = null
  form.value = { username: '', name: '', department: '', role: 'doctor', password: '', active: true }
  formError.value = ''
  formDialog.value?.showModal()
}

function openEdit(user: AdminUser) {
  editing.value = user
  form.value = {
    username: user.username, name: user.name, department: user.department,
    role: user.role === 'admin' ? 'admin' : 'doctor', password: '', active: user.active,
  }
  formError.value = ''
  formDialog.value?.showModal()
}

async function save() {
  formError.value = ''; notice.value = ''; saving.value = true
  try {
    if (editing.value) {
      const body: AdminUserUpdate = {
        name: form.value.name.trim(), department: form.value.department.trim(),
        role: form.value.role, active: form.value.active,
      }
      await updateAdminUser(editing.value.id, body)
      notice.value = `已更新用户 ${form.value.name.trim()}`
    } else {
      await createAdminUser({
        username: form.value.username.trim(), name: form.value.name.trim(),
        department: form.value.department.trim(), role: form.value.role, password: form.value.password,
      })
      notice.value = `已创建用户 ${form.value.username.trim()}`
    }
    formDialog.value?.close()
    await load()
  } catch (reason) {
    formError.value = (reason as Error).message
  } finally {
    saving.value = false
  }
}

function openPassword(user: AdminUser) {
  passwordTarget.value = user
  newPassword.value = ''
  passwordError.value = ''
  passwordDialog.value?.showModal()
}

async function resetPassword() {
  if (!passwordTarget.value) return
  passwordError.value = ''; notice.value = ''; resetting.value = true
  try {
    await resetAdminPassword(passwordTarget.value.id, newPassword.value)
    notice.value = `已重置 ${passwordTarget.value.name} 的密码`
    passwordDialog.value?.close()
  } catch (reason) {
    passwordError.value = (reason as Error).message
  } finally {
    resetting.value = false
  }
}

async function toggleActive(user: AdminUser) {
  if (user.id === props.currentUser.id) return
  error.value = ''; notice.value = ''; toggling.value = user.id
  try {
    await updateAdminUser(user.id, { active: !user.active })
    notice.value = `${user.active ? '已停用' : '已启用'} ${user.name}`
    await load()
  } catch (reason) {
    error.value = (reason as Error).message
  } finally {
    toggling.value = null
  }
}

function roleLabel(value: string) { return value === 'admin' ? '管理员' : '医生' }

onMounted(() => void load(0))
</script>

<template>
  <section class="admin-section" aria-labelledby="admin-users-title">
    <div class="admin-section-heading">
      <div><h2 id="admin-users-title">用户管理</h2><p>创建账号、调整角色与停用账号；停用后该用户所有登录会话立即失效。</p></div>
      <button class="button button-primary" @click="openCreate"><Icon name="file-plus" />新增用户</button>
    </div>
    <div class="inpatient-panel">
      <div class="inpatient-toolbar admin-toolbar">
        <form class="inpatient-search" role="search" aria-label="用户检索" @submit.prevent="search">
          <label for="admin-user-query">用户检索</label>
          <div class="inpatient-query"><Icon name="search" /><input id="admin-user-query" v-model="q" type="search" maxlength="80"
            placeholder="账号 / 姓名 / 科室" :disabled="loading"></div>
          <select v-model="role" aria-label="角色筛选" :disabled="loading"><option value="">全部角色</option><option value="doctor">医生</option><option value="admin">管理员</option></select>
          <select v-model="active" aria-label="状态筛选" :disabled="loading"><option value="">全部状态</option><option value="true">启用</option><option value="false">停用</option></select>
          <button type="submit" class="button button-primary" :disabled="loading">检索</button>
          <button type="button" class="button button-secondary" :disabled="loading" @click="resetFilters">清除</button>
        </form>
        <button class="button button-secondary" :disabled="loading" @click="load()">刷新列表</button>
      </div>
      <p v-if="notice" class="admin-notice" role="status">{{ notice }}</p>
      <p v-if="error" class="inpatient-error" role="alert">{{ error }}</p>
      <div class="inpatient-table-scroll" :aria-busy="loading">
        <table class="inpatient-table" aria-label="用户列表">
          <thead><tr><th scope="col">账号</th><th scope="col">姓名</th><th scope="col">科室</th><th scope="col">角色</th><th scope="col">状态</th><th scope="col">操作</th></tr></thead>
          <tbody>
            <tr v-if="loading"><td colspan="6" class="inpatient-empty" role="status">正在加载用户…</td></tr>
            <template v-else>
              <tr v-for="user in users" :key="user.id">
                <td><strong>{{ user.username }}</strong><span v-if="user.id === currentUser.id" class="admin-self">当前账号</span></td>
                <td>{{ user.name }}</td><td>{{ user.department }}</td>
                <td><span class="badge" :class="user.role === 'admin' ? 'badge-blue' : 'badge-neutral'">{{ roleLabel(user.role) }}</span></td>
                <td><span class="badge" :class="user.active ? 'badge-mint' : 'badge-amber'">{{ user.active ? '启用' : '停用' }}</span></td>
                <td class="admin-actions">
                  <button class="text-button" @click="openEdit(user)">编辑</button>
                  <button class="text-button" @click="openPassword(user)">重置密码</button>
                  <button class="text-button" :disabled="user.id === currentUser.id || toggling === user.id" @click="toggleActive(user)">{{ user.active ? '停用' : '启用' }}</button>
                </td>
              </tr>
              <tr v-if="!users.length"><td colspan="6" class="inpatient-empty">没有匹配的用户。</td></tr>
            </template>
          </tbody>
        </table>
      </div>
      <footer class="inpatient-pagination">
        <span role="status" aria-label="用户列表统计">共 {{ total }} 个用户<span v-if="users.length && !loading">，当前 {{ offset + 1 }}–{{ offset + users.length }}</span></span>
        <div><label>每页<select v-model.number="limit" aria-label="每页用户数" :disabled="loading" @change="load(0)"><option :value="20">20</option><option :value="50">50</option><option :value="100">100</option></select></label>
          <button class="button button-secondary" :disabled="loading || offset === 0" @click="load(Math.max(0, offset - limit))">上一页</button>
          <span>第 {{ pageNumber }} / {{ pageCount }} 页</span>
          <button class="button button-secondary" :disabled="loading || offset + limit >= total" @click="load(offset + limit)">下一页</button></div>
      </footer>
    </div>

    <dialog ref="formDialog" class="admin-dialog" aria-label="用户信息">
      <form @submit.prevent="save">
        <div class="info-heading"><h2>{{ editing ? '编辑用户' : '新增用户' }}</h2>
          <button type="button" class="round-control" aria-label="关闭用户窗口" @click="formDialog?.close()"><Icon name="x" /></button></div>
        <label>账号<input v-model="form.username" :disabled="!!editing" maxlength="80" required autocomplete="off"></label>
        <label>姓名<input v-model="form.name" maxlength="80" required></label>
        <label>科室<input v-model="form.department" maxlength="80" required></label>
        <label>角色<select v-model="form.role" :disabled="!!editing && editing.id === currentUser.id"><option value="doctor">医生</option><option value="admin">管理员</option></select></label>
        <label v-if="editing">状态<select v-model="form.active" :disabled="editing.id === currentUser.id"><option :value="true">启用</option><option :value="false">停用</option></select></label>
        <label v-if="!editing">初始密码<input v-model="form.password" type="password" minlength="12" maxlength="200" required autocomplete="new-password"><small>至少 12 位</small></label>
        <p v-if="editing && editing.id === currentUser.id" class="input-footnote">不能停用自己或取消自己的管理员权限。</p>
        <p v-if="formError" class="admin-error" role="alert">{{ formError }}</p>
        <div class="admin-dialog-actions"><button type="button" class="button button-secondary" @click="formDialog?.close()">取消</button>
          <button class="button button-primary" :disabled="saving">{{ saving ? '保存中' : '保存' }}</button></div>
      </form>
    </dialog>

    <dialog ref="passwordDialog" class="admin-dialog" aria-label="重置密码">
      <form @submit.prevent="resetPassword">
        <div class="info-heading"><h2>重置密码</h2>
          <button type="button" class="round-control" aria-label="关闭密码窗口" @click="passwordDialog?.close()"><Icon name="x" /></button></div>
        <p>为 <strong>{{ passwordTarget?.name }}（{{ passwordTarget?.username }}）</strong> 设置新密码。该用户的其他登录会话将立即失效。</p>
        <label>新密码<input v-model="newPassword" type="password" minlength="12" maxlength="200" required autocomplete="new-password"><small>至少 12 位</small></label>
        <p v-if="passwordError" class="admin-error" role="alert">{{ passwordError }}</p>
        <div class="admin-dialog-actions"><button type="button" class="button button-secondary" @click="passwordDialog?.close()">取消</button>
          <button class="button button-primary" :disabled="resetting">{{ resetting ? '重置中' : '确认重置' }}</button></div>
      </form>
    </dialog>
  </section>
</template>

<style scoped>
.admin-section-heading { display: flex; align-items: center; justify-content: space-between; gap: 20px; margin-bottom: 14px; }
.admin-section-heading h2 { font-size: 20px; color: #203e69; }
.admin-section-heading p { margin-top: 6px; color: var(--muted); font-size: 13px; }
.admin-section-heading .button { display: flex; align-items: center; gap: 7px; white-space: nowrap; }
.admin-section-heading .button svg { width: 16px; height: 16px; }
.admin-toolbar { flex-wrap: wrap; }
.admin-toolbar select { padding: 8px 10px; border: 1px solid #d7dfeb; border-radius: 5px; background: #fff; font-size: 13px; color: #435d7e; }
.admin-notice { margin: 0; padding: 12px 20px; background: #eefaf6; color: #1c7a66; font-size: 13px; border-bottom: 1px solid #d9f0e9; }
.admin-error { margin: 8px 0 0; color: #a63735; font-size: 13px; }
.admin-self { margin-left: 8px; padding: 2px 6px; border-radius: 4px; background: #e3ecff; color: #4c6ca2; font-size: 11px; }
.admin-actions { display: flex; gap: 12px; }
.admin-actions .text-button { font-size: 13px; }
.admin-dialog { width: min(460px, calc(100vw - 40px)); border: 1px solid #d3deeb; border-radius: 10px; padding: 22px; box-shadow: 0 20px 60px #203e6933; }
.admin-dialog::backdrop { background: #203e6940; }
.admin-dialog h2 { font-size: 18px; color: #203e69; }
.admin-dialog label { display: grid; gap: 7px; margin: 14px 0; font-size: 13px; color: #435d7e; }
.admin-dialog input, .admin-dialog select { border: 1px solid #d7dfeb; border-radius: 5px; padding: 10px 11px; font-size: 14px; background: #fff; color: #203e69; }
.admin-dialog small { color: #7a8ca5; font-size: 11px; }
.admin-dialog-actions { display: flex; justify-content: flex-end; gap: 10px; margin-top: 20px; }
@media (max-width: 600px) {
  .admin-section-heading { align-items: flex-start; flex-direction: column; gap: 10px; }
  .admin-toolbar { align-items: flex-start; }
  .admin-actions { flex-wrap: wrap; gap: 8px; }
}
</style>
