# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
import hashlib
import importlib.util
import json
import sqlite3
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "deploy/cloud_test_release.py"
SPEC = importlib.util.spec_from_file_location("cloud_test_release", HELPER)
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


def archive_at(root, entries, *, hashes=None):
    path = root / "source.zip"
    manifest = {"commit": "a" * 40, "files": hashes or {
        name: hashlib.sha256(content).hexdigest() for name, content in entries.items()
    }}
    with zipfile.ZipFile(path, "w") as output:
        for name, content in entries.items():
            output.writestr(name, content)
        output.writestr("release-manifest.json", json.dumps(manifest))
    return path


def test_extract_preserves_unicode_and_verifies_all_hashes_before_writing(tmp_path):
    path = archive_at(tmp_path, {"backend/app/模块.py": b"print('fixture')\n", "frontend/package.json": b"{}"})
    target = tmp_path / "release"
    release.extract(path, target)
    assert (target / "backend/app/模块.py").read_bytes() == b"print('fixture')\n"
    with pytest.raises(release.ReleaseError, match="already exists"):
        release.extract(path, target)
    path = archive_at(tmp_path, {"backend/app/main.py": b"tampered"}, hashes={"backend/app/main.py": "0" * 64})
    with pytest.raises(release.ReleaseError, match="checksum"):
        release.extract(path, tmp_path / "bad-release")
    assert not (tmp_path / "bad-release").exists()


@pytest.mark.parametrize("name", ["../escape.py", "C:/escape.py", "backend/app/a.py:stream", "backend/CON.py", "backend//a.py",
                                       "backend/app/a.py.", "backend/.env", "backend/data/test.db",
                                       "backend/.ENV", "deploy/cloud-test.LOCAL.JSON",
                                       "backend/app/modules/pdf检索/index/manifest.json", "deploy/cloud-test.local.json",
                                       "backend/app/modules/pdf分块/父子分块算法（最终)/output/data.jsonl"])
def test_rejects_unsafe_and_persistent_paths_before_extraction(tmp_path, name):
    path = archive_at(tmp_path, {name: b"fixture"})
    with pytest.raises(release.ReleaseError):
        release.extract(path, tmp_path / "release")
    assert not (tmp_path / "release").exists()


def test_rejects_links_and_case_collisions(tmp_path):
    path = archive_at(tmp_path, {"backend/a.py": b"../target"})
    with zipfile.ZipFile(path) as original:
        manifest = original.read("release-manifest.json")
    with zipfile.ZipFile(path, "w") as output:
        link = zipfile.ZipInfo("backend/a.py")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        output.writestr(link, b"../target")
        output.writestr("release-manifest.json", manifest)
    with pytest.raises(release.ReleaseError, match="regular"):
        release.extract(path, tmp_path / "release")
    path = archive_at(tmp_path, {"backend/a.py": b"a", "backend/A.py": b"b"})
    with pytest.raises(release.ReleaseError, match="duplicate"):
        release.extract(path, tmp_path / "release")


def fixture_application(tmp_path, *, environment="development"):
    original = tmp_path / "project"
    candidate = tmp_path / "candidate"
    backend = original / "backend"
    backend.mkdir(parents=True)
    settings = candidate / "backend/app/core/config.py"
    settings.parent.mkdir(parents=True)
    settings.write_bytes((ROOT / "backend/app/core/config.py").read_bytes())
    (backend / ".env").write_text(f"APP_ENV={environment}\nDATABASE_URL=sqlite:///./data/test.db\nSTORAGE_ROOT=data/audio\nTASK_MODE=local\nPDF_RETRIEVAL_URL=http://127.0.0.1:8077\nASR_PROVIDER=demo\n", encoding="utf-8")
    (backend / "data").mkdir()
    with sqlite3.connect(backend / "data/test.db") as connection:
        connection.execute("CREATE TABLE fixture(value TEXT)")
        connection.execute("INSERT INTO fixture VALUES ('retained')")
    module = original / "backend/app/modules/pdf检索"
    (module / "index").mkdir(parents=True)
    (module / "index/manifest.json").write_text("{}")
    (module / "config.json").write_text(json.dumps({"index_dir": "index", "data_dir": "data", "uploads_dir": "uploads", "chunk_source": "../chunks", "embedding_model_id": "retained-model"}), encoding="utf-8")
    (candidate / "backend/app/modules/pdf检索").mkdir(parents=True)
    (candidate / "backend/app/modules/pdf检索/config.json").write_bytes((ROOT / "backend/app/modules/pdf检索/config.json").read_bytes())
    (original / ".env").write_text(f'RAG_STORE_DIR={json.dumps(str(tmp_path / "rag-store"))}\n', encoding="utf-8")
    return original, candidate


