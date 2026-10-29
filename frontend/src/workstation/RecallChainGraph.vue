<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import type { EvidenceGraphEdge, EvidenceGraphNode, RecallChain } from '../api'
import { fitBounds } from '../graphs/geometry'

const props = defineProps<{ chain: RecallChain; fill?: boolean }>()

const MIN_SCALE = 0.01
const MAX_SCALE = 2.6
const maximized = ref(false)
const viewportWidth = ref(window.innerWidth)

// The graph scales as a whole, so the type has to be sized from the screen rather
// than from the fixed SVG units. The panel keeps its compact baseline; the full
// page (and the fullscreen overlay) grows with the available width.
const metrics = computed(() => {
  const page = props.fill || maximized.value
  const factor = page
    ? Math.min(1.4, Math.max(0.9, viewportWidth.value / 1400))
    : 1
  return {
    factor,
    nodeW: (page ? 188 : 176) * factor,
    nodeH: (page ? 64 : 54) * factor,
    colGap: (page ? 46 : 64) * factor,
    rowGap: (page ? 14 : 16) * factor,
    rootGap: (page ? 24 : 30) * factor,
    pad: (page ? 20 : 28) * factor,
    labelFont: (page ? 16 : 11.5) * factor,
    metaFont: (page ? 12 : 9.5) * factor,
    edgeFont: (page ? 10 : 9) * factor,
    uiFont: (page ? 12 : 11) * factor,
    toggleFont: (page ? 12 : 11) * factor,
    barW: 4 * factor,
    radius: 9 * factor,
    barRadius: 2 * factor,
    labelX: 12 * factor,
    labelY: (page ? 25 : 22) * factor,
    metaY: (page ? 47 : 39) * factor,
    toggleOffset: 15 * factor,
    toggleRadius: 9 * factor,
    toggleTextY: 3.5 * factor,
    legendDot: 8 * factor,
  }
})
const graphStyle = computed((): Record<string, string> => {
  const m = metrics.value
  return {
    '--recall-label-size': m.labelFont + 'px',
    '--recall-meta-size': m.metaFont + 'px',
    '--recall-edge-size': m.edgeFont + 'px',
    '--recall-ui-size': m.uiFont + 'px',
    '--recall-toggle-size': m.toggleFont + 'px',
    '--recall-dot-size': m.legendDot + 'px',
  }
})

const typeLabels: Record<string, string> = {
  conclusion: '结论', term: '病名', query: '查询', evidence: '命中', guideline: '指南父块',
  finding: '提示', rule: '规则', history: '既往', imaging: '影像',
}
const relationLabels: Record<string, string> = {
  derived_from: '规则推导', supported_by: '原文支持', retrieved_from: '检索命中',
  references: '引用', contradicts: '既往对照', applies_to: '适用于', contains: '包含',
}

const collapsed = ref<Set<string>>(new Set())
const selected = ref<EvidenceGraphNode | null>(null)
const scale = ref(1)
const panX = ref(0)
const panY = ref(0)
const viewport = ref<HTMLElement | null>(null)
const dragging = ref(false)
let drag: { pointerId: number; startX: number; startY: number; panX: number; panY: number } | null = null
let userAdjusted = false
let resizeObserver: ResizeObserver | undefined
let fitFrame = 0
let lastWidth = 0
let lastHeight = 0

const nodeById = computed(() => new Map(props.chain.nodes.map(node => [node.id, node])))
const outgoing = computed(() => {
  const result = new Map<string, EvidenceGraphEdge[]>()
  for (const edge of props.chain.edges) {
    const list = result.get(edge.from) ?? []
    list.push(edge)
    result.set(edge.from, list)
  }
  return result
})

const treeRoots = computed(() => {
  const incoming = new Set(props.chain.edges.map(edge => edge.to))
  const primary = props.chain.nodes.filter(node => !incoming.has(node.id))
  if (primary.length) return primary
  const fallback = props.chain.nodes.filter(node => node.type === 'conclusion' || node.type === 'term')
  return fallback.length ? fallback : props.chain.nodes.slice(0, 1)
})

