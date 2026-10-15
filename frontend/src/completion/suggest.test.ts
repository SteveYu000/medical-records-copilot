import { describe, expect, it } from 'vitest'
import { suggest } from './suggest'

describe('上下文驱动的补全（对应文章：定位光标上下文 → 结合静态定义给出建议）', () => {
  it('在槽位内做前缀匹配（文章示例 te → testFun1/testFun2）', () => {
    const text = '主诉：头'
    expect(suggest('subjective', text, text.length).items).toContain('头痛')
  })

  it('语法不完整（token 为空）时返回该上下文全部候选（文章示例「1 + 」→ 全部变量/数值函数）', () => {
    const text = '瞳孔：'
    const result = suggest('objective', text, text.length)
    expect(result.items).toContain('瞳孔等大等圆，对光反射灵敏')
    expect(result.items.length).toBeGreaterThan(1)
    expect(result.start).toBe(text.length)
  })

  it('接受时只替换当前词，而不是整段', () => {
    const text = '查体：肌力：四'
    const result = suggest('objective', text, text.length)
    expect(result.start).toBe(text.length - 1)
    expect(result.items).toContain('四肢肌力5级')
  })

  it('数值槽位不提示（由医生填写数字）', () => {
    expect(suggest('objective', 'GCS：', 4).items).toEqual([])
  })

  it('未命中触发关键词时回退到章节通用候选', () => {
    expect(suggest('subjective', '头', 1).items).toContain('头痛')
  })

  it('不同章节使用各自的上下文词表', () => {
    expect(suggest('assessment', '诊断：脑出', 5).items).toContain('脑出血')
  })
})
