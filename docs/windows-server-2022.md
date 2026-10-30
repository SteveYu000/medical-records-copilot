# Windows Server 2022 原生部署

适用环境：Windows Server 2022，无 Linux 虚拟机。以下命令在目标服务器执行，部署路径示例为 `C:\Apps\MedicalRecordsCopilot`，业务数据放在 `C:\ProgramData\MedicalRecordsCopilot`，访问域名示例为 `medical.example.test`。请替换域名、密码、模型接口和密钥。本文是操作手册，未在目标服务器执行安装或验收。

## 运行结构

| 组件 | 运行方式 | 监听/存储 |
| --- | --- | --- |
| 前端 | IIS 托管 `frontend/dist` | HTTPS 443 |
| API | Uvicorn，由 Windows 服务托管 | `127.0.0.1:8000` |
| 后台任务 | `python -m app.cli worker`，单实例 Windows 服务 | PostgreSQL 任务记录；处理转写和周期审查 |
| 指南检索 | 独立 Python 环境，由 Windows 服务托管 | `127.0.0.1:8077` |
| 数据库 | PostgreSQL 17 Windows 服务 | 本机 5432 |

采用 `TASK_MODE=local` 和 `CACHE_ENABLED=false`，这条路径不依赖 Redis。Celery 官方不支持 Windows；Docker Desktop 官方也不支持 Windows Server。当前 `compose.yml` 使用 Linux 镜像，不直接用于这条原生部署路径。

`scripts/start-dev.ps1` 用于开发，会执行演示数据导入；`deploy/start-server.ps1` 则硬编码了旧目录，并通过后台进程启动服务。正式运行使用下面的服务托管方式。

## 1. 安装软件并准备发布版本

在服务器安装：Python 3.12 x64（所有用户可用）、Node.js 24、Git、FFmpeg/ffprobe、PostgreSQL 17、IIS 静态内容功能、URL Rewrite 和 Application Request Routing（ARR）。确认命令行中可以使用 `py`、`node`、`npm`、`git`、`tar`。

