<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'

const props = defineProps<{ message: string }>()
const visible = ref(Boolean(props.message))
let timer: ReturnType<typeof setTimeout> | undefined

watch(() => props.message, value => {
  clearTimeout(timer)
  if (!value) { visible.value = false; return }
  visible.value = true
  timer = setTimeout(() => { visible.value = false }, 6500)
})
onUnmounted(() => clearTimeout(timer))
</script>

<template>
  <div v-if="visible && props.message" id="toast" class="toast" role="status" aria-label="操作提示" aria-live="polite">{{ props.message }}</div>
</template>
