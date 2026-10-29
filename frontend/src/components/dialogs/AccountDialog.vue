<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { ref, watch } from 'vue'
import Icon from '../../workstation/Icon.vue'

const open = defineModel<boolean>('open', { required: true })
const username = defineModel<string>('username', { required: true })
const password = defineModel<string>('password', { required: true })
defineProps<{
  authBusy: boolean
  locked: boolean
}>()
const emit = defineEmits<{ submit: []; logout: [] }>()

const dialog = ref<HTMLDialogElement>()
watch(open, value => {
  const element = dialog.value
  if (!element) return
  if (value && !element.open) element.showModal()
  else if (!value && element.open) element.close()
}, { flush: 'post' })
</script>

<template>
  <dialog ref="dialog" class="info-dialog" @close="open = false">
    <template v-if="open">
      <div class="info-heading">
        <h2>账号与登录会话</h2>
        <button class="round-control" aria-label="关闭账号窗口" @click="open = false"><Icon name="x" /></button>
      </div>
      <form class="auth-form" @submit.prevent="emit('submit')">
        <label>账号<input v-model="username" readonly autocomplete="username"></label>
        <label>密码<input v-model="password" type="password" required autocomplete="current-password"></label>
        <button class="button button-primary" :disabled="authBusy">续登录</button>
        <button type="button" class="button button-secondary" :disabled="locked" @click="emit('logout')">退出登录</button>
      </form>
    </template>
  </dialog>
</template>
