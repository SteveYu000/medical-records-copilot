<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api, json, type User, type Encounter, type Round, type Recording, type Job,
  type Transcript, type Review, type Suggestion, type RuntimeConfig } from './api'
import { prepareCapture, type Capture } from './audio/recorder'
import { ChunkUploader, type UploadProgress } from './audio/uploader'
import AudioPlayback from './audio/AudioPlayback.vue'
import CompletionWorkbench from './completion/CompletionWorkbench.vue'

const user = ref<User | null>(null)
const username = ref('doctor')
const password = ref('')
const config = ref<RuntimeConfig>()
const message = ref('')
const query = ref('')
const patients = ref<Encounter[]>([])
const total = ref(0)
const offset = ref(0)
const patient = ref<Encounter>()
const rounds = ref<Round[]>([])
const currentRound = ref<Round>()
const recordings = ref<Recording[]>([])
const currentRecording = ref<Recording>()
const jobs = ref<Job[]>([])
const transcripts = ref<Transcript[]>([])
const transcript = ref<Transcript>()
const review = ref<Review>()
const draft = ref('')
const decisions = ref<{ suggestion_id: string; status: 'accepted' | 'rejected' }[]>([])
const acknowledged = ref<string[]>([])
const authBusy = ref(false)
const busy = ref(false)
const phase = ref('idle')
const elapsed = ref(0)
const progress = ref<UploadProgress>({ savedBytes: 0, savedChunks: 0, pendingBytes: 0, error: '' })
const audio = ref<InstanceType<typeof AudioPlayback>>()
const dirty = computed(() => Boolean(review.value && (draft.value !== review.value.text || decisions.value.length)))
const documentDirty = ref(false)
const locked = computed(() => phase.value !== 'idle' || dirty.value || documentDirty.value || busy.value)
const canConfirm = computed(() => review.value?.revision_id && !dirty.value && !review.value.confirmation
  && review.value.changes.every(change => acknowledged.value.includes(change.id)))
let capture: Capture | undefined
let uploader: ChunkUploader | undefined
let finalManifest: { chunks: number; duration_ms: number } | undefined
let committing = false
let heartbeatTimer: ReturnType<typeof setInterval> | undefined
let elapsedTimer: ReturnType<typeof setInterval> | undefined
let pollTimer: ReturnType<typeof setTimeout> | undefined
let viewGeneration = 0
const kb = (bytes: number) => `${(bytes / 1024).toFixed(1)} KB`
const time = (ms: number) => `${Math.floor(ms / 60000).toString().padStart(2, '0')}:${Math.floor(ms % 60000 / 1000).toString().padStart(2, '0')}`
const date = (timestamp: number) => new Date(timestamp * 1000).toLocaleString('zh-CN')
const status: Record<string, string> = {
  queued: '排队中', processing: '处理中', completed: '已完成', failed: '失败',
  recording: '采集中', interrupted: '采集中断', stopped: '采集已停止', aborted: '已放弃',
  receiving: '上传未提交', complete: '上传已提交', ready: '音频校验完成', pending: '等待音频',
  preparing: '准备中', stopping: '停止采集中', uploading: '正在保存', retry: '等待重试', idle: '空闲',
  purged: '音频已按保留策略清理',
  purge_pending: '音频清理中',
}

async function perform(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; message.value = ''
  try { await action() } catch (error) { message.value = (error as Error).message }
  finally { busy.value = false }
}

async function login() {
  authBusy.value = true
  try {
    const loggedIn = await api<User>('/auth/login', json('POST', { username: username.value, password: password.value }))
    if (user.value && user.value.id !== loggedIn.id && phase.value !== 'idle') {
      message.value = '当前待上传录音属于其他账号，请重新登录原账号'; return
    }
    user.value = loggedIn; password.value = ''; message.value = ''
    await loadPatients()
    if (phase.value === 'idle') await recoverPointer()
  } catch (error) { message.value = (error as Error).message }
  finally { authBusy.value = false }
}

