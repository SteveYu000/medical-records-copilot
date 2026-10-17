<script setup lang="ts">
import AudioPlayback from '../audio/AudioPlayback.vue'
import type { useWorkspace } from './useWorkspace'
const props = defineProps<{ workspace: ReturnType<typeof useWorkspace> }>()
const { ready, user, username, password, config, message, query, patients, total, offset, patient, rounds, currentRound, recordings, currentRecording, jobs, transcripts, transcript, review, draft, decisions, acknowledged, authBusy, busy, phase, elapsed, progress, audio, dirty, documentDirty, locked, canConfirm, finalManifest, kb, time, date, status, perform, login, logout, loadPatients, selectPatient, newRound, selectRound, selectRecording, refreshRecording, loadReview, startRecording, stopRecording, retryUpload, retryRecovered, abortInterrupted, completeRound, retranscribe, decide, saveReview, confirmReview, seek } = props.workspace
</script>
<template>
<div class="recording-panel"><h3>查房录音</h3><p class="input-footnote">Opus · 64 kbps · 单声道 · 语音优化</p><div class="capture-controls">
<p v-if="config?.asr_provider === 'qwen_flash'" class="input-footnote">语音识别：{{ config.asr_model || 'qwen3-asr-flash' }} · API</p>
<p v-if="config?.asr_provider === 'qwen_flash' && config.asr_api_configured === false" class="notice" role="status" aria-label="语音服务配置">请在后端配置语音识别 API Key，并重启服务。</p>
<button :disabled="locked || currentRound?.status !== 'open' || currentRound.owner_id !== user?.id" @click="startRecording">开始录音</button>
        <button :disabled="phase !== 'recording'" @click="stopRecording">停止录音</button>
        <span> {{ status[phase] }} / {{ time(elapsed) }}</span>
        <p>服务器已保存 {{ kb(progress.savedBytes) }} / {{ progress.savedChunks }} 块；本页待上传 {{ kb(progress.pendingBytes) }}</p>
        <p v-if="progress.error">{{ progress.error }}</p>
        <button v-if="phase === 'retry' || (phase === 'uploading' && progress.error)" @click="retryUpload">重试上传</button>
        <button v-if="phase === 'retry'" @click="perform(abortInterrupted)">放弃中断段</button>
        <p v-if="phase !== 'idle'">录音绑定当前患者。请保留页面，刷新会丢失尚未上传的缓存。</p>
        <ul><li v-for="item in recordings" :key="item.id">
          <button :disabled="locked" @click="perform(() => selectRecording(item))">录音 {{ date(item.created_at) }}</button>
          {{ status[item.capture_state] ?? item.capture_state }} / {{ status[item.upload_state] ?? item.upload_state }}
        </li></ul>
      </div>

      <div v-if="currentRecording" class="transcription-panel">
        <h3>录音状态与转写核对</h3>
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
          <p v-if="transcript.segments.some(segment => segment.alignment === 'slice_only')" class="input-footnote">回听按音频分段定位，非逐字时间戳。</p>
          <p v-if="!transcript.text.trim()" class="input-footnote">未识别到文字，请回听录音后检查或重新转写。</p>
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
      </div>

</div>
</template>
