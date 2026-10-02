# 浏览器与系统兼容

录音流程为：麦克风 → AudioWorklet 单声道 PCM → 模块 Worker → libopus WASM → Ogg → 分块上传。所有浏览器使用相同编码器，64,000 bit/s CBR、20 ms 帧、`OPUS_APPLICATION_VOIP` 和 `OPUS_SIGNAL_VOICE`。原生 AudioEncoder 的缺失或参数差异不会阻止录音。

`libopus-wasm@0.4.1` 内置 libopus 1.6.1，预编译 WASM 内嵌在本地 Worker 资源中，生产 Worker 约 444 kB（未压缩）。首次开始录音等待初始化，15 秒超时会提示并关闭麦克风；初始化失败不会创建空的服务器录音段。无需安装 libopus 本地开发工具，无需共享内存或跨域隔离头。许可随静态资源分发。

## 目标与实际验证范围

| 环境 | 实现支持 | 本次验证 |
| --- | --- | --- |
| Windows 10/11，Chrome / Edge | 标准采集 API、WASM、原生回放 | Chromium 与本机 Edge 完整流程通过 |
| Windows 10/11，Firefox | 相同 WASM 编码，无 WebCodecs 参数限制 | 真实 AudioWorklet + 测试麦克风、断网恢复、回放、修订 |
| macOS，Chrome / Firefox | 同一前端，设备速率由重采样器处理 | 本次没有 macOS 实机，仍需麦克风与回放验收 |
| macOS，Safari | 原生 AudioContext 用户点击恢复；允许原生设备采样率；Ogg/WebM 回放选择 | Windows 的 WebKit 验证了 Worker/WASM、上传、WebM HTTP 和修订；尚未代替 Safari 实机验证 |
| Linux，Chrome / Firefox | 同一前端；本地 Python/Node/FFmpeg 启动方式可用 | 本次没有 Linux 实机；需验证浏览器依赖、声音服务和麦克风权限 |

面向当前受支持的浏览器版本。Windows/Linux 上的 Safari 已不属于目标运行环境；Safari 在 macOS 上验收。Linux 优先选择具有浏览器音频依赖的桌面发行版。录音页面需要 localhost 或 HTTPS；从其他机器访问普通 HTTP 的局域网地址时，浏览器会限制麦克风。

Safari 的 Ogg 容器支持与系统版本有关：[WebKit 官方说明](https://webkit.org/blog/16574/webkit-features-in-safari-18-4/)列出了 Safari 18.4 与 macOS 15.4 等平台。应用通过能力检测选择兼容回放容器，不按 UA 字符串判断。WebM 仅重新封装同一批 Opus 包，没有重新进行有损编码。旧录音尚无 WebM 时会提示重新转写以生成兼容文件；两个容器都不支持的浏览器会明确提示升级。

## macOS / Linux 本地运行

先安装 Python 3.12+、Node.js 22.12+、FFmpeg 与 ffprobe，并确保这些命令在 PATH。后端使用同一份锁定依赖；无需编译前端 WASM。

从项目根目录，在终端 1 执行：

```sh
python3.12 -m venv .venv
cd backend
../.venv/bin/python -m pip install -r requirements.lock
../.venv/bin/python -m pip install -e . --no-deps
# 首次运行复制，后续保留已有配置
cp -n .env.example .env
../.venv/bin/python -m alembic upgrade head
../.venv/bin/python -m app.cli seed-demo
../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

从项目根目录，在终端 2 执行：

```sh
cd backend
../.venv/bin/python -m app.cli worker
```

从项目根目录，在终端 3 执行：

```sh
cd frontend
npm ci
npm run dev
```

浏览器打开 <http://127.0.0.1:5173>，账号 `doctor`、密码 `demo-change-me`。各终端使用 Ctrl+C 停止对应服务。Windows 使用 README 中的 PowerShell 命令。Docker Compose 也可以使用同一份配置，但真实 GPU ASR 的运行环境需独立配置。

## 可重复的兼容测试

停止占用 8000/5173 的开发服务后，从 frontend 目录执行：

```sh
npm ci
npx playwright install chromium firefox webkit
npm test
npm run test:e2e
```

Linux 缺少浏览器系统依赖时，执行 `npx playwright install --with-deps chromium firefox webkit`。只测一个内核：`npm run test:e2e -- --project=firefox`。

生产构建及 CSP 的 POSIX 验证：

```sh
npm run build
E2E_PRODUCTION=1 npm run test:e2e
```

PowerShell 中先设置 `$env:E2E_PRODUCTION='1'`，再运行 `npm run test:e2e`。Windows 沙箱/管理员环境可能阻止 Firefox 创建页面子进程；应使用普通本地终端运行兼容测试，不降低应用或浏览器的生产安全配置。

Windows WebKit 没有 getUserMedia、AudioContext 和 AudioWorkletNode，本测试构建的原生回放也有限制。测试明确记录 `nativeCapture=false`，使用 44.1 kHz 合成 PCM 驱动真实 Worker/编码器，验证完整音频上传、FFmpeg 校验、授权 WebM Range 响应及核对 UI。Chromium/Firefox 则真实运行采集图、编码、离线恢复和播放器。具备采集 API 的 WebKit 测试使用仅在测试中注入的音频流，生产前端不包含这个替代来源。

跨平台实机验收还应覆盖：拒绝/撤销麦克风权限、默认输入设备和蓝牙设备、长录音、后台/睡眠中断、网络恢复、原始与兼容回放、回听跳转和结束录音。以上操作系统实机项目不能由 Windows 上的引擎测试结果替代。