const treeInfo = computed(() => {
  const parent = new Map<string, string>()
  const depth = new Map<string, number>()
  const visited = new Set<string>()
  const queue: string[] = []
  for (const root of treeRoots.value) {
    visited.add(root.id)
    depth.set(root.id, 0)
    queue.push(root.id)
  }
  for (let index = 0; index < queue.length; index++) {
    const id = queue[index]!
    const currentDepth = depth.get(id) ?? 0
    for (const edge of outgoing.value.get(id) ?? []) {
      if (edge.to === id || visited.has(edge.to) || !nodeById.value.has(edge.to)) continue
      visited.add(edge.to)
      parent.set(edge.to, id)
      depth.set(edge.to, currentDepth + 1)
      queue.push(edge.to)
    }
  }
  return { parent, depth }
})

const treeChildren = computed(() => {
  const result = new Map<string, string[]>()
  for (const node of props.chain.nodes) {
    const parentId = treeInfo.value.parent.get(node.id)
    if (!parentId) continue
    const list = result.get(parentId) ?? []
    list.push(node.id)
    result.set(parentId, list)
  }
  return result
})

const subtreeCount = computed(() => {
  const counts = new Map<string, number>()
  const visit = (id: string): number => {
    const cached = counts.get(id)
    if (cached !== undefined) return cached
    let total = 0
    for (const child of treeChildren.value.get(id) ?? []) total += 1 + visit(child)
    counts.set(id, total)
    return total
  }
  for (const node of props.chain.nodes) visit(node.id)
  return counts
})

const visible = computed(() => {
  const result = new Set<string>()
  const stack = treeRoots.value.map(node => node.id)
  while (stack.length) {
    const id = stack.pop()!
    if (result.has(id) || !nodeById.value.has(id)) continue
    result.add(id)
    if (collapsed.value.has(id)) continue
    for (const child of treeChildren.value.get(id) ?? []) stack.push(child)
  }
  return result
})

const visibleNodes = computed(() => props.chain.nodes.filter(node => visible.value.has(node.id)))

function hasChildren(id: string) {
  return (treeChildren.value.get(id)?.length ?? 0) > 0
}

const layout = computed(() => {
  const m = metrics.value
  const memo = new Map<string, number>()
  const measure = (id: string): number => {
    const cached = memo.get(id)
    if (cached !== undefined) return cached
    const children = collapsed.value.has(id)
      ? []
      : (treeChildren.value.get(id) ?? []).filter(child => visible.value.has(child))
    const total = children.length
      ? children.reduce((sum, child) => sum + measure(child), 0) + m.rowGap * (children.length - 1)
      : m.nodeH
    const height = Math.max(m.nodeH, total)
    memo.set(id, height)
    return height
  }

  const positions = new Map<string, { x: number; y: number }>()
  let maxDepth = 0
  let cursorY = m.pad
  const place = (id: string, depth: number, top: number) => {
    maxDepth = Math.max(maxDepth, depth)
    const height = measure(id)
    positions.set(id, {
      x: m.pad + depth * (m.nodeW + m.colGap),
      y: top + height / 2 - m.nodeH / 2,
    })
    if (collapsed.value.has(id)) return
    let childTop = top
    for (const child of (treeChildren.value.get(id) ?? []).filter(item => visible.value.has(item))) {
      const childHeight = measure(child)
      place(child, depth + 1, childTop)
      childTop += childHeight + m.rowGap
    }
  }

  for (const root of treeRoots.value.filter(node => visible.value.has(node.id))) {
    const height = measure(root.id)
    place(root.id, 0, cursorY)
    cursorY += height + m.rootGap
  }

  return {
    positions,
    width: m.pad * 2 + (maxDepth + 1) * m.nodeW + maxDepth * m.colGap,
    height: Math.max(m.pad * 2 + m.nodeH, cursorY - m.rootGap + m.pad),
  }
})

interface EdgePath {
  edge: EvidenceGraphEdge
  cross: boolean
  d: string
  labelX: number
  labelY: number
}

const edges = computed<EdgePath[]>(() => {
  const m = metrics.value
  const result: EdgePath[] = []
  for (const edge of props.chain.edges) {
    if (!visible.value.has(edge.from) || !visible.value.has(edge.to)) continue
    const from = layout.value.positions.get(edge.from)
    const to = layout.value.positions.get(edge.to)
    if (!from || !to) continue
    const x1 = from.x + m.nodeW
    const y1 = from.y + m.nodeH / 2
    const x2 = to.x
    const y2 = to.y + m.nodeH / 2
    const middle = (x1 + x2) / 2
    result.push({
      edge,
      cross: treeInfo.value.parent.get(edge.to) !== edge.from,
      d: `M ${x1} ${y1} C ${middle} ${y1}, ${middle} ${y2}, ${x2} ${y2}`,
      labelX: middle,
      labelY: (y1 + y2) / 2 - 4 * m.factor,
    })
  }
  return result
})