Windows 服务包装器使用 [WinSW 官方发行版](https://github.com/winsw/winsw/releases)。下面的 XML 示例按 WinSW 2.x 文档编写；选择兼容该配置的发行版，并保留其版本及校验信息。

先把当前修改提交为确定的发布版本，或制作对应源码发布包，再将该版本放到服务器。服务器执行 `git clone` 不会包含开发机尚未提交的修改。不要复制开发机的 `.venv`，在服务器重新创建环境。

```powershell
Set-Location C:\Apps\MedicalRecordsCopilot
$projectRoot = (Get-Location).Path
$backendPython = Join-Path $projectRoot '.venv\Scripts\python.exe'
$ragPython = Join-Path $projectRoot 'work\rag-venv\Scripts\python.exe'

py -3.12 -m venv .venv
& $backendPython -m pip install -r backend\requirements.lock
& $backendPython -m pip install -e .\backend --no-deps

py -3.12 -m venv work\rag-venv
& $ragPython -m pip install -r backend\app\modules\pdf检索\requirements.txt

npm --prefix frontend ci
npm --prefix frontend run build
```

每一步退出码应为 0。保留完整的 `frontend/dist`，其中包括录音 Worker、许可证及对应源码下载文件。Node.js 仅用于构建，网站运行由 IIS 提供。

## 2. 配置 PostgreSQL 和应用环境

使用 PostgreSQL 安装器或 pgAdmin 创建普通业务账号 `medical` 和由它拥有的数据库 `medical`；应用不使用 `postgres` 超级用户账号。数据库仅供本机应用访问。

将 `backend/.env.example` 复制为 `backend/.env`，至少修改以下项目：

```dotenv
APP_ENV=production
DATABASE_URL=postgresql+psycopg://medical:REPLACE_WITH_URL_ENCODED_PASSWORD@127.0.0.1:5432/medical
STORAGE_ROOT=C:/ProgramData/MedicalRecordsCopilot/audio
TASK_MODE=local
CACHE_ENABLED=false
COOKIE_SECURE=true
TRUSTED_ORIGINS=https://medical.example.test
PDF_RETRIEVAL_URL=http://127.0.0.1:8077
FFMPEG_BIN=C:/Tools/ffmpeg/bin/ffmpeg.exe
FFPROBE_BIN=C:/Tools/ffmpeg/bin/ffprobe.exe
ASR_PROVIDER=qwen_flash
ASR_API_KEY=REPLACE_WITH_YOUR_KEY
```

数据库密码含 `@`、`:`、`/`、`#` 等字符时，需要在连接串内进行 URL 编码。域名包含实际 HTTPS 端口时，`TRUSTED_ORIGINS` 也要包含该端口；多个地址用逗号分隔，不加空格或结尾斜杠。

根据已有可用配置填写 `TEXT_MODEL_*`、`MODEL_REVIEW_ENABLED` 和 `RADAR_*`。要开启文本模型调用，需设置 `TEXT_MODEL_PROVIDER=http`；自动补全要求支持 Responses 协议的接口及 `TEXT_MODEL_PROTOCOL=responses`。只支持 Chat Completions 的接口可以用于相应的整理/审查路径，不能据此认定自动补全已启用。

在项目根目录新建 `.env`，配置检索服务：

```dotenv
RAG_EMBEDDING_PROVIDER=siliconflow
SILICONFLOW_API_KEY=REPLACE_WITH_YOUR_KEY
SILICONFLOW_BASE_URL=https://api.siliconflow.cn/v1
SILICONFLOW_EMBEDDING_MODEL=BAAI/bge-m3
RAG_STORE_DIR=C:/ProgramData/MedicalRecordsCopilot/rag-store
```

上面使用 API 嵌入模式，对应检索模块的 `requirements.txt`。如果选择本地模型，则改用 `requirements-local.txt`、配置 `RAG_EMBEDDING_PROVIDER=local` 和持久模型缓存，并评估实际内存占用。两种模式切换时在目标服务器重新构建索引。

`RAG_STORE_DIR` 必须是固定的纯 ASCII 路径。模块名称含中文，未配置时 Chroma/Kùzu 在 Windows 上可能退回系统临时目录；服务账号与交互账号的临时目录也不同。

两个 `.env` 文件仅授予管理员及应用服务账号读取权限，不放入 IIS 站点目录。

## 3. 初始化数据库、账号及知识库

以下沿用第 1 步的 `$projectRoot`、`$backendPython`、`$ragPython`。创建数据目录：

```powershell
New-Item -ItemType Directory -Force -Path `
  C:\ProgramData\MedicalRecordsCopilot\audio, `
  C:\ProgramData\MedicalRecordsCopilot\rag-store, `
  C:\ProgramData\MedicalRecordsCopilot\logs | Out-Null

Push-Location (Join-Path $projectRoot 'backend')
try {
    & $backendPython -m alembic upgrade head
    # 上一步成功后再创建账号；密码通过交互提示输入。
    & $backendPython -m app.cli create-user admin --name 管理员 --department 神经外科 --role admin
} finally { Pop-Location }
```

不要在生产库运行 `seed-demo`。当前模拟测试 SQLite 库与生产 PostgreSQL 库独立，修改连接串不会自动迁移旧数据。

把有使用权的知识库分块资料放入 `backend/app/modules/pdf分块/父子分块算法（最终)/output`，或修改检索模块 `config.json` 的 `chunk_source`。部分本地资料不随源码仓库分发，需要单独准备。

```powershell
Push-Location (Join-Path $projectRoot 'backend\app\modules\pdf检索')
try {
    & $ragPython scripts/build_index.py
} finally { Pop-Location }
```

确认建库成功，再启动检索服务。建库和服务运行必须使用相同的检索配置和 `RAG_STORE_DIR`。

## 4. 注册三个 Windows 服务

将 WinSW x64 可执行文件分别复制为以下三个文件，与同名 XML 放在 `C:\Apps\MedicalRecordsCopilot\services` 中：

- `medical-api.exe` / `medical-api.xml`
- `medical-worker.exe` / `medical-worker.xml`
- `medical-rag.exe` / `medical-rag.xml`

`medical-api.xml` 示例：

```xml
<service>
  <id>MedicalRecordsApi</id>
  <name>Medical Records API</name>
  <description>Medical Records Copilot API service.</description>
  <executable>C:\Apps\MedicalRecordsCopilot\.venv\Scripts\python.exe</executable>
  <arguments>-m uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1</arguments>
  <workingdirectory>C:\Apps\MedicalRecordsCopilot\backend</workingdirectory>
  <env name="PYTHONUTF8" value="1" />
  <env name="PYTHONUNBUFFERED" value="1" />
  <startmode>Automatic</startmode>
  <delayedAutoStart>true</delayedAutoStart>
  <hidewindow>true</hidewindow>
  <stoptimeout>60 sec</stoptimeout>
  <onfailure action="restart" delay="10 sec" />
  <logpath>C:\ProgramData\MedicalRecordsCopilot\logs\api</logpath>
  <log mode="roll-by-size">
    <sizeThreshold>10240</sizeThreshold>
    <keepFiles>8</keepFiles>
  </log>
  <serviceaccount>
    <domain>NT AUTHORITY</domain>
    <user>LocalService</user>
  </serviceaccount>
