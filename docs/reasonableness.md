# 病历合理性审查（每 5 分钟）

对「本次病历草稿」做一次结合**既往病历 + 院内指南**的合理性检查，输出：合理度分级/评分、6 维因子分、红/黄/绿分级提示、命中的指南依据（父块，命中子块标红）。**只提示、不阻断、不替代医生**。

设计来源见仓库 `提示词/1`（S1–S6 流水线）。规格与实现按本仓库架构（模块化 FastAPI + 独立 RAG 服务 + 统一文本模型适配器）落地。

## 触发方式

- **周期**：本地 worker 每 N 秒（默认 300s，可按科室配置）扫描到期的未确认草稿。
- **手动**：前端「审查病历」点运行（`force=true`，强制重算同一版本）。

## 代码文件地图

| 层 | 文件 | 作用 |
| --- | --- | --- |
| 存储 | `backend/app/modules/reasonableness/models.py` | 4 张表：`ReasonablenessRun`(L9)/`ReasonablenessTerm`(L27)/`ReasonablenessGuideline`(L44)/`ReasonablenessFinding`(L63) |
| 存储 | `backend/migrations/versions/c3f1a9d24b7e_reasonableness_review.py`、`d4b2e7c9a1f3_reasonableness_child_texts.py` | 建表 + 增 `matched_child_texts` |
| 提示词 | `reasonableness/prompts.py` | P1 整合 / P2 病名拆分 / P4 父块评分 / P5 审查（临床思维） |
| 模型调用 | `reasonableness/text_ai.py` | 结构化输出；`responses`/`chat`(DeepSeek) 双协议（`structured` L104） |
| 检索 | `reasonableness/retrieval.py` | 代 `knowledge` 调 RAG，按 `parent_id` 聚合、去重子块、带 `min_score`（`retrieve` L21） |
| 评分 | `reasonableness/scoring.py` | 父块相关度：同模型 3 种子并发 + 聚合（`score_parents` L82） |
| 编排 | `reasonableness/service.py` | **核心**：S1–S6 流水线、规则检查、评分、落库、视图（`execute_review` L243） |
| 调度 | `reasonableness/scheduler.py` | 周期触发（`tick` L22） |
| 接口 | `reasonableness/router.py` | HTTP 端点 |
| 前端 | `frontend/src/workstation/ReasonablenessPanel.vue` | 右栏「审查病历」模块（高亮置顶展开） |
| 前端 | `frontend/src/api.ts` | `getReasonableness / runReasonableness / decideReasonablenessFinding` |

## 流水线 S1 → S6

`service.execute_review`（`service.py:243`）依次执行：

```mermaid
flowchart LR
  A[本次病历文本] --> S1[S1 整合 既往+本次]
  B[既往病历] --> S1
  S1 --> S2[S2 病名拆分 JSON]
  S2 --> S3[S3 RAG 父子块检索]
  S3 --> S4[S4 父块相关度 3种子并发]
  S4 --> S5[S5 Top-5 父块]
  S5 --> S6[S6 分级提示+评分 → 落库]
```

- **输入**：`_document_text`(L78) 取草稿 sections 文本；`_history_text`(L85) 取**同患者其它就诊**的文书作为既往。
- **S1 整合** `_integrate`(L124)：模型可用 → `prompts.P1` + `text_ai.structured`（JSON）；否则按行规则拼事实。
- **S2 病名拆分** `_split_terms`(L138)：优先 `prompts.P2`（标准术语 + 极性 + 确定性 + 来源）；否则 `_rule_terms`(L108) 用 `DISEASE_TERMS` 词表 + 否定词窗口。
- **S3 检索** `retrieval.retrieve`(`retrieval.py:21`)：以「本次非否定病名」为 query 调 `knowledge.search`，子块命中 → 按 `parent_id` 聚合成父块，保留 `matched_child_ids/matched_child_texts`（用于**信息性高亮**）。
- **S4 评分** `scoring.score_parents`(`scoring.py`)：**0–1** 相关度。①粗筛 N→M（`review_score_prefilter`，按 RAG 稠密 `score` 或启发式）；②分批评分（每批 `review_score_batch` 块，`P4_SCORE_BATCH` 一次给整批打分）；③每批多个固定种子（`review_score_samples`）→ `_aggregate` 去极值均值 + 多数标签 + 方差过大标 `low_confidence`；④某批失败 → 回退逐块 `P4_SCORE`，再失败 → `heuristic_score`；无模型全程启发式。
- **S5 融合**：按聚合分降序取 `review_top_parents`（默认 5）作为「指南依据」。
- **S6 审查** `_build_findings` 规则化检查 + `_factor_scores` 计算因子分/总分/等级；落库 4 张表并写 `audit`。

**幂等**：键为 `(document_id, state_version = document.revision)`；`force` 时先删旧 run 及其子表再重算（避免唯一约束冲突）。

## 分级与评分

**红色（red）只用于「高度错误嫌疑」**——明确矛盾、患者信息不符、或与已确认事实/证据直接冲突（法律风险）；「字段空白/未记录」一律 yellow。

规则检查 `_build_findings` 覆盖 6 维：

