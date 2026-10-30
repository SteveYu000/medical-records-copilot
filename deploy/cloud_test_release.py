# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Release archive, persistent configuration and database backup helpers. No seeding."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

ROOTS = {"backend", "frontend", "scripts", "deploy", "docs", "LICENSES"}
EXCLUDED = {
    ".git", ".venv", ".rag-venv", "venv", "node_modules", "work", "dist", "data", "index", "uploads",
    "cache", ".cache", "__pycache__", ".pytest_cache", ".ruff_cache", "test-results",
    "playwright-report", "services", "tools", ".deploy",
}
PRIVATE_NAME = re.compile(r"(?:^|[._-])(?:secrets?|credentials|tokens?|private[_-]?key|id_rsa|id_ed25519)(?:[._-]|$)", re.IGNORECASE)
PRIVATE_EXTENSION = re.compile(r"\.(?:db|sqlite\d*|log|py[co]|pkl|pickle|pem|key|p12|pfx|bak|tar|gz|zip|7z|pt|safetensors)$", re.IGNORECASE)


class ReleaseError(ValueError):
    """An actionable deployment error containing no configuration values or secrets."""


def safe_name(name: str) -> bool:
    parts = PurePosixPath(name).parts
    return bool(parts) and not name.startswith("/") and "\\" not in name and all(
        bool(part) and part not in {".", ".."} and not re.search(r'[\x00-\x1f<>:"|?*]', part) and not part.endswith((" ", "."))
        and not re.fullmatch(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part, re.IGNORECASE)
        for part in name.split("/")
    )


def permitted(name: str, resources: set[str]) -> bool:
    if not safe_name(name) or name == "backend/app/modules/pdf分块/父子分块算法（最终)/output/data.jsonl":
        return False
    parts = name.split("/")
    leaf = parts[-1]
    if any(part.lower() in EXCLUDED for part in parts):
        return False
    if any(part.lower().startswith(".env") and part.lower() != ".env.example" for part in parts):
        return False
    if leaf.lower().endswith(".local.json") or PRIVATE_NAME.search(leaf) or PRIVATE_EXTENSION.search(leaf):
        return False
    if leaf.lower().endswith(".jsonl") and name not in resources:
        return False
    if len(parts) == 1:
        return leaf in {"README.md", "LICENSE", "COPYRIGHT", "NOTICE", "THIRD_PARTY_NOTICES.txt", ".env.example"}
    return parts[0] in ROOTS


def pack(repository: Path, revision: str, output: Path) -> dict:
    commit = subprocess.check_output(["git", "-C", str(repository), "rev-parse", "--verify", f"{revision}^{{commit}}"], text=True).strip()
    declared = json.loads(subprocess.check_output(["git", "-C", str(repository), "show", f"{commit}:LICENSES/resources.json"]))
    resources = {item["path"] for item in declared.get("project_resources", []) if item.get("license") != "NOASSERTION"}
    archive = subprocess.check_output(["git", "-C", str(repository), "archive", "--format=tar", commit])
    output.parent.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as source, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        seen: set[str] = set()
        for member in source:
            if not permitted(member.name, resources):
                continue
            if member.isdir():
                continue
            if not member.isfile():
                raise ReleaseError(f"Release source is not a regular file: {member.name}")
            folded = member.name.casefold()
            if folded in seen:
                raise ReleaseError(f"Duplicate Windows path: {member.name}")
            seen.add(folded)
            data = source.extractfile(member).read()
            files[member.name] = hashlib.sha256(data).hexdigest()
            target.writestr(member.name, data)
        required = {"backend/requirements.lock", "backend/pyproject.toml", "frontend/package-lock.json", "scripts/package-source.mjs"}
        if not required <= files.keys():
            raise ReleaseError("Required release build inputs are missing")
        target.writestr("release-manifest.json", json.dumps({"commit": commit, "files": files}, ensure_ascii=False))
    return {"commit": commit, "files": len(files), "sha256": hashlib.sha256(output.read_bytes()).hexdigest(), "archive": str(output)}


