# 智写病历 · 神外明证

> 当前 `master` 已合入 `end-api`：容器及直接启动检索服务默认使用硅基流动 API（`BAAI/bge-m3`），
> `SILICONFLOW_API_KEY` 放在项目根目录 `.env`。Windows 本地启动脚本默认保留本地嵌入模型。

面向神经外科查房的病历辅助工作站，提供桌面端与手机端。

## 功能

- 患者与住院管理、查房会话、访问授权和操作审计。
- Opus 录音、分块校验与重传、异步转写、回听、人工修订和版本确认。
- 从本次输入和已确认转写抽取来源事实，核对术语、清理口语并按模板生成病历草稿。
- 编辑时提供本地短语候选和带来源核对的模型续写；支持取消过期请求。
- 病历合理性审查、关键查体前后对照、既往病历检索、确认版留档与导出。
- 本地知识库混合检索，以及可配置的影像和文本模型接口。

系统用于辅助书写，模型输出需要医生核对。当前院内身份、HIS/EMR 写回及正式电子签名仍需接入；演示账号和病例不能用于真实诊疗。

## 技术与目录

前端使用 Vue 3、TypeScript、Tiptap 和 Vite；后端使用 FastAPI、SQLAlchemy 和 Alembic。开发模式使用 SQLite 与本地 Worker；Docker 使用 PostgreSQL、Redis 和 Celery。检索服务组合 bge-m3、BM25、RRF 和父子分块。

```text
backend/app/          业务 API、模型适配器和检索服务
backend/migrations/   数据库迁移
backend/tests/        后端测试
backend/evaluation/   公开病例测试集与评估代码
frontend/src/         桌面端、手机端、编辑器与录音代码
frontend/tests/       浏览器端到端测试
scripts/              开发启动、许可清单与源码归档工具
LICENSES/             资源许可和第三方法律材料
```

## 本地启动

需要 Python 3.12+、Node.js 22.12+、FFmpeg、ffprobe 和 tar。录音需要 localhost 或 HTTPS。以下命令从项目根目录执行：

```powershell
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -r backend/requirements.lock
.venv/Scripts/python.exe -m pip install -e ./backend --no-deps
Copy-Item backend/.env.example backend/.env
Set-Location frontend
npm ci
Set-Location ..
./scripts/start-dev.ps1 -InstallDependencies
```

访问 <http://127.0.0.1:5173>，手机端访问 `/mobile`。本地脚本自动迁移数据库并导入虚构演示数据；账号为 `doctor`、`other`、`admin`，初始密码均为 `demo-change-me`。

重启使用 `./scripts/start-dev.ps1 -Restart`，停止使用 `./scripts/stop-dev.ps1 -Recover`。运行日志和开发数据位于被 Git 忽略的 `work/`。

更新代码后如有新增依赖，使用 `./scripts/start-dev.ps1 -InstallDependencies -Restart` 同步环境。普通启动会在准备检索和重启服务前检查 API 和 Worker 的导入依赖，安装模式则在更新依赖后检查；缺少依赖时直接显示导入错误。等待就绪期间若进程退出，会立即报告对应服务及日志；进程仍在运行但探测超时，则保留最后一次探测错误。

Windows 本地启动同时启用指南检索服务（8077），并将 `backend/.env` 的 `PDF_RETRIEVAL_URL` 同步到本地地址。首次使用 `-InstallDependencies` 会在 `work/rag-venv/` 安装独立检索依赖；也可设置 `RAG_PYTHON` 使用已安装依赖的解释器。缺少索引时自动从现有知识分块构建，首次可能下载 bge-m3 模型到 `work/huggingface/`（可用 `HF_HOME` 指定其他缓存），耗时较长。后续启动复用环境和索引。依赖缺失、索引构建失败或实际搜索失败会明确报错；启动成功前会执行一次检索验证。检索日志位于 `work/rag.stdout.log` 和 `work/rag.stderr.log`。

本地启动默认 `RAG_EMBEDDING_PROVIDER=local`，安装 `requirements-local.txt` 的本地模型依赖；如需使用远程嵌入，在启动终端设置 `$env:RAG_EMBEDDING_PROVIDER='siliconflow'` 并配置 `SILICONFLOW_API_KEY`。两种编码方式的向量缓存独立；切换编码方式后需重建索引。

macOS/Linux 可用 `python3 -m venv .venv`、`.venv/bin/python` 安装同一依赖，然后分别从 `backend/` 运行 `python -m alembic upgrade head`、`python -m app.cli seed-demo`、`python -m uvicorn app.main:app --port 8000`、`python -m app.cli worker`；从 `frontend/` 运行 `npm run dev`。

## 模型与知识库

