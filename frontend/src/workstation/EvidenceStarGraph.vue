<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, useId, watch } from 'vue'
import type { EvidenceGraph } from '../api'
import { projectPoint, starPositions, type Point3 } from '../graphs/geometry'

const props = defineProps<{ graph: EvidenceGraph }>()
const colors: Record<string, string> = { conclusion: '#a6c8ff', finding: '#ffb78f', rule: '#f5c86d',
  evidence: '#5fe2fb', guideline: '#b59aff', query: '#70a6ff', term: '#70e1b3', history: '#eea2eb', imaging: '#64e2d1' }
const types: Record<string, string> = { conclusion: '审查结论', finding: '审查提示', rule: '核对规则',
  evidence: '原文证据', guideline: '指南依据', query: '检索查询', term: '医学术语', history: '既往病历', imaging: '影像证据' }
const sources: Record<string, string> = { hardcoded_rule: '规则核对', clinical_text: '病历原文',
  knowledge_base: '本地知识库', web_search: '网络检索', history: '既往病历', imaging: '影像证据', text_model: '文本模型' }
const relations: Record<string, string> = { derived_from: '规则推导', supported_by: '原文支持',
  retrieved_from: '检索命中', references: '引用', contradicts: '既往对照', applies_to: '适用于', contains: '包含' }
const severities: Record<string, string> = { red: '法律风险提醒', yellow: '完整性提醒', green: '规范提示' }
const sceneId = 'evidence-stars-' + useId().replace(/[^\w-]/g, '')
const viewport = ref<HTMLElement | null>(null)
const width = ref(500), height = ref(420)
const yaw = ref(0.35), pitch = ref(-0.18), zoom = ref(1), panX = ref(0), panY = ref(0)
const selectedId = ref('')
const fullscreen = ref(false), playing = ref(true), inView = ref(false), pageVisible = ref(!document.hidden)
const pointerOver = ref(false), dragging = ref(false)
const motionActive = computed(() => playing.value && inView.value && pageVisible.value)
const positions = computed(() => starPositions(props.graph.nodes, props.graph.edges))
const radius = computed(() => Math.max(180, ...[...positions.value.values()].map(point => Math.hypot(point.x, point.y, point.z))))
const fitScale = computed(() => Math.max(0.1, Math.min((width.value - 90) / (radius.value * 2.6), (height.value - 70) / (radius.value * 2.25))))
function color(type: string) { return colors[type] ?? '#a6c8ff' }
function screen(point: Point3) {
  const projected = projectPoint(point, yaw.value, pitch.value)
  return { ...projected, x: width.value / 2 + panX.value + projected.x * fitScale.value * zoom.value,
    y: height.value / 2 + panY.value + projected.y * fitScale.value * zoom.value }
}
const stars = computed(() => props.graph.nodes.map(node => ({ ...node, ...screen(positions.value.get(node.id)!),
  active: node.id === selectedId.value })))