</service>
```

复制该 XML，再按表修改另外两个服务。每个服务使用独立 `id`、`name`、日志子目录：

| 文件 | id | executable | arguments | workingdirectory |
| --- | --- | --- | --- | --- |
| `medical-worker.xml` | `MedicalRecordsWorker` | `C:\Apps\MedicalRecordsCopilot\.venv\Scripts\python.exe` | `-m app.cli worker` | `C:\Apps\MedicalRecordsCopilot\backend` |
| `medical-rag.xml` | `MedicalRecordsRag` | `C:\Apps\MedicalRecordsCopilot\work\rag-venv\Scripts\python.exe` | `-m uvicorn api:app --host 127.0.0.1 --port 8077` | `C:\Apps\MedicalRecordsCopilot\backend\app\modules\pdf检索` |

使用 `LocalService` 时，为它授予代码、Python 安装目录、虚拟环境和 `.env` 的读取/执行权限；授予音频、日志、`RAG_STORE_DIR` 以及检索模块 `index`、`uploads`、`data` 目录修改权限。这些目录先创建，再配置 NTFS 权限。IIS 应用池只需读取 `frontend/dist`。

以管理员身份在服务目录运行：

```powershell
Set-Location C:\Apps\MedicalRecordsCopilot\services
./medical-rag.exe install
./medical-api.exe install
./medical-worker.exe install
./medical-rag.exe start
./medical-api.exe start
./medical-worker.exe start
```

PostgreSQL 应先就绪。可在服务属性中配置实际 PostgreSQL 服务名作为依赖；名称以服务器 `Get-Service *postgres*` 的结果为准。首次部署先运行一个 API 实例、一个 Worker、一个检索实例，再根据压测调整。检索模块使用嵌入式数据库，不直接增加多个 Uvicorn Worker。

## 5. IIS 站点、HTTPS 与反向代理

创建独立 IIS 应用池（无托管代码）和站点，物理目录设置为 `C:\Apps\MedicalRecordsCopilot\frontend\dist`。配置真实域名的 HTTPS 443 绑定及受客户端信任的证书，DNS 指向服务器。手机端录音也需要可信的 HTTPS；`COOKIE_SECURE=true` 下使用普通 HTTP 无法完成正常会话。

在服务器级 ARR 的 Server Proxy Settings 中启用代理。为本项目的流式补全配置足够的代理超时，并关闭分块响应缓冲。ARR 设置可能影响服务器上的其他站点，先备份 IIS 配置；具体属性以安装的 ARR schema 为准。ARR 3.x 常用配置为：

```powershell
$appcmd = Join-Path $env:windir 'System32\inetsrv\appcmd.exe'
& $appcmd add backup MedicalRecordsCopilot-BeforeARR
& $appcmd set config -section:system.webServer/proxy /enabled:true /preserveHostHeader:true /timeout:00:10:00 /minResponseBuffer:0 /bufferChunkedResponses:false /commit:apphost
```

在 `frontend/dist/web.config` 写入以下站点配置。前端每次重新构建会清理 `dist`，发布时须重新部署该配置：

```xml
<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <system.webServer>
    <directoryBrowse enabled="false" />
    <httpErrors existingResponse="PassThrough" />
    <urlCompression doDynamicCompression="false" />
    <staticContent>
      <remove fileExtension=".wasm" />
      <mimeMap fileExtension=".wasm" mimeType="application/wasm" />
      <remove fileExtension=".mjs" />
      <mimeMap fileExtension=".mjs" mimeType="text/javascript" />
      <remove fileExtension=".gz" />
      <mimeMap fileExtension=".gz" mimeType="application/gzip" />
    </staticContent>
    <security>
      <requestFiltering><requestLimits maxAllowedContentLength="26214400" /></requestFiltering>
    </security>
    <httpProtocol>
      <customHeaders>
        <remove name="Content-Security-Policy" />
        <add name="Content-Security-Policy" value="default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; connect-src 'self'; media-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'" />
        <remove name="X-Content-Type-Options" />
        <add name="X-Content-Type-Options" value="nosniff" />
      </customHeaders>
    </httpProtocol>
    <rewrite>
      <rules>
        <rule name="Medical API" stopProcessing="true">
          <match url="^api(?:/.*)?$" />
          <action type="Rewrite" url="http://127.0.0.1:8000/{R:0}" appendQueryString="true" />
        </rule>
        <rule name="Vue routes" stopProcessing="true">
          <match url=".*" />
          <conditions logicalGrouping="MatchAll">
            <add input="{REQUEST_FILENAME}" matchType="IsFile" negate="true" />
            <add input="{REQUEST_FILENAME}" matchType="IsDirectory" negate="true" />
          </conditions>
          <action type="Rewrite" url="/index.html" />
        </rule>
      </rules>
    </rewrite>
  </system.webServer>
