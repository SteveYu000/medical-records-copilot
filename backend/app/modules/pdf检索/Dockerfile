# 指南检索服务（方案C，API 嵌入模式）。构建上下文为 backend/modules/，以带上 pdf分块 的切块数据。
#   docker build -f backend/app/modules/pdf检索/Dockerfile -t mrc-rag-api backend/app/modules
# 首次建库时通过 SILICONFLOW_API_KEY 调用硅基流动 bge-m3（无需下载本地模型）：
#   docker run --rm -e SILICONFLOW_API_KEY=... -v mrc-rag-index:/app/pdf检索/index mrc-rag-api \
#     python scripts/build_index.py
FROM python:3.12-slim

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends build-essential curl \
    && rm -rf /var/lib/apt/lists/*

COPY pdf检索/requirements.txt /app/pdf检索/requirements.txt
RUN pip install -r /app/pdf检索/requirements.txt

COPY pdf检索 /app/pdf检索
COPY pdf分块 /app/pdf分块

WORKDIR /app/pdf检索
VOLUME ["/app/pdf检索/index"]
EXPOSE 8077

HEALTHCHECK --interval=30s --timeout=5s --retries=5 \
    CMD curl --fail http://localhost:8077/health || exit 1

CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8077"]
