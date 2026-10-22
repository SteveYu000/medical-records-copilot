<!--
SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
SPDX-License-Identifier: AGPL-3.0-only
-->

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { EvidenceGraphEdge, EvidenceGraphNode, RecallChain } from '../api'

const props = defineProps<{ chain: RecallChain }>()

const NODE_W = 190
const NODE_H = 58
const COL_GAP = 86
const ROW_GAP = 18
const PAD = 24

interface Position { x: number; y: number }
interface EdgePath extends EvidenceGraphEdge { d: string; labelX: number; labelY: number }

const typeLabels: Record<string, string> = {
  conclusion: '结论', term: '病名', query: '查询', evidence: '命中', guideline: '指南父块',
}

const depthById = computed(() => {
  const incoming = new Map<string, number>()
  const children = new Map<string, string[]>()
  for (const edge of props.chain.edges) {
    incoming.set(edge.to, (incoming.get(edge.to) ?? 0) + 1)
    const list = children.get(edge.from) ?? []
    list.push(edge.to)
    children.set(edge.from, list)
  }
  const depth = new Map<string, number>()
  const queue: string[] = []
  for (const node of props.chain.nodes) {
    if (!incoming.has(node.id)) {
      depth.set(node.id, 0)
      queue.push(node.id)
    }
  }
  if (!queue.length && props.chain.nodes.length) {
    depth.set(props.chain.nodes[0].id, 0)
    queue.push(props.chain.nodes[0].id)
  }
  for (let index = 0; index < queue.length; index++) {
    const id = queue[index]
    const next = (depth.get(id) ?? 0) + 1
    for (const child of children.get(id) ?? []) {
      if ((depth.get(child) ?? -1) < next) {
        depth.set(child, next)
        queue.push(child)
      }
    }
  }
  for (const node of props.chain.nodes) if (!depth.has(node.id)) depth.set(node.id, 0)
  return depth
})

const layout = computed(() => {
  const columns = new Map<number, string[]>()
  for (const node of props.chain.nodes) {
    const depth = depthById.value.get(node.id) ?? 0
    const list = columns.get(depth) ?? []
    list.push(node.id)
    columns.set(depth, list)
  }
  const positions = new Map<string, Position>()
  let maxColumn = 0
  let maxRows = 0
  for (const [depth, ids] of columns) {
    maxColumn = Math.max(maxColumn, depth)
    maxRows = Math.max(maxRows, ids.length)
    ids.forEach((id, row) => {
      positions.set(id, { x: PAD + depth * (NODE_W + COL_GAP), y: PAD + row * (NODE_H + ROW_GAP) })
    })
  }
  return {
    positions,
    width: PAD * 2 + (maxColumn + 1) * NODE_W + maxColumn * COL_GAP,
    height: PAD * 2 + maxRows * NODE_H + Math.max(0, maxRows - 1) * ROW_GAP,
  }
})

const paths = computed<EdgePath[]>(() => {
  const result: EdgePath[] = []
  for (const edge of props.chain.edges) {
    const from = layout.value.positions.get(edge.from)
    const to = layout.value.positions.get(edge.to)
    if (!from || !to) continue
    const x1 = from.x + NODE_W
    const y1 = from.y + NODE_H / 2
    const x2 = to.x
    const y2 = to.y + NODE_H / 2
    const middle = (x1 + x2) / 2
    result.push({
      ...edge,
      d: `M ${x1} ${y1} C ${middle} ${y1}, ${middle} ${y2}, ${x2} ${y2}`,
      labelX: middle,
      labelY: (y1 + y2) / 2 - 4,
    })
  }
  return result
})

const showEdgeLabels = computed(() => props.chain.edges.length <= 60)
const selected = ref<EvidenceGraphNode | null>(null)
const selectedNode = computed(() => selected.value ?? props.chain.nodes[0] ?? null)

