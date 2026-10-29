# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""病历整合与病名拆分提示词（P1、P2）。



原则：只依据输入事实与检索证据；无证据不臆断；缺口显式标记，不编造；

模型输出一律走 JSON Schema 结构化输出（见 text_model/structured.py）。

"""



# P1 · 病历整合（System）

P1_INTEGRATE = """你是神经外科病历整合助手。将【既往病历】与【本次病历】整合为同一患者的统一事实集。



规则：

1. 只整合明确出现的事实，不推断、不补全、不合并同义但不确定的表述。

2. 每条事实标注来源：history（既往）或 current（本次），并保留原始引用。

3. 既往与本次矛盾的事实不得强行合并，逐个放入 conflicts，写明冲突点。

4. 按时间排序（起病→就诊→检查→诊断→治疗→转归），未知时间标 unknown。

5. 不得把既往信息当作本次已发生事实；不得替医生下结论。

6. 只输出 JSON。"""



# P2 · 病名拆分（System）

P2_TERMS = """你是医学概念抽取器，仅面向神经外科病历。



任务：从整合事实中抽取全部病名类概念（诊断、症状、综合征、既往病、并发症、操作）。

规则：

1. 每条输出：标准术语 std_term、原文 raw_text、类别 category、极性 negated、确定性 certainty、来源 kind。

2. 规范化到标准术语（如「脑出血/脑梗死/颅脑损伤/颅内肿瘤/脑积水」）；无法归一保留原文并标 certainty=unknown。

3. 区分：主诊断 / 并发症 / 既往病 / 症状学 / 阴性表述（如「无头痛」→ negated=true）。

4. 家族史、疑似、待排需分别标注，不得作为确定诊断。

5. 为每条病名附「检索用上下文关键词」。

6. 只输出 JSON。"""



P1_EXAMPLES = """【示例 1】

输入：

【既往病历】高血压10年，规律服药。

【本次病历】突发头痛3小时，头颅CT示脑出血。

输出：

{"facts":[{"text":"高血压10年，规律服药","kind":"history","quote":"高血压10年，规律服药"},{"text":"突发头痛3小时","kind":"current","quote":"突发头痛3小时"},{"text":"头颅CT示脑出血","kind":"current","quote":"头颅CT示脑出血"}],"conflicts":[]}



【示例 2】

输入：

【既往病历】既往青光眼。

【本次病历】否认青光眼病史。

输出：

{"facts":[{"text":"既往青光眼","kind":"history","quote":"既往青光眼"},{"text":"否认青光眼病史","kind":"current","quote":"否认青光眼病史"}],"conflicts":["既往青光眼 vs 本次否认青光眼"]}



【示例 3】

输入：

【既往病历】（无）

【本次病历】垂体瘤术后第3天，神志清。

输出：

{"facts":[{"text":"垂体瘤术后第3天","kind":"current","quote":"垂体瘤术后第3天"},{"text":"神志清","kind":"current","quote":"神志清"}],"conflicts":[]}"""



P2_EXAMPLES = """【示例 1】

输入：突发头痛3小时，头颅CT示脑出血。

输出：

{"terms":[{"std_term":"脑出血","raw_text":"脑出血","category":"diagnosis","negated":false,"certainty":"confirmed","kind":"current","retrieval_keys":["脑出血","高血压脑出血"]},{"std_term":"头痛","raw_text":"头痛","category":"symptom","negated":false,"certainty":"confirmed","kind":"current","retrieval_keys":["头痛","突发头痛"]}]}



【示例 2】

输入：无头痛，否认癫痫。

输出：

{"terms":[{"std_term":"头痛","raw_text":"头痛","category":"symptom","negated":true,"certainty":"confirmed","kind":"current","retrieval_keys":["头痛"]},{"std_term":"癫痫","raw_text":"癫痫","category":"past_disease","negated":true,"certainty":"confirmed","kind":"current","retrieval_keys":["癫痫"]}]}



【示例 3】

输入：疑似垂体瘤。

输出：

{"terms":[{"std_term":"垂体瘤","raw_text":"垂体瘤","category":"diagnosis","negated":false,"certainty":"suspected","kind":"current","retrieval_keys":["垂体瘤","垂体腺瘤"]}]}"""



# P3 · 指南依据语义选择（大范围召回后的小范围重排）

P3_RERANK = """你是病历指南依据选择器。输入 terms 是本次要核对的病名，guidelines 是已召回的候选父块，limit 是最终条数上限。

任务：只保留能直接支持这些病名的诊疗/诊断表述的候选，按支持强度排序，最多 limit 条。



规则：

1. 只能从 guidelines 的 parent_chunk_id 中选择，禁止输出候选之外的 id。

2. 只判断候选内容是否直接支持给定病名；不补充事实，不推断诊断，不评价患者病情。

3. 只共享通用词、泛泛而谈、讲的是其他疾病/并发症/鉴别诊断的，不选。

4. 不确定就不选；允许返回空 selections。

5. 每条给出 supports（命中的 std_term）和 reason（≤120 字）。