def extract(archive: Path, destination: Path) -> None:
    if destination.exists():
        raise ReleaseError("Release destination already exists")
    with zipfile.ZipFile(archive) as source:
        names = source.namelist()
        if len(names) != len({name.casefold() for name in names}) or not all(safe_name(name) for name in names):
            raise ReleaseError("Unsafe or duplicate archive path")
        if sum(info.file_size for info in source.infolist()) > 256 * 1024 * 1024:
            raise ReleaseError("Release archive exceeds 256 MiB")
        manifest = json.loads(source.read("release-manifest.json"))
        if not re.fullmatch(r"[0-9a-f]{40,64}", manifest["commit"]):
            raise ReleaseError("Invalid commit")
        if set(names) != set(manifest["files"]) | {"release-manifest.json"}:
            raise ReleaseError("Archive does not match manifest")
        for info in source.infolist():
            if stat.S_ISLNK(info.external_attr >> 16) or info.is_dir():
                raise ReleaseError("Only regular files are allowed")
            if info.filename != "release-manifest.json":
                # The receiver enforces protected paths even if the sender is misconfigured.
                if not permitted(info.filename, set(manifest["files"])):
                    raise ReleaseError("Protected file in release")
                if hashlib.sha256(source.read(info)).hexdigest() != manifest["files"][info.filename]:
                    raise ReleaseError("Archive file checksum mismatch")
        destination.mkdir(parents=True)
        for name in names:
            target = destination.joinpath(*name.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read(name))