const showLabels = computed(() => edges.value.length <= 60 && scale.value >= 0.55)
const hasCrossLinks = computed(() => edges.value.some(item => item.cross))
const selectedNode = computed(() => {
  if (selected.value && visible.value.has(selected.value.id)) return selected.value
  return visibleNodes.value[0] ?? null
})

function position(id: string) {
  return layout.value.positions.get(id) ?? { x: 0, y: 0 }
}
function shortLabel(value: string) {
  const text = value || ''
  const m = metrics.value
  const max = Math.max(8, Math.floor((m.nodeW - 30) / (m.labelFont * 0.92)))
  return text.length > max ? text.slice(0, max - 1) + '…' : text
}
function shortMeta(value: string) {
  const m = metrics.value
  const max = Math.max(10, Math.floor((m.nodeW - 24) / (m.metaFont * 0.8)))
  return value.length > max ? value.slice(0, max - 1) + '…' : value
}
function relationLabel(value: string) {
  return relationLabels[value] ?? value
}
function nodeMeta(node: EvidenceGraphNode) {
  const parts = [typeLabels[node.type] ?? node.type]
  if (typeof node.similarity === 'number' && node.similarity > 0) {
    parts.push(Math.round(node.similarity * 100) + '%')
  }
  if (node.severity === 'yellow') parts.push('失败')
  if (collapsed.value.has(node.id)) {
    const count = subtreeCount.value.get(node.id) ?? 0
    if (count) parts.push(`已收起 ${count}`)
  }
  return parts.join(' · ')
}
function clampScale(value: number) {
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, value))
}
function setScale(next: number, centerX?: number, centerY?: number) {
  const target = clampScale(next)
  const old = scale.value
  if (Math.abs(target - old) < 0.0001) return
  if (typeof centerX === 'number' && typeof centerY === 'number') {
    panX.value = centerX - (centerX - panX.value) * (target / old)
    panY.value = centerY - (centerY - panY.value) * (target / old)
  }
  scale.value = target
}
function zoomIn() {
  userAdjusted = true
  const element = viewport.value
  setScale(scale.value * 1.18, element ? element.clientWidth / 2 : undefined, element ? element.clientHeight / 2 : undefined)
}
function zoomOut() {
  userAdjusted = true
  const element = viewport.value
  setScale(scale.value / 1.18, element ? element.clientWidth / 2 : undefined, element ? element.clientHeight / 2 : undefined)
}
function fit() {
  userAdjusted = false
  const element = viewport.value
  if (!element) return
  const width = element.clientWidth
  const height = element.clientHeight
  if (!width || !height) return
  const m = metrics.value
  const positions = visibleNodes.value
    .map(node => layout.value.positions.get(node.id))
    .filter((position): position is { x: number; y: number } => Boolean(position))
  if (!positions.length) return
  const minX = Math.min(...positions.map(position => position.x))
  const maxX = Math.max(...positions.map(position => position.x)) + m.nodeW
  const minY = Math.min(...positions.map(position => position.y))
  const maxY = Math.max(...positions.map(position => position.y)) + m.nodeH
  const contentWidth = Math.max(1, maxX - minX)
  const contentHeight = Math.max(1, maxY - minY)
  const view = fitBounds({ x: minX, y: minY, width: contentWidth, height: contentHeight }, width, height)
  if (!view) return
  scale.value = view.scale
  panX.value = view.x
  panY.value = view.y
}
function resetView() {
  fit()
}
function scheduleFit() {
  void nextTick(() => {
    cancelAnimationFrame(fitFrame)
    fitFrame = requestAnimationFrame(() => { if (!userAdjusted) fit() })
  })
}
function onWheel(event: WheelEvent) {
  userAdjusted = true
  const element = viewport.value
  if (!element) return
  const rect = element.getBoundingClientRect()
  const factor = event.deltaY < 0 ? 1.12 : 0.89
  setScale(scale.value * factor, event.clientX - rect.left, event.clientY - rect.top)
}
function onPointerDown(event: PointerEvent) {
  if (event.button !== 0 || (event.target as Element).closest('.recall-toolbar')) return
  const element = event.currentTarget as HTMLElement
  drag = {
    pointerId: event.pointerId,
    startX: event.clientX,
    startY: event.clientY,
    panX: panX.value,
    panY: panY.value,
  }
  dragging.value = true
  element.setPointerCapture(event.pointerId)
  event.preventDefault()
}
function onPointerMove(event: PointerEvent) {
  if (!drag || drag.pointerId !== event.pointerId) return
  if (Math.hypot(event.clientX - drag.startX, event.clientY - drag.startY) < 3) return
  userAdjusted = true
  panX.value = drag.panX + (event.clientX - drag.startX)
  panY.value = drag.panY + (event.clientY - drag.startY)
}
function onPointerUp(event: PointerEvent) {
  if (!drag || drag.pointerId !== event.pointerId) return
  const element = event.currentTarget as HTMLElement
  if (element.hasPointerCapture(event.pointerId)) element.releasePointerCapture(event.pointerId)
  drag = null
  dragging.value = false
}
function toggleCollapse(id: string) {
  const next = new Set(collapsed.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  collapsed.value = next
}
function onNodeClick(node: EvidenceGraphNode) {
  selected.value = node
  if (hasChildren(node.id)) toggleCollapse(node.id)
}
function expandAll() {
  collapsed.value = new Set()
}
function collapseAll() {
  collapsed.value = new Set(props.chain.nodes.filter(node => hasChildren(node.id)).map(node => node.id))
  if (selected.value && !visible.value.has(selected.value.id)) selected.value = null
}
function toggleMaximize() {
  maximized.value = !maximized.value
}
function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && maximized.value) maximized.value = false
}
function onViewportResize() {
  viewportWidth.value = window.innerWidth
  scheduleFit()
}