def helper(*arguments):
    return subprocess.run([sys.executable, "-X", "utf8", str(HELPER), *map(str, arguments)], capture_output=True, text=True, encoding="utf-8", check=False)


def test_prepare_and_sqlite_backup_retain_server_data(tmp_path):
    from dotenv import dotenv_values
    from sqlalchemy.engine import make_url

    original, candidate = fixture_application(tmp_path)
    result = helper("prepare", original, candidate, "--rag-port", 8077)
    assert result.returncode == 0, result.stderr
    values = dotenv_values(candidate / "backend/.env")
    database = Path(make_url(values["DATABASE_URL"]).database)
    assert database == original / "backend/data/test.db"
    assert Path(values["STORAGE_ROOT"]) == original / "backend/data/audio"
    config = json.loads((candidate / "backend/app/modules/pdf检索/config.json").read_text(encoding="utf-8"))
    assert config["embedding_model_id"] == "retained-model"
    assert Path(config["index_dir"]) == original / "backend/app/modules/pdf检索/index"
    result = helper("backup", candidate / "backend", tmp_path / "backup", "--pg-dump", "unused-pg-dump")
    assert result.returncode == 0, result.stderr
    with sqlite3.connect(tmp_path / "backup/database.sqlite3") as connection:
        assert connection.execute("SELECT value FROM fixture").fetchall() == [("retained",)]
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM fixture").fetchone() == (1,)


def test_production_configuration_is_refused_without_printing_secret_input(tmp_path):
    original, candidate = fixture_application(tmp_path, environment="production")
    with (original / "backend/.env").open("a") as output:
        output.write("ASR_API_KEY=fake-private-test-value\n")
    result = helper("prepare", original, candidate, "--rag-port", 8077)
    assert result.returncode == 1
    assert "fake-private-test-value" not in result.stdout + result.stderr
    assert not (candidate / "backend/.env").exists()


def test_frontend_artifacts_round_trip_and_reject_path_escape(tmp_path):
    source = tmp_path / "dist"
    (source / "assets").mkdir(parents=True)
    (source / "index.html").write_text("<html>fixture</html>")
    (source / "assets/app.js").write_text("console.log('fixture')")
    bundle = tmp_path / "frontend.zip"
    release.frontend_pack(source, bundle)
    release.frontend_extract(bundle, tmp_path / "candidate")
    assert (tmp_path / "candidate/assets/app.js").read_bytes() == (source / "assets/app.js").read_bytes()
    with zipfile.ZipFile(bundle, "w") as output:
        output.writestr("index.html", "fixture")
        output.writestr("../escape", "fixture")
    with pytest.raises(release.ReleaseError, match="Unsafe"):
        release.frontend_extract(bundle, tmp_path / "unsafe")
    assert not (tmp_path / "unsafe").exists()


def test_count_verification_detects_changes_to_preserved_records(tmp_path):
    original, candidate = fixture_application(tmp_path)
    assert helper("prepare", original, candidate, "--rag-port", 8077).returncode == 0
    database = original / "backend/data/test.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE patients(id TEXT)")
        connection.execute("INSERT INTO patients VALUES ('existing-record')")
    snapshot = tmp_path / "counts.json"
    assert helper("counts", candidate / "backend", snapshot).returncode == 0
    assert helper("counts", candidate / "backend", snapshot, "--verify").returncode == 0
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM patients")
    result = helper("counts", candidate / "backend", snapshot, "--verify")
    assert result.returncode == 1
    assert "record counts changed" in result.stderr