def prepare(project: Path, release: Path, rag_port: int) -> None:
    from dotenv import dotenv_values
    from sqlalchemy.engine import make_url

    backend = project / "backend"
    os.chdir(backend)
    sys.path.insert(0, str(release / "backend"))
    from app.core.config import Settings

    settings = Settings(_env_file=backend / ".env")
    if settings.app_env != "development" or settings.task_mode != "local":
        raise ReleaseError("Cloud test publication requires APP_ENV=development and TASK_MODE=local")
    if settings.pdf_retrieval_url.rstrip("/") != f"http://127.0.0.1:{rag_port}":
        raise ReleaseError("PDF_RETRIEVAL_URL does not match the configured local RAG port")
    env = {}
    rag_relative = Path("backend/app/modules/pdf检索")
    for relative in (Path(".env"), Path("backend/.env"), rag_relative / ".env"):
        original = project / relative
        if original.is_file():
            target = release / relative
            shutil.copyfile(original, target)
            for key, value in dotenv_values(original).items():
                env.setdefault(key, value)
    store = os.environ.get("RAG_STORE_DIR", env.get("RAG_STORE_DIR", "")) or ""
    if not store.isascii() or not Path(store).is_absolute():
        raise ReleaseError("RAG_STORE_DIR must be a persistent absolute ASCII path")
    database = make_url(settings.database_url)
    if database.get_backend_name() == "sqlite":
        if not database.database or database.database == ":memory:" or database.query:
            raise ReleaseError("A persistent SQLite file without URI query options is required")
        database = database.set(database=str((backend / database.database).resolve()))
        if not Path(database.database).is_file():
            raise ReleaseError("Existing test database not found; initialize the server first")
    elif database.get_backend_name() != "postgresql":
        raise ReleaseError("Only SQLite and PostgreSQL backups are supported")
    overrides = {"DATABASE_URL": database.render_as_string(hide_password=False),
                 "STORAGE_ROOT": str((backend / settings.storage_root).resolve()),
                 "COMPLETION_CORPUS_PATH": str((backend / settings.completion_corpus_path).resolve())}
    if settings.reasonableness_web_cache_file:
        overrides["REASONABLENESS_WEB_CACHE_FILE"] = str((backend / settings.reasonableness_web_cache_file).resolve())
    with (release / "backend/.env").open("a", encoding="utf-8") as output:
        output.write("\n# Stable server data paths for this release.\n")
        for key, value in overrides.items():
            output.write(f"{key}={json.dumps(value, ensure_ascii=False)}\n")
    original_module = project / rag_relative
    config = json.loads((release / rag_relative / "config.json").read_text(encoding="utf-8-sig"))
    config.update(json.loads((original_module / "config.json").read_text(encoding="utf-8-sig")))
    for field in ("index_dir", "data_dir", "uploads_dir", "chunk_source"):
        config[field] = str((original_module / config[field]).resolve())
    if not (Path(config["index_dir"]) / "manifest.json").is_file():
        raise ReleaseError("RAG index manifest not found; prepare the knowledge index before publication")
    (release / rag_relative / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Persistent configuration prepared; database, audio and RAG paths retained.")


def backup(backend: Path, output: Path, pg_dump: str) -> None:
    os.chdir(backend)
    sys.path.insert(0, str(backend))
    from app.core.config import get_settings
    from sqlalchemy.engine import make_url

    url = make_url(get_settings().database_url)
    output.mkdir(parents=True, exist_ok=True)
    if url.get_backend_name() == "sqlite":
        database = Path(url.database).resolve()
        if not database.is_file():
            raise ReleaseError("Test database missing")
        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as source, sqlite3.connect(output / "database.sqlite3") as target:
            source.backup(target)
    elif url.get_backend_name() == "postgresql":
        environment = os.environ.copy()
        for key, value in {"PGHOST": url.host or "127.0.0.1", "PGPORT": str(url.port or 5432),
                           "PGUSER": url.username or "", "PGPASSWORD": url.password or "", "PGDATABASE": url.database or ""}.items():
            environment[key] = value
        for key in ("sslmode", "sslcert", "sslkey", "sslrootcert", "connect_timeout"):
            if key in url.query:
                environment["PG" + key.upper()] = str(url.query[key])
        subprocess.run([pg_dump, "--no-password", "--format=custom", f"--file={output / 'database.dump'}"],
                       env=environment, check=True)
    else:
        raise ReleaseError("Unsupported database")
    print("Database backup completed.")


def frontend_pack(directory: Path, output: Path) -> None:
    if not (directory / "index.html").is_file():
        raise ReleaseError("Build the frontend before packaging")
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(directory.rglob("*")):
            if file.is_symlink():
                raise ReleaseError("Frontend symbolic links are not allowed")
            if file.is_file():
                archive.write(file, file.relative_to(directory).as_posix())


def frontend_extract(archive: Path, destination: Path) -> None:
    with zipfile.ZipFile(archive) as source:
        names = source.namelist()
        if len(names) != len({name.casefold() for name in names}) or not all(safe_name(name) for name in names):
            raise ReleaseError("Unsafe frontend path")
        if "index.html" not in names or sum(info.file_size for info in source.infolist()) > 128 * 1024 * 1024:
            raise ReleaseError("Invalid frontend artifact")
        if any(info.is_dir() or stat.S_ISLNK(info.external_attr >> 16) for info in source.infolist()):
            raise ReleaseError("Only regular frontend files are allowed")
        destination.mkdir(parents=True, exist_ok=False)
        for name in names:
            file = destination.joinpath(*name.split("/"))
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(source.read(name))


def counts(backend: Path, snapshot: Path, verify: bool) -> None:
    os.chdir(backend)
    sys.path.insert(0, str(backend))
    from app.core.config import get_settings
    from sqlalchemy import create_engine, inspect, text

    engine = create_engine(get_settings().database_url)
    with engine.connect() as connection:
        tables = inspect(connection).get_table_names()
        result = {table: connection.execute(text(f'SELECT count(*) FROM "{table}"')).scalar()
                  for table in ("users", "patients", "encounters", "clinical_documents", "recordings") if table in tables}
    if verify:
        if result != json.loads(snapshot.read_text(encoding="utf-8")):
            raise ReleaseError("Existing record counts changed during migration; application remains stopped")
    else:
        snapshot.write_text(json.dumps(result), encoding="utf-8")
    print(json.dumps(result))


def main() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    bundle = commands.add_parser("pack")
    bundle.add_argument("repository", type=Path)
    bundle.add_argument("output", type=Path)
    bundle.add_argument("--revision", default="HEAD")
    unpack = commands.add_parser("extract")
    unpack.add_argument("archive", type=Path)
    unpack.add_argument("destination", type=Path)
    configuration = commands.add_parser("prepare")
    configuration.add_argument("project", type=Path)
    configuration.add_argument("release", type=Path)
    configuration.add_argument("--rag-port", type=int, required=True)
    database = commands.add_parser("backup")
    database.add_argument("backend", type=Path)
    database.add_argument("output", type=Path)
    database.add_argument("--pg-dump", required=True)
    for name in ("frontend-pack", "frontend-extract"):
        frontend = commands.add_parser(name)
        frontend.add_argument("source", type=Path)
        frontend.add_argument("destination", type=Path)
    records = commands.add_parser("counts")
    records.add_argument("backend", type=Path)
    records.add_argument("snapshot", type=Path)
    records.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.command == "pack":
        print(json.dumps(pack(args.repository, args.revision, args.output)))
    elif args.command == "extract":
        extract(args.archive, args.destination)
    elif args.command == "prepare":
        prepare(args.project, args.release, args.rag_port)
    elif args.command == "backup":
        backup(args.backend, args.output, args.pg_dump)
    elif args.command == "frontend-pack":
        frontend_pack(args.source, args.destination)
    elif args.command == "frontend-extract":
        frontend_extract(args.source, args.destination)
    else:
        counts(args.backend, args.snapshot, args.verify)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:  # noqa: BLE001 -- Do not print secret-bearing validation exceptions.
        # Configuration validation exceptions may contain secret input values.
        message = str(error) if isinstance(error, ReleaseError) else f"Release helper failed ({type(error).__name__}). Check configuration and build prerequisites; no credentials are printed."
        print(message, file=sys.stderr)
        sys.exit(1)