onMounted(() => {
  resizeObserver = new ResizeObserver(entries => {
    const rect = entries[0]?.contentRect
    if (!rect || !rect.width || !rect.height) return
    if (userAdjusted && lastWidth && lastHeight) {
      panX.value += (rect.width - lastWidth) / 2
      panY.value += (rect.height - lastHeight) / 2
    } else scheduleFit()
    lastWidth = rect.width
    lastHeight = rect.height
  })
  if (viewport.value) resizeObserver.observe(viewport.value)
  scheduleFit()
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('resize', onViewportResize)
})
onUnmounted(() => {
  resizeObserver?.disconnect()
  cancelAnimationFrame(fitFrame)
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('resize', onViewportResize)
})
watch(() => props.chain, () => {
  collapsed.value = new Set()
  selected.value = null
  userAdjusted = false
  scheduleFit()
})
watch(layout, () => { if (!userAdjusted) scheduleFit() })
watch(maximized, () => {
  userAdjusted = false
  scheduleFit()
})

defineExpose({ fit, resetView, expandAll, collapseAll, zoomIn, zoomOut })
</script>

<template>
  <div class="recall-chain" :class="{ maximized, fill: props.fill }" :style="graphStyle">
    <p v-if="chain.summary" class="recall-summary">{{ chain.summary }}</p>
    <div class="recall-toolbar">
      <span class="recall-hint">滚轮缩放 · 拖拽平移 · 点击节点展开/收起</span>
      <div class="recall-controls">
        <button type="button" aria-label="缩小图谱" title="缩小" @click="zoomOut">−</button>
        <span class="recall-scale">{{ Math.round(scale * 100) }}%</span>
        <button type="button" aria-label="放大图谱" title="放大" @click="zoomIn">＋</button>
        <button type="button" title="适应画布" @click="fit">适应</button>
        <button type="button" :title="maximized ? '退出全屏' : '全屏查看知识图谱'" @click="toggleMaximize">
          {{ maximized ? '退出全屏' : '全屏' }}
        </button>
      </div>
    </div>

    <div ref="viewport" class="recall-viewport" :class="{ dragging }"
      @wheel.prevent="onWheel" @pointerdown="onPointerDown" @pointermove="onPointerMove"
      @pointerup="onPointerUp" @pointercancel="onPointerUp">
      <div class="recall-stage" :style="{
        width: layout.width + 'px',
        height: layout.height + 'px',
        transform: `translate(${panX}px, ${panY}px) scale(${scale})`,
      }">
        <svg :width="layout.width" :height="layout.height" :viewBox="`0 0 ${layout.width} ${layout.height}`"
          role="img" aria-label="召回链路知识图谱">
          <g class="recall-edges">
            <path v-for="(item, index) in edges" :key="'edge-' + index" :d="item.d"
              :class="['recall-edge', { cross: item.cross }]" />
            <text v-for="(item, index) in (showLabels ? edges : [])" :key="'label-' + index"
              :x="item.labelX" :y="item.labelY" class="recall-edge-label" text-anchor="middle">
              {{ item.edge.label || relationLabel(item.edge.relation) }}
            </text>
          </g>
          <g v-for="node in visibleNodes" :key="node.id" class="recall-node-group"
            :class="['node-' + node.type, { selected: selectedNode?.id === node.id, collapsed: collapsed.has(node.id) }]"
            :transform="`translate(${position(node.id).x},${position(node.id).y})`"
            @pointerdown.stop @click.stop="onNodeClick(node)">
            <title>{{ node.label }}</title>
            <rect :width="metrics.nodeW" :height="metrics.nodeH" :rx="metrics.radius" class="recall-node" />
            <rect :width="metrics.barW" :height="metrics.nodeH" :rx="metrics.barRadius" class="recall-node-bar" />
            <text :x="metrics.labelX" :y="metrics.labelY" class="recall-node-label">{{ shortLabel(node.label) }}</text>
            <text :x="metrics.labelX" :y="metrics.metaY" class="recall-node-meta">{{ shortMeta(nodeMeta(node)) }}</text>
            <g v-if="hasChildren(node.id)" class="recall-toggle"
              :transform="`translate(${metrics.nodeW - metrics.toggleOffset},${metrics.nodeH / 2})`"
              @pointerdown.stop @click.stop="toggleCollapse(node.id)">
              <circle :r="metrics.toggleRadius" />
              <text :y="metrics.toggleTextY" text-anchor="middle">{{ collapsed.has(node.id) ? '+' : '−' }}</text>
            </g>
          </g>
        </svg>
      </div>
      <div v-if="!visibleNodes.length" class="recall-empty">暂无可见节点</div>
    </div>

    <div class="recall-legend">
      <span v-for="(label, type) in typeLabels" :key="type" class="recall-legend-item">
        <span :class="['recall-legend-dot', 'bar-' + type]"></span>{{ label }}
      </span>
      <span v-if="hasCrossLinks" class="recall-legend-item recall-legend-cross">虚线：跨层引用</span>
    </div>

    <p v-if="selectedNode" class="recall-selected">
      <strong>{{ selectedNode.label }}</strong>
      <span v-if="selectedNode.ref" class="muted"> · {{ selectedNode.ref }}</span>
      <span v-if="selectedNode.similarity_label" class="muted"> · {{ selectedNode.similarity_label }}</span>
      <br />
      <span class="muted">{{ selectedNode.detail || '无详情' }}</span>
    </p>
  </div>
