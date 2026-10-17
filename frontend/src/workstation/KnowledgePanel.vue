<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { getGuidelines, searchKnowledge, type GuidelineHit } from '../api'

const props = defineProps<{ encounterId?: string; autoLoad?: boolean }>()
const query = ref('')
const results = ref<GuidelineHit[]>([])
const model = ref<string | null>(null)
const info = ref('')
const error = ref('')
const busy = ref(false)

async function run(text: string) {
  const value = text.trim()
  if (!value) return
  busy.value = true; error.value = ''; info.value = ''
  try {
    const data = await searchKnowledge(value, 5)
    results.value = data.results; model.value = data.model
    info.value = (data.count ? '命中 ' + data.count + ' 条指南要点' : '未命中指南要点') + (data.cached ? '（缓存命中）' : '')
  } catch (caught) { results.value = []; error.value = (caught as Error).message }
  finally { busy.value = false }
}

async function loadForEncounter() {
  if (!props.encounterId) return
  busy.value = true; error.value = ''; info.value = ''
  try {
    const data = await getGuidelines(props.encounterId, 5)
    query.value = data.query; results.value = data.results; model.value = data.model
    info.value = (data.count ? '按已确认事实检索：命中 ' + data.count + ' 条' : '暂无已确认事实可用于检索') + (data.cached ? '（缓存命中）' : '')
  } catch (caught) { results.value = []; error.value = (caught as Error).message }
  finally { busy.value = false }
}

watch(() => props.encounterId, () => { results.value = []; info.value = ''; error.value = '' })
onMounted(() => { if (props.autoLoad && props.encounterId) void loadForEncounter() })
</script>

<template>
  <div class="knowledge-panel">
    <div class="section-heading"><h3>指南依据 · 院内知识库</h3>
      <span class="badge badge-neutral">{{ model || '院内指南' }}</span></div>
    <p class="input-footnote">来自院内指南的混合检索结果，仅供医生核对参考，不写入病历正文。</p>
    <form class="knowledge-search" @submit.prevent="run(query)">
      <input v-model="query" maxlength="200" aria-label="指南检索关键词" placeholder="检索指南，如：脑膜瘤影像" :disabled="busy">
      <button class="text-button" :disabled="busy || !query.trim()">检索</button>
    </form>
    <button class="text-button knowledge-load" :disabled="busy || !encounterId" @click="loadForEncounter">按本次已确认事实检索</button>
    <p v-if="info" class="muted">{{ info }}</p>
    <p v-if="error" class="knowledge-error" role="alert">{{ error }}</p>
    <div v-if="results.length" class="knowledge-results">
      <article v-for="hit in results" :key="hit.chunk_id" class="knowledge-hit">
        <div class="knowledge-hit-head"><span class="badge badge-blue">#{{ hit.rank }}</span>
          <span class="badge badge-neutral">{{ hit.doc_id || '—' }}</span></div>
        <p class="knowledge-path">{{ hit.heading_path || '（无标题）' }}</p>
        <p>{{ hit.content }}</p>
        <details v-if="hit.parent_content"><summary>父块上下文</summary><p class="muted">{{ hit.parent_content }}</p></details>
      </article>
    </div>
    <p v-else-if="!info && !error" class="muted">输入关键词检索；或在核对事实后按已确认事实检索。</p>
  </div>
</template>

<style scoped>
.knowledge-panel { margin-top: 16px; }
.knowledge-search { display: flex; gap: 6px; margin: 6px 0; }
.knowledge-search input { flex: 1; min-width: 0; padding: 6px 8px; border: 1px solid var(--line, #d9d9d9); border-radius: 6px; }
.knowledge-load { margin-bottom: 4px; }
.knowledge-error { color: #c0392b; }
.knowledge-results { display: flex; flex-direction: column; gap: 10px; margin-top: 8px; }
.knowledge-hit { border: 1px solid var(--line, #e3e3e3); border-left: 3px solid #2f6fed; border-radius: 6px; padding: 8px 10px; }
.knowledge-hit-head { display: flex; gap: 6px; margin-bottom: 4px; }
.knowledge-path { color: #6b7480; font-size: 12px; margin: 0 0 4px; }
.knowledge-hit p { margin: 0 0 4px; line-height: 1.5; }
.knowledge-hit summary { cursor: pointer; color: #6b7480; font-size: 12px; }
</style>
