# 自动补全后端与工作站编辑器

本次实现为审核词表、候选排序与事实约束续写提供完整测试流程。默认 `TEXT_MODEL_PROVIDER=template`，从当前患者已确认的事实中选择短句，不调用文本大模型。病历草稿与转写修订分开保存。

## 更新与测试

已有本地环境可在项目根目录运行：

```powershell
./scripts/stop-dev.ps1
./scripts/start-dev.ps1 -InstallDependencies
```

脚本应用增量迁移，保留原有患者、录音与转写。新项目按 README 安装。访问 http://127.0.0.1:5173，用测试账号登录并选择患者。自动补全同时用于中间正文的各章节和右侧助手的“编辑”步骤，共用后端候选、事实约束续写、取消与采纳校验。右侧“录入”步骤的原始查房文本框用于保存来源，不提供病历续写。完整操作见[工作站说明](workstation.md)。

1. 新建本次记录，在“录入”输入 `神志清楚。`，点击“整理本次记录”。在“核对”确认章节为“查体”、主体为“患者”、时间为“本次”、确定性为“明确”，勾选此事实。
2. 点击“以确认事实生成草稿”，后端发布不可变快照并保存草稿。确认的是来源陈述；该操作不代表系统完成医学审查。
3. 在中间正文的“查体”输入区，或右侧“编辑”的“查体”章节，将该章节内容改成 `查体：` 并停止输入。短句 `神志清楚。` 以灰字显示，Tab 或“接受续写”插入。Ctrl/Cmd+Z 一次撤销此次插入。
4. 输入 `神` 测试候选词“神志清楚／神志不清”。没有默认选项，↑↓ 选择后 Enter 接受，也可点击按钮。候选框显示时 Tab 保持正常焦点移动；关闭候选框后才能用 Tab 接受灰字。
5. 灰字出现时点击保存，然后重新加载；未接受的灰字不会进入正文。开始输入、中文输入法组合开始、粘贴、删除、移动光标、选区变化、失焦或切换章节会隐藏并取消旧建议。
6. 也可在“录入”展开录音区域，保存并确认转写修订，再点击“从已确认转写提取事实”。第一版逐句保留原文并提出规则分类，事实仍需医生逐项确认。录音来源提供授权回听。

重新选择或补充事实后，回到“核对”生成新草稿，将当前快照绑定到新修订。历史快照、修订和确认版保持不可变。保存冲突返回 409，页面保留当前输入与患者；不要在未合并前直接丢弃草稿。

## 时延、取消与版本

候选链路从最后一次已提交输入起计时：150 ms 防抖后查询基础词表，再用剩余预算做模型排序。包括网络等待在内最多 3 秒，超时不更新候选框；基础结果已经显示时继续使用它。排序不会改变医生正在用键盘选择的列表顺序。

续写在停止输入 600 ms 后请求，不受 3 秒截止限制。默认服务异常等待上限为 120 秒，可配置 4–600 秒；这用于释放异常任务。输入变化会立即中止浏览器请求，更新数据库共享会话序号；后端约每 150 ms 检查取消、文书版本、快照和词表版本并中止模型连接。相同数据库的多个 API 实例共享取消状态和推理槽位，不依赖单进程锁。进程故障的槽位通过租约超时恢复。

请求携带编辑器会话、输入序号、本地版本、文书修订、章节、光标、快照和词表版本。客户端和后端都会检查，接受时后端再校验一次。HTTP 连接关闭能停止本应用读取输出，模型服务器是否立即停止 GPU 计算仍取决于其断连处理。不会显示已失效的结果。

模型的原始增量文本只在后端缓冲，完整且通过事实校验的结果才发送到编辑器。业务续写接口使用 NDJSON 状态流，包含心跳；它是本应用接口，远程模型通信统一为 Responses SSE。Nginx 已关闭响应缓冲。

## 所有远程大模型接口：OpenAI Responses

