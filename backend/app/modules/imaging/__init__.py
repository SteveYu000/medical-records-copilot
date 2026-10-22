# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""影像输入模块：上传医学影像，调用多模态影像推理服务（如 DAMO RADAR）生成所见/印象，
供医生核对后写入本次病历。服务地址由 `RADAR_BASE_URL` 配置，未配置时透明降级。"""