async function logout() {
  await api('/auth/logout', { method: 'POST' })
  user.value = null; patient.value = undefined; rounds.value = []; recordings.value = []
  currentRound.value = undefined; resetRecordingView()
}

async function loadPatients(reset = false) {
  if (reset) offset.value = 0
  const result = await api<{ items: Encounter[]; total: number }>(`/encounters?q=${encodeURIComponent(query.value)}&offset=${offset.value}&limit=20`)
  patients.value = result.items; total.value = result.total
}

function resetRecordingView() {
  viewGeneration++
  currentRecording.value = undefined; jobs.value = []; transcripts.value = []
  transcript.value = undefined; review.value = undefined; draft.value = ''
  decisions.value = []; acknowledged.value = []
}

async function selectPatient(selected: Encounter) {
  patient.value = selected; currentRound.value = undefined; recordings.value = []
  resetRecordingView()
  rounds.value = await api<Round[]>(`/encounters/${selected.id}/rounds`)
  if (rounds.value[0]) await selectRound(rounds.value[0])
}

async function newRound() {
  if (!patient.value) return
  const key = crypto.randomUUID()
  const item = await api<Round>('/rounds', json('POST', { encounter_id: patient.value.id, client_key: key }))
  rounds.value.unshift(item)
  await selectRound(item)
}

async function selectRound(item: Round) {
  resetRecordingView(); currentRound.value = item
  recordings.value = await api<Recording[]>(`/rounds/${item.id}/recordings`)
  if (recordings.value.length) await selectRecording(recordings.value.at(-1)!)
}

async function selectRecording(item: Recording) {
  resetRecordingView(); currentRecording.value = item
  await refreshRecording()
}

async function refreshRecording() {
  const selected = currentRecording.value
  const generation = viewGeneration
  if (!selected) return
  const [latest, taskList, versions] = await Promise.all([
    api<Recording>(`/recordings/${selected.id}`),
    api<Job[]>(`/recordings/${selected.id}/jobs`),
    api<Transcript[]>(`/recordings/${selected.id}/transcripts`),
  ])
  if (generation !== viewGeneration) return
  currentRecording.value = latest; jobs.value = taskList; transcripts.value = versions
  recordings.value = recordings.value.map(item => item.id === latest.id ? latest : item)
  if (!transcript.value && versions[0]) await loadReview(versions[0])
}

async function loadReview(version: Transcript) {
  const generation = viewGeneration
  const loaded = await api<Review>(`/transcripts/${version.id}/review`)
  if (generation !== viewGeneration) return
  transcript.value = version; review.value = loaded; draft.value = loaded.text
  acknowledged.value = []; decisions.value = []
}

async function startRecording() {
  if (!currentRound.value || !config.value) return
  phase.value = 'preparing'; finalManifest = undefined
  progress.value = { savedBytes: 0, savedChunks: 0, pendingBytes: 0, error: '' }; elapsed.value = 0
  const failCapture = (reason: string) => {
    message.value = reason
    if (phase.value === 'recording') void stopRecording()
  }
  try {
    // Prepare microphone/encoder before creating the server recording. A denied mic creates no empty segment.
    capture = await prepareCapture(data => uploader!.enqueue(data), failCapture, config.value.max_recording_seconds)
    const item = await api<Recording>('/recordings', json('POST', {
      round_id: currentRound.value.id, client_key: crypto.randomUUID(), codec: 'opus', bitrate: 64000,
      application: 'voip', channels: 1, format: 'ogg',
    }))
    resetRecordingView(); currentRecording.value = item
    recordings.value.push(item)
    sessionStorage.setItem('mrc-pending-id', item.id)
    uploader = new ChunkUploader(item.id, config.value.max_pending_bytes,
      value => { progress.value = value }, failCapture)
    capture.start(); phase.value = 'recording'
    elapsedTimer = setInterval(() => { elapsed.value = capture?.duration_ms() ?? elapsed.value }, 500)
    heartbeatTimer = setInterval(async () => {
      try {
        const result = await api<{ remaining_seconds: number }>(`/recordings/${item.id}/heartbeat`, { method: 'POST' })
        if (result.remaining_seconds <= 1) failCapture('已达到录音时间上限，正在停止')
      } catch (error) {
        if ((error as { status?: number }).status === 409) failCapture((error as Error).message)
        else message.value = '连接暂时中断；请查看已保存量，恢复连接后会重试上传'
      }
    }, 20000)
  } catch (error) {
    await capture?.close(); capture = undefined; phase.value = 'idle'
    message.value = (error as Error).message
  }
}