const starMap = computed(() => new Map(stars.value.map(node => [node.id, node])))
const links = computed(() => props.graph.edges.flatMap((edge, index) => {
  const from = starMap.value.get(edge.from), to = starMap.value.get(edge.to)
  if (!from || !to) return []
  const bend = (index % 2 ? 1 : -1) * 12 * zoom.value
  return [{ ...edge, color: color(to.type),
    path: `M ${from.x} ${from.y} Q ${(from.x + to.x) / 2 + bend} ${(from.y + to.y) / 2 - bend} ${to.x} ${to.y}` }]
}))
const orbits = computed(() => [0, 1, 2].map(plane => Array.from({ length: 73 }, (_, index) => {
  const angle = index / 72 * Math.PI * 2, r = radius.value * (0.65 + plane * 0.17)
  const point = plane === 0 ? { x: Math.cos(angle) * r, y: Math.sin(angle) * r, z: 0 }
    : plane === 1 ? { x: Math.cos(angle) * r, y: 0, z: Math.sin(angle) * r }
      : { x: 0, y: Math.cos(angle) * r, z: Math.sin(angle) * r }
  const projected = screen(point)
  return `${index ? 'L' : 'M'} ${projected.x} ${projected.y}`
}).join(' ')))
const backgroundStars = Array.from({ length: 74 }, (_, index) => ({
  x: (index * 137.508 + 17) % 100, y: (index * 73.83 + 11) % 100,
  size: index % 7 === 0 ? 1.6 : 0.8, delay: -(index % 9),
}))
const selected = computed(() => props.graph.nodes.find(node => node.id === selectedId.value) ?? props.graph.nodes[0])
const selectedLinks = computed(() => props.graph.edges.flatMap(edge => {
  const id = edge.from === selected.value?.id ? edge.to : edge.to === selected.value?.id ? edge.from : ''
  const node = props.graph.nodes.find(item => item.id === id)
  return node ? [{ node, label: edge.label || relations[edge.relation] || edge.relation,
    incoming: edge.to === selected.value?.id }] : []
}))
const legend = computed(() => [...new Set(props.graph.nodes.map(node => node.type))])

function select(id: string) { selectedId.value = id; playing.value = false }
function resize() { if (viewport.value) { width.value = viewport.value.clientWidth || width.value; height.value = viewport.value.clientHeight || height.value } }
function fit() { yaw.value = 0.35; pitch.value = -0.18; zoom.value = 1; panX.value = 0; panY.value = 0 }
function setZoom(value: number) { zoom.value = Math.min(3.5, Math.max(0.4, value)) }
function toggleFullscreen() { fullscreen.value = !fullscreen.value; zoom.value = 1; panX.value = 0; panY.value = 0 }
let drag: { id: number; x: number; y: number; yaw: number; pitch: number; panX: number; panY: number; pan: boolean } | null = null
function onPointerDown(event: PointerEvent) {
  if ((event.target as Element).closest('button') || ![0, 2].includes(event.button)) return
  drag = { id: event.pointerId, x: event.clientX, y: event.clientY, yaw: yaw.value, pitch: pitch.value,
    panX: panX.value, panY: panY.value, pan: event.shiftKey || event.button === 2 }
  playing.value = false; dragging.value = true
  viewport.value?.setPointerCapture(event.pointerId)
  event.preventDefault()
}
function onPointerMove(event: PointerEvent) {
  if (!drag || drag.id !== event.pointerId) return
  const x = event.clientX - drag.x, y = event.clientY - drag.y
  if (drag.pan) { panX.value = drag.panX + x; panY.value = drag.panY + y }
  else { yaw.value = drag.yaw + x * 0.008; pitch.value = Math.min(1.35, Math.max(-1.35, drag.pitch + y * 0.008)) }
}
function onPointerUp(event: PointerEvent) {
  if (!drag || drag.id !== event.pointerId) return
  if (viewport.value?.hasPointerCapture(event.pointerId)) viewport.value.releasePointerCapture(event.pointerId)
  drag = null; dragging.value = false
}
function onSceneKeydown(event: KeyboardEvent) {
  if ((event.target as Element).closest('select')) return
  const actions: Record<string, () => void> = {
    ArrowLeft: () => { yaw.value -= 0.12 }, ArrowRight: () => { yaw.value += 0.12 },
    ArrowUp: () => { pitch.value = Math.max(-1.35, pitch.value - 0.12) },
    ArrowDown: () => { pitch.value = Math.min(1.35, pitch.value + 0.12) },
    '+': () => setZoom(zoom.value * 1.15), '=': () => setZoom(zoom.value * 1.15),
    '-': () => setZoom(zoom.value / 1.15), Home: fit,
  }
  if (actions[event.key]) { event.preventDefault(); playing.value = false; actions[event.key]!() }
}
function onEscape(event: KeyboardEvent) { if (event.key === 'Escape') fullscreen.value = false }
function onVisibility() { pageVisible.value = !document.hidden }
function onMotionPreference(event: MediaQueryListEvent) { if (event.matches) playing.value = false }
let frame = 0, lastTick = 0
function animate(time: number) {
  if (!motionActive.value) return
  if (!lastTick) lastTick = time
  if (time - lastTick >= 32) {
    if (!pointerOver.value && !dragging.value) yaw.value += Math.min(80, time - lastTick) * 0.000045
    lastTick = time
  }
  frame = requestAnimationFrame(animate)
}
watch(motionActive, active => {
  cancelAnimationFrame(frame); lastTick = 0
  if (active) frame = requestAnimationFrame(animate)
})
watch(() => props.graph, graph => { selectedId.value = graph.nodes.find(node => node.type === 'conclusion')?.id ?? graph.nodes[0]?.id ?? ''; fit() }, { immediate: true })
let resizeObserver: ResizeObserver | undefined, intersectionObserver: IntersectionObserver | undefined
let media: MediaQueryList | undefined
onMounted(() => {
  media = window.matchMedia('(prefers-reduced-motion: reduce)')
  playing.value = !media.matches
  media.addEventListener('change', onMotionPreference)
  resizeObserver = new ResizeObserver(resize)
  intersectionObserver = new IntersectionObserver(entries => { inView.value = Boolean(entries[0]?.isIntersecting) })
  if (viewport.value) { resizeObserver.observe(viewport.value); intersectionObserver.observe(viewport.value) }
  resize()
  window.addEventListener('keydown', onEscape)
  document.addEventListener('visibilitychange', onVisibility)
})
onUnmounted(() => {
  cancelAnimationFrame(frame); resizeObserver?.disconnect(); intersectionObserver?.disconnect()
  media?.removeEventListener('change', onMotionPreference)
  window.removeEventListener('keydown', onEscape)
  document.removeEventListener('visibilitychange', onVisibility)
})
</script>

