# 影像输入（多模态影像模型）

把医学影像交给多模态影像模型（如阿里达摩院开源的 **DAMO RADAR**：https://github.com/alibaba-damo-academy/damo-radar ），
生成「影像所见 / 印象」，供医生核对后写入本次病历。RADAR 是研究用途的腹部 CT 模型（CC BY-NC-SA 4.0，需 GPU 与自建推理），
本项目作为**客户端**接入，不在主后端进程内加载模型。

## 后端契约

影像推理服务需实现（由部署方提供 wrapper）：

```
POST <RADAR_BASE_URL>/analyze
  multipart/form-data: file=<影像文件>, kind=ct|mri|xray, note=<可选>
  -> 200 {"findings": "影像所见", "impression": "影像印象", "model": "DAMO-RADAR"}
```

本应用接口：

| 路径 | 方法 | 说明 |
| --- | --- | --- |
| `/api/encounters/{id}/imaging` | GET | 本次住院历次影像输入 |
| `/api/encounters/{id}/imaging` | POST | 原始二进制 body 上传影像；查询参数 `kind`、`filename`、`note` |

`POST` 返回 `{study, text}`，`text` 可直接填入「本次查房输入」。未配置服务时返回 **503**（前端提示，不阻断书写）。

## 配置（backend/.env）

```dotenv
RADAR_ENABLED=true
RADAR_BASE_URL=http://127.0.0.1:8090   # wrapper 地址；留空即降级
RADAR_MODEL_NAME=DAMO-RADAR
RADAR_TIMEOUT_SECONDS=120
```

## 部署 RADAR（示例）

```bash
git clone https://github.com/alibaba-damo-academy/damo-radar
cd damo-radar && conda create -n radar python=3.10 && conda activate radar
pip install -r requirements.txt
cd download_scripts && python download_checkpoints.py && python download_auxiliary_data.py
# 用 RADAR_inference 的推理函数实现上面的 /analyze wrapper（FastAPI），暴露 8090
```

## 前端

工作站「录入」阶段 → 展开 **影像输入** → 选择 CT/MRI/X 光文件 → `调用影像模型分析` → 结果可 `填入本次输入`，
随后与其它输入一起「整理本次记录」→ 逐条核对，影像结论不会自动成为事实。

> 免责：模型输出仅供参考，须医生核对；RADAR 当前仅限研究用途。
