<!-- SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors -->
<!-- SPDX-License-Identifier: AGPL-3.0-only -->
<script setup lang="ts">
import { computed } from 'vue'
import type { ReasonablenessFinding } from '../api'
import { reviewCardId, severityLabels, sortFindings } from './annotations'
const props = defineProps<{ findings: ReasonablenessFinding[]; activeIds?: string[] }>()
const emit = defineEmits<{ activate: [ids: string[]] }>()
const ordered = computed(() => sortFindings(props.findings))
const ids = computed(() => ordered.value.map(item => item.id))
const description = computed(() => ordered.value.map(item => `${severityLabels[item.severity]}：${item.message}`).join('；'))
function activate() { emit('activate', ids.value) }
</script>
<template>
  <mark class="review-mark" :class="['review-mark-' + ordered[0]?.severity, { 'is-active': ids.some(id => activeIds?.includes(id)) }]"
    tabindex="0" role="button" :aria-label="description" :title="description"
    :aria-controls="ids.map(reviewCardId).join(' ')" :data-review-findings="ids.join(' ')"
    @mouseenter="activate" @focus="activate" @click="activate" @keydown.enter.prevent="activate" @keydown.space.prevent="activate"><slot /></mark>
</template>
<style scoped>
.review-mark { color: inherit; padding: 1px 0; border-radius: 3px; cursor: pointer;
  box-decoration-break: clone; -webkit-box-decoration-break: clone; transition: box-shadow .15s; }
.review-mark-red { background: #fbdad6; box-shadow: inset 0 -1px #d98c83; }
.review-mark-yellow { background: #fff0b9; box-shadow: inset 0 -1px #d6b45b; }
.review-mark-green { background: #dff0e3; box-shadow: inset 0 -1px #91bd9d; }
.review-mark:hover, .review-mark:focus-visible, .review-mark.is-active { outline: 2px solid #536f91; outline-offset: 2px; }
@media print { .review-mark { background: transparent; box-shadow: none; outline: 0 !important; } }
</style>
