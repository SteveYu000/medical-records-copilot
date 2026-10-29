// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

import { describe, expect, it } from 'vitest'
import { fitBounds, projectPoint, starPositions } from './geometry'

describe('graph camera', () => {
  it('fits large, offset content inside the viewport and centers its actual bounds', () => {
    const bounds = { x: -250, y: 140, width: 8400, height: 3400 }
    const view = fitBounds(bounds, 1200, 760)!
    expect(bounds.x * view.scale + view.x).toBeGreaterThanOrEqual(27.99)
    expect((bounds.x + bounds.width) * view.scale + view.x).toBeLessThanOrEqual(1172.01)
    expect(bounds.y * view.scale + view.y).toBeGreaterThanOrEqual(27.99)
    expect((bounds.y + bounds.height) * view.scale + view.y).toBeLessThanOrEqual(732.01)
    expect((bounds.x + bounds.width / 2) * view.scale + view.x).toBeCloseTo(600)
    expect((bounds.y + bounds.height / 2) * view.scale + view.y).toBeCloseTo(380)
  })
  it('waits for a hidden viewport to become measurable and limits enlargement of small graphs', () => {
    expect(fitBounds({ x: 0, y: 0, width: 100, height: 50 }, 0, 0)).toBeNull()
    expect(fitBounds({ x: 0, y: 0, width: 100, height: 50 }, 1400, 900)!.scale).toBeLessThanOrEqual(1.7)
  })
  it('gives every original node a stable 3D position, including isolated and cyclic components', () => {
    const nodes = ['root', 'fact', 'loop-a', 'loop-b', 'isolated'].map(id => ({ id, type: id === 'root' ? 'conclusion' : 'evidence' }))
    const edges = [{ from: 'root', to: 'fact' }, { from: 'loop-a', to: 'loop-b' }, { from: 'loop-b', to: 'loop-a' },
      { from: 'root', to: 'missing' }]
    const points = starPositions(nodes, edges)
    expect([...points.keys()].sort()).toEqual(nodes.map(node => node.id).sort())
    expect(points).toEqual(starPositions(nodes, edges))
    expect(new Set([...points.values()].map(point => JSON.stringify(point))).size).toBe(nodes.length)
    for (const point of points.values()) expect([point.x, point.y, point.z].every(Number.isFinite)).toBe(true)
    expect([...points.values()].some(point => Math.abs(point.z) > 20)).toBe(true)
  })
  it('rotates all three dimensions and gives nearby stars greater perspective', () => {
    const point = { x: 100, y: 20, z: 120 }
    expect(projectPoint(point, 0.8, 0.4)).not.toEqual(projectPoint(point, 0, 0))
    expect(projectPoint({ x: 100, y: 0, z: -200 }, 0, 0).x).toBeGreaterThan(
      projectPoint({ x: 100, y: 0, z: 200 }, 0, 0).x,
    )
    expect(projectPoint({ x: 0, y: 0, z: 0 }, 2, 1)).toMatchObject({ x: 0, y: 0 })
  })
})