`text_model` 是远程文本推理入口，候选排序与续写共用适配器。调用 `POST <TEXT_MODEL_BASE_URL>/responses`，使用 `instructions`、`input`、`max_output_tokens`、`text.format` JSON Schema、`stream=true`、`store=false`。解析 `response.output_text.delta` 与 `response.completed`，拒绝失败、不完整、拒答和不一致的输出。普通 JSON 响应也必须是 Responses 的 `output[].content[].text` 结构。协议依据 [OpenAI Responses 迁移文档](https://developers.openai.com/api/docs/guides/migrate-to-responses) 与[流式事件文档](https://developers.openai.com/api/docs/guides/streaming-responses)。

后续大模型功能应调用这个统一适配器；现有本机 Qwen3-ASR 是直接调用语音识别库的独立 Worker。

在 `backend/.env` 配置并重启 API：

```dotenv
TEXT_MODEL_PROVIDER=http
TEXT_MODEL_BASE_URL=http://127.0.0.1:8002/v1
TEXT_MODEL_NAME=your-deployed-model-name
TEXT_MODEL_API_KEY=
TEXT_MODEL_TIMEOUT_SECONDS=120
TEXT_MODEL_MAX_CONCURRENCY=4
COMPLETION_CANDIDATE_TIMEOUT_MS=3000
```

服务必须真正支持 Responses 和 `text.format` JSON Schema。只提供其他接口的服务器需在服务端加 Responses 网关。模型名和密钥只放后端，前端不接触密钥。接口地址默认为本机，不会在模板模式下访问远程服务。Docker 中需使用 API 容器可达的地址；Windows/macOS Docker Desktop 可使用 `host.docker.internal`，Linux 使用可达主机地址或自行配置 host-gateway。

`TEXT_MODEL_TEMPLATE_DELAY_MS=5000` 可模拟慢模型：基础候选仍快速返回，排序最多等待剩余的 3 秒预算；灰字在 5 秒后仍可显示，提前输入会取消。此参数仅用于本地测试，默认 0。

## 模块与接口

| 模块 | 职责 |
| --- | --- |
| `clinical_facts` | 待确认事实、人工裁定、带原文/录音证据的抽取、不可变快照 |
| `documents` | 独立病历草稿、纯文本编辑器 JSON、修订历史、乐观并发保存、来源绑定 |
| `terminology` | 有科室/章节范围的审核词表、审核与停用、版本号 |
| `completion` | 上下文检查、候选召回、排序、事实短句校验、共享取消与推理容量、反馈 |
| `text_model` | 事实模板与统一 Responses HTTP 适配器 |

接口详情见 http://127.0.0.1:8000/api/docs。接口均检查登录和本次住院访问权限。

| 路径（均加 `/api`） | 方法 | 用途 |
| --- | --- | --- |
| `/encounters/{id}/facts` | GET / POST | 查询 / 手工添加待确认事实 |
| `/facts/{id}/decision` | POST | 确认或拒绝待确认事实 |
| `/rounds/{id}/fact-extractions` | POST | 从已确认转写修订抽取候选事实 |
| `/fact-snapshots` | POST | 按预期版本发布已确认事实集合 |
| `/fact-snapshots/{id}` | GET | 读取历史快照与来源 |
| `/encounters/{id}/documents` | GET / POST | 草稿列表 / 新建 |
| `/documents/{id}` | GET / PUT | 读取 / 按预期修订保存 |
| `/documents/{id}/revisions/{number}` | GET | 读取历史病历修订 |
| `/document-templates` | GET | 最简章节模板 |
| `/terminology` | GET | 当前词表版本 |
| `/admin/terms` | GET / POST | 管理员查询 / 添加待审核词条 |
| `/admin/terms/{id}/decision` | POST | 审核或停用词条 |
| `/documents/{id}/completion/candidates` | POST | 基础候选词 |
| `/documents/{id}/completion/rank` | POST | 在剩余预算内模型排序 |
| `/documents/{id}/completion/continuation` | POST | 校验后续写状态流 |
| `/documents/{id}/completion/cancel` | POST | 使共享编辑器会话的旧序号失效 |
| `/documents/{id}/completion/{request_id}` | DELETE | 取消指定任务 |
| `/documents/{id}/completion/{request_id}/feedback` | POST | 接受、忽略、拒绝、撤销、修改反馈 |

## 第一版边界与验收

基础召回按输入后缀与表达前缀匹配，词条支持触发词和科室、章节限制；不默认选择互斥检查结果。暂未检查、明显否定、家属或历史语境会过滤相关候选。内置词条仅为测试资产，生产模式排除，正式词条需要管理员审核。

灰字仅在章节尾部使用当前有效快照的明确患者事实。保留原句与关键值，模型只能选择允许的原句续写，不做自由改写。疑似、家属、取消事件、冲突事实不直接续写；计划章节仅续写明确的计划。手工录入不能赋予真实“已下医嘱”回执状态。灰字采纳后显示来源并保存“需医生核对”，手工修改也不会被标为已证实的临床事实。

规则抽取、前缀匹配和保守短句选择是可运行基础实现；尚未做方言/拼音/向量召回或自由语义改写。真实中文模型的质量、时延和高并发容量需要模型部署后评测。3 秒是交互截止，不能据此承诺所有请求在过载或故障下成功。

测试包括后端事实/权限/版本/来源与慢任务取消、Responses JSON/SSE/断连契约，前端截止/IME/过期响应，以及 Chromium、Firefox、WebKit 的编辑器保存、灰字接受与撤销。Windows 浏览器引擎测试不代替真实 macOS Safari、Windows Firefox 与 Linux 设备的院内验收。Docker、真实模型与 GPU 吞吐需在部署环境验证。

## 中间正文未出现建议时

中间正文已复用右侧的编辑器与后端补全链路，需打开“当前草稿 · 可编辑”的本次病历。历史资料和确认版预览保持只读。右侧有未保存修改或正在录音时，中间正文暂时锁定；先保存右侧修改或结束录音。

当前默认使用事实模板，不会对任意文字自由预测。候选词需要匹配当前章节的已审核词条，例如在“查体”输入“神”；灰色续写需要本次已确认并发布到当前快照、且尚未写入本章节的事实，例如确认“神志清楚。”后在查体章节输入“查体：”。没有合适事实、服务失败或快照过期时，编辑区显示状态或错误说明。

候选最多等待 3 秒；灰色续写允许继续等待，输入、中文组合输入、移开光标、失焦或切换患者时取消。只有主动接受的文本和来源绑定才会保存；未接受的灰字也不会打印。
