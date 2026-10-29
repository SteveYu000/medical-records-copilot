# 智能病历：患者、录音与自动补全

> 本目录是 `end-api`：指南检索的稠密向量与可选重排改走**硅基流动 API**（默认 `BAAI/bge-m3`），
> 检索服务不再下载或加载本地 torch/transformers 模型。`SILICONFLOW_API_KEY` 放在项目根目录 `.env`。
>
> AI 文本审查通过 `MODEL_REVIEW_ENABLED=true` 开启；影像分析需把 `RADAR_*` 指向视觉模型
> （本部署使用硅基流动 `Qwen/Qwen3-VL-8B-Instruct`，`RADAR_OUTPUT_FORMAT=json_object`）。

第一版实现患者在管列表、检索、住院详情、查房与多段录音、可靠分块上传、异步转写、回听、人工修订、逐项确认和审计。前端现采用“智写病历·神外明证”设计稿的三栏工作站：患者与目录、病历正文、查房助手。保留原始 LOGO 与文书样式，界面数据与状态来自后端。

工作站采用“录入并生成 → 正文编辑 → 审查 → 完成本次编辑”的流程。顶部提供“新建病历、进入编辑、保存草稿、打印文书”；右侧书写页只负责录入，点击“整理本次记录”会抽取带原文来源的临床事实，并按当前文书模板生成草稿。点击“进入编辑”才启用正文自动补全，“完成并审查”保存后打开右侧审查页，“完成本次编辑”保存不可变确认版。支持患者切换前保存、录音故障恢复和历史版本。详见[工作站说明](docs/workstation.md)及[事实抽取与成文](docs/document-generation.md)。

医生手机端入口为 `/mobile`（工作站顶部“手机端”会新窗口打开；`mobile.` 域名根路径直接进入手机端），沿用同一登录、患者授权与后端数据。手机端按“患者 → 查房录入/录音 → 整理草稿 → 分段编辑 → 审查与查体对照 → 我的病历”组织，包含患者搜索筛选、既往病历对照、影像分析入口、审查提示和确认签署；桌面工作站不受影响。移动端录音同样要求 localhost 或 HTTPS。

自动补全的候选优先使用当前就诊采纳记忆和可选指南短语 Trie，未命中时通过 Responses 文本模型生成；灰色续写由模型生成并核对来源。候选最多等待 3 秒，续写在继续输入时立即取消。未配置模型时仍可编辑；事实整理会透明地使用原文规则。配置、接口和公开病例评估方法见[自动补全说明](docs/autocomplete.md)。

生成草稿时会清理明确语气词和口语称谓，并结合本地知识库与现有联网术语检索核对疑似识别误词。书写页和审查页展示原文、整理后文字、引用及待核对项；原始转写和来源事实保留。配置和实现范围见[病历术语与书写规范化](docs/document-normalization.md)。升级执行 `python -m alembic upgrade head`，迁移 `j0k1l2m3n4o5` 为生成记录新增规范化留档字段。

## 快速启动：Windows 本地测试

要求 Python 3.12+、Node.js 22.12+、FFmpeg（包含 libopus）、ffprobe。前端面向新版 Chrome、Firefox、Safari 和 Edge；录音只能在 localhost 或 HTTPS 上运行。本地模式使用 SQLite 和独立轮询 Worker，无需安装 Redis、Docker 或 GPU。macOS、Linux 的启动方式与验证范围见[跨平台说明](docs/browser-compatibility.md)。

在项目根目录打开 PowerShell：