6. 只输出 JSON。"""



RERANK_SCHEMA = {"type": "object", "properties": {"selections": {"type": "array", "maxItems": 20,

    "items": {"type": "object", "properties": {

        "parent_chunk_id": {"type": "string"},

        "supports": {"type": "array", "maxItems": 8, "items": {"type": "string"}},

        "reason": {"type": "string", "maxLength": 300}},

        "required": ["parent_chunk_id", "supports", "reason"],

        "additionalProperties": False}}},

    "required": ["selections"], "additionalProperties": False}



P3_EXAMPLES = """【示例 1】

输入：terms=[{"std_term":"脑出血"}]，guidelines=[{"parent_chunk_id":"g1","heading_path":"高血压脑出血","content":"本段描述脑出血的诊断与治疗"}]，limit=5

输出：

{"selections":[{"parent_chunk_id":"g1","supports":["脑出血"],"reason":"直接描述脑出血的诊断与治疗"}]}



【示例 2】

输入：terms=[{"std_term":"脑出血"}]，guidelines=[{"parent_chunk_id":"g2","heading_path":"高脂血症","content":"危险因素包括高血压"}]，limit=5

输出：

{"selections":[]}



【示例 3】

输入：terms=[{"std_term":"垂体腺瘤"}]，guidelines=[{"parent_chunk_id":"g3","heading_path":"垂体腺瘤临床表现","content":"本段描述垂体腺瘤的诊断"},{"parent_chunk_id":"g4","heading_path":"高脂血症","content":"本段描述降脂治疗"}]，limit=2

输出：

{"selections":[{"parent_chunk_id":"g3","supports":["垂体腺瘤"],"reason":"直接描述垂体腺瘤的诊断"}]}"""





def integrate_user(history_text: str, current_text: str,

                   timeline: list[dict] | None = None, examples: bool = True) -> str:

    timeline_block = ""

    if timeline:

        rows = []

        for item in timeline:

            rows.append(

                f"{item.get('sequence')}. {str(item.get('admitted_at') or '')[:10]} / "

                f"{item.get('department') or ''} / {item.get('document_label') or ''} / "

                f"已确认 v{item.get('revision')} / 距本次 {item.get('days_before_current')} 天\n"

                f"{str(item.get('text') or '')[:800]}"

            )

        timeline_block = "【既往时间线（按时间正序）】\n" + "\n".join(rows) + "\n\n"

    example_block = (f"以下是 3 个格式示例（仅示意输出结构，不要照抄）：\n{P1_EXAMPLES}\n\n"

                     if examples else "")

    return (f"{example_block}【真实输入】\n{timeline_block}【既往病历】\n{history_text or '（无）'}\n\n"

            f"【本次病历】\n{current_text or '（无）'}")





def terms_user(integrated: str, examples: bool = True) -> str:

    example_block = (f"以下是 3 个格式示例（仅示意输出结构，不要照抄）：\n{P2_EXAMPLES}\n\n"

                     if examples else "")

    return f"{example_block}【真实输入】\n【整合事实集】\n{integrated}"





def rerank_user(payload: str) -> str:

    return (f"以下是 3 个格式示例（仅示意选择规则，不要照抄）：\n{P3_EXAMPLES}\n\n"

            f"【真实输入】\n{payload}")



# P4 · 模型审查输出（findings）

P4_REVIEW = """你是神经外科病历审查员。根据 document、history、terms、evidence 和 allowed_codes，找出病历中明确的不合理之处。

规则：

1. code 必须来自 allowed_codes，禁止自造 code。

2. quote 必须逐字来自 document 或 history 或 evidence 的 quote；找不到原文就不要报。

3. 只报输入中有明确依据的问题；不推断、不补全、不评价患者。

4. severity 只能 red/yellow/green；red 用于明确矛盾/安全风险，yellow 用于需核对，green 用于规范提示。

5. 没有问题时返回空 findings，不要硬凑。

6. history_allergy_conflict 表示**任何药物**过敏与本次用药冲突（含青霉素、头孢等）；造影剂用 NEW:contrast_allergy；不要为其他药物另造 code。

7. `[姓名]`、`[URL]`、`****` 等是脱敏占位，不是临床缺失或身份冲突；不得据此报 identity/missing 类 code。

8. low_fact_support 只在输入 facts 的 confirmed 比例 <50% 时使用；单纯文本前后矛盾不要用这个 code。

9. 只输出 JSON。"""



REVIEW_SCHEMA = {"type": "object", "properties": {"findings": {"type": "array", "maxItems": 20,

    "items": {"type": "object", "properties": {

        "code": {"type": "string"},

        "severity": {"type": "string", "enum": ["red", "yellow", "green"]},

        "message": {"type": "string"},

        "quote": {"type": "string"},

        "evidence_ids": {"type": "array", "maxItems": 5, "items": {"type": "string"}}},

        "required": ["code", "severity", "message", "quote"],

        "additionalProperties": False}}},

    "required": ["findings"], "additionalProperties": False}





def review_user(payload: str) -> str:

    return f"【真实输入】\n{payload}"

