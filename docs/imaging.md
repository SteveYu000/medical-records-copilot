# 影像输入（直接调用多模态大模型读图）

把医学影像**直接交给 OpenAI 兼容的多模态大模型**读图，生成「影像所见 / 印象」，供医生核对后写入本次病历。
与文本模型**同一端点、同一 Key**，通过 `chat/completions` 的视觉消息（image_url data URL）调用，无需单独部署推理服务。

> 说明：模型必须**支持视觉**。请把 `RADAR_MODEL_NAME` 设为具备视觉能力的模型
> （如 qwen-vl-max、gpt-4o、glm-4v、deepseek-vl 等）；若沿用纯文本模型名，读图会因模型不接受图像而失败。

## 调用方式（后端）

`backend/app/modules/imaging/client.py`：

```
POST <BASE>/chat/completions        # BASE = RADAR_BASE_URL 或 TEXT_MODEL_BASE_URL
Authorization: Bearer <RADAR_API_KEY 或 TEXT_MODEL_API_KEY>
{
  "model": "<RADAR_MODEL_NAME 或 TEXT_MODEL_NAME>",
  "temperature": 0, "stream": false,
  "messages": [
    {"role": "system", "content": "你是影像科医生…"},
    {"role": "user", "content": [
      {"type": "text", "text": "检查类型：ct。请输出影像所见与印象。"},
      {"type": "image_url", "image_url": {"url": "data:image/png;base64,…"}}
    ]}
  ]
}
```

本应用接口：

| 路径（加 `/api`） | 方法 | 说明 |
| --- | --- | --- |
| `/encounters/{id}/imaging` | GET | 本次住院历次影像输入 |
| `/encounters/{id}/imaging` | POST | 原始二进制 body 上传影像；查询参数 `kind`、`filename`、`note` |

`POST` 返回 `{study, text}`，`text` 可直接填入「本次查房输入」。未配置端点或模型不可用时返回 **503**（前端提示，不阻断书写）。

## 配置（backend/.env）

```dotenv
TEXT_MODEL_BASE_URL=https://<your-endpoint>/v1
TEXT_MODEL_NAME=<text-model>
TEXT_MODEL_API_KEY=<key>

# 读图：留空即复用上面的端点/Key/模型；建议显式指定视觉模型
RADAR_ENABLED=true
RADAR_BASE_URL=                 # 留空 -> TEXT_MODEL_BASE_URL
RADAR_MODEL_NAME=               # 留空 -> TEXT_MODEL_NAME；读图请填视觉模型，如 qwen-vl-max
RADAR_API_KEY=                  # 留空 -> TEXT_MODEL_API_KEY
RADAR_TIMEOUT_SECONDS=120
```

## 前端

工作站「录入」阶段 → 展开 **影像输入** → 选择 CT/MRI/X 光文件 → `调用影像模型分析` → 结果可 `填入本次输入`，
随后与其它输入一起「整理本次记录」→ 逐条核对。影像结论**不会自动成为事实**。

> 免责：模型输出仅供参考，须医生核对。DICOM/NIfTI 等非图片格式需先转成图片再上传。