</configuration>
```

IIS 默认文档设置为 `index.html`。网站保留匿名访问，由应用自己的账号和 Cookie 验证登录。若需要 HTTP 80，配置为跳转到固定的正式 HTTPS 域名。对用户开放 HTTPS 入口，8000、8077 和数据库端口保持内部访问。原始检索接口包含上传和管理功能，不通过 IIS 直接向用户发布。

## 6. 验证、更新与备份

服务器本机验证：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health/ready
Invoke-RestMethod http://127.0.0.1:8077/health
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8077/search `
  -ContentType 'application/json' `
  -Body ([Text.Encoding]::UTF8.GetBytes('{"query":"病历书写","topk":1}'))
```

API 就绪应返回 `ok=true`，检索应返回有效命中。随后从客户端通过 HTTPS 验证登录、`/mobile` 和 `/graph` 路由刷新、录音与回听、转写、病历保存、审查、星图和流式补全。补全应逐步返回内容；若所有内容在最后一起出现，继续排查 ARR/上游代理的缓冲配置。

注销远程桌面及重启服务器后，确认三个应用服务和 PostgreSQL 自动启动，索引仍可检索。

生产模式下，代码禁止导入演示病例和手工创建患者。正式业务需要实现医院适配器，并通过 `hospital_integration/service.py` 的同步逻辑导入患者及医生授权；当前没有可直接配置即用的真实 HIS 接口。管理员登录成功不代表已有患者访问授权。

后台任务的 `local` 模式按单进程轮询处理转写和周期审查。部署前需要按目标并发验证延迟及容量，不能套用 Celery 多队列部署的容量预期。

备份 PostgreSQL（例如 `pg_dump`）、`STORAGE_ROOT`、检索模块 `index/uploads/data`、`RAG_STORE_DIR`、配置及所用知识资料；备份放到另一台机器或独立存储，并验证恢复。更新时进入维护窗口，停止应用服务，保留可回退版本和数据备份，再更新依赖、迁移数据库、构建前端、恢复 `web.config` 并启动服务。索引仅在知识资料或编码模型变更时重建。

## 云端测试版本的一键发布