```powershell
py -3.12 -m venv .venv
Set-Location backend
..\.venv\Scripts\python.exe -m pip install -r requirements.lock
..\.venv\Scripts\python.exe -m pip install -e . --no-deps
Copy-Item .env.example .env
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m app.cli seed-demo
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

另开两个终端，分别运行后台任务与前端：

```powershell
# 项目根目录，终端 2
Set-Location backend
..\.venv\Scripts\python.exe -m app.cli worker
```

```powershell
# 项目根目录，终端 3
Set-Location frontend
npm ci
npm run dev
```

访问 <http://127.0.0.1:5173>。测试账号 `doctor`、`other`、`admin` 的密码均为 `demo-change-me`。doctor 只拥有神经外科测试患者，other 只拥有外科测试患者；管理员具有全院测试数据权限。演示数据全部为虚构记录，需显式导入，生产配置禁止导入。

测试版配置默认使用百炼北京地域的 `qwen3-asr-flash` API，无需本地 GPU。在 `backend/.env` 填写 `ASR_API_KEY` 后重启 API 和 Worker。缺少密钥时，页面显示配置提示，录音仍会保存并可回听；识别任务明确失败，不生成演示转写。完整配置见[语音 API 说明](docs/asr-api.md)。

需要完全离线测试流程时可显式设置 `ASR_PROVIDER=demo` 并重启；该模式只输出带演示标记的合成文本，不识别实际录音。

首次安装完成后，也可从项目根目录运行 `./scripts/start-dev.ps1`，后台启动 API、Worker 和前端；需要重新安装依赖时添加 `-InstallDependencies`。`./scripts/stop-dev.ps1` 根据进程 ID、启动时间和程序路径停止本脚本启动的进程，日志保存到 `work/`。

切换分支后使用 `./scripts/start-dev.ps1 -Restart`：即使找不到原终端或启动记录，也会按项目路径、进程树与启动 nonce 恢复停止本项目服务，再启动当前分支。仅停止也可运行 `./scripts/stop-dev.ps1 -Recover`。启动前检查端口，若其他项目占用端口则报告端口和 PID；新服务退出时报告对应日志位置。

## 测试流程

1. 登录，查询并选择患者，点击“新建病历”。
2. 在右侧书写页展开“录音、回听与转写核对”，点击“开始录音”并允许麦克风。观察计时、已保存块数与待上传量。
3. 录音时患者、查房和录音选择被锁定。停止采集后，剩余上传完成才提交音频清单。
4. Worker 校验音频，生成可回听资产，并异步识别。等待状态显示完成。
5. 保留 ASR 原文，在人工修订框修改并保存。逐项回听确认差异，再确认当前版本。
6. 填写口述输入，或直接使用本次已确认转写，点击“整理本次记录”抽取来源事实并生成草稿。
7. 点击“进入编辑”核对中央正文，编辑模式提供自动补全；点击“完成并审查”保存并打开审查，再点击“完成本次编辑”保存确认版。确认版可在版本窗口下载或通过顶部按钮打印。转写排队期间可以开始下一位患者的查房。

旧四步页面、独立词表管理、分步抽取和快照生成路径已清理，具体移除及保留范围见[历史功能清理记录](docs/legacy-cleanup.md)。

“音频校验完成”表示服务器文件已就绪；播放器成功读取时长后才显示“回放已就绪”。如果播放器显示 0:00 / 0:00、加载超时或错误，点击“重试回放”重新加载音频。登录失效时会提示在顶部续登录后重试；回放重试不会重新识别或修改录音。片段回听按钮在播放器加载完成前禁用。

断网后上传会指数退避重试。待上传内存接近 2 MiB 时自动停止采集，保留页面可继续上传；刷新页面会丢失尚未上传的缓存。登录失效时可在同一页面使用原账号“续登录”后重试。中断段显示已收到的字节与块数，只有完整音频通过校验才会识别。切到后台或麦克风断开会结束当前段；不会自动开始下一段。单段最多 60 分钟。

## 录音参数

前端统一使用 AudioWorklet 采集与 Worker 中的 WebAssembly/libopus 编码。依赖固定为 `libopus-wasm@0.4.1`，内置 `libopus 1.6.1`；WASM 随前端打包，不依赖 CDN、本机编译器、WebCodecs、SharedArrayBuffer 或 COOP/COEP。

| 参数 | 值 |
| --- | --- |
| 编码与容器 | Opus / Ogg |
| 目标码率 | 64,000 bit/s，CBR |
| 语音模式 | libopus `OPUS_APPLICATION_VOIP`、`OPUS_SIGNAL_VOICE` |
| 声道 | 单声道 |
| 采集速率 | 优先 48 kHz；兼容设备实际 44.1 kHz 等速率 |
| Opus 编码与时间基准 | 重采样为 48 kHz |
| 帧长 | 20 ms |
| 上传 | 约每 5 秒一个块，每块 SHA-256 与顺序编号 |
| ASR 输入 | Worker 解码为 16 kHz、16 bit、单声道 PCM |

浏览器按实际能力检查麦克风、AudioWorklet、Worker 和 WebAssembly，不检查浏览器名称或原生 Opus 编码参数。设备采样率不同，由流式抗混叠重采样器转换；停止时补齐编码器延迟并用 Ogg 结束页裁剪至实际时长。编码队列超过两秒时停止并保存，上传缓冲仍有独立上限。

码率为编码载荷目标值，Ogg/HTTP 的头部会增加少量传输开销。64 kbps 约 8 KB/s，每小时约 28.8 MB；1000 路连续上传约 64 Mbps、8 MB/s、28.8 GB/h，不包含重传、复制和协议开销。

上传块按字节拼接为同一个 Ogg 流，块不等于独立录音段或识别切片。后端验证块校验和、Ogg 页 CRC、流序列、结束页、Opus 单声道及实际解码时长。语音优化选项无法仅凭文件头反推，参数由经过检查的前端编码器设置。原始编码音频保留，不进行二次有损压缩。

校验后同时生成 WebM 兼容回放文件，FFmpeg 使用 `-c:a copy` 保留每个 Opus 数据包。播放器优先 Ogg，不支持或解码失败时切换 WebM；两种容器均经过原来的权限、Range 和保留策略。当前存储同时保留上传块、原始 Ogg 和 WebM，长期磁盘预算约为编码载荷的三倍，另计临时 PCM。升级前的录音没有 WebM 时，可点击“重新转写”补齐文件。

生产 CSP 需要允许 `'wasm-unsafe-eval'`，已写入 `frontend/nginx.conf`；仅允许 WASM 编译。第三方许可随构建保存在 `THIRD_PARTY_NOTICES.txt`。

## 语音识别 API（测试版默认）

在 `backend/.env` 配置：

```dotenv
ASR_PROVIDER=qwen_flash
ASR_MODEL=qwen3-asr-flash
ASR_API_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
ASR_API_KEY=在本机填写北京地域的百炼密钥
ASR_LANGUAGE=auto
ASR_API_SLICE_SECONDS=60
ASR_API_TIMEOUT_SECONDS=120
ASR_API_ENABLE_ITN=false
```

保存后在项目根目录运行 `./scripts/start-dev.ps1 -Restart`。密钥仅由后端读取，也支持 `DASHSCOPE_API_KEY`；识别请求会将录音分段发送至所配置的百炼服务。已有的演示转写保留，点击“重新转写”创建新的 API 识别版本。

浏览器仍采集 Opus / Ogg、64 kbps、语音优化音频。Worker 解码为 WAV 后按 60 秒分段调用；时长可设为 1–180 秒，避免超过 API 的单次输入限制。该模型的官方协议为 Chat Completions 语音请求，单独封装于 ASR 适配器；文本模型继续使用各自协议配置。API 不提供逐字时间戳，回听定位为音频分段起点。详见[配置、限制及故障处理](docs/asr-api.md)。

## 本地 Qwen3-ASR（可选）

在独立 Worker 环境安装 `pip install -e '.[asr]'`，配置 backend/.env：

```dotenv
ASR_PROVIDER=qwen
ASR_MODEL=/models/Qwen3-ASR-1.7B
ASR_ALIGNER=/models/Qwen3-ForcedAligner-0.6B
ASR_DEVICE=cuda:0
ASR_LANGUAGE=Chinese
```

从官方发布预先下载模型到院内磁盘；离线运行设置 `HF_HUB_OFFLINE=1`，并使用本地路径。模型只在 Worker 第一次识别时加载，API 不加载 GPU 模型。适配器采用官方 `qwen_asr.Qwen3ASRModel.from_pretrained` 与 `transcribe(return_time_stamps=True)`，安装包固定为 `qwen-asr==0.0.6`。每次最多处理 240 秒，保持在强制对齐模型的长度范围内，时间戳累加为录音的绝对时间。固定切片边界可能截断词句，临床试点前需要增加语音活动检测并评测识别准确率。

实际 GPU 推理未纳入无 GPU 的本地测试。界面区分原始识别、词典建议、人工修订和确认。术语建议仅有演示词典，医学词典/纠错模型通过 `CorrectionProvider` 替换；任何建议都不会覆盖原文。第一版保守地要求所有文本差异逐项确认，确认绑定修订 ID，下一次修改必须重新确认。

## Docker Compose（PostgreSQL / Redis / Celery）

```powershell
Copy-Item .env.example .env
docker compose up --build -d
docker compose exec api python -m app.cli seed-demo
```

Compose 的语音密钥填写在项目根目录 `.env` 的 `ASR_API_KEY`，与本地脚本使用的 `backend/.env` 分开；修改后运行 `docker compose up -d --force-recreate api worker`。

访问 <http://localhost:8080>。数据库和 Redis 不映射主机端口，API、Worker 共用私有音频卷。数据库迁移在 API 启动前完成。开启 GPU 识别需在根目录 `.env` 设置 `ASR_PROVIDER=qwen`、本地 `ASR_MODEL` 路径和 `ASR_LANGUAGE=Chinese`，并使用具备 NVIDIA Container Toolkit 的环境：

```powershell
docker compose -f compose.yml -f compose.qwen.yml up --build -d
```

院内部署通过 HTTPS 反向代理，将 `APP_ENV=production`、`COOKIE_SECURE=true`，同时设置实际 `TRUSTED_ORIGINS`、PostgreSQL、真实 ASR 与用户数据。生产配置拒绝 SQLite 和 demo ASR。真实医院身份系统与 HIS/EMR 尚需接入：`identity` 是本地账号实现，`hospital_integration` 提供统一适配契约与演示同步器。只有科室和患者授权同时匹配才允许访问；具体管床授权由医院同步适配器写入。

## 模块与扩展

```text
backend/app/
  core/                  配置、数据库会话、错误处理
  modules/
    identity/            账号、HttpOnly 会话、超时、登录限流
    hospital_integration/医院接口契约与演示适配器
    patients/            患者、住院与授权查询
    rounds/              查房会话、版本化文本输入、幂等创建、查房结束
    recordings/          绑定、采集状态、心跳、数据库录音锁
    audio/               分块、共享存储适配器、校验、授权回放
    transcription/       数据库任务、租约、Celery、ASR、不可覆盖的原文
    review/              术语建议、修订版本、差分、逐项确认
    clinical_facts/      本次文本/确认转写的待核对事实、不可变快照
    documents/           事实模板草稿、修订、确认版本、授权导出
    completion/          候选词、灰色续写、超时与取消、采纳反馈
    text_model/          事实模板与 OpenAI Responses 适配器
    knowledge/           指南检索代理、术语回退与结果缓存
    pdf检索/             独立指南检索服务（硅基流动 bge-m3 API + BM25 + RRF + 父块回溯）
    pdf分块/             指南 PDF 分块流水线与切块数据
    audit/               操作审计