async function stopRecording() {
  if (!capture || phase.value !== 'recording') return
  phase.value = 'stopping'
  clearInterval(heartbeatTimer); clearInterval(elapsedTimer)
  try {
    finalManifest = await capture.stop(); elapsed.value = finalManifest.duration_ms
    capture = undefined; phase.value = 'uploading'
    // Capture stop is persisted even if the remaining audio upload is offline.
    try {
      await api(`/recordings/${currentRecording.value!.id}/stop`, json('POST', {
        expected_chunks: finalManifest.chunks, duration_ms: finalManifest.duration_ms,
      }))
    } catch (error) { message.value = `采集已停止，待连接恢复后提交：${(error as Error).message}` }
    void commitUpload()
  } catch (error) {
    capture = undefined; phase.value = 'retry'
    message.value = `录音未完整结束：${(error as Error).message}。请放弃中断段后重新录音`
  }
}

async function commitUpload() {
  if (committing || !finalManifest || !currentRecording.value) return
  committing = true; phase.value = 'uploading'
  const recordingId = currentRecording.value.id
  try {
    await uploader!.drained()
    await api(`/recordings/${recordingId}/stop`, json('POST', {
      expected_chunks: finalManifest.chunks, duration_ms: finalManifest.duration_ms,
    }))
    await api(`/recordings/${recordingId}/complete`, { method: 'POST' })
    sessionStorage.removeItem('mrc-pending-id')
    uploader!.dispose(); uploader = undefined; phase.value = 'idle'
    message.value = '音频已完整提交，转写在后台排队；可以选择下一位患者'
    await refreshRecording()
  } catch (error) { phase.value = 'retry'; message.value = (error as Error).message }
  finally { committing = false }
}

function retryUpload() { uploader?.retry(); void commitUpload() }

async function recoverPointer() {
  const recordingId = sessionStorage.getItem('mrc-pending-id')
  if (!recordingId) return
  try {
    const recording = await api<Recording>(`/recordings/${recordingId}`)
    const encounter = await api<Encounter>(`/encounters/${recording.encounter_id}`)
    await selectPatient(encounter)
    const itemRound = rounds.value.find(item => item.id === recording.round_id)
    if (itemRound) await selectRound(itemRound)
    await selectRecording(recording)
    if (recording.upload_state === 'complete' || recording.capture_state === 'aborted') {
      sessionStorage.removeItem('mrc-pending-id'); return
    }
    const manifest = await api<{ bytes: number; received: number[] }>(`/recordings/${recordingId}/manifest`)
    progress.value = { savedBytes: manifest.bytes, savedChunks: manifest.received.length, pendingBytes: 0, error: '' }
    message.value = `检测到中断录音，服务器已收到 ${kb(manifest.bytes)}。页面刷新前未提交的内容无法恢复`
  } catch (error) { message.value = (error as Error).message }
}

async function retryRecovered() {
  if (!currentRecording.value?.expected_chunks) return
  await api(`/recordings/${currentRecording.value.id}/complete`, { method: 'POST' })
  sessionStorage.removeItem('mrc-pending-id'); await refreshRecording()
}

async function abortInterrupted() {
  if (!currentRecording.value) return
  await api(`/recordings/${currentRecording.value.id}/abort`, { method: 'POST' })
  uploader?.dispose(); uploader = undefined; capture = undefined; finalManifest = undefined; phase.value = 'idle'
  sessionStorage.removeItem('mrc-pending-id'); await refreshRecording()
  message.value = '中断录音已放弃，可手动开始新录音段'
}

