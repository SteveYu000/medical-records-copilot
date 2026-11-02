<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import type { NormalizationEdit, NormalizationReport } from '../completion/types'
const props = defineProps<{ report: NormalizationReport; warnings: string[] }>()
function reference(id: string) { return props.report.evidence?.find(item => item.id === id) }
function editLabel(kind: NormalizationEdit['kind']) {
  return { terminology: '术语纠正', wording: '表达整理', filler: '表达整理', formatting: '格式规范',
    disfluency: '口语去重', correction: '口误纠正' }[kind]
}
function sourceLabel(id: string) {
  const item = reference(id)
  if (item?.source !== 'knowledge_base') return '联网检索'
  return item.retrieval_mode === 'local_chunks' ? '本地知识库 · 分块关键词检索' : '本地知识库'
}
function safeUrl(value?: string) {
  if (!value) return undefined
  try { const url = new URL(value); return ['https:', 'http:'].includes(url.protocol) ? url.href : undefined }
  catch { return undefined }
}
</script>

<template>
  <details v-if="report.mode" class="normalization-review" :open="Boolean(report.changes?.length || report.suggestions?.length)">
    <summary>术语纠正与书写整理<span>{{ report.changes?.length || 0 }} 段已整理 · {{ report.suggestions?.length || 0 }} 项待核对</span></summary>
    <p class="normalization-note">显示生成时的整理记录，原始录音、转写与输入均保留。请结合上下文核对；后续修改以当前正文为准。</p>
    <ul v-if="warnings.length" class="normalization-warnings"><li v-for="note in warnings" :key="note">{{ note }}</li></ul>
    <article v-for="change in report.changes" :key="change.unit_id" class="normalization-change">
      <p><b>原文：</b>{{ change.original }}</p><p><b>整理：</b>{{ change.text || '（仅语气词，已去除）' }}</p>
      <div v-for="edit in change.edits" :key="edit.id" class="normalization-edit">
        <span>{{ editLabel(edit.kind) }} · {{ edit.reason }}</span>
        <blockquote v-for="(citation, index) in edit.evidence" :key="index">
          <a v-if="safeUrl(reference(citation.evidence_id)?.url)" :href="safeUrl(reference(citation.evidence_id)?.url)" target="_blank" rel="noopener noreferrer">{{ reference(citation.evidence_id)?.title }}</a>
          <b v-else>{{ reference(citation.evidence_id)?.title }}</b>
          <small>{{ sourceLabel(citation.evidence_id) }}</small>
          <p>{{ citation.quote }}</p>
        </blockquote>
      </div>
    </article>
    <article v-for="item in report.suggestions" :key="item.id" class="normalization-pending">
      <b>保留原文，待核对：</b>{{ item.original }} → {{ item.replacement || '删除' }}<p>{{ item.review_reason }}</p>
    </article>
    <p v-if="!report.changes?.length && !report.suggestions?.length" class="normalization-note">本次没有自动修改文字。</p>
  </details>
</template>

<style scoped>
.normalization-review { border: 1px solid #d9e2ef; border-radius: 7px; padding: 12px; margin-top: 16px; font: 13px/1.7 var(--font); }
summary { color: #29486c; cursor: pointer; font-weight: 600; }
summary span { display: block; font-size: 12px; color: #6d7c94; font-weight: 400; }
.normalization-note { color: #65758a; margin: 9px 0; }
.normalization-warnings, .normalization-pending { background: #fff8e8; color: #806333; padding: 9px 12px; margin-top: 9px; }
.normalization-warnings { padding-left: 25px; }
.normalization-change { border-top: 1px solid #e5ebf3; padding: 10px 0; overflow-wrap: anywhere; }
.normalization-edit { color: #596a80; margin-top: 6px; }
blockquote { border-left: 2px solid #bdd0e9; margin: 8px 0; padding: 7px 10px; background: #f6f9fd; }
blockquote a { color: #2455bc; } blockquote small { display: block; color: #718095; }
</style>