frontend/src/audio/      采集、Opus 编码、Ogg 封装、重传队列
frontend/src/workstation/三栏界面、查房流程、分章节编辑与版本窗口
```

模块访问其他业务数据通过服务接口。任务 ID 持久化在上传完成的同一个数据库事务中；后台扫描器从数据库投递到 Celery，投递失败或 Redis 重启后重新扫描。Worker 原子领取任务，续租并使用令牌阻止过期 Worker 保存结果。普通任务和 ASR 使用 control/asr 两个队列，GPU 默认一次只执行一个任务，失败最多自动尝试三次；录音与原始转写不会被重试覆盖。

扫描间隔 15 秒，默认最多预投递 8 个排队任务，未启动任务在 5 分钟后可以重投；重复投递由数据库领取令牌消除重复结果。长时间积压保存在 PostgreSQL，调度参数 `TASK_DISPATCH_LIMIT`、`TASK_REDELIVERY_SECONDS` 可按 GPU Worker 数量与队列延迟调整。Beat 调度器运行一个实例。

音频保留策略由院方确定，不默认定期删除。操作员可执行 `python -m app.cli purge-audio --older-than-days 天数` 预览清单；追加 `--apply` 才执行音频文件清理。程序先持久化清理标记、停止回放和新转写，再删除对应文件；处理中的任务跳过，重复执行可恢复未完成清理。仅清理音频文件，患者、文本版本和审计记录保留。

## 负载与测试

API 无进程内会话/录音锁，可以运行多个副本。患者查询分页，数据库连接池默认每进程 `10 + 5`，所有 API 与 Worker 进程的最大连接数必须合计。生产并发一致性由 PostgreSQL 的行锁和唯一约束控制。SQLite 只用于单机开发。

1000 用户稳定性仍需在目标硬件进行独立压测。队列能可靠保存任务，不能保证 GPU 识别完成时间。另需验证 PostgreSQL、Redis、共享存储的冗余、备份恢复、容量和任务积压监控；当前 Compose 为单机测试配置。

```powershell
# backend
..\.venv\Scripts\python.exe -m pip install -e '.[dev]'
..\.venv\Scripts\python.exe -m pytest -q
..\.venv\Scripts\python.exe -m ruff check app tests
..\.venv\Scripts\python.exe -m alembic check
# frontend
npm run build
npm test
npm run test:e2e
```

端到端测试默认运行 Chromium、Firefox、WebKit；先执行 `npx playwright install chromium firefox webkit`（Linux 可使用 `npx playwright install --with-deps`）。可通过 `--project=firefox` 只测试一个内核，设置 `E2E_BROWSER_CHANNEL=msedge` 可使用本机 Edge。测试统一禁用原生 AudioEncoder，验证真实 WASM 编码。Chromium/Firefox 使用浏览器测试麦克风，覆盖断网、上传、FFmpeg 校验、回听和修订；Windows WebKit 没有采集 API，以 PCM 驱动真实 Worker，验证上传、兼容回放 HTTP 响应和修订，不断言该环境的实际声音采集或播放。macOS/Linux 的 WebKit 使用虚拟音频流验证采集路径。数据单独写入 `work/`。PostgreSQL 并发测试需指定测试专用 `TEST_POSTGRES_URL`，不要指向包含真实数据的数据库。

限制子进程管理的执行环境可先按 `frontend/playwright.config.ts` 的环境变量单独启动 `python -m app.devserver` 和 Vite，再设置 `E2E_EXTERNAL_SERVERS=1` 运行端到端测试。此模式由调用方负责停止测试服务；请保留其中的独立 `work/e2e.db` 和 `work/e2e-audio` 配置，不要使用日常开发数据库。

为同时保留日常测试页，可将独立测试 API 运行在 8001、Vite 运行在 5174，设置 Vite 的 `API_PROXY_TARGET=http://127.0.0.1:8001`、测试 API 的 `TRUSTED_ORIGINS=http://127.0.0.1:5174`，并设置 Playwright 的 `E2E_BASE_URL=http://127.0.0.1:5174`。端到端用例包含首次回放请求失败、重试恢复、播放进度前进及登录失效提示。

