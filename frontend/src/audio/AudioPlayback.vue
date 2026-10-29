<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'

const props = defineProps<{ recordingId: string }>()
const player = ref<HTMLAudioElement>()
const phase = ref<'loading' | 'ready' | 'error'>('loading')
const error = ref('')
const duration = ref(0)
const ready = computed(() => phase.value === 'ready')
const container = ref(document.createElement('audio').canPlayType('audio/ogg; codecs="opus"') ? 'ogg' : 'webm')
const reloadKey = ref(0)
const source = computed(() => {
  const query = new URLSearchParams()
  if (container.value === 'webm') query.set('container', 'webm')
  if (reloadKey.value) query.set('retry', String(reloadKey.value))
  const search = query.toString()
  return `/api/recordings/${props.recordingId}/audio${search ? `?${search}` : ''}`
})
let attempt = 0
let timeout: ReturnType<typeof setTimeout> | undefined
let diagnostic: AbortController | undefined

function beginLoad() {
  attempt++
  diagnostic?.abort()
  diagnostic = undefined
  clearTimeout(timeout)
  phase.value = 'loading'; error.value = ''; duration.value = 0
  timeout = setTimeout(() => {
    if (phase.value === 'loading') {
      phase.value = 'error'
      error.value = '回放音频加载超时，请检查连接后点击“重试回放”。'
    }
  }, 20000)
}

function loaded(event: Event) {
  if (event.target !== player.value) return
  const value = player.value?.duration
  if (value === undefined || !Number.isFinite(value) || value <= 0) return
  clearTimeout(timeout)
  diagnostic?.abort()
  diagnostic = undefined
  duration.value = value; phase.value = 'ready'; error.value = ''
}

async function failed(event: Event) {
  if (event.target !== player.value) return
  clearTimeout(timeout)
  phase.value = 'error'
  const code = player.value?.error?.code
  error.value = code === 3 || code === 4
    ? '浏览器未能加载或解码音频，请点击“重试回放”。'
    : '音频加载中断，请检查连接后点击“重试回放”。'
  const currentAttempt = attempt
  diagnostic?.abort()
  const controller = new AbortController()
  diagnostic = controller
  // MediaError does not expose HTTP errors. Probe one byte through the same authorized endpoint.
  try {
    const response = await fetch(source.value, {
      credentials: 'same-origin', headers: { Range: 'bytes=0-0' }, signal: controller.signal,
    })
    await response.body?.cancel()
    if (currentAttempt !== attempt || controller.signal.aborted) return
    if (response.status === 401) {
      error.value = '登录已失效，请在顶部续登录后点击“重试回放”。'
    } else if (response.status === 403 || response.status === 404) {
      error.value = '当前账号无法访问这段录音，请核对患者和账号权限。'
    } else if (response.status === 410) {
      error.value = '音频文件已清理或暂不可用，请联系管理员核查存储。'
    } else if (response.status === 409 && container.value === 'webm') {
      error.value = '这段历史录音尚无兼容回放文件，请点击“重新转写”生成后刷新状态。'
    } else if (!response.ok) {
      error.value = `回放接口返回 ${response.status}，请恢复服务后点击“重试回放”。`
    } else if (code === 3 || code === 4) {
      if (container.value === 'ogg') {
        container.value = 'webm'; beginLoad()
        await nextTick(); player.value?.load()
      } else error.value = '音频接口正常，但浏览器未能解码兼容音频，请升级浏览器后重试。'
    }
  } catch {
    if (currentAttempt === attempt && !controller.signal.aborted) {
      error.value = '无法连接回放接口，请检查连接后点击“重试回放”。'
    }
  }
}

async function retry() {
  // WebKit can retain a failed media request even after load(); use a fresh URL.
  reloadKey.value++
  beginLoad()
  // Refreshing recording metadata keeps the same src and does not reset a failed media element.
  await nextTick(); player.value?.load()
}

async function seek(seconds: number) {
  if (!ready.value || !player.value) return
  player.value.currentTime = Math.min(Math.max(0, seconds), duration.value)
  try { await player.value.play() }
  catch { error.value = '播放未能启动，请点击播放器中的播放按钮。' }
}

onMounted(beginLoad)
onBeforeUnmount(() => { attempt++; clearTimeout(timeout); diagnostic?.abort() })
defineExpose({ ready, seek, retry })
</script>

<template>
  <audio :key="`${recordingId}:${container}:${reloadKey}`" ref="player" controls preload="metadata" :src="source"
    @loadedmetadata="loaded" @durationchange="loaded" @canplay="loaded" @error="failed"></audio>
  <p role="status" aria-label="回放状态">
    {{ phase === 'loading' ? '正在加载回放音频…' : phase === 'ready' ? `回放已就绪（${duration.toFixed(1)} 秒）` : '回放加载失败' }}
    <button type="button" @click="retry">重试回放</button>
  </p>
  <p v-if="error" role="alert" class="message">{{ error }}</p>
</template>
