# 运行与验证说明

## 2026-10-17 中间正文自动补全

中间正文原先只调用前端本地词表，未连接后端候选及灰色续写。现按章节复用右侧 DocumentEditor，统一调用已审核词表、事实快照、推理与采纳反馈接口；候选最多等待三秒，灰色续写允许超过三秒，后续输入、中文组合输入、失焦或切换上下文时取消。

正文继续维护独立编辑副本，保存时包含已接受续写的来源绑定，与右侧通过文书修订同步；保存失败或版本冲突保留本页输入。未接受的灰字不进入保存结果，也在打印样式中隐藏。

TypeScript 与生产构建通过，前端单元测试 23 项通过。Chromium、Firefox、WebKit 的正文补全、右侧补全和双编辑区同步共 9 项场景通过；WebKit 的异步候选采纳用例增加显式等待，避免将灰字预览误判为已采纳文本。新增浏览器用例验证正文后端候选、明确选择、超过三秒的续写、未接受预览不保存/打印、中文输入取消、章节切换、采纳撤销、事实来源绑定和重载。测试使用独立的 work/paper-completion-cross-20261017.db 与事实模板，不修改日常患者资料或模型密钥。

## 2026-10-17 Qwen3-ASR-Flash API

测试版默认 ASR 已切换为百炼北京地域 `qwen3-asr-flash`，保留原有 Opus 64 kbps 录音与 Ogg / WebM 回放。新增 HTTP 适配器按 WAV 分段调用官方 Chat Completions 语音接口，保留原始转写版本与 API 模型标识，回听明确按音频分段定位。配置方式见[语音 API 说明](asr-api.md)。

后端完整测试 99 项通过、6 项 PostgreSQL 专项因未配置测试实例跳过；其中新增语音 API 测试 30 项，覆盖请求契约、Base64 输入大小、语言识别、分段位置、失败重试、不可变版本和失败后回放。密钥空白回退配置调整后的 26 项适配器测试通过。前端单元测试 23 项通过，TypeScript 检查与生产构建通过；修改的 Python 文件 Ruff 检查通过。生产资源下 Chromium 录音、断网重传、回放失败恢复及转写核对流程通过，使用独立的 work/asr-e2e-confirm-20261017.db 和 demo ASR 验证浏览器链路。

用户配置密钥后，已使用百炼北京业务空间专属域名完成真实 API 联调：本机合成约 10.4 秒、不含患者信息的中文语音，编码为 Opus 64 kbps，经实际上传、Worker 解码识别、不可变转写和修订初始化，Ogg Range 回放返回 206、WebM 回放返回 200。识别文本与测试内容一致，Worker 此单次处理耗时约 1.78 秒、尝试一次完成；该样本不代表容量或医学语音准确率评测。安全摘要保存在 work/asr-flash-live-20261017.json，隔离数据保存在 work/asr-flash-live-20261017.db。

日常数据库版本已确认处于 e5c3f1a8b902，无需新增迁移。已通过 start-dev.ps1 -Restart 重启本项目的 API、Worker 与前端，使本机 backend/.env 中的 qwen3-asr-flash 配置生效；密钥未写入源码、文档或前端。

## 2026-10-17 end 合并至 master

保留 end 的“病历书写／审查病历”选项卡、面板内滚动和新增后端模块，同时保留 master 的住院管理、患者切换及“系统 / 住院管理 / 病历书写”紧凑导航。中间正文与助手草稿分别维护编辑副本，保存后同步修订；切换前保存、版本冲突保护、加载期间的切换保护及跨患者审查结果隔离已接通。

TypeScript 检查及生产构建通过；前端单元测试 23 项通过；后端测试 69 项通过，6 项 PostgreSQL 专项因未配置测试实例跳过。开发进程识别回归与 start-dev.ps1 语法检查通过。

Windows 上使用完整 Chromium、Firefox、WebKit 完成 12 项端到端用例验证，覆盖住院管理检索与分页、连续切换患者、双编辑区同步与保存冲突、审查选项卡、隐藏编辑器取消补全、Opus 上传回放和确认版本导出。Windows WebKit 的采集测试沿用 PCM 测试源验证实际 Worker / WASM Opus 编码链路。新增 WebKit 用例的初始化等待与现有住院管理用例一致；自动补全的业务时间限制保持原设置。

