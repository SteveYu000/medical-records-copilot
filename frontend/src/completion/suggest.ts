import { DELIMITERS, GRAMMAR } from './catalog'
import type { SectionId } from './types'

export interface SuggestionResult { items: string[]; start: number; end: number }

/** 光标所在的当前词（自上一个分隔符到光标）。 */
export function currentToken(text: string, cursor: number) {
  const end = Math.max(0, Math.min(cursor, text.length))
  let start = end
  while (start > 0 && !DELIMITERS.test(text[start - 1]!)) start--
  return { token: text.slice(start, end), start, end }
}

/** 依据光标前的最近触发关键词定位上下文槽位（对应文章中的「找到光标所在节点及其上下文」）。 */
function nearestSlot(section: SectionId, text: string, cursor: number) {
  const before = text.slice(0, cursor)
  let hit: { index: number; slot: (typeof GRAMMAR)[SectionId]['slots'][number] } | null = null
  for (const slot of GRAMMAR[section].slots) {
    const index = before.lastIndexOf(slot.keyword)
    if (index >= 0 && (!hit || index > hit.index)) hit = { index, slot }
  }
  return hit?.slot ?? null
}

/**
 * 给出补全建议（对应文章中的 suggest）。
 * - 按章节 + 触发关键词确定上下文；未命中关键词则用章节通用候选。
 * - 前缀过滤；**token 为空（语法不完整，如刚输入「瞳孔：」或「1 + 」）时返回该上下文全部候选**。
 * - 数值槽位不提示（由医生填写数字）。
 */
export function suggest(section: SectionId, text: string, cursor: number): SuggestionResult {
  const { token, start } = currentToken(text, cursor)
  const end = Math.max(0, Math.min(cursor, text.length))
  const slot = nearestSlot(section, text, cursor)
  if (slot?.type === 'number') return { items: [], start, end }
  const pool = slot ? slot.values : GRAMMAR[section].general
  const items = Array.from(new Set(pool.filter(item => item.startsWith(token)))).slice(0, 8)
  return { items, start, end }
}
