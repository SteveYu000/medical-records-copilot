FROM python:3.12-slim
ARG INSTALL_ASR=false
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg curl && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml ./
COPY app ./app
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock && pip install --no-cache-dir --no-deps .
RUN if [ "$INSTALL_ASR" = "true" ]; then pip install --no-cache-dir '.[asr]'; fi
COPY alembic.ini ./
COPY migrations ./migrations
RUN useradd --uid 10001 --create-home app && mkdir -p /data/audio && chown -R app:app /data
USER app
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
