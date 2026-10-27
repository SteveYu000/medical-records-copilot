# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import importlib.util
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

SCRIPT = Path(__file__).resolve().parents[1] / "build_dataset_db.py"
spec = importlib.util.spec_from_file_location("build_dataset_db", SCRIPT)
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def write_archive(path, leak=False):
    groups = {}
    for group, key, patient in [("clean", "B-1", "p1"), ("history", "B-1-H", "p1"),
                                ("current", "C-1-current", "p2")]:
        gold = {"clean": group == "clean", "expected_findings": []}
        history = [{"admitted_at": "2022-01-01", "discharged_at": "2022-01-02", "confirmed": True,
                    "sections": [{"id": "past_history", "text": "既往青霉素过敏。"}]}] if group == "history" else []
        groups[group] = {"case_id": key, "patient": {"external_id": patient}, "department": "神经外科",
                         "subtype": "测试", "encounter": {"admitted_at": "2024-01-01", "discharged_at": "2024-01-02"},
                         "sections": [{"id": "chief_complaint", "text": "头痛。"}], "history": history,
                         "facts": [{"text": "头痛。", "status": "confirmed", "source": "chief_complaint"}],
                         "full_text": "头痛。", "gold": gold}
    with ZipFile(path, "w") as archive:
        for group, folder in builder.GROUPS.items():
            case = groups[group]
            archive.writestr(f"{folder}/cases.jsonl", builder.dumps(case))
            archive.writestr(f"{folder}/gold.jsonl", builder.dumps({"case_id": case["case_id"], **case["gold"]}))
        dev = [groups["clean"], groups["history"]] if not leak else [groups["clean"]]
        test = [groups["current"]] if not leak else [groups["current"], groups["history"]]
        for split, cases in [("dev", dev), ("test", test)]:
            archive.writestr(f"splits/{split}_cases.jsonl", "\n".join(builder.dumps(c) for c in cases))
        for name in ["README.md", "manifest/summary.json", "manifest/distribution.csv", "splits/splits.json"]:
            archive.writestr(name, "{}")


class DatasetDatabaseTests(unittest.TestCase):
    def test_build_preserves_source_and_creates_isolated_history(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / "source.zip", Path(folder) / "sandbox.db"
            write_archive(source)
            report = builder.build_database(source, output)
            self.assertEqual((report["patients"], report["encounters"], report["documents"]), (3, 4, 4))
            self.assertEqual(report["history_confirmations"], 1)
            db = sqlite3.connect(output)
            try:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                rows = db.execute("SELECT case_id, payload_json, gold_json FROM dataset_cases").fetchall()
                self.assertEqual(len(rows), 3)
                for key, payload, gold in rows:
                    self.assertEqual(json.loads(payload)["case_id"], key)
                    self.assertEqual(json.loads(payload)["gold"], {k: v for k, v in json.loads(gold).items() if k != "case_id"})
                self.assertEqual(db.execute("SELECT count(*) FROM encounters WHERE discharged_at IS NULL").fetchone()[0], 3)
                self.assertEqual(db.execute("SELECT count(*) FROM dataset_files").fetchone()[0], 12)
            finally:
                db.close()
            from app.core.db import make_engine
            from app.modules.documents.models import ClinicalDocument
            from app.modules.documents.schemas import DocumentSave
            from app.modules.documents.service import save_document
            from app.modules.identity.models import User
            from sqlalchemy import select
            from sqlalchemy.orm import Session

            engine = make_engine(f"sqlite:///{output.as_posix()}")
            try:
                with Session(engine) as session, session.begin():
                    doctor = session.scalar(select(User))
                    document = session.scalar(select(ClinicalDocument).where(ClinicalDocument.round_id.is_not(None)))
                    result = save_document(session, doctor, document.id, DocumentSave(
                        expected_revision=1, snapshot_id=document.snapshot_id,
                        sections=[{"id": s["id"], "editor_json": s["editor_json"], "bindings": []}
                                  for s in document.sections]))
                    self.assertEqual(result["revision"], 2)
            finally:
                engine.dispose()
            # A successful build must release every handle (especially on Windows).
            output.rename(Path(folder) / "renamed.db")

    def test_rejects_split_patient_leakage(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "source.zip"
            write_archive(source, leak=True)
            with self.assertRaisesRegex(ValueError, "leakage"):
                builder.read_dataset(source)

    def test_never_overwrites_existing_database(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "existing.db"
            output.write_bytes(b"keep existing database")
            with self.assertRaises(FileExistsError):
                builder.build_database(Path(folder) / "absent.zip", output)
            self.assertEqual(output.read_bytes(), b"keep existing database")


if __name__ == "__main__":
    unittest.main()
