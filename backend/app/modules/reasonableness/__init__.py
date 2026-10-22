# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""病历合理性审查模块（每 5 分钟一轮）。

S1–S6 审查流水线：
S1 病历整合 → S2 病名拆分 → S3 RAG 父子块检索 → S4 父块相关度评分（同模型 3 个随机种子）
→ S5 Top-5 父块 → S6 审查输出（分级提示 + 合理度评分）。
"""
