<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import LicenseLinks from '../LicenseLinks.vue'

const username = defineModel<string>('username', { required: true })
const password = defineModel<string>('password', { required: true })
defineProps<{
  authBusy: boolean
  message: string
  debugAdminHint: string
}>()
const emit = defineEmits<{ submit: [] }>()
</script>

<template>
  <div class="auth-backdrop">
    <section class="auth-card" aria-labelledby="login-title">
      <img src="/brand.png" alt="智写病历·神外明证">
      <h2 id="login-title">登录病历工作站</h2>
      <p>使用授权账号访问患者与查房记录。</p>
      <form @submit.prevent="emit('submit')">
        <label>账号<input v-model="username" autocomplete="username" required :disabled="authBusy"></label>
        <label>密码<input v-model="password" type="password" autocomplete="current-password" required :disabled="authBusy"></label>
        <button class="button button-primary" :disabled="authBusy">{{ authBusy ? '正在登录' : '登录' }}</button>
      </form>
      <p class="input-footnote">调试账号 doctor · 密码 demo-change-me</p>
      <p v-if="debugAdminHint" class="input-footnote">调试模式 · {{ debugAdminHint }}</p>
      <p v-if="message" role="alert">{{ message }}</p>
      <LicenseLinks />
    </section>
  </div>
</template>

<style scoped>
.auth-card { max-height: calc(100dvh - 40px); overflow-y: auto; }
</style>
