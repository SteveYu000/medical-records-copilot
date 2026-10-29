<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import Icon from '../../workstation/Icon.vue'
import LicenseLinks from '../LicenseLinks.vue'
import type { RuntimeConfig, User } from '../../api'

const open = defineModel<boolean>('open', { required: true })
const fontSize = defineModel<string>('fontSize', { required: true })
const props = defineProps<{
  type: string
  connection: string
  config?: RuntimeConfig
  user: User | null
}>()

const dialog = ref<HTMLDialogElement>()
const title = computed(() => props.type === 'connection' ? '接口与当前环境'
  : props.type === 'preferences' ? '正文阅读字号' : '智写病历·神外明证')

watch(open, value => {
  const element = dialog.value
  if (!element) return
  if (value && !element.open) element.showModal()
  else if (!value && element.open) element.close()
}, { flush: 'post' })
</script>

<template>
  <dialog ref="dialog" class="info-dialog" aria-labelledby="info-title" @close="open = false">
    <div class="info-heading">
      <h2 id="info-title">{{ title }}</h2>
      <button class="round-control" aria-label="关闭说明" @click="open = false"><Icon name="x" /></button>
    </div>
    <template v-if="props.type === 'connection'">
      <p>{{ props.connection }}</p>
      <div class="info-row"><span>身份与患者权限</span><span class="badge badge-blue">{{ props.user ? '已登录授权账号' : '等待登录' }}</span></div>
      <div class="info-row"><span>录音编码</span><span class="badge badge-mint">WASM libopus · 64 kbps · 语音优化</span></div>
      <div class="info-row"><span>语音转写</span><span class="badge badge-neutral">{{ props.config?.asr_provider === 'demo' ? '演示输出' : props.config?.asr_model || props.config?.asr_provider || '未连接' }}{{ props.config?.asr_provider === 'qwen_flash' ? ' · API' : '' }}</span></div>
      <div class="info-row"><span>自动补全</span><span class="badge badge-neutral">{{ props.config?.text_model_provider === 'http' && props.config?.text_model_protocol === 'responses' ? 'Responses 文本模型' : '未配置文本模型' }}</span></div>
      <div class="info-row"><span>医院 HIS / EMR</span><span class="badge badge-amber">尚未接入</span></div>
      <p>草稿与确认版保存于当前服务。医院签名与写回需要接入院内接口。</p>
    </template>
    <template v-else-if="props.type === 'preferences'">
      <p>仅调整阅读区字号，不改变病历内容。</p>
      <label class="settings-row">正文阅读字号
        <select v-model="fontSize" aria-label="正文阅读字号">
          <option value="15">标准 · 15 px</option><option value="17">舒适 · 17 px</option><option value="19">大字 · 19 px</option>
        </select>
      </label>
    </template>
    <template v-else>
      <img src="/brand.png" alt="智写病历·神外明证 NeuroNote Evidence 明证医工队">
      <p class="about-lead">智写病历·神外明证（NeuroNote Evidence）是面向神经外科查房与围手术期场景的 AI 病历辅助书写工作站。</p>
      <p>系统将本次查房录入、录音转写核对、临床事实确认、辅助成文、合理性审查和版本导出集中在同一界面，并坚持“AI 只出初稿，医生最终确认”：所有建议需主动采纳，正文可逐句追溯到原始转写，确认版以不可变修订留痕，空缺信息不会被自动补成患者事实。</p>
      <div class="about-facts"><span>查房录音与回听</span><span>事实级溯源</span><span>辅助成文</span><span>合理性审查</span><span>确认版导出</span></div>
      <p class="about-note">当前为本地测试与竞赛演示版本，采用虚构患者与本地服务；确认版不等同于医院签署病历，真实身份认证、HIS / EMR 写回仍需院内接入。远程文本模型统一使用 OpenAI Responses 格式。</p>
      <LicenseLinks />
    </template>
  </dialog>
</template>
