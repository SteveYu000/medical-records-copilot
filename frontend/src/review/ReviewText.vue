<!-- SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors -->
<!-- SPDX-License-Identifier: AGPL-3.0-only -->
<script setup lang="ts">
import { computed } from 'vue'
import { reviewSegments, type ReviewAnchor } from './annotations'
import ReviewMark from './ReviewMark.vue'
const props = defineProps<{ text: string; anchors: ReviewAnchor[]; activeIds?: string[] }>()
const emit = defineEmits<{ activate: [ids: string[]] }>()
const segments = computed(() => reviewSegments(props.text, props.anchors))
</script>
<template><span class="review-text"><template v-for="(segment, index) in segments" :key="index"><ReviewMark
  v-if="segment.findings.length" :findings="segment.findings" :active-ids="activeIds"
  @activate="emit('activate', $event)">{{ segment.text }}</ReviewMark><template v-else>{{ segment.text }}</template></template></span></template>
<style scoped>.review-text { white-space: pre-wrap; }</style>
