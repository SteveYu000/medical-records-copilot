# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

FROM python:3.12-slim
ARG INSTALL_ASR=false
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg curl && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/pyproject.toml ./
COPY backend/app ./app
COPY backend/requirements.lock ./
COPY LICENSE COPYRIGHT THIRD_PARTY_NOTICES.txt ./
COPY LICENSES ./licenses/legal
COPY scripts/generate_python_notices.py ./scripts/generate_python_notices.py
RUN pip install --no-cache-dir -r requirements.lock && pip install --no-cache-dir --no-deps .
RUN if [ "$INSTALL_ASR" = "true" ]; then pip install --no-cache-dir '.[asr]'; fi
RUN python scripts/generate_python_notices.py --all-installed --output-dir /app/licenses/python \
    && dpkg-query -W -f='${Package}\t${Version}\t${source:Package}\t${source:Version}\n' > /app/licenses/system-packages.tsv \
    && ffmpeg -L > /app/licenses/ffmpeg-license.txt 2>&1 \
    && ffmpeg -buildconf > /app/licenses/ffmpeg-buildconf.txt 2>&1
COPY backend/alembic.ini ./
COPY backend/migrations ./migrations
RUN useradd --uid 10001 --create-home app && mkdir -p /data/audio && chown -R app:app /data
USER app
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