测试使用独立的 work/merge-e2e-20261017.db、事实模板文本模型和 demo ASR；审查结果隔离使用受控延迟响应验证。未运行日常开发库迁移，也未更改本机模型服务配置。

## 2026-10-15 住院管理导航

导航现为“系统 / 住院管理 / 病历书写”，住院管理读取授权在院患者列表，点击患者进入对应病历书写。操作与权限范围见[工作站说明](workstation.md)。

TypeScript 检查与生产构建通过。新增住院管理流程在 Chromium、Firefox、WebKit 均通过，覆盖检索、空结果、分页大小、刷新失败后重试、患者行点击、切换前保存、保存冲突保护及窄屏显示。另有 Chromium 自动补全与确认导出、WASM Opus 录音上传回放两项回归通过。测试使用独立的 work/inpatients-e2e-20261015.db，不写入日常开发数据库。

## 2026-10-11 工作站 UI 接入

前端现使用神外明证设计稿的三栏布局，后端接入和操作方法见[工作站说明](workstation.md)。此前的最简控件测试页已由“录入 / 核对 / 编辑 / 确认”界面替换。

本轮：后端 39 项通过、前端单元 17 项通过，生产资源下 Chromium / Firefox / WebKit 共 6 个流程通过。6 项 PostgreSQL 专项因未配置本轮测试实例而跳过。含旧病历修订的 SQLite 迁移、回退、再次升级与外键检查通过；原有 5 名测试患者、4 段录音和 4 个转写保留。

本地 8000 / 5173 服务已升级。默认仍使用 demo ASR 与事实模板补全，医院接口、正式签名和真实模型需配置。以下保留此前录音功能的历史验收记录。

验证日期：2026-10-02。源代码已保存到 `E:\DesktopPlus\Works\Code\智能病历\medical-records-copilot`。

## 现在开始测试

本机测试页面：<http://127.0.0.1:5173>。请使用新版 Edge、Chrome 或 Firefox，并允许麦克风。已切换为统一 WASM 编码；macOS Safari 与 Linux 的启动方式及验证范围见 `docs/browser-compatibility.md`。

测试账号 `doctor`，密码 `demo-change-me`。患者为虚构数据。可依次测试：选择患者 → 新建查房 → 开始录音 → 停止并等待上传 → 回听 → 保存修订 → 逐项确认差异 → 确认当前版本。

默认转写模式为 `demo`，输出明确标注的合成测试文本，不识别录音内容。真实 Qwen3-ASR 适配器、模型路径、离线模式和独立 Worker 配置已提供，详见项目根目录 `README.md`。

本机已建立 `.venv` 并安装运行依赖。服务启动和停止命令如下：

```powershell
Set-Location 'E:\DesktopPlus\Works\Code\智能病历\medical-records-copilot'
./scripts/start-dev.ps1
# 停止本脚本启动的 API、Worker 和前端
./scripts/stop-dev.ps1
```

服务日志保存在项目 `work/`，本地开发数据库和音频保存在 `backend/data/`。端到端测试使用独立的 `work/e2e.db` 和 `work/e2e-audio/`。首次安装及 Docker Compose 部署步骤见 `README.md`。

## 已实现内容

- Vue 3 最简测试前端，以及按业务模块组织的 FastAPI 后端。
- 患者与本次住院查询、授权范围、新建查房、同次查房的多段录音。
- AudioWorklet 采集、独立 Worker 中的 libopus WASM 编码；单声道 Opus，64,000 bit/s CBR，`application=voip`、`signal=voice`；Ogg 封装，20 ms 帧，约 5 秒分块。
- 兼容 44.1/48/96 kHz 等设备输入；流式抗混叠重采样、结束时补齐编码延迟，精确保留最后一帧和短录音。
- Ogg 优先回放，WebM 兼容回放仅重新封装原始 Opus 数据包；两个容器沿用授权、Range、审计与清理规则。
- 编号与 SHA-256 校验、幂等上传、断网重传、缓冲上限、采集与上传状态分离、60 分钟上限。
- FFmpeg 实际解码校验、授权回听及 Range 请求、持久化转写任务、有限重试、租约与过期任务恢复。
- 原始转写版本保留、术语建议、人工修订、并发冲突检测、修订绑定的逐项确认与操作审计。
- Alembic 数据库迁移、PostgreSQL/Redis/Celery Compose 配置、可替换的医院接口、存储、ASR 和纠错适配器。

