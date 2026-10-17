import type { SectionId } from './types'

/**
 * 静态临床词表（对应文章中的「可访问变量 / 函数 / 参数类型」）。
 * 每个章节有一组「槽位(slot)」：由触发关键词定位，值带类型（枚举 / 数值 / 自由文本）。
 * 未命中任何关键词时使用 general（章节通用候选）。
 */
export type SlotType = 'enum' | 'number' | 'text'

export interface Slot {
  /** 触发关键词（光标前的最近一个词，如 瞳孔 / 肌力 / GCS） */
  keyword: string
  type: SlotType
  /** 枚举或数值位置的候选（数值位置只给提示词，如 GCS） */
  values: string[]
}

export interface SectionGrammar {
  general: string[]
  slots: Slot[]
}

// 神经外科常见书写要素；仅作可运行基础，正式词条应由管理员审核。
export const GRAMMAR: Record<SectionId, SectionGrammar> = {
  subjective: {
    general: ['头痛', '头晕', '恶心', '呕吐', '肢体无力', '言语不清', '意识障碍', '抽搐', '发热', '视物模糊'],
    slots: [
      { keyword: '主诉', type: 'text', values: ['头痛', '头晕', '肢体无力', '言语不清'] },
      { keyword: '症状', type: 'enum', values: ['头痛', '头晕', '恶心', '呕吐', '肢体无力', '言语不清', '意识障碍', '抽搐'] },
      { keyword: '时长', type: 'text', values: ['1小时', '3小时', '1天', '3天', '1周'] },
    ],
  },
  objective: {
    general: ['神志清楚', '瞳孔等大等圆', '对光反射灵敏', '四肢肌力5级', '巴宾斯基征阴性'],
    slots: [
      { keyword: '神志', type: 'enum', values: ['神志清楚', '神志模糊', '嗜睡', '昏睡', '昏迷', '谵妄'] },
      { keyword: '意识', type: 'enum', values: ['神志清楚', '嗜睡', '昏睡', '昏迷'] },
      { keyword: '瞳孔', type: 'enum', values: ['瞳孔等大等圆，对光反射灵敏', '左侧瞳孔散大', '右侧瞳孔散大',
        '双侧瞳孔散大', '对光反射迟钝', '对光反射消失'] },
      { keyword: '肌力', type: 'enum', values: ['四肢肌力5级', '左侧肢体肌力3级', '右侧肢体肌力3级', '四肢肌力0级'] },
      { keyword: 'GCS', type: 'number', values: ['GCS'] },
      { keyword: '血压', type: 'number', values: ['血压'] },
      { keyword: '心率', type: 'number', values: ['心率'] },
      { keyword: '病理反射', type: 'enum', values: ['巴宾斯基征阴性', '巴宾斯基征阳性'] },
    ],
  },
  assessment: {
    general: ['脑出血', '脑梗死', '蛛网膜下腔出血', '颅脑损伤', '颅内肿瘤', '脑积水', '癫痫'],
    slots: [
      { keyword: '诊断', type: 'enum', values: ['脑出血', '脑梗死', '蛛网膜下腔出血', '颅脑损伤', '颅内肿瘤',
        '脑积水', '癫痫', '颅内感染'] },
    ],
  },
  plan: {
    general: ['复查头颅CT', '完善头颅MRI', '监测生命体征', '脱水降颅压', '抗癫痫治疗', '请神经外科会诊'],
    slots: [
      { keyword: '计划', type: 'enum', values: ['复查头颅CT', '完善头颅MRI', '监测生命体征', '脱水降颅压',
        '抗癫痫治疗', '抗感染治疗', '请神经外科会诊'] },
    ],
  },
  history: {
    general: ['高血压', '糖尿病', '冠心病', '脑梗死', '手术史', '过敏史'],
    slots: [
      { keyword: '既往', type: 'enum', values: ['高血压', '糖尿病', '冠心病', '脑梗死', '手术史'] },
      { keyword: '过敏', type: 'enum', values: ['无过敏史', '青霉素过敏', '头孢过敏', '磺胺过敏'] },
    ],
  },
  course: {
    general: ['病情平稳', '症状缓解', '意识好转', '继续观察'],
    slots: [],
  },
}

export const DELIMITERS = /[，。；;、,.\s：:（）()【】\[\]「」"'“”]/u