async function completeRound() {
  if (!currentRound.value) return
  currentRound.value = await api<Round>(`/rounds/${currentRound.value.id}/complete`, { method: 'POST' })
  const existing = rounds.value.find(item => item.id === currentRound.value!.id)
  if (existing) existing.status = currentRound.value.status
}

async function retranscribe() {
  if (!currentRecording.value) return
  await api(`/recordings/${currentRecording.value.id}/transcribe`, { method: 'POST' }); await refreshRecording()
}

function decide(suggestion: Suggestion, accepted: boolean) {
  if (accepted) {
    const first = draft.value.indexOf(suggestion.original)
    if (first < 0 || first !== draft.value.lastIndexOf(suggestion.original)) {
      message.value = '文本位置已变化或有多处相同术语，请人工编辑后再接受建议'; return
    }
    draft.value = draft.value.slice(0, first) + suggestion.replacement + draft.value.slice(first + suggestion.original.length)
  }
  decisions.value = decisions.value.filter(item => item.suggestion_id !== suggestion.id)
  decisions.value.push({ suggestion_id: suggestion.id, status: accepted ? 'accepted' : 'rejected' })
  acknowledged.value = []
}

async function saveReview() {
  if (!review.value || !transcript.value) return
  const result = await api<Review>(`/transcripts/${transcript.value.id}/review`, json('PUT', {
    expected_revision: review.value.revision, text: draft.value, decisions: decisions.value,
  }))
  review.value = result; draft.value = result.text; acknowledged.value = []; decisions.value = []
  message.value = '修订已保存，请核对本版本的差异后确认'
}

async function confirmReview() {
  if (!review.value || !transcript.value) return
  review.value = await api<Review>(`/transcripts/${transcript.value.id}/confirm`, json('POST', {
    revision_id: review.value.revision_id, acknowledged_change_ids: acknowledged.value,
  }))
  message.value = '当前修订版本已确认'
}

function seek(seconds: number) {
  void audio.value?.seek(seconds)
}

function warnClose(event: BeforeUnloadEvent) {
  if (phase.value !== 'idle' || dirty.value || documentDirty.value) { event.preventDefault(); event.returnValue = '' }
}

function visibilityChange() {
  if (document.hidden && phase.value === 'recording') { message.value = '页面已切到后台，正在结束并保存当前录音段'; void stopRecording() }
}

async function poll() {
  try { if (user.value && currentRecording.value && phase.value === 'idle' && !busy.value) await refreshRecording() }
  catch { /* Foreground actions show failures; background polling retries without overwriting the draft. */ }
  pollTimer = setTimeout(() => void poll(), 8000 + Math.random() * 3000)
}

onMounted(async () => {
  window.addEventListener('beforeunload', warnClose)
  document.addEventListener('visibilitychange', visibilityChange)
  try {
    config.value = await api<RuntimeConfig>('/config')
    user.value = await api<User>('/auth/me').catch(() => null)
    if (user.value) { await loadPatients(); await recoverPointer() }
  } catch (error) { message.value = (error as Error).message }
  void poll()
})
onUnmounted(() => {
  clearInterval(heartbeatTimer); clearInterval(elapsedTimer); clearTimeout(pollTimer)
  window.removeEventListener('beforeunload', warnClose)
  document.removeEventListener('visibilitychange', visibilityChange)
  uploader?.dispose(); void capture?.close()
})
</script>