生产资源验证：先执行 `npm run build`，设置 `E2E_PRODUCTION=1` 再执行端到端测试，测试服务改为 Vite preview，并沿用 nginx 的 CSP。可同时设置 `E2E_API_PORT=8001`、`E2E_BASE_URL=http://127.0.0.1:5175` 使用独立端口。解释器默认按 Windows 的 `.venv/Scripts/python.exe` 或 POSIX 的 `.venv/bin/python` 选择，也可用 `E2E_PYTHON` 指定路径。

负载脚本位于 `backend/load/locustfile.py`：安装 `pip install -e '.[load]'` 后运行 `locust -f load/locustfile.py --host http://localhost:8080`，逐步增加到 1000 个虚拟用户。只测试患者查询时可指定 `PatientUser`；短录音集中提交使用 `AudioBurstUser`，须准备专用账号 CSV（username、password）、`LOAD_ACCOUNTS_CSV`、`LOAD_AUDIO_OGG` 和准确的 `LOAD_AUDIO_MS`。录音用户必须各用独立账号并具有对应患者权限。该脚本测试短录音提交峰值；1000 路持续录音、存储带宽与 GPU 吞吐仍须分别测量。验收记录 P95、非预期错误率、队列等待时间与恢复时间。

官方接口依据：[libopus WASM](https://libopus-wasm.dev/encoding.html)、[libopus 编码接口](https://opus-codec.org/docs/opus_api-1.5/group__opus__encoder.html)、[Ogg/Opus 封装](https://www.rfc-editor.org/rfc/rfc7845)、[Qwen3-ASR](https://github.com/QwenLM/Qwen3-ASR)、[FFmpeg libopus](https://ffmpeg.org/ffmpeg-codecs.html#libopus-1)。
