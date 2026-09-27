# 智能病历 · Medical Records Copilot

这是根据《病历辅助书写系统开发文档》开始实现的首个原型。当前已具备就诊创建、口述文本/录音入口、临床事件审核、病历草稿生成、事实来源展示、医生编辑与确认，以及“神志 → 清楚/不清”候选词。模型能力通过后端 API 接入。

## 当前状态

**仅供开发和虚构数据演示。** `APP_DEMO_AUTH=true` 使用固定演示医生身份；正式身份认证、院内 EMR 写回和生产级数据库迁移尚未实现。请勿录入真实患者信息或诊室录音。没有模型 API 密钥时，可以手工输入转写与事件，生成只复述已确认事件的演示草稿。

## 目录

```text
backend/      FastAPI、SQLAlchemy、Celery、LangChain 适配、规则与测试
frontend/     React、Ant Design、Tiptap 医生工作台
docker-compose.yml  PostgreSQL、Redis、后端、Worker、前端演示部署
```

## 本地运行

后端已在 Python 3.12 和 Debian 13 的 Python 3.13 上验证。进入 `backend`，复制 `.env.example` 为 `.env`，创建虚拟环境并安装 `requirements.txt`，然后运行：

```bash
uvicorn app.main:app --reload
```

开发配置默认用 SQLite 和内联任务。访问 `http://localhost:8000/docs` 查看接口；也可以运行 `python -m pytest -q` 验证关键流程。

前端需要 Node.js 24。进入 `frontend` 后运行：

```bash
npm ci
npm run dev
```

浏览器访问 `http://localhost:5173`。本地开发服务器会将 `/api` 请求转发到后端。

内存较小的 Debian 虚拟机可以使用 Python 服务和 Nginx 部署，操作与本次验证记录见 [Debian 部署文档](docs/DEBIAN_DEPLOY.md)。

也可以在仓库根目录建立 `.env`（参考 `backend/.env.example`），然后运行 `docker compose up --build`，访问 `http://localhost:8080`。Docker 演示使用 PostgreSQL 与 Redis；如需使用录音或模型抽取，应在 `.env` 配置实际 API 地址、模型名和密钥。

## 模型 API 配置

| 配置项 | 用途 |
|---|---|
| `AI_CHAT_BASE_URL` | 文本模型 OpenAI 兼容接口的服务地址；空值使用集成包默认地址 |
| `AI_CHAT_API_KEY` | 文本模型服务端密钥 |
| `AI_CHAT_MODEL` | 文本模型 ID |
| `AI_ASR_URL` | 语音识别的完整 HTTP 转写端点 |
| `AI_ASR_API_KEY` | 语音识别服务端密钥 |
| `AI_ASR_MODEL` | 语音识别模型 ID |

文本模型使用 LangChain 的 `ChatOpenAI` 适配器和 JSON Schema 结构化输出。服务商需要兼容所用请求格式；实际接入时须用目标 API 验证。语音识别端点需接受 `multipart/form-data` 的 `file` 与 `model`，并返回包含 `text` 的 JSON。两项配置可以指向不同服务商。API 密钥只在后端环境使用。

## 已实现的主要流程

1. 建立演示就诊，录入口述文本，或在配置 ASR API 后录音转写。
2. 配置文本模型后抽取临床事件；也可以在演示模式手工录入有转写原文证据的事件。
3. 医生确认或否决事件。口述不能将检查直接标记为“已下医嘱”。
4. 基于已确认事件生成病历草稿，展示每句来源。无模型密钥的演示草稿逐条复述已确认事件。
5. 医生编辑并保存新版本，查看质控提示，确认草稿。确认不代表写入医院 EMR。

## 下一步

接入试点医院真实身份和 EMR 草稿接口、实现数据库迁移、扩充科室词库与质控规则、完善音频格式适配、接入患者历史数据及语义检索。上线前需完成临床样本评测、权限审计和院方验收。
