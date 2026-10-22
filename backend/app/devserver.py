# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Isolated integration-test server. Never use for production."""
import os
import subprocess
import sys

import uvicorn

from app.cli import seed_demo
from app.core.config import get_settings

if get_settings().app_env != "development":
    raise SystemExit("Test server requires development configuration")
subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
seed_demo()
uvicorn.run("app.main:app", host="127.0.0.1", port=int(os.environ.get("E2E_API_PORT", "8000")))