1. **完整性**：缺主诉/查体 → 黄。
2. **诊断-查体-影像一致**：有脑部诊断却无瞳孔/意识/GCS → 黄；涉及出血/梗死却无 CT/MRI → 黄。
3. **既往-本次一致**：既往高血压本次无血压 → 黄；既往青霉素过敏 + 本次出现青霉素 → **红（高度错误嫌疑）**。
4. **事实支持率**：已确认事实占比 <50% → 黄。
5. **规范符合度**：强制章节缺失 → 绿。
6. **时间线**：无起病/病程要素 → 绿。

评分 `_factor_scores`：每个因子从 100 起，按命中提示扣分（红 45 / 黄 20 / 绿 5，`SEVERITY_PENALTY`），再加权（`FACTOR_WEIGHTS`：完整性/三元各 0.20，时间线/既往/支持率/规范各 0.15）→ 总分；等级：≥85 优、≥70 良、否则存疑（`reasonableness_grade_good/fair`）。

前端高亮：**病名 / 指南命中子块为信息性高亮（非红）**；仅 red finding 的 evidence 引用片段在正文标**红**。

## 指南检索：阈值 → 二级爬虫检索 → 不知道

- RAG `/search` 返回每条命中的稠密 **cosine `score`**，并支持入参 `min_score` 过滤（`modules/pdf检索/scripts/search.py`、`api.py`）。
- `execute_review`：
  1. **一级**：`min_score = review_min_score`（默认 **0.68**）检索本地指南。
  2. **全部低于阈值**（一级无命中）且 `REASONABLENESS_WEB_ENABLE=true` → **二级爬虫检索（移植 HyKGE `utils/search_web`）**：抓取 **A+医学百科**（`a-hospital.com/w/{病名}`）首段摘要，用 `knowledge.embed` 做“查询—摘要” cosine 过滤（`reasonableness_web_sim_threshold`，默认 **0.2**），命中摘要作为「指南依据」（`doc_id=web:a-hospital.com`）。
  3. 仍为空 → 记 `no_evidence`，提示「未检索到达到阈值的指南依据 —— **不知道**」；web 失败记 `web_unavailable`。
- 视图 `build_view` 额外给出 `no_evidence` 字段，供前端显示。
- 实现：`reasonableness/web_search.py`（`WebSearcher` 抓取 + `EncyclopediaDictionary` 缓存）、`service._web_guidelines`；检索服务 `/embed` 提供向量（`modules/pdf检索/api.py`）。`review_min_score_fallback` 已弃用（由二级爬虫检索取代）。

## 触发与接口

- 周期：`scheduler.tick`(`scheduler.py:22`) 按 `review_interval_seconds` gate；`due_targets`(`service.py:392`) 选「revision>0、距上次更新已过科室间隔、当前版本未审查」的文书 → `execute_review(force=True)`。
- 接口（`router.py`）：

| 路径（加 `/api`） | 方法 | 说明 |
| --- | --- | --- |
| `/documents/{id}/reasonableness` | GET | 最新结果（未审查返回 null） |
| `/documents/{id}/reasonableness?force=` | POST | 运行审查 |
| `/encounters/{id}/reasonableness` | GET | 本次住院历次结果 |
| `/reasonableness/findings/{id}` | PATCH | 医生「已知情/不适用」留痕 |

## 降级与边界

`degrade_reason` 记录限制：`model_unavailable`（未接文本模型，走规则）、`history_unavailable`（无既往病历）、`retrieval_unavailable`（RAG 不可用）、`no_evidence`（无依据 → 不知道）。原则：**只依据输入与检索证据，无依据不臆断**；确认版/历史版只读；AI 不阻断提交。

## 前端

- `App.vue`：右侧 dock 选项卡 `病历书写 / 审查病历`；「审查病历」渲染 `ReasonablenessPanel`，把当前文档（草稿优先）作为 `document` 传入。
- `ReasonablenessPanel.vue`：**高亮信息置顶展开**（病名 chips + 正文病名标红 `term-hit` + 指南父块内命中子块标红 `rag-hit`）→ 审查结论（分级/因子条）→ 分级提示（`已知情/不适用`）。
- 中间主区仅病历（`PaperEditor.vue`，可就地编辑 + 上下文补全）。

## 配置项（`core/config.py` / `.env`）

`REASONABLENESS_ENABLED`、`REVIEW_INTERVAL_SECONDS`、`REVIEW_INTERVAL_BY_DEPARTMENT`、`REVIEW_TOPK_CHILDREN`、`REVIEW_TOP_PARENTS`、`REVIEW_SCORE_SAMPLES`、`REVIEW_SCORE_CONCURRENCY`、`REVIEW_SCORE_PREFILTER`、`REVIEW_SCORE_BATCH`、`REVIEW_MIN_SCORE`（`REVIEW_MIN_SCORE_FALLBACK` 已弃用）、`REASONABLENESS_WEB_ENABLE`、`REASONABLENESS_WEB_SIM_THRESHOLD`、`REASONABLENESS_WEB_TIMEOUT_SECONDS`、`REASONABLENESS_WEB_PROXY`、`REASONABLENESS_WEB_CACHE_FILE`、`REASONABLENESS_WEB_MAX_ENTITIES`、`REASONABLENESS_GRADE_GOOD`、`REASONABLENESS_GRADE_FAIR`。

## 测试

- `backend/tests/test_reasonableness.py`：无模型端到端、按版本幂等、强制重算、周期调度落库。

```powershell
cd backend
python -m pytest tests/test_reasonableness.py -q
```
