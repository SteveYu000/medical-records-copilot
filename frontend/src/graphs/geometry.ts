// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

export interface Point3 { x: number; y: number; z: number }
export interface Bounds { x: number; y: number; width: number; height: number }

export function fitBounds(bounds: Bounds, width: number, height: number, padding = 28, maxScale = 1.7) {
  if (width <= 0 || height <= 0 || bounds.width <= 0 || bounds.height <= 0) return null
  const scale = Math.max(0.01, Math.min(
    Math.max(1, width - padding * 2) / bounds.width,
    Math.max(1, height - padding * 2) / bounds.height, maxScale,
  ))
  return { scale, x: width / 2 - (bounds.x + bounds.width / 2) * scale,
    y: height / 2 - (bounds.y + bounds.height / 2) * scale }
}

/** Deterministic depth shells, including disconnected components and cyclic graphs. */
export function starPositions(nodes: { id: string; type: string }[], edges: { from: string; to: string }[]) {
  const ids = new Set(nodes.map(node => node.id))
  const incoming = new Set(edges.filter(edge => ids.has(edge.from)).map(edge => edge.to))
  const outgoing = new Map<string, string[]>()
  for (const edge of edges) {
    if (!ids.has(edge.from) || !ids.has(edge.to)) continue
    outgoing.set(edge.from, [...(outgoing.get(edge.from) ?? []), edge.to])
  }
  const primary = nodes.find(node => node.type === 'conclusion') ?? nodes.find(node => !incoming.has(node.id)) ?? nodes[0]
  const depths = new Map<string, number>()
  if (primary) depths.set(primary.id, 0)
  const queue = primary ? [primary.id] : []
  for (let index = 0; index < queue.length; index++) {
    const id = queue[index]!
    for (const child of outgoing.get(id) ?? []) {
      if (depths.has(child)) continue
      depths.set(child, Math.min(4, (depths.get(id) ?? 0) + 1))
      queue.push(child)
    }
  }
  const shells = new Map<number, string[]>()
  for (const node of nodes) {
    const depth = depths.get(node.id) ?? 2
    shells.set(depth, [...(shells.get(depth) ?? []), node.id])
  }
  const result = new Map<string, Point3>()
  for (const [depth, members] of shells) {
    members.forEach((id, index) => {
      if (depth === 0) { result.set(id, { x: 0, y: 0, z: 0 }); return }
      const angle = index * Math.PI * (3 - Math.sqrt(5)) + depth * 0.85
      const latitude = (index + 0.5) / members.length * 1.9 - 0.95
      const radius = 132 + depth * 52
      result.set(id, { x: Math.cos(angle) * radius * Math.cos(latitude),
        y: Math.sin(latitude) * radius * 1.15, z: Math.sin(angle) * radius * Math.cos(latitude) })
    })
  }
  return result
}

export function projectPoint(point: Point3, yaw: number, pitch: number) {
  const x = point.x * Math.cos(yaw) + point.z * Math.sin(yaw)
  const depth = -point.x * Math.sin(yaw) + point.z * Math.cos(yaw)
  const y = point.y * Math.cos(pitch) - depth * Math.sin(pitch)
  const z = point.y * Math.sin(pitch) + depth * Math.cos(pitch)
  const perspective = 1050 / Math.max(250, 1050 + z)
  return { x: x * perspective, y: y * perspective, z, perspective }
}
