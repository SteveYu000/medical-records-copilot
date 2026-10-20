# 神经外科病历自动补全

候选词优先从本地候选层召回：医生在当前就诊中采纳过的续写（按医生/科室/章节/就诊隔离），以及从指南分块数据构建的通用医学短语 Trie。本地候选置信度不足或未命中时，才调用文本大模型生成；灰色续写仍由模型生成并独立核对。未配置模型、模型失败或输出不合适时，不展示模型建议。当前提示针对神经外科，保留 GCS 分项、瞳孔、肌力、左右侧、术后时间和引流信息；它们是上下文要求，不是候选词清单。

## 本机运行和配置

在 `backend/.env` 配置后，从项目根目录运行 `./scripts/start-dev.ps1 -Restart`。页面地址为 http://127.0.0.1:5173。演示账号 doctor 的科室和其前三位演示患者为神经外科；重启时更新已有演示账号科室，保留密码和授权。

```dotenv
TEXT_MODEL_PROVIDER=http
TEXT_MODEL_PROTOCOL=responses
TEXT_MODEL_BASE_URL=https://api.deepseek.com
TEXT_MODEL_NAME=deepseek-flash
TEXT_MODEL_API_KEY=填写本机密钥
TEXT_MODEL_REASONING_EFFORT=none
TEXT_MODEL_OUTPUT_FORMAT=json_schema
TEXT_MODEL_TRUST_ENV=false
TEXT_MODEL_TIMEOUT_SECONDS=120
TEXT_MODEL_MAX_CONCURRENCY=4
COMPLETION_CANDIDATE_TIMEOUT_MS=3000
```