</template>

<style scoped>
.recall-chain { display: flex; flex-direction: column; gap: 8px; min-width: 0; }
.recall-chain.fill { flex: 1; min-height: 0; }
.recall-chain.fill .recall-viewport { flex: 1; height: auto; min-height: 180px; }
.recall-chain.fill > :not(.recall-viewport) { flex-shrink: 0; }
.recall-summary { margin: 0; color: #4b5563; font-size: var(--recall-ui-size, 12px); line-height: 1.6; }
.recall-toolbar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.recall-hint { font-size: var(--recall-ui-size, 11px); color: #8792a4; }
.recall-controls { display: flex; align-items: center; gap: 4px; margin-left: auto; }
.recall-controls button {
  border: 1px solid #d8e1ee; background: #fff; color: #526a8c; border-radius: 6px;
  padding: 3px 8px; font-size: var(--recall-ui-size, 11px); cursor: pointer;
}
.recall-controls button:hover { color: var(--blue); border-color: #b9caff; background: #f5f8ff; }
.recall-scale { min-width: 38px; text-align: center; font-size: var(--recall-ui-size, 11px); color: #6b7480; }
.recall-viewport {
  position: relative; height: 520px; overflow: hidden; border: 1px solid #e3e7ed; border-radius: 10px;
  background:
    linear-gradient(#f3f6fb 1px, transparent 1px),
    linear-gradient(90deg, #f3f6fb 1px, transparent 1px),
    #fbfcfe;
  background-size: 22px 22px, 22px 22px, auto;
  cursor: grab; touch-action: none;
}
.recall-viewport.dragging { cursor: grabbing; }
.recall-stage { position: absolute; top: 0; left: 0; transform-origin: 0 0; will-change: transform; }
/* The application's icon defaults set every SVG to 20px. This SVG owns a full stage. */
.recall-stage svg { display: block; width: 100%; height: 100%; stroke: none; overflow: visible; max-width: none; max-height: none; }
.recall-edge { fill: none; stroke: #b6c0cc; stroke-width: 1.4; opacity: .9; }
.recall-edge.cross { stroke: #c7a96b; stroke-dasharray: 4 3; opacity: .85; }
.recall-edge-label {
  fill: #8a94a0; font-size: var(--recall-edge-size, 9px); paint-order: stroke; stroke: #fbfcfe; stroke-width: 2px;
  stroke-linejoin: round;
}
.recall-node-group { cursor: pointer; }
.recall-node { fill: #fff; stroke-width: 1.3; }
.recall-node-group.selected .recall-node {
  stroke-width: 2.4; filter: drop-shadow(0 3px 6px rgba(31, 45, 61, .18));
}
.recall-node-group.collapsed .recall-node { fill: #f8fafc; }
.recall-node-label { fill: #1f2d3d; font-size: var(--recall-label-size, 11.5px); font-weight: 600; }
.recall-node-meta { fill: #6b7480; font-size: var(--recall-meta-size, 9.5px); }
.recall-node-bar { fill: #95a5a6; }
.recall-toggle circle { fill: #fff; stroke: #c2cfe2; stroke-width: 1; }
.recall-toggle text { fill: #526a8c; font-size: var(--recall-toggle-size, 11px); font-weight: 600; }
.recall-toggle:hover circle { fill: #edf2ff; stroke: #8ea8ff; }
.node-conclusion .recall-node { stroke: #1f2d3d; }
.node-term .recall-node { stroke: #1e8449; }
.node-query .recall-node { stroke: #4a5568; }
.node-evidence .recall-node { stroke: #2e6da4; }
.node-guideline .recall-node { stroke: #8a6d3b; }
.node-finding .recall-node, .node-rule .recall-node { stroke: #b03a2e; }
.node-history .recall-node { stroke: #7d3c98; }
.node-imaging .recall-node { stroke: #0f766e; }
.bar-conclusion { fill: #1f2d3d; }
.bar-term { fill: #1e8449; }
.bar-query { fill: #4a5568; }
.bar-evidence { fill: #2e6da4; }
.bar-guideline { fill: #8a6d3b; }
.bar-finding, .bar-rule { fill: #b03a2e; }
.bar-history { fill: #7d3c98; }
.bar-imaging { fill: #0f766e; }
.recall-legend { display: flex; flex-wrap: wrap; gap: 8px 12px; font-size: var(--recall-ui-size, 11px); color: #6b7480; }
.recall-legend-item { display: inline-flex; align-items: center; gap: 4px; }
.recall-legend-dot { width: var(--recall-dot-size, 8px); height: var(--recall-dot-size, 8px); border-radius: 2px; display: inline-block; }
.recall-legend-cross { color: #a07a2c; }
.recall-selected {
  margin: 0; padding: 7px 9px; background: #f7f8fa; border-radius: 6px; font-size: calc(var(--recall-ui-size, 11px) + 1px);
  line-height: 1.6; max-height: 100px; overflow: auto;
}
.recall-empty {
  position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
  color: #8792a4; font-size: var(--recall-ui-size, 12px); pointer-events: none;
}
.recall-chain.maximized {
  position: fixed; inset: 24px; z-index: 90; display: flex; flex-direction: column; gap: 8px;
  padding: 18px; border-radius: 14px; background: #fff;
  box-shadow: 0 0 0 100vmax rgba(15, 23, 42, .34), 0 30px 80px rgba(15, 23, 42, .32);
}
.recall-chain.maximized .recall-toolbar,
.recall-chain.maximized .recall-legend,
.recall-chain.maximized .recall-selected { flex-shrink: 0; }
.recall-chain.maximized .recall-viewport { flex: 1; height: auto; min-height: 0; }
@media (max-width: 600px) {
  .recall-viewport { height: 360px; }
  .recall-chain.maximized { inset: 8px; padding: 10px; }
}
@media (prefers-reduced-motion: reduce) {
  .recall-chain * { transition: none !important; }
}
</style>
