
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api, json, type User, type Encounter, type Round, type Recording, type Job,
  type Transcript, type Review, type Suggestion, type RuntimeConfig } from '../api'
import { prepareCapture, type Capture } from '../audio/recorder'
import { ChunkUploader, type UploadProgress } from '../audio/uploader'
import AudioPlayback from '../audio/AudioPlayback.vue'

export function useWorkspace() {
const ready = ref(false)
const user = ref<User | null>(null)
const username = ref('doctor')
const password = ref('demo-change-me')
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
const locked = computed(() => phase.value !== 'idle' || dirty.value || busy.value)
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
  ready.value = true
  void poll()
})
onUnmounted(() => {
  clearInterval(heartbeatTimer); clearInterval(elapsedTimer); clearTimeout(pollTimer)
  window.removeEventListener('beforeunload', warnClose)
  document.removeEventListener('visibilitychange', visibilityChange)
  uploader?.dispose(); void capture?.close()
})

return { ready, user, username, password, config, message, query, patients, total, offset, patient, rounds, currentRound, recordings, currentRecording, jobs, transcripts, transcript, review, draft, decisions, acknowledged, authBusy, busy, phase, elapsed, progress, audio, dirty, documentDirty, locked, canConfirm, finalManifest, kb, time, date, status, perform, login, logout, loadPatients, selectPatient, newRound, selectRound, selectRecording, refreshRecording, loadReview, startRecording, stopRecording, retryUpload, retryRecovered, abortInterrupted, completeRound, retranscribe, decide, saveReview, confirmReview, seek }
}
