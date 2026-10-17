# 指南检索服务（方案C）。构建上下文为 backend/modules/，以便同时带上 pdf分块 的切块数据。
#   docker build -f backend/modules/pdf检索/Dockerfile -t mrc-rag backend/modules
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

COPY pdf检索/requirements.txt /app/pdf检索/requirements.txt
RUN pip install -r /app/pdf检索/requirements.txt

COPY pdf检索 /app/pdf检索
COPY pdf分块 /app/pdf分块

WORKDIR /app/pdf检索
VOLUME ["/app/pdf检索/index", "/data/hf"]
EXPOSE 8077

HEALTHCHECK --interval=30s --timeout=5s --retries=5 \
    CMD curl --fail http://localhost:8077/health || exit 1

CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8077"]
