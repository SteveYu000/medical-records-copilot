# Qwen3-ASR-Flash 语音 API

测试版使用阿里云百炼北京地域的 `qwen3-asr-flash`。浏览器录音方式保持 WASM libopus、Opus / Ogg、64 kbps、单声道、语音优化；Worker 完成完整性验证并生成回放文件后，解码为 16 kHz、16 bit、单声道 WAV，按顺序分段请求语音 API。

## 本地配置

在 `backend/.env` 填写以下内容。API Key 仅保存在本机后端配置中，不放入前端或版本库。

```dotenv
ASR_PROVIDER=qwen_flash
ASR_MODEL=qwen3-asr-flash
ASR_API_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
ASR_API_KEY=在本机填写北京地域的百炼密钥
ASR_LANGUAGE=auto
ASR_API_TIMEOUT_SECONDS=120
ASR_API_SLICE_SECONDS=60
ASR_API_ENABLE_ITN=false
```

也可通过 `DASHSCOPE_API_KEY` 配置密钥，优先使用非空的 `ASR_API_KEY`。文本模型的密钥不会自动用于语音接口。若使用业务空间专属域名，Base URL 可改为对应的 `https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`；不要再追加 `/chat/completions`。

在项目根目录执行：

```powershell
./scripts/start-dev.ps1 -Restart
```

macOS / Linux 按原启动方式重启 API 与 Worker。Docker Compose 读取项目根目录 `.env`，配置同名字段后运行 `docker compose up -d --force-recreate api worker`。

登录测试页，在右侧“病历书写”的“录入”步骤展开录音区。页面应显示 `qwen3-asr-flash · API`；若仍显示缺少密钥提示，检查 API 和 Worker 是否均已重启。录一段测试语音，停止并等待上传，查看任务完成、识别版本和实际文本，再回听核对。旧演示文本不会被覆盖，可点击“重新转写”生成新版本。

## 接口和时间定位

该模型的[官方接口](https://help.aliyun.com/zh/model-studio/qwen-asr-api-reference)使用 OpenAI 兼容的 Chat Completions 语音协议：`POST /chat/completions`，消息包含 `input_audio.data` 的 WAV Base64 Data URL。当前官方接口未提供 Responses 用法，因此由独立 ASR 适配器调用，文本模型协议不受影响。

单次输入受模型的 5 分钟、10 MB 限制，Base64 也会增加请求体大小。应用默认每段 60 秒，配置允许 1–180 秒；180 秒的此格式 WAV 编码后约 7.68 MB。音频无须公开上传到对象存储。自动语言识别使用 `auto`，指定中文用 `zh`，粤语用 `yue`；兼容原配置的 `Chinese`。`ASR_API_ENABLE_ITN=false` 表示不启用逆文本正则化，是否开启需结合实际录音评测。

此同步模型不返回逐字时间戳。应用按实际音频帧计算每段在完整录音中的开始、结束位置，明确标记 `slice_only`；点击片段回听从该段起点播放。固定分段可能切断词句，应结合真实语料评估识别效果；当前未声称已完成医学语音准确率验证。

每次成功识别保存不可变转写、分段原始响应、API 返回的模型标识和使用量。模型别名不保证固定检查点，版本栏显示 `api:` 加返回标识。静音返回空文本时保留空结果，提示回听检查；不补造文字。原始音频与 API 识别文本均需要医生核对。

## 失败处理

- 未配置密钥、鉴权失败、无权限、地址/模型错误及输入过大：任务立即失败并显示配置方向，不反复自动调用。
- 超时、网络错误、限流或上游服务异常：沿用数据库任务的有限重试，最多尝试三次；耗尽后可手动重新转写。
- 返回格式错误或截断结果：不保存部分转写，按失败处理；所有分段成功后才提交新版本。
- 识别失败：已通过校验的 Ogg / WebM 回放资产仍可访问，不回退为演示转写。

API Key、请求音频 Data URL 和上游错误正文不写入转写结果或面向用户的错误信息。页面配置接口只返回模型名和“是否已配置密钥”的布尔值。

## 自动化验证

`backend/tests/test_qwen_flash.py` 使用 HTTP MockTransport 验证官方请求格式、分段 WAV、长度上限、绝对回听位置、语言选项、错误处理和密钥不泄露；集成测试从真实 Opus 上传运行 Worker，验证回放、不可变版本与无演示回退。此类测试验证实现契约，不能代替有效密钥下的真实百炼 API 联调和识别质量评测。

本次真实 API 联调与浏览器回归记录见[运行与验证说明](verification.md)。