本地通过 `scripts/publish-test.ps1` 发布当前 Git 提交。脚本用 SSH/SCP 上传经过筛选、带逐文件校验的源码包，由服务器独立构建后切换现有 IIS/WinSW 服务；不要求服务器登录 Gitee。首次仍需通过 RDP 配置 SSH 公钥和第 1～5 节的应用环境。脚本用于更新已经初始化的测试站点，不安装 PostgreSQL、IIS、证书或 WinSW，也不导入测试病例。

也支持现有 Windows Nginx 测试服务器：在本地 `cloud-test.local.json` 设置 `"Runtime": "native"`，服务器 `.deploy/config.json` 使用 `deploy/cloud-test-native.example.json` 的结构。此模式在开发机构建前端并上传成品，因此服务器无需 Node.js 或 IIS；API、Worker、RAG 和 Nginx 由四个 WinSW 服务托管，默认前缀为 `MRCCloud`。WinSW 2.12.0 从官方发行版下载并校验固定 SHA-256。`SourceRoot` 指向旧应用目录，保留其中实际数据库、录音、模型配置和知识索引；首次切换会停用对应旧计划任务，并按可执行路径和启动时间识别、停止本项目旧进程。

原生模式的候选版本使用独立 Python 环境。RAG 依赖沿用服务器既有版本约束，保持 Chroma/Kùzu 索引格式兼容；发布前后核对用户、患者、就诊及病历记录数。运行账号为 LocalService，只为必要的数据、索引和日志目录授予修改权限。服务在退出 SSH/RDP 后继续运行，并设置为随系统自动启动。HTTP/HTTPS 入口按 `TestUrl` 记录；配置下述 `Tls` 后，一键发布会继续保留 HTTPS、证书验证路径和流式代理。

服务器下载 Python 包较慢时，可把匹配 Windows/Python 版本的依赖 wheel 包放在服务器 `.deploy/wheels`。发布器会先验证该缓存是否完整；完整时离线安装，否则自动使用在线来源补齐。缓存应包含后端锁定依赖、按照服务器已有版本约束准备的 RAG 依赖，以及 `setuptools`、`wheel` 构建工具。

### 首次通过 RDP 启用 SSH

在 Windows Server 2022 的管理员 Windows PowerShell 中执行：

```powershell
Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0
Start-Service sshd
Set-Service -Name sshd -StartupType Automatic
Get-Service sshd
Get-NetFirewallRule -Name OpenSSH-Server-In-TCP
```

确认服务为 `Running`、入站规则启用。云服务器安全组还需允许来自开发电脑公网 IP 的 SSH 端口（默认 22）；云安全组与 Windows 防火墙两层都要放行。若服务器由组织管理，使用其批准的远程访问规则。首次安装可能需要从 Windows Update 或组织提供的功能源获取组件。

在开发电脑的项目目录运行：

```powershell
./scripts/setup-cloud-test-ssh.ps1
```

它在 Git 忽略的 `work/cloud-test-ssh` 中生成 Ed25519 密钥，私钥 NTFS 权限仅授予当前用户。已有密钥不会被覆盖。可给私钥设置口令，随后通过 `ssh-agent` 缓存。将生成的 **`authorize-key-on-server.ps1`** 通过 RDP 复制到服务器，在管理员 PowerShell 中运行；该文件仅含公钥，会保留原有授权。

需要无交互的一键发布时，可使用 `./scripts/setup-cloud-test-ssh.ps1 -Unattended` 创建无口令的专用发布密钥，同样通过当前用户专属 NTFS 权限保护；不会覆盖已经存在的密钥。

`Administrator` 属于管理员组，Windows OpenSSH 默认从 `C:\ProgramData\ssh\administrators_authorized_keys` 读取其公钥，放入普通用户的 `.ssh/authorized_keys` 通常不会生效。生成的脚本会设置该文件仅允许 Administrators 和 SYSTEM 访问，并显示服务器主机密钥指纹。

在本地首次连接，替换实际地址，核对上述指纹后接受主机密钥：

```powershell
ssh -i ./work/cloud-test-ssh/id_ed25519 -p 22 Administrator@server.example.test
```

发布命令会严格验证已登记的主机密钥，并使用非交互认证。若私钥有口令，先在本机启动 `ssh-agent`（修改服务启动方式需要本机管理员权限），再在开发终端加载密钥：

