<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { onUnmounted, ref } from 'vue'

const props = defineProps<{
  width: number
  min: number
  max: number
}>()
const emit = defineEmits<{
  resize: [value: number]
  commit: []
  reset: []
  nudge: [delta: number]
  limit: [edge: 'min' | 'max']
}>()

const active = ref(false)
let startX = 0
let startWidth = 0

function onPointerDown(event: PointerEvent) {
  startX = event.clientX
  startWidth = document.getElementById('patient-navigation')?.getBoundingClientRect().width ?? props.width
  active.value = true
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
  document.body.classList.add('sidebar-resizing')
  event.preventDefault()
}
function onPointerMove(event: PointerEvent) {
  if (!active.value) return
  emit('resize', startWidth + (event.clientX - startX))
}
function onPointerUp(event: PointerEvent) {
  if (!active.value) return
  active.value = false
  const handle = event.currentTarget as HTMLElement
  if (handle.hasPointerCapture(event.pointerId)) handle.releasePointerCapture(event.pointerId)
  document.body.classList.remove('sidebar-resizing')
  emit('commit')
}
function onKeydown(event: KeyboardEvent) {
  const step = event.shiftKey ? 32 : 12
  if (event.key === 'ArrowLeft') { event.preventDefault(); emit('nudge', -step) }
  else if (event.key === 'ArrowRight') { event.preventDefault(); emit('nudge', step) }
  else if (event.key === 'Home') { event.preventDefault(); emit('limit', 'min') }
  else if (event.key === 'End') { event.preventDefault(); emit('limit', 'max') }
}

onUnmounted(() => document.body.classList.remove('sidebar-resizing'))
</script>

<template>
  <div class="sidebar-resizer" :class="{ active }" role="separator" tabindex="0" aria-orientation="vertical"
    :aria-label="'调整患者导航宽度，当前约 ' + Math.round(props.width) + ' 像素'" :aria-valuenow="Math.round(props.width)"
    :aria-valuemin="props.min" :aria-valuemax="props.max"
    title="拖动调整患者导航宽度 · 双击恢复默认 · 方向键微调"
    @pointerdown="onPointerDown" @pointermove="onPointerMove" @pointerup="onPointerUp"
    @pointercancel="onPointerUp" @dblclick="emit('reset')" @keydown="onKeydown"></div>
</template>
