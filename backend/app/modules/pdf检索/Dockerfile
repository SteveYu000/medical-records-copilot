# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

# 指南检索服务。构建上下文为项目根目录，保留许可证和已授权资源。
#   docker build -f backend/app/modules/pdf检索/Dockerfile -t mrc-rag .
# 首次需在容器内构建索引（读取 pdf分块 的 jsonl，会下载 BAAI/bge-m3）：
#   docker run --rm -v mrc-rag-index:/app/pdf检索/index -v mrc-hf:/data/hf mrc-rag \
#     python scripts/build_index.py
FROM python:3.12-slim

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/data/hf \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends build-essential curl \
    && rm -rf /var/lib/apt/lists/*

# CPU 版 torch，避免拉取 CUDA 运行时
RUN pip install --index-url https://download.pytorch.org/whl/cpu "torch>=2.2"

COPY backend/app/modules/pdf检索/requirements.txt /app/pdf检索/requirements.txt
RUN pip install -r /app/pdf检索/requirements.txt

COPY backend/app/modules/pdf检索 /app/pdf检索
COPY backend/app/modules/pdf分块 /app/pdf分块
COPY LICENSE COPYRIGHT THIRD_PARTY_NOTICES.txt /app/
COPY LICENSES /app/licenses/legal
COPY scripts/generate_python_notices.py /app/scripts/generate_python_notices.py
RUN python /app/scripts/generate_python_notices.py --all-installed --output-dir /app/licenses/python \
    && dpkg-query -W -f='${Package}\t${Version}\t${source:Package}\t${source:Version}\n' > /app/licenses/system-packages.tsv

WORKDIR /app/pdf检索
VOLUME ["/app/pdf检索/index", "/data/hf"]
EXPOSE 8077

HEALTHCHECK --interval=30s --timeout=5s --retries=5 \
    CMD curl --fail http://localhost:8077/health || exit 1

CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8077"]