```powershell
# 本机管理员终端执行一次：
Set-Service -Name ssh-agent -StartupType Automatic
Start-Service ssh-agent
# 开发终端执行，口令仅在本地输入：
ssh-add ./work/cloud-test-ssh/id_ed25519
```

私钥、口令和服务器密码不写入项目配置或聊天；复制到服务器的只有公钥安装脚本。

### 本地发布配置

复制 `deploy/cloud-test.example.json` 为 `deploy/cloud-test.local.json`，填写服务器地址、SSH 端口、用户名和项目目录；本地文件已被 Git 忽略。`IdentityFile` 支持相对项目根目录的路径，也可使用其他既有私钥的绝对路径；留空则使用 OpenSSH 默认密钥/代理。

```powershell
Copy-Item deploy/cloud-test.example.json deploy/cloud-test.local.json
# 填写后检查 SSH 登录及服务器上的软件、服务、IIS 站点：
./scripts/publish-test.ps1 -Check
```

该检查不修改服务器，不打印 `.env`；也会显示项目进程及常见监听端口，帮助定位旧脚本启动的应用。若本地配置已经填好，不要用示例覆盖它。

### 测试站点配置

为测试版本使用独立项目目录，例如 `C:\apps\medical-records-copilot`，持久数据放到 `C:\ProgramData\MedicalRecordsCopilotTest`。使用独立的测试数据库、IIS HTTPS 域名及 Windows 服务；若同机存在正式站点，分配不同的 API/检索端口。

测试环境可以使用 `APP_ENV=development` 保留测试患者创建和测试数据导入功能，同时为云端 HTTPS 设置 `COOKIE_SECURE=true` 和实际 `TRUSTED_ORIGINS`。这与前文正式业务环境的 `APP_ENV=production` 有区别。初始测试账号改为独立凭据，访问范围限定为测试人员。

数据库、录音、模型缓存、知识库索引、日志及 `.env` 不随每次代码发布覆盖。测试数据只在首次准备或明确要求时导入，发布流程不运行带 `--reset` 的种子命令。

从旧部署直接覆盖时，先读取旧应用实际使用的数据库连接配置并备份数据库，再以原连接配置准备第 1～5 节的新运行环境。代码、启动配置和前端可以覆盖；保留数据库及其原有记录，不执行数据库重置或演示数据重建。即使旧启动脚本包含历史 `end-api` 路径，也以实际运行配置指向的数据库为准。数据库路径的核对用于确保保留正确的数据，不要求沿用旧部署方式。

在服务器项目目录中创建 `.deploy/config.json`，内容参照 `deploy/cloud-test-server.example.json`（首次可通过 RDP 复制该示例）。填写实际 `ProjectRoot`、`IisSite`、`TestUrl`、三个服务名称和 WinSW XML 相对路径。`TestUrl` 要使用服务端可访问、证书受信任的真实 HTTPS 地址。首次站点指向原项目的 `frontend/dist`，完成这次覆盖配置后，后续版本使用同一条发布命令。

若按照前面生产部署示例创建服务，默认名称为 `MedicalRecordsApi`、`MedicalRecordsWorker`、`MedicalRecordsRag`，XML 位于 `services/medical-*.xml`；另建的测试服务需填写自己的名称。脚本会核对服务实际注册的 WinSW 可执行文件及 XML 的服务 ID，禁止凭名称接管其他程序。

前置条件还包括：

- 原项目保留可用的 `.venv`、`backend/.env`、根 `.env`、检索配置/索引和原站点 `web.config`。更新脚本不会把本机密钥或数据库传过去。
- `backend/.env` 使用 `APP_ENV=development`、`TASK_MODE=local`；`PDF_RETRIEVAL_URL` 对应配置中的 `http://127.0.0.1:8077`，端口变更时一并调整。
- `RAG_STORE_DIR` 是服务器上的绝对 ASCII 路径。索引已建好，并能用“病历书写”查询得到至少一条命中。
- `PythonLauncher` 能创建 Python 3.12 环境，SSH 登录后的 PATH 能找到 `npm.cmd`。PostgreSQL 环境须配置可用的 `PgDump`；SQLite 使用 Python 备份接口，无需 pg_dump。
- API、Worker、RAG 的服务账号能读取项目 `.deploy/releases` 下的新版本目录，访问现有数据目录；三个 XML 和 `.env` 的权限按前文配置。根目录及其备份只授予部署人员与相应服务账号必要权限。
- API/RAG 原有进程必须已经停止或由这三个 WinSW 服务托管；脚本不会根据旧 PID 文件杀进程。使用旧 `deploy/start-server.ps1` 的环境应先完成服务化。
- 使用本地嵌入模型时，将 `RagRequirements` 改为 `requirements-local.txt`，模型缓存设置到独立持久目录；普通 API 嵌入模式使用 `requirements.txt`。

