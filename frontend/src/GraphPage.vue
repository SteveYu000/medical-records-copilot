<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { getReasonablenessRecall, type RecallChain } from './api'
import RecallChainGraph from './workstation/RecallChainGraph.vue'

const runId = new URLSearchParams(window.location.search).get('run') ?? ''
const chain = ref<RecallChain | null>(null)
const graph = ref<InstanceType<typeof RecallChainGraph> | null>(null)
const loading = ref(false)
const error = ref('')

async function load() {
  if (!runId) {
    error.value = '缺少审查记录 ID，无法加载召回链路。'
    return
  }
  loading.value = true
  error.value = ''
  try {
    chain.value = await getReasonablenessRecall(runId)
  } catch (caught) {
    const message = (caught as Error).message
    error.value = message.includes('登录') || message.includes('401')
      ? '登录状态已失效，请返回工作站重新登录后再打开图谱。'
      : message
  } finally {
    loading.value = false
  }
}
function expandAll() { graph.value?.expandAll() }
function collapseAll() { graph.value?.collapseAll() }
function fit() { graph.value?.fit() }

onMounted(load)
</script>

<template>
  <div class="graph-page">
    <header class="graph-page-header">
      <div class="graph-page-title">
        <a class="graph-back" href="/">← 返回工作站</a>
        <h1>召回链路 · 知识图谱</h1>
        <span v-if="chain" class="graph-badge">{{ chain.queries.length }} 条查询 · {{ chain.nodes.length }} 个节点</span>
      </div>
      <div class="graph-page-actions">
        <button type="button" :disabled="!chain" @click="expandAll">一键展开</button>
        <button type="button" :disabled="!chain" @click="collapseAll">全部收起</button>
        <button type="button" :disabled="!chain" @click="fit">适应画布</button>
        <button type="button" :disabled="loading" @click="load">{{ loading ? '加载中…' : '刷新' }}</button>
      </div>
    </header>
    <main class="graph-page-main">
      <p v-if="loading && !chain" class="graph-page-state">正在加载召回链路…</p>
      <div v-else-if="error" class="graph-page-state graph-page-error" role="alert">
        <p>{{ error }}</p>
        <a href="/">返回工作站登录</a>
      </div>
      <RecallChainGraph v-else-if="chain" ref="graph" :chain="chain" fill />
      <p v-else class="graph-page-state">没有可展示的召回链路。</p>
    </main>
  </div>
</template>

<style scoped>
.graph-page {
  height: 100dvh;
  display: flex;
  flex-direction: column;
  gap: 12px;
  box-sizing: border-box;
  padding: 14px 18px 18px;
  background: #edf1f6;
  color: #203e69;
}
.graph-page-header {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
  flex-shrink: 0;
  padding: 12px 16px;
  border: 1px solid #d8e1ee;
  border-radius: 10px;
  background: #fff;
  box-shadow: 0 4px 18px #40557908;
}
.graph-page-title { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; min-width: 0; }
.graph-back { color: #526a8c; text-decoration: none; font-size: clamp(11px, .75vw, 14px); white-space: nowrap; }
.graph-back:hover { color: #2455f5; }
.graph-page-title h1 { margin: 0; font-size: clamp(16px, 1.2vw, 24px); letter-spacing: .5px; }
.graph-badge {
  padding: 3px 9px; border: 1px solid #dbe3ef; border-radius: 999px;
  background: #f7faff; color: #526a8c; font-size: clamp(10px, .7vw, 13px);
}
.graph-page-actions { display: flex; gap: 6px; flex-wrap: wrap; margin-left: auto; }
.graph-page-actions button {
  padding: 6px 11px; border: 1px solid #d8e1ee; border-radius: 7px;
  background: #fff; color: #35506e; font-size: clamp(11px, .75vw, 14px); cursor: pointer;
}
.graph-page-actions button:hover:not(:disabled) { color: #2455f5; border-color: #b9caff; background: #f5f8ff; }
.graph-page-actions button:disabled { opacity: .5; cursor: not-allowed; }
.graph-page-main {
  width: 100%; max-width: none; margin: 0;
  flex: 1; min-height: 0; display: flex; flex-direction: column;
  padding: 12px; border: 1px solid #d8e1ee; border-radius: 10px;
  background: #fff; box-shadow: 0 4px 18px #40557908; overflow: hidden;
}
.graph-page-state { margin: auto; color: #6b7d94; font-size: clamp(12px, .8vw, 15px); text-align: center; }
.graph-page-error { color: #b03a2e; }
.graph-page-error a { display: block; margin-top: 8px; color: #2455f5; }
@media (max-width: 700px) {
  .graph-page { padding: 8px; }
  .graph-page-main { padding: 6px; }
  .graph-page-title h1 { font-size: 16px; }
  .graph-page-actions { width: 100%; margin-left: 0; }
}
</style>
