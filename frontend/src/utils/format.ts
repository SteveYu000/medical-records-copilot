// SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
// SPDX-License-Identifier: AGPL-3.0-only

export function formatDate(timestamp: number) {
  return new Date(timestamp * 1000).toLocaleString('zh-CN')
}

export function calculateAge(birth: string) {
  const born = new Date(birth)
  if (!Number.isFinite(born.getTime())) return '年龄未提供'
  const now = new Date()
  let years = now.getFullYear() - born.getFullYear()
  if (now.getMonth() < born.getMonth() || (now.getMonth() === born.getMonth() && now.getDate() < born.getDate())) years--
  return Math.max(0, years) + ' 岁'
}