function position(id: string): Position {
  return layout.value.positions.get(id) ?? { x: 0, y: 0 }
}
function shortLabel(value: string): string {
  const text = value || ''
  return text.length > 14 ? text.slice(0, 13) + '…' : text
}
function nodeMeta(node: EvidenceGraphNode): string {
  const parts = [typeLabels[node.type] ?? node.type]
  if (typeof node.similarity === 'number') parts.push(Math.round(node.similarity * 100) + '%')
  if (node.severity === 'yellow') parts.push('失败')
  return parts.join(' · ')
}
</script>

<template>
  <div class="recall-chain">
    <p class="recall-summary">{{ chain.summary }}</p>
    <div class="recall-canvas">
      <svg :width="layout.width" :height="layout.height" :viewBox="`0 0 ${layout.width} ${layout.height}`"
           role="img" aria-label="召回链路图">
        <g class="recall-edges">
          <path v-for="(edge, index) in paths" :key="'path-' + index" :d="edge.d" class="recall-edge" />
          <text v-for="(edge, index) in (showEdgeLabels ? paths : [])" :key="'label-' + index"
                :x="edge.labelX" :y="edge.labelY" class="recall-edge-label" text-anchor="middle">
            {{ edge.label }}
          </text>
        </g>
        <g v-for="node in chain.nodes" :key="node.id" class="recall-node-group"
           :transform="`translate(${position(node.id).x},${position(node.id).y})`"
           @mouseenter="selected = node" @click="selected = node">
          <rect :width="NODE_W" :height="NODE_H" rx="8" :class="['recall-node', 'node-' + node.type]" />
          <rect width="4" :height="NODE_H" rx="2" :class="['recall-node-bar', 'bar-' + node.type]" />
          <text x="12" y="23" class="recall-node-label">{{ shortLabel(node.label) }}</text>
          <text x="12" y="43" class="recall-node-meta">{{ nodeMeta(node) }}</text>
        </g>
      </svg>
    </div>
    <div class="recall-legend">
      <span v-for="(label, type) in typeLabels" :key="type" class="recall-legend-item">
        <span :class="['recall-legend-dot', 'bar-' + type]"></span>{{ label }}
      </span>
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
.recall-chain { display: flex; flex-direction: column; gap: 8px; }
.recall-summary { margin: 0; color: #4b5563; font-size: 12px; line-height: 1.6; }
.recall-canvas { max-height: 560px; overflow: auto; border: 1px solid #e3e7ed; border-radius: 8px;
  background: #fbfcfe; }
.recall-canvas svg { display: block; min-width: 100%; }
.recall-edge { fill: none; stroke: #b6c0cc; stroke-width: 1.2; }
.recall-edge-label { fill: #8a94a0; font-size: 9px; }
.recall-node-group { cursor: pointer; }
.recall-node { fill: #fff; stroke-width: 1.2; }
.recall-node-label { fill: #1f2d3d; font-size: 12px; font-weight: 600; }
.recall-node-meta { fill: #6b7480; font-size: 10px; }
.recall-node-bar { fill: #95a5a6; }
.node-conclusion { stroke: #1f2d3d; }
.node-term { stroke: #1e8449; }
.node-query { stroke: #4a5568; }
.node-evidence { stroke: #2e6da4; }
.node-guideline { stroke: #8a6d3b; }
.bar-conclusion { fill: #1f2d3d; }
.bar-term { fill: #1e8449; }
.bar-query { fill: #4a5568; }
.bar-evidence { fill: #2e6da4; }
.bar-guideline { fill: #8a6d3b; }
.recall-legend { display: flex; flex-wrap: wrap; gap: 10px; font-size: 11px; color: #6b7480; }
.recall-legend-item { display: inline-flex; align-items: center; gap: 4px; }
.recall-legend-dot { width: 8px; height: 8px; border-radius: 2px; display: inline-block; }
.recall-selected { margin: 0; padding: 7px 9px; background: #f7f8fa; border-radius: 6px;
  font-size: 12px; line-height: 1.6; }
</style>