<template>
  <main>
    <h1>患者与查房录音测试台</h1>
    <p>Opus · 64 kbps · 单声道 · 语音优化。切到后台会结束当前录音段。</p>
    <p v-if="config?.asr_provider === 'demo'" class="notice">演示转写模式：输出为测试文本。真实识别需启用本地 Qwen3-ASR。</p>
    <form @submit.prevent="login">
      <label>账号 <input v-model="username" autocomplete="username" required :disabled="authBusy"></label>
      <label>密码 <input v-model="password" type="password" autocomplete="current-password" required :disabled="authBusy"></label>
      <button :disabled="authBusy">{{ user ? '续登录' : '登录' }}</button>
      <button v-if="user" type="button" :disabled="locked" @click="perform(logout)">退出</button>
    </form>
    <p v-if="user">{{ user.name }} / {{ user.department }}</p>
    <p v-if="config?.asr_provider === 'demo' && !user">测试账号 doctor；密码 demo-change-me（先运行演示数据导入）。</p>
    <p role="status" aria-label="操作提示" class="message">{{ message }}</p>

    <template v-if="user">
      <fieldset>
        <legend>患者工作台</legend>
        <form @submit.prevent="perform(() => loadPatients(true))">
          <label>检索姓名、住院号或床位 <input v-model="query" maxlength="80"></label>
          <button :disabled="busy">查询</button>
        </form>
        <table><thead><tr><th>床位</th><th>患者</th><th>住院号</th><th>科室</th><th></th></tr></thead>
          <tbody><tr v-for="item in patients" :key="item.id">
            <td>{{ item.ward }} / {{ item.bed }}</td><td>{{ item.name }}</td><td>{{ item.hospital_no }}</td><td>{{ item.department }}</td>
            <td><button :disabled="locked" @click="perform(() => selectPatient(item))">选择 {{ item.name }}</button></td>
          </tr></tbody>
        </table>
        <p>共 {{ total }} 人
          <button :disabled="busy || offset === 0" @click="offset -= 20; perform(() => loadPatients())">上一页</button>
          <button :disabled="busy || offset + 20 >= total" @click="offset += 20; perform(() => loadPatients())">下一页</button>
        </p>
      </fieldset>

      <fieldset v-if="patient">
        <legend>录音工作台</legend>
        <p><strong>当前患者：{{ patient.name }} · {{ patient.hospital_no }} · {{ patient.bed }} 床</strong></p>
        <p>{{ patient.sex }} / {{ patient.birth_date }} / 住院 {{ patient.admitted_at }} / 最近同步 {{ date(patient.synced_at) }}</p>
        <button :disabled="locked" @click="perform(newRound)">新建查房</button>
        <label>本次查房
          <select :value="currentRound?.id ?? ''" :disabled="locked" @change="perform(() => selectRound(rounds.find(item => item.id === ($event.target as HTMLSelectElement).value)!))">
            <option disabled value="">请选择</option><option v-for="item in rounds" :key="item.id" :value="item.id">{{ date(item.created_at) }} / {{ item.status === 'open' ? '进行中' : '已结束' }}</option>
          </select>
        </label>
        <button :disabled="locked || currentRound?.status !== 'open' || currentRound.owner_id !== user.id" @click="perform(completeRound)">完成查房</button>
        <hr>
        <button :disabled="locked || currentRound?.status !== 'open' || currentRound.owner_id !== user.id" @click="startRecording">开始录音</button>
        <button :disabled="phase !== 'recording'" @click="stopRecording">停止录音</button>
        <span> {{ status[phase] }} / {{ time(elapsed) }}</span>
        <p>服务器已保存 {{ kb(progress.savedBytes) }} / {{ progress.savedChunks }} 块；本页待上传 {{ kb(progress.pendingBytes) }}</p>
        <p v-if="progress.error">{{ progress.error }}</p>
        <button v-if="phase === 'retry' || (phase === 'uploading' && progress.error)" @click="retryUpload">重试上传</button>
        <button v-if="phase === 'retry' && !finalManifest" @click="perform(abortInterrupted)">放弃中断段</button>
        <p v-if="phase !== 'idle'">录音绑定当前患者。请保留页面，刷新会丢失尚未上传的缓存。</p>
        <ul><li v-for="item in recordings" :key="item.id">
          <button :disabled="locked" @click="perform(() => selectRecording(item))">录音 {{ date(item.created_at) }}</button>
          {{ status[item.capture_state] ?? item.capture_state }} / {{ status[item.upload_state] ?? item.upload_state }}
        </li></ul>
      </fieldset>

      <fieldset v-if="currentRecording">
        <legend>录音状态与转写核对</legend>
        <p>{{ status[currentRecording.capture_state] }} / {{ status[currentRecording.upload_state] }} / {{ status[currentRecording.audio_state] }}</p>
        <template v-if="phase === 'idle' && currentRecording.upload_state !== 'complete' && currentRecording.capture_state !== 'aborted'">
          <button :disabled="busy || !currentRecording.expected_chunks" @click="perform(retryRecovered)">检查并提交已上传音频</button>
          <button :disabled="busy" @click="perform(abortInterrupted)">放弃中断录音</button>
        </template>
        <AudioPlayback v-if="currentRecording.audio_state === 'ready'" :key="currentRecording.id" ref="audio" :recording-id="currentRecording.id"></AudioPlayback>
        <button :disabled="locked" @click="perform(refreshRecording)">刷新状态</button>
        <button :disabled="locked || currentRecording.upload_state !== 'complete' || jobs.some(job => ['queued', 'processing'].includes(job.status))" @click="perform(retranscribe)">重新转写</button>
        <ul><li v-for="job in jobs" :key="job.id">任务 v{{ job.generation }}：{{ status[job.status] }} / 尝试 {{ job.attempts }} {{ job.error }}</li></ul>

        <template v-if="transcript && review">
          <label>原始识别版本
            <select :value="transcript.id" :disabled="dirty || busy" @change="perform(() => loadReview(transcripts.find(item => item.id === ($event.target as HTMLSelectElement).value)!))">
              <option v-for="version in transcripts" :key="version.id" :value="version.id">v{{ version.version }} {{ version.model }}</option>
            </select>
          </label>
          <p v-if="transcript.is_demo" class="notice">当前为演示文本，请回听录音。演示输出不代表实际识别结果。</p>
          <p>{{ transcript.model_version }}</p>
          <div class="columns">
            <label>ASR 原始文本<textarea :value="transcript.text" readonly rows="9"></textarea></label>
            <label>人工修订（当前 v{{ review.revision }}）<textarea v-model="draft" rows="9" @input="acknowledged = []"></textarea></label>
          </div>
          <p>点击片段回听：<button v-for="(segment, index) in transcript.segments" :key="index" :disabled="!audio?.ready" @click="seek(segment.start)">{{ segment.start.toFixed(1) }} 秒 {{ segment.text }}</button></p>
          <ul><li v-for="suggestion in review.suggestions" :key="suggestion.id">
            {{ suggestion.original }} → {{ suggestion.replacement }}；{{ suggestion.basis }} / {{ suggestion.status }}
            <template v-if="suggestion.status === 'pending' && !decisions.some(item => item.suggestion_id === suggestion.id)">
              <button :disabled="busy" @click="decide(suggestion, true)">接受</button><button :disabled="busy" @click="decide(suggestion, false)">拒绝</button>
            </template>
          </li></ul>
          <button :disabled="busy" @click="perform(saveReview)">保存修订</button>
          <button :disabled="busy || !canConfirm" @click="perform(confirmReview)">确认当前版本</button>
          <button :disabled="busy" @click="perform(() => loadReview(transcript!))">重新加载并丢弃本页未保存修改</button>
          <p>{{ dirty ? '有未保存修改，请先保存' : review.confirmation ? '此修订版本已确认' : '待核对确认' }}</p>
          <ul><li v-for="change in review.changes" :key="change.id">
            <label><input v-model="acknowledged" type="checkbox" :value="change.id" :disabled="dirty || Boolean(review.confirmation)">已回听并确认：{{ change.before || '（新增）' }} → {{ change.after || '（删除）' }} [{{ change.risks.join('、') }}]</label>
          </li></ul>
          <p v-if="review.changes.length">第一版要求逐项确认所有文本修改。</p>
          <p>已保存修订：{{ review.history.map(item => `v${item.number}`).join('、') || '暂无' }}</p>
        </template>
      </fieldset>
      <CompletionWorkbench v-if="patient" :key="`${user.id}/${patient.id}`" :encounter-id="patient.id"
        :round-id="currentRound?.id" :confirmed-revision-id="review?.confirmation ? review.revision_id : null"
        :provider="config?.text_model_provider ?? 'template'" @dirty="documentDirty = $event" />
    </template>
  </main>
</template>