切到后台或麦克风中断会结束当前录音段。断网期间请保留页面；刷新页面会丢失尚未上传的内存缓存，界面会显示服务器实际收到的块数。

## 验证结果

| 验证 | 结果 |
| --- | --- |
| 后端 pytest | 共 19 项通过：13 项业务/媒体测试与 6 项 PostgreSQL 测试分别运行 |
| 其中 PostgreSQL 17.10 并发测试 | 6 项通过，5.75 秒：抢占录音、重复上传、重复提交、任务领取、修订冲突、过期 Worker 防覆盖 |
| 前端单元测试 | 12 项通过：真实 libopus/FFmpeg 解码、64 kbps CBR、精确时长和结尾、短录音、重采样及抗混叠、上传重试 |
| Chromium 生产资源端到端 | 通过，12.9 秒：真实 AudioWorklet/Worker/WASM，禁用原生 AudioEncoder，断网恢复、回放失败重试、Ogg/WebM 播放、登录失效及修订确认 |
| Firefox 生产资源端到端 | 通过，18.6 秒：同样的完整采集、编码、上传、实际回放和核对流程 |
| WebKit 生产资源测试（Windows） | 通过，27.7 秒：44.1 kHz PCM 驱动真实 WASM Worker、上传、FFmpeg 校验、授权 WebM Range 响应及修订确认；不包含该构建缺少的原生采集/播放 |
| 本机 Edge 生产资源端到端 | 通过，14.9 秒：WASM 编码、离线重传、实际回放与核对流程 |
| TypeScript 与 Vite 生产构建 | 通过 |
| Ruff 静态检查 | 通过 |
| Alembic 升级、结构检查、降级、再次升级 | 通过；使用独立测试数据库 |
| Compose YAML、依赖、卷与 GPU 扩展配置 | 静态检查通过 |
| 本地 API 与前端健康检查 | HTTP 200，配置确认 Opus / 64000 / voip / voice |

生产资源测试通过 Vite preview 使用与 nginx 相同的 CSP，确认 `'wasm-unsafe-eval'` 允许本地 WASM 编译。依赖固定为 `libopus-wasm@0.4.1`，实际加载版本 `libopus 1.6.1`。编码器随静态资源分发，不访问 CDN。

后端测试有一条 Starlette 对 httpx TestClient 的弃用提示，不影响测试通过。临时 PostgreSQL 测试实例已经停止；当前测试页面使用 SQLite 和本地独立 Worker。

回放修复：后端音频就绪与浏览器实际加载状态分别显示。新增回放加载超时、HTTP 权限/会话错误提示和“重试回放”。已在本机内置浏览器验证最新的 9.9 秒录音能够加载并播放，文件仍为原始 Opus 编码。

WASM 更新后已重启本机 API、Worker、前端，保持原来的 8000/5173 地址。此前三段已验证的本地录音已补齐 WebM 兼容文件并记录审计；原始音频、文本和识别版本没有修改。新增录音由 Worker 自动生成兼容文件，保留策略同时清理两种容器。

## 尚需实际环境验证

本次只有 Windows 实机。macOS 的 Safari/Chrome/Firefox、Linux 的浏览器与真实麦克风尚需按跨平台说明验收；Windows WebKit 测试不能替代这些实机结果。

真实 GPU 推理、医学识别准确率、医院身份/HIS 接口及 1000 用户负载尚未验证。本机没有 Docker，Compose 容器构建与运行也尚未执行。当前 Compose 是单机测试配置；负载脚本已提供，不能据此承诺 1000 并发稳定。

Qwen 适配器依据[官方推理接口](https://github.com/QwenLM/Qwen3-ASR/blob/main/qwen_asr/inference/qwen3_asr.py)与[时间对齐结果接口](https://github.com/QwenLM/Qwen3-ASR/blob/main/qwen_asr/inference/qwen3_forced_aligner.py)实现。模型只在 Worker 中加载；第一版固定切片边界仍需结合语音活动检测及院内语料评测优化。