### 一键发布

本地修改完成并提交后，在项目根目录执行：

```powershell
./scripts/publish-test.ps1
```

可以使用独立 `cloud-test` 分支；脚本发布当前 `HEAD` 的精确提交，要求工作区干净。默认先执行本地前端单元测试和后端测试，再上传包；服务器执行 `npm ci`、前端构建、独立 API/RAG 虚拟环境安装和导入检查。已有测试通过且无新变化时，可显式使用 `-SkipTests`。

在 VS Code 的“终端 → 运行任务”中也可选择“云端测试：发布当前提交”。仅验证打包、完全不访问服务器时使用：

```powershell
./scripts/publish-test.ps1 -PackageOnly
```

`-PackageOnly` 即使有未提交修改也只导出 `HEAD`，不能用于预览这些修改；新加入的文件需提交后才会进入发布包。Git 记录的环境文件、私钥、数据库、索引、工作目录、依赖目录和未授权本地知识资料仍会被过滤。

服务器按以下顺序更新：

1. 校验包 SHA-256 与逐文件清单，获取项目发布锁，建立 `.deploy/releases/<提交号>-<随机标识>`。
2. 创建独立 API/RAG 虚拟环境，安装依赖、构建前端并生成对应源码/许可证。构建期间现有站点继续运行。
3. 从原项目读取服务配置，将数据库、录音、知识索引和分块来源解析成固定服务器路径；保留原检索配置及 `.env` 权限。原项目 `backend/data` 通过目录联接供新版本缓存等默认路径继续使用。
4. 保留旧 WinSW XML 和 IIS 物理路径，停止测试站点及 Worker/API/RAG，备份 SQLite 或 PostgreSQL，再执行 Alembic 迁移。
5. 将三个 WinSW XML 的 Python 可执行文件和工作目录切换到新版本；统一设置本项目的单实例 API、Worker、RAG 启动参数，保留服务账号、日志、依赖及失败重启策略。IIS 切换到新版本 `frontend/dist`，沿用原站点 `web.config`。
6. 启动服务，检查本机 API/RAG、实际知识检索、可信 HTTPS 页面及代理 API。成功后记录 `.deploy/current.json` 和完整提交号。

发布会短暂停站。构建失败时原服务继续使用；迁移前失败时恢复原来运行的服务及站点。**一旦迁移开始，后续失败会停止测试站点及应用服务，保留日志和备份，不自动切回旧代码或降级数据库。** 这样可避免旧代码继续写入不兼容的新表结构。

日志位于 `.deploy/logs`，数据库备份和旧 XML/IIS 路径位于 `.deploy/backups/<版本>`，代码和独立依赖环境位于 `.deploy/releases/<版本>`。确认数据库迁移兼容性后，可按照备份中的 `previous.json` 恢复旧 XML 与 IIS 物理路径；数据库恢复应单独处理，先保留失败现场。原项目根目录及其中数据路径仍是持久数据来源，应继续保留。

脚本不自动删除旧版本或备份；每个版本保留独立依赖，需定期根据磁盘容量和回退需要人工清理未使用的版本。知识资料或编码模型变化时再单独重建索引，不在普通代码发布时重建。该流程运行稳定后可再接 CI 或 Git 推送事件。

## 原生 Nginx 的 Let’s Encrypt HTTPS