Base URL 不包含 `/responses`。适配器调用 `POST <base>/responses`，使用 instructions、input、text.format、stream=true、store=false、max_output_tokens；候选和续写均不回退到 Chat Completions。依据 [DeepSeek Responses 文档](https://api-docs.deepseek.com/guides/responses_api/) 和 [OpenAI 结构化输出文档](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=responses)。

本机若依靠系统代理联网，使用 `TEXT_MODEL_TRUST_ENV=true`；直连服务器通常保持 false。代理选项会影响模型连接，密钥只保存在后端本机配置中。DeepSeek 配置 reasoning=none 以减少输入预测等待；更换模型时按其 Responses 支持情况配置。provider 仅支持 `disabled` 与 `http`，旧的 `template` 别名已删除。

## 如何测试

中间“当前草稿 · 可编辑”的章节与右侧“编辑”步骤共用补全链路。右侧“录入”是资料输入框，不是正文补全区。历史文书和确认版预览保持只读。

1. 选择神经外科患者，新建本次记录和草稿，在查体章节输入未完成词头并停顿，例如“右上肢肌”。模型可能提供候选，也可以返回空列表；没有固定的必现词。
2. 在“录入”保存本次查房资料，或在“核对”确认事实。录音转写需先核对确认才纳入来源。再编辑相应正文；可有灰色续写。
3. ↑↓ 后 Enter 或点击接受候选；关闭候选框后 Tab 接受灰色续写，Esc 关闭。Ctrl/Cmd+Z 撤销整个插入。建议不默认插入，不默认选中互斥检查结果。
4. 继续输入、中文输入法开始组合、粘贴、删除、移动光标、选区变化、失焦、切换章节或患者，都会取消旧建议和模型连接。未接受的灰字不会保存或打印。
5. 保存草稿时保留采纳的来源关联和“需核对”标记。模型改写的文字不自动成为已确认临床事实。

## 两条生成链路

### 候选词

最后一次已提交输入后等待 150 ms，再请求一次模型，返回 0–3 个词或短语。模型收到科室、文书类型、章节、光标前后文、其他章节和本次资料；返回 text、replace_tail、source_ids。replace_tail 必须是当前词头的确切后缀，前端以 UTF-16 偏移替换，保留其余文字。

候选先查本地 Trie：患者级采纳记忆优先，其次是基于 RAG 指南分块 token 构建的通用医学短语；本地结果达到置信度阈值时直接返回，否则回退模型。后端对本地和模型候选执行同一套结构、长度、重复项、来源 ID、替换范围和已有数字校验，丢弃明显破坏原文的插入。候选可以提供供医生主动选择的表达，不代表患者已经存在该体征。

本地指南 Trie 不读取患者数据；患者级采纳记忆只用于同一 `encounter`，避免跨患者串词。指南短语来自 `scripts/build_completion_corpus.py` 生成的 `data/completion_corpus.json`，可通过 `COMPLETION_CORPUS_*` 配置开关和阈值。

从最后一次输入起，防抖、网络和结果处理合计最多 3 秒。后端使用剩余预算；浏览器有独立中止计时，迟到结果不展示。繁忙时返回 busy，不在推理槽位外无限排队。

### 灰色续写

停止输入 600 ms 后开始。资料包括当前就诊最新事实快照、当前查房已保存的录入、当前查房已确认的转写修订，以及其他章节的当前文字。其他查房的转写、未确认转写、已被替换的修订和活动章节已删除的旧正文不作为隐蔽来源。

灰色续写允许自由改述资料，采用两次 Responses 调用：

1. 生成一小段插入文字。
2. 独立核对衔接、主体、时间、否定、左右侧、数值和资料支持，返回判断与逐字原文摘录。

每条摘录必须来自本次提供的来源，来源 ID 和连续原文都由服务端再次检查；没有来源或没有有效摘录时返回空续写。若核对器否决整句，但生成文本存在一段逐字出现在来源中的前缀，则只保留该前缀并附带对应来源；否则返回空。候选词仍可在缺少患者资料时独立工作。摘录和判断不能保证语义正确，医生仍需核对采纳内容。

灰字不在 3 秒时强制停止；两次调用共用默认 120 秒异常超时上限（可配置 4–600 秒）。编辑变化立即中止前端请求，后端约每 150 ms 检查共享取消状态，取消当时进行的生成或核对连接。远程服务是否立即停止计算取决于其断连处理。

候选词使用 Responses SSE 增量解析：每个候选 JSON 对象闭合后立即校验、落库并推送，模型尚未生成完时医生就可以选择。灰色续写仍完整生成并通过 `verify` 后才展示；核对器否决时只允许回退到逐字来源前缀。浏览器业务接口使用 NDJSON 状态流及心跳；远程模型使用 Responses SSE。拒绝不完整、失败、拒答、异常字段和不一致的响应；超时或上游失败时保留已推送且已校验的候选。

## 版本、权限和保存

请求绑定用户、患者住院、文书修订、编辑会话、输入序号、本地版本、章节、光标和左右文。后端还检查最新事实、查房资料修订、转写修订及提示版本；接受建议时重新校验。文书原绑定的事实快照与本次补全最新资料分开处理，更新资料不要求先覆盖正文。

推理期间不长期占用数据库事务。会话、取消、推理槽位及租约放在共享数据库中。多 API 实例可协作；进程异常退出后槽位按租约恢复。共享槽位限制不是 1000 人并发性能承诺。

采纳反馈只允许引用本次真实返回且仍有效的结果。source_ids 表示参考来源，evidence_quotes 记录核对摘录；它们不是事实认证。草稿保存保留与 CompletionRun 的关联、独立修订历史和乐观锁；不创建新的 ClinicalFact。

## 接口

以下路径均加 `/api`，需登录并有对应住院访问权限。

| 接口 | 用途 |
| --- | --- |
| POST /documents/{id}/completion/candidates | 单次候选生成（本地 Trie 优先，未命中回退模型） |
| POST /documents/{id}/completion/candidates/stream | 候选级 NDJSON 流 |
| POST /documents/{id}/completion/{request_id}/accept | 原子接受候选并停止剩余输出 |
| POST /documents/{id}/completion/continuation | 生成、核对后返回续写状态流 |
| POST /documents/{id}/completion/cancel | 使编辑会话的旧输入序号失效 |
| DELETE /documents/{id}/completion/{request_id} | 取消指定任务 |
| POST /documents/{id}/completion/{request_id}/feedback | 接受、忽略、拒绝、撤销、修改 |
| GET / POST /encounters/{id}/facts | 查询及人工录入待确认事实 |
| POST /facts/{id}/decision | 确认或拒绝事实 |
| POST /fact-snapshots | 发布不可变的确认事实快照 |
| GET / PUT /documents/{id} | 读取及按预期修订保存草稿 |

旧 /completion/rank、术语列表管理接口及请求字段 term_version 已移除。自动补全使用文本模型与语料召回；旧词表的数据库映射仅为保留迁移元数据及已有记录而保留。

## 研究与真实模型评估

采用中文病历输入研究的科室—章节—局部文字上下文，结合 [FIM](https://arxiv.org/abs/2207.14255) 的前后文编辑思路；参考 [ClinDoc Copilot 稿件](https://openreview.net/pdf/de9887d5ed0b4d585f9e21d3043463935f868336.pdf) 的转写上下文、灰字和显式接受交互。中文输入研究 [Using less keystrokes…](https://pmc.ncbi.nlm.nih.gov/articles/PMC10226174/) 采用频率与候选机制，本项目按当前要求改用模型直接生成，不能沿用该论文的效率数字。

复现实验从 backend 目录运行，输出目录必须是新的：

```powershell
..\.venv\Scripts\python.exe -m evaluation.evaluate_completion --output ../work/neuro-evaluation-new --cases 4 --probes 12
```

脚本使用全新 SQLite 数据库，通过真实应用权限、上下文和校验链路调用已配置模型。4 份神经外科病例来自公开病例报告，其中 2 份中文、2 份英文译写。来源、许可、改动和目标段落见 [数据集](../backend/evaluation/public_cases.json)。目标未来文字不交给模型，只用于事后评分。

每病例固定 12 个光标点，分别测试纯前文与附带另行改述的患者事实；两种模式合计 192 次应用请求。候选超过 3 秒不算可用。回放只接受整个插入与参考一致的建议，并扣除选择动作；800 ms、2 秒及充分等待分别统计。这个理想采纳模拟不等于真实医生采纳率，字符数不等于拼音击键，不能据此宣称实际书写时间缩短。

正式结果与限制见 [神经外科评估记录](evaluations/neurosurgery-completion-2026-10-17.md)。前端协议夹具只验证交互，不参与真实模型质量或效率统计。
