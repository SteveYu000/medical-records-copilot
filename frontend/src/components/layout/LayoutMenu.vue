<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import Icon from '../../workstation/Icon.vue'
import type { LayoutPreset } from '../../app/types'

const props = defineProps<{
  presets: LayoutPreset[]
  active: string
  currentWidth: number
}>()
const emit = defineEmits<{ choose: [preset: LayoutPreset] }>()

const root = ref<HTMLElement>()
const open = ref(false)

function closeOnOutside(event: PointerEvent) {
  if (!open.value || root.value?.contains(event.target as Node)) return
  open.value = false
}
function choose(preset: LayoutPreset) {
  open.value = false
  emit('choose', preset)
}

onMounted(() => document.addEventListener('pointerdown', closeOnOutside))
onUnmounted(() => document.removeEventListener('pointerdown', closeOnOutside))
</script>

<template>
  <div ref="root" class="layout-control" @keydown.esc="open = false">
    <button id="expand-dock" class="round-control" aria-haspopup="menu" :aria-expanded="open"
      aria-label="调整页面布局" title="调整页面布局" @click="open = !open"><Icon name="layout" /></button>
    <div v-if="open" class="layout-menu" role="menu" aria-label="页面布局">
      <div class="layout-menu-heading">页面布局</div>
      <button v-for="preset in props.presets" :key="preset.id" class="layout-option"
        :class="{ active: props.active === preset.id }" role="menuitemradio"
        :aria-checked="props.active === preset.id" @click="choose(preset)">
        <span class="layout-preview" :class="preset.id"><i></i><i></i></span>
        <span class="layout-option-text"><strong>{{ preset.label }}</strong><small>{{ preset.hint }}</small></span>
        <Icon v-if="props.active === preset.id" name="check" />
      </button>
      <p class="layout-menu-note">
        {{ props.active === 'custom' ? '自定义宽度 · 当前 ' + props.currentWidth + 'px' : '也可拖动病历区与侧栏之间的分隔条' }}
      </p>
    </div>
  </div>
</template>