<template>
  <div class="evidence-star-graph" :class="{ 'is-fullscreen': fullscreen, 'is-paused': !motionActive }">
    <div class="star-toolbar">
      <span class="star-counter"><i></i>{{ graph.nodes.length }} 星点 · {{ graph.edges.length }} 条关联</span>
      <div class="star-tools">
        <button type="button" :aria-pressed="playing" @click="playing = !playing">{{ playing ? '暂停动效' : '播放动效' }}</button>
        <button type="button" aria-label="缩小星图" @click="setZoom(zoom / 1.18)">−</button>
        <span class="star-scale">{{ Math.round(zoom * 100) }}%</span>
        <button type="button" aria-label="放大星图" @click="setZoom(zoom * 1.18)">＋</button>
        <button type="button" @click="fit">复位</button>
        <button type="button" :aria-expanded="fullscreen" @click="toggleFullscreen">{{ fullscreen ? '退出星图全屏' : '星图全屏' }}</button>
      </div>
    </div>
    <div ref="viewport" class="star-viewport" :class="{ dragging }" tabindex="0" role="group" aria-label="三维证据星图"
      :aria-describedby="sceneId + '-hint'" :data-yaw="yaw.toFixed(3)" :data-pitch="pitch.toFixed(3)"
      @pointerdown="onPointerDown" @pointermove="onPointerMove" @pointerup="onPointerUp" @pointercancel="onPointerUp"
      @pointerenter="pointerOver = true" @pointerleave="pointerOver = false"
      @wheel.prevent="setZoom(zoom * ( $event.deltaY < 0 ? 1.12 : 0.89 ))" @contextmenu.prevent @keydown="onSceneKeydown">
      <div class="star-nebula"></div>
      <div class="star-grid"></div>
      <svg class="star-space" :viewBox="`0 0 ${width} ${height}`" aria-hidden="true">
        <circle v-for="(star, index) in backgroundStars" :key="'ambient-' + index" class="star-ambient"
          :cx="star.x * width / 100" :cy="star.y * height / 100" :r="star.size" :style="{ animationDelay: star.delay + 's' }" />
        <path v-for="(orbit, index) in orbits" :key="'orbit-' + index" :d="orbit" class="star-orbit" />
        <path v-for="(link, index) in links" :key="'link-' + index" :d="link.path" class="star-link" :stroke="link.color" />
        <circle v-for="(link, index) in (motionActive ? links : [])" :key="'pulse-' + index" r="1.9" :fill="link.color" class="star-signal">
          <animateMotion :path="link.path" :dur="(4 + index % 4) + 's'" :begin="-(index % 4) + 's'" repeatCount="indefinite" />
        </circle>
      </svg>
      <button v-for="node in stars" :key="node.id" type="button" class="star-node"
        :class="{ active: node.active }"
        :data-node-id="node.id" :aria-label="(types[node.type] ?? node.type) + '：' + node.label" :aria-pressed="selectedId === node.id"
        :title="node.label" :style="{ left: node.x + 'px', top: node.y + 'px', '--star-color': color(node.type),
          '--star-depth': Math.min(1.2, Math.max(.65, node.perspective)), zIndex: Math.round(500 - node.z),
          opacity: node.active ? 1 : Math.min(.85, Math.max(.4, node.perspective * .7)) }"
        @pointerdown.stop @click.stop="select(node.id)">
        <span class="star-node-halo"></span><span class="star-node-point"></span>
        <span class="star-node-label"><small>{{ types[node.type] ?? node.type }}</small>{{ node.label }}</span>
      </button>
      <span class="star-coordinate">证据星域 <b>3D</b></span>
      <span :id="sceneId + '-hint'" class="star-hint">拖动旋转 · Shift + 拖动平移 · 滚轮缩放<br />方向键旋转 · Home 复位 · 点击星点查看证据</span>
    </div>
    <div class="star-legend"><span v-for="type in legend" :key="type"><i :style="{ background: color(type) }"></i>{{ types[type] ?? type }}</span></div>
    <div class="star-selection">
      <label :for="sceneId + '-select'">选择证据节点</label>
      <select :id="sceneId + '-select'" :value="selectedId" @change="select(($event.target as HTMLSelectElement).value)">
        <option v-for="node in graph.nodes" :key="node.id" :value="node.id">{{ types[node.type] ?? node.type }} · {{ node.label }}</option>
      </select>
    </div>
    <div v-if="selected" class="star-detail" aria-live="polite">
      <div class="star-detail-meta"><span :style="{ color: color(selected.type) }">{{ types[selected.type] ?? selected.type }}</span>
        <span v-if="severities[selected.severity]">{{ severities[selected.severity] }}</span>
        <span v-if="selected.similarity !== null && selected.similarity > 0">{{ selected.similarity_label || '相似度' }} {{ Math.round(selected.similarity * 100) }}%</span>
      </div>
      <strong>{{ selected.label }}</strong>
      <p v-if="selected.detail">{{ selected.detail }}</p>
      <div class="star-source">证据来源：{{ sources[selected.source] || selected.source || '未标明' }}<span v-if="selected.ref"> · {{ selected.ref }}</span></div>
      <div v-if="selectedLinks.length" class="star-relations"><button v-for="(link, index) in selectedLinks" :key="index" type="button" @click="select(link.node.id)">
        <span>{{ link.incoming ? '←' : '→' }} {{ link.label }}</span>{{ link.node.label }}
      </button></div>
    </div>
  </div>