Let’s Encrypt 已支持公网 IPv4/IPv6 证书，无域名时可以直接使用服务器的公网 IP。IP 证书使用 `shortlived` 配置，有效期为 160 小时，必须保持自动续期。官方说明：[IP 与短期证书](https://letsencrypt.org/2026/01/15/6day-and-ip-general-availability/)、[证书配置](https://letsencrypt.org/ca/docs/profiles/)。

已配置服务器采用经过官方 SHA-256 校验的 Lego 4.31.0 Windows 客户端，通过 HTTP-01 验证签发。正式证书位于 `.deploy/tls/production/certificates`，账户密钥和证书私钥保留在服务器。账户目录仅允许管理员和 SYSTEM 访问；LocalService 仅有读取证书目录的权限。客户端可无邮箱注册 ACME 账户。

服务器 `.deploy/config.json` 中将 `TestUrl` 改为实际 HTTPS 地址，并加入：

```json
"Tls": {
  "Enabled": true,
  "RedirectHttp": true,
  "ServerName": "YOUR_PUBLIC_IP_OR_DOMAIN",
  "Port": 443,
  "Certificate": "C:\\apps\\medical-records-copilot\\.deploy\\tls\\production\\certificates\\YOUR_PUBLIC_IP_OR_DOMAIN.crt",
  "Key": "C:\\apps\\medical-records-copilot\\.deploy\\tls\\production\\certificates\\YOUR_PUBLIC_IP_OR_DOMAIN.key"
}
```

80 端口保留 `/.well-known/acme-challenge/`，该路径从稳定的 `.deploy/acme-webroot` 提供文件并对不存在的令牌返回 404；其他 HTTP 请求以 308 跳转到 HTTPS。443 使用正式证书、TLS 1.2/1.3。云安全组与 Windows 防火墙须允许 80/443 入站。首次启用时可临时设置 `RedirectHttp=false`，在验证公网 HTTPS 成功后再开启跳转。

源应用和当前版本的 `backend/.env` 设置 `COOKIE_SECURE=true`、`TRUSTED_ORIGINS=https://实际IP或域名`，然后重启 API。发布流程从源应用读取这些设置，后续更新不会覆盖它们。

`MRCCloudCertificateRenewal` 计划任务以 SYSTEM 每六小时检查续期，调度器附加最多十五分钟随机延迟，失败后五分钟重试，最多三次。续期脚本使用 ACME ARI 与动态续期时间；证书更新后先检查 Nginx，再重新加载证书。计划任务和发布脚本共用发布锁，避免续期与版本切换同时修改运行配置。

服务器管理员 PowerShell 可检查状态或手动执行：

```powershell
Get-ScheduledTaskInfo -TaskName MRCCloudCertificateRenewal
Get-Content C:\apps\medical-records-copilot\.deploy\tls\renew-production-status.json
& C:\apps\medical-records-copilot\.deploy\tls\tools\renew-cloud-test-cert.ps1 `
  -ProjectRoot C:\apps\medical-records-copilot
```

续期日志位于 `.deploy/tls/logs`，状态文件记录是否成功、是否换证及到期时间。签发前已通过 Let’s Encrypt 测试环境验证；测试环境可通过脚本的 `-Staging -Force` 验证续签，避免消耗正式证书签发额度。该选项使用独立账户和证书目录，不替换正式证书。

## 参考

- [PostgreSQL Windows 安装与支持平台](https://www.postgresql.org/download/windows/)
- [IIS URL Rewrite 与 ARR 反向代理](https://learn.microsoft.com/en-us/iis/extensions/url-rewrite-module/reverse-proxy-with-url-rewrite-v2-and-application-request-routing)
- [IIS 静态文件 MIME 配置](https://learn.microsoft.com/en-us/iis/configuration/system.webServer/staticContent/mimeMap)
- [WinSW 2.12 XML 配置](https://github.com/winsw/winsw/blob/v2.12.0/doc/xmlConfigFile.md)
- [Docker Desktop Windows Server 支持情况](https://docs.docker.com/desktop/troubleshoot-and-support/faqs/windowsfaqs/)
- [Celery 支持平台](https://docs.celeryq.dev/en/stable/getting-started/introduction.html)
- [Windows OpenSSH Server 安装与首次使用](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_install_firstuse)
