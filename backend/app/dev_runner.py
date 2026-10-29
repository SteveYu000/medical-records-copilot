# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Windows launcher helper: record the interpreter PID for scoped local shutdown."""

import argparse

import json

import os

import sys

from pathlib import Path



import uvicorn



from app.core.config import get_settings





def main() -> None:

    parser = argparse.ArgumentParser()

    parser.add_argument("mode", choices=["api", "worker"])

    parser.add_argument("--pid-file", required=True)

    parser.add_argument("--nonce", required=True)

    parser.add_argument("--debug", action="store_true")

    arguments = parser.parse_args()

    if get_settings().app_env != "development":

        raise SystemExit("Local runner requires development mode")

    Path(arguments.pid_file).write_text(

        json.dumps({"pid": os.getpid(), "nonce": arguments.nonce}), encoding="utf-8")

    if arguments.mode == "api":

        uvicorn.run("app.main:app", host="127.0.0.1", port=8000,

                    reload=arguments.debug, log_level="debug" if arguments.debug else "info")

    else:

        from app.cli import main as cli_main

        sys.argv = [sys.argv[0], "worker"]

        cli_main()





if __name__ == "__main__":

    main()