</template>

<style scoped>
.evidence-star-graph { --space-line: #8db6eb26; color: #deebff; background: #09152a; border: 1px solid #253d62; border-radius: 13px; overflow: hidden; min-width: 0; box-shadow: 0 10px 28px #10244319; }
.star-toolbar { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; padding: 12px 13px; background: #10213b; border-bottom: 1px solid var(--space-line); }
.star-counter { display: flex; align-items: center; gap: 7px; color: #a7bddb; font-size: 11px; white-space: nowrap; }
.star-counter > i { width: 5px; height: 5px; background: #7ce8dc; border-radius: 50%; box-shadow: 0 0 9px #7ce8dc; }
.star-tools { display: flex; gap: 4px; align-items: center; flex-wrap: wrap; margin-left: auto; }
.star-tools button { border: 1px solid #48638766; border-radius: 5px; background: #19314f; color: #cbdcf3; padding: 4px 7px; font-size: 11px; cursor: pointer; }
.star-tools button:hover { background: #254c72; border-color: #72c6f4; color: #fff; }
.star-scale { font-size: 10px; color: #9eb6d7; min-width: 30px; text-align: center; }
.star-viewport { position: relative; isolation: isolate; height: 430px; min-height: 330px; overflow: hidden; cursor: grab; touch-action: none; background: radial-gradient(ellipse at 45% 46%, #18325785, transparent 65%), #071123; }
.star-viewport.dragging { cursor: grabbing; }
.star-viewport:focus-visible { outline: 2px solid #65dafa; outline-offset: -3px; }
.star-nebula { position: absolute; inset: -25%; pointer-events: none; background: radial-gradient(ellipse at 28% 35%, #7042a535, transparent 40%), radial-gradient(ellipse at 70% 60%, #1c7b9d39, transparent 43%); filter: blur(18px); animation: nebula-drift 20s ease-in-out infinite alternate; }
.star-grid { position: absolute; left: -40%; right: -40%; bottom: -60%; height: 85%; background-image: linear-gradient(#3a6b9e20 1px, transparent 1px), linear-gradient(90deg, #3a6b9e20 1px, transparent 1px); background-size: 32px 32px; transform: perspective(250px) rotateX(55deg); mask-image: linear-gradient(transparent, #0009); pointer-events: none; }
.star-space { position: absolute; inset: 0; width: 100%; height: 100%; stroke: none; fill: none; overflow: hidden; pointer-events: none; }
.star-ambient { fill: #c8e0ff; opacity: .5; animation: twinkle 5s ease-in-out infinite alternate; }
.star-orbit { fill: none; stroke: #80b9ed22; stroke-width: .8; stroke-dasharray: 2 7; }
.star-link { fill: none; stroke-width: .8; opacity: .19; }
.star-signal { opacity: .8; }
.star-node { position: absolute; display: grid; place-items: center; width: 26px; height: 26px; border: 0; padding: 0; background: transparent; cursor: pointer; transform: translate(-50%, -50%) scale(var(--star-depth)); color: #d8e8ff; }
.star-node-point { width: 7px; height: 7px; border-radius: 50%; background: #f0f9ff; box-shadow: 0 0 7px 2px var(--star-color), 0 0 18px 3px var(--star-color); }
.star-node-halo { position: absolute; inset: 3px; border-radius: 50%; border: 1px solid var(--star-color); opacity: .25; }
.star-node.active .star-node-point { width: 11px; height: 11px; }
.star-node.active .star-node-halo { inset: -3px; opacity: .7; box-shadow: 0 0 17px color-mix(in srgb, var(--star-color) 30%, transparent); animation: star-pulse 3s ease-out infinite; }
.star-node.active { opacity: 1 !important; }
.star-node:focus-visible { outline: 1px solid #fff; outline-offset: 7px; border-radius: 50%; }
.star-node-label { position: absolute; left: 50%; top: 29px; transform: translateX(-50%); width: 122px; font-size: 11px; font-weight: 500; line-height: 1.6; text-align: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; pointer-events: none; text-shadow: 0 1px 4px #020916, 0 0 8px #020916; }
.star-node-label small { display: block; color: var(--star-color); font-size: 9px; font-weight: 400; letter-spacing: .8px; }
.star-node.active .star-node-label { color: #fff; }
.star-coordinate { position: absolute; top: 17px; left: 17px; font-size: 10px; color: #829abf; letter-spacing: 2px; pointer-events: none; }
.star-coordinate b { color: #85b9ea; border: 1px solid #5f8bb655; padding: 2px 4px; margin-left: 5px; border-radius: 3px; font-size: 9px; font-weight: 500; }
.star-hint { position: absolute; bottom: 13px; left: 15px; z-index: 900; font-size: 10px; line-height: 1.7; color: #9db4d1; pointer-events: none; text-shadow: 0 1px 4px #071123; }
.star-legend { display: flex; gap: 7px 14px; flex-wrap: wrap; padding: 11px 14px; color: #a9bddb; font-size: 10px; border-top: 1px solid var(--space-line); }
.star-legend > span { display: flex; gap: 5px; align-items: center; }
.star-legend i { display: block; width: 5px; height: 5px; border-radius: 50%; }
.star-selection { padding: 3px 13px 11px; display: flex; gap: 10px; align-items: center; }
.star-selection label { font-size: 10px; color: #a9bddb; white-space: nowrap; }
.star-selection select { width: 100%; min-width: 0; padding: 5px 7px; border: 1px solid #345174; border-radius: 5px; background: #10233e; color: #c8daf1; font-size: 11px; }
.star-detail { margin: 0 12px 12px; padding: 13px; border: 1px solid #294362; border-radius: 8px; background: #10203a; overflow: auto; max-height: 260px; overflow-wrap: anywhere; font-size: 12px; }
.star-detail-meta { display: flex; flex-wrap: wrap; gap: 10px; font-size: 10px; color: #b8cce6; margin-bottom: 8px; }
.star-detail strong { font-size: 13px; color: #e4eeff; line-height: 1.7; }
.star-detail p { margin: 8px 0; color: #b7c9e1; white-space: pre-wrap; line-height: 1.75; font-size: 11px; }
.star-source { margin-top: 8px; color: #93accd; font-size: 10px; line-height: 1.7; }
.star-relations { margin-top: 10px; display: grid; gap: 5px; }
.star-relations button { border: 0; padding: 6px 8px; background: #1a355155; border-radius: 4px; text-align: left; color: #c2dcf6; font-size: 11px; cursor: pointer; overflow-wrap: anywhere; }
.star-relations button:hover { background: #24496e; }
.star-relations button > span { color: #7da7cc; margin-right: 8px; font-size: 10px; }
.is-paused *, .is-paused ::before, .is-paused ::after { animation-play-state: paused !important; }
.is-fullscreen { position: fixed; inset: 20px; z-index: 95; display: flex; flex-direction: column; box-shadow: 0 0 0 100vmax #020817b3, 0 20px 70px #02081788; }
.is-fullscreen .star-viewport { flex: 1; min-height: 160px; height: auto; }
.is-fullscreen > :not(.star-viewport) { flex-shrink: 0; }
.is-fullscreen .star-node-label { width: 160px; font-size: 13px; }
.is-fullscreen .star-node-label small { font-size: 10px; }
.is-fullscreen .star-tools button { font-size: 12px; padding: 5px 9px; }
.is-fullscreen .star-counter, .is-fullscreen .star-legend, .is-fullscreen .star-selection label { font-size: 12px; }
.is-fullscreen .star-selection select { font-size: 13px; }
.is-fullscreen .star-detail { max-height: 210px; }
.is-fullscreen .star-detail strong { font-size: 15px; }
.is-fullscreen .star-detail p { font-size: 13px; }
.is-fullscreen .star-source, .is-fullscreen .star-detail-meta, .is-fullscreen .star-relations button { font-size: 12px; }
@keyframes twinkle { from { opacity: .15; } to { opacity: .8; } }
@keyframes nebula-drift { from { transform: translate(-2%, -1%) rotate(-7deg); } to { transform: translate(3%, 2%) rotate(6deg); } }
@keyframes star-pulse { from { transform: scale(.9); opacity: .8; } to { transform: scale(1.7); opacity: 0; } }
@media (max-width: 600px) { .is-fullscreen { inset: 8px; } .star-viewport { height: 390px; } .star-tools { margin-left: 0; } }
@media (prefers-reduced-motion: reduce) { .star-nebula, .star-ambient, .star-node-halo { animation: none !important; } }
</style>