配置示例位于 `backend/.env.example`，复制后的 `.env` 只保存在本机。

| 能力 | 配置 |
| --- | --- |
| 百炼语音转写 | `ASR_PROVIDER=qwen_flash`，设置 `ASR_API_KEY` 或 `DASHSCOPE_API_KEY` |
| 本地 Qwen ASR | 安装 `pip install -e './backend[asr]'`，设置 `ASR_PROVIDER=qwen`、本地模型路径和 `ASR_DEVICE` |
| 文本模型 | 设置 `TEXT_MODEL_PROVIDER=http`、`TEXT_MODEL_BASE_URL`、`TEXT_MODEL_NAME`、`TEXT_MODEL_API_KEY` 与协议 |
| 自动补全 | 当前远程补全要求 `TEXT_MODEL_PROTOCOL=responses`；病历整理还支持 `chat` |
| 知识库服务 | 设置 `PDF_RETRIEVAL_URL`；检索依赖见 `backend/app/modules/pdf检索/requirements.txt` |
| 本地术语备用检索 | `DOCUMENT_LOCAL_KNOWLEDGE_PATH` 指向有使用权的 JSONL 文件或目录 |

未配置文本模型时仍可编辑，并按明确的规则整理原文。术语联网核对默认只发送经过过滤的短医学术语；录音和病历是否发送外部 API 取决于部署配置。

模型权重和外部服务分别适用上游许可证或服务条款，详见 [第三方声明](THIRD_PARTY_NOTICES.txt)。知识库中的 `data.jsonl` 包含明确的出版社版权标记，仅保留为本地资料，不随开源分发；资源许可范围见 [资源清单](LICENSES/resources.json)。

## Docker

```powershell
Copy-Item .env.example .env
# 在根目录 .env 中设置 POSTGRES_PASSWORD、ASR_API_KEY 等配置
docker compose up --build -d
docker compose exec api python -m app.cli seed-demo
```

访问 <http://localhost:8080>。可选 GPU Worker 使用 `docker compose -f compose.yml -f compose.qwen.yml up --build -d`，需要合适的 NVIDIA 容器环境。检索索引首次需要构建：

```sh
docker compose exec rag python scripts/build_index.py
```

生产部署需使用 HTTPS、真实账号与患者授权，将 `APP_ENV=production`、`COOKIE_SECURE=true` 和 `TRUSTED_ORIGINS` 配置为实际环境，并使用 PostgreSQL。当前 Compose 是单机配置，并发容量和故障恢复应在目标硬件验证。

Windows Server 2022 原生部署（IIS、PostgreSQL、Windows 服务）参见 [部署手册](docs/windows-server-2022.md)。
已初始化的云端测试站点支持 `scripts/publish-test.ps1` 一键发布；首次 SSH 公钥及本地/服务器配置见手册的“云端测试版本的一键发布”。

## 测试

```powershell
.venv/Scripts/python.exe -m pip install -e './backend[dev]'
.venv/Scripts/python.exe -m pytest backend/tests -q
.venv/Scripts/python.exe -m unittest discover -s scripts/tests -p 'test_*.py'
node --test scripts/tests/package-source.test.mjs frontend/scripts/generate-third-party-notices.test.mjs
Set-Location frontend
npm test
npm run build
npx playwright install chromium firefox webkit
npm run test:e2e
```

公开病例测试集保留逐例 CC BY 授名和改编说明。PostgreSQL 并发测试需要独立测试库 `TEST_POSTGRES_URL`；负载测试入口为 `backend/load/locustfile.py`。

## 版权与分发

Copyright © 2026 SteveYu000, happiness-hash and all contributors.

- 原创代码及明确声明的自有资源使用 [AGPL-3.0-only](LICENSE)，完整范围和例外见 [COPYRIGHT](COPYRIGHT)。
- 第三方依赖、改编图标、公开病例和模型保留原许可证。
- 前端启动和构建会生成依赖声明以及 `/source.tar.gz` 对应源码下载；桌面产品说明和手机端提供许可证、第三方声明及源码入口。重新部署修改版时应同时更新源码包。
- 更新前端依赖后运行 `node frontend/scripts/generate-third-party-notices.mjs`；后端运行 `.venv/Scripts/python.exe scripts/generate_python_notices.py`。在安装可选依赖或构建镜像的实际环境中，用 `--all-installed --output-dir 目录` 重新生成完整安装清单。
- 分发容器还需保留系统软件的版权信息，并履行实际安装的 FFmpeg、LGPL 组件等对应源码和再链接义务。Python/npm 清单不替代操作系统及原生库清单。

项目仓库：<https://gitee.com/steveyu000/medical-records-copilot>。
