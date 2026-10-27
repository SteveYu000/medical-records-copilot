# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Build a separate, application-compatible SQLite sandbox from processed_data.zip."""

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
GROUPS = {"clean": "clean", "current": "defects/current", "history": "defects/history"}


def dumps(value):
    return json.dumps(value, ensure_ascii=False)


def read_dataset(path):
    """Read only named members; never extract or execute dataset content."""
    cases, splits, files = {}, {}, {}
    with ZipFile(path) as archive:
        def read(name):
            content = archive.read(name)
            files[name] = content
            return content.decode("utf-8-sig")

        def rows(name):
            return [json.loads(line) for line in read(name).splitlines() if line.strip()]

        for group, folder in GROUPS.items():
            gold_rows = rows(f"{folder}/gold.jsonl")
            labels = {r["case_id"]: r for r in gold_rows}
            if len(labels) != len(gold_rows):
                raise ValueError(f"Duplicate gold labels: {group}")
            group_rows = rows(f"{folder}/cases.jsonl")
            for case in group_rows:
                key = case["case_id"]
                if key in cases or key not in labels:
                    raise ValueError(f"Duplicate case or missing gold: {key}")
                if case.get("gold") != {k: v for k, v in labels[key].items() if k != "case_id"}:
                    raise ValueError(f"Embedded/separate gold mismatch: {key}")
                if not isinstance(case["sections"], list):
                    raise TypeError(f"Invalid sections: {key}")
                cases[key] = (group, case, labels[key])
            if set(labels) != {r["case_id"] for r in group_rows}:
                raise ValueError(f"Orphan gold labels: {group}")
        for split in ("dev", "test"):
            for case in rows(f"splits/{split}_cases.jsonl"):
                key = case["case_id"]
                if key in splits or key not in cases or case != cases[key][1]:
                    raise ValueError(f"Duplicate/unknown/changed split case: {key}")
                splits[key] = split
        if set(splits) != set(cases):
            raise ValueError("Split coverage is incomplete")
        # All variants from the same source must stay in the same split.
        source_splits = {}
        for key, (_, case, _) in cases.items():
            source = case["patient"]["external_id"]
            if source in source_splits and source_splits[source] != splits[key]:
                raise ValueError(f"Patient leakage across splits: {key}")
            source_splits[source] = splits[key]
        for name in ("README.md", "manifest/summary.json", "manifest/distribution.csv", "splits/splits.json"):
            read(name)
    return cases, splits, files


def section_key(source):
    if source in {"chief_complaint", "present_illness"}:
        return "subjective"
    if source.endswith("history"):
        return "history"
    if source in {"admission_status", "discharge_status", "physical_exam", "exam", "imaging"}:
        return "objective"
    if "diagnosis" in source:
        return "assessment"
    return "plan"


def app_sections(sections):
    from app.modules.documents.service import TEMPLATES, plain_document

    grouped = {key: [] for key, _ in TEMPLATES["admission"]}
    for section in sections:
        if section.get("text"):
            grouped[section_key(section["id"])].append(section["text"])
    return [{"id": key, "title": title, "text": "\n\n".join(grouped[key]),
             "editor_json": plain_document("\n\n".join(grouped[key])), "bindings": []}
            for key, title in TEMPLATES["admission"]]


def timestamp(value):
    return datetime.fromisoformat(value[:10] + "T12:00:00+08:00").timestamp()


def populate(engine, cases, splits, password):
    from app.core.db import new_id
    from app.modules.clinical_facts.models import ClinicalFact, FactHead, FactSnapshot
    from app.modules.clinical_facts.service import classify_statement, fact_view
    from app.modules.documents.models import ClinicalDocument, DocumentConfirmation, DocumentRevision
    from app.modules.identity.models import User
    from app.modules.identity.service import hash_password
    from app.modules.patients.models import Encounter, EncounterGrant, Patient
    from app.modules.rounds.models import Round
    from sqlalchemy.orm import Session

    mappings = []
    with Session(engine) as db, db.begin():
        doctor = User(username="doctor", name="数据集测试医生", department="神经外科", role="doctor",
                      password_hash=hash_password(password))
        db.add(doctor)
        db.flush()
        for number, (key, (group, case, gold)) in enumerate(sorted(cases.items()), 1):
            patient = Patient(external_id=f"dataset:{key}", hospital_no=f"SIM-{number:04d}",
                              name=f"模拟-{key}", sex="未知", birth_date="")
            db.add(patient)
            db.flush()

            def encounter(record, suffix, active=False, *, key=key, patient=patient,
                          case=case, group=group, number=number):
                item = Encounter(external_id=f"dataset:{key}:{suffix}", patient_id=patient.id,
                                 department=case["department"], ward=f"模拟-{splits[key]}-{group}",
                                 bed=f"{number:04d}", admitted_at=record["admitted_at"],
                                 discharged_at=None if active else record.get("discharged_at"),
                                 synced_at=timestamp(record["admitted_at"]))
                db.add(item)
                db.flush()
                db.add(EncounterGrant(encounter_id=item.id, user_id=doctor.id))
                return item

            current = encounter(case["encounter"], "current", active=True)
            at = timestamp(case["encounter"].get("discharged_at") or case["encounter"]["admitted_at"])
            round_item = Round(encounter_id=current.id, owner_id=doctor.id, client_key=new_id(),
                               occurred_at=at, created_at=at, updated_at=at, input_text=case["full_text"])
            db.add(round_item)
            db.flush()
            facts = []
            for raw in case.get("facts", []):
                classified = classify_statement(raw["text"])
                classified["section"] = section_key(raw.get("source", ""))
                fact = ClinicalFact(encounter_id=current.id, statement=raw["text"], **classified,
                                    source={"kind": "manual", "dataset_case": key, "round_id": round_item.id,
                                            "quote": raw.get("quote", ""), "occurred_at": at},
                                    status=raw.get("status", "pending"), is_demo=True, author_id=doctor.id,
                                    reviewer_id=doctor.id if raw.get("status") == "confirmed" else None,
                                    created_at=at)
                db.add(fact)
                facts.append(fact)
            db.flush()
            snapshot = FactSnapshot(encounter_id=current.id, version=1, author_id=doctor.id,
                                    facts=[fact_view(f) for f in facts if f.status == "confirmed"], created_at=at)
            db.add(snapshot)
            db.flush()
            db.add(FactHead(encounter_id=current.id, version=1, snapshot_id=snapshot.id))

            def document(item, raw_sections, created_at, confirmed=False, current_round=None,
                         snapshot_id=None, *, patient=patient):
                sections = app_sections(raw_sections)
                doc = ClinicalDocument(encounter_id=item.id, owner_id=doctor.id, client_key=new_id(),
                                       document_type="admission", revision=1, sections=sections,
                                       created_at=created_at, updated_at=created_at,
                                       round_id=current_round, snapshot_id=snapshot_id)
                db.add(doc)
                db.flush()
                revision = DocumentRevision(document_id=doc.id, number=1, sections=sections,
                                            snapshot_id=snapshot_id, author_id=doctor.id, created_at=created_at)
                db.add(revision)
                db.flush()
                if confirmed:
                    db.add(DocumentConfirmation(document_id=doc.id, revision=1, revision_id=revision.id,
                                                actor_id=doctor.id, created_at=created_at,
                                                patient_context={"patient_id": patient.id, "encounter_id": item.id,
                                                                 "name": patient.name, "hospital_no": patient.hospital_no,
                                                                 "department": item.department, "bed": item.bed},
                                                export_text="\n\n".join(s["text"] for s in sections)))
                return doc

            doc = document(current, case["sections"], at, current_round=round_item.id, snapshot_id=snapshot.id)
            for index, history in enumerate(case.get("history", [])):
                historical = encounter(history, f"history-{index}")
                document(historical, history["sections"], timestamp(history["admitted_at"]),
                         confirmed=history.get("confirmed", False))
            mappings.append((key, group, splits[key], case.get("variant", "clean"), case["subtype"],
                             patient.id, current.id, doc.id, dumps(case), dumps(gold)))
    return mappings


def build_database(source, output, password="demo-change-me"):
    if os.environ.get("APP_ENV", "").lower() == "production":
        raise ValueError("Production environment is not supported")
    source, output = Path(source).resolve(), Path(output).resolve()
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite existing database: {output}")
    cases, splits, files = read_dataset(source)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Build and verify off to the side; a failed build never replaces an existing database.
    with tempfile.TemporaryDirectory(prefix="dataset-build-", dir=output.parent) as temporary:
        staging = Path(temporary) / "sandbox.db"
        url = f"sqlite:///{staging.as_posix()}"
        env = {**os.environ, "DATABASE_URL": url, "APP_ENV": "development", "TEXT_MODEL_PROVIDER": "disabled"}
        subprocess.run([sys.executable, "-m", "alembic", "-c", str(ROOT / "backend/alembic.ini"),
                        "upgrade", "head"], cwd=ROOT / "backend", env=env, check=True, capture_output=True)
        from app.core.db import all_models, make_engine

        all_models()
        engine = make_engine(url)
        try:
            mappings = populate(engine, cases, splits, password)
        finally:
            engine.dispose()
        with closing(sqlite3.connect(staging)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript("""
                CREATE TABLE dataset_cases (
                    case_id TEXT PRIMARY KEY, scenario_group TEXT NOT NULL, split TEXT NOT NULL,
                    variant TEXT NOT NULL, subtype TEXT NOT NULL,
                    patient_id TEXT NOT NULL REFERENCES patients(id),
                    encounter_id TEXT NOT NULL REFERENCES encounters(id),
                    document_id TEXT NOT NULL REFERENCES clinical_documents(id),
                    payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
                    gold_json TEXT NOT NULL CHECK(json_valid(gold_json))
                );
                CREATE INDEX ix_dataset_split_group ON dataset_cases(split, scenario_group);
                CREATE TABLE dataset_files (name TEXT PRIMARY KEY, sha256 TEXT NOT NULL, content BLOB NOT NULL);
                CREATE TABLE dataset_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            db.executemany("INSERT INTO dataset_cases VALUES (?,?,?,?,?,?,?,?,?,?)", mappings)
            db.executemany("INSERT INTO dataset_files VALUES (?,?,?)",
                           [(name, hashlib.sha256(content).hexdigest(), content) for name, content in files.items()])
            report = {"cases": len(cases), "groups": dict(Counter(v[0] for v in cases.values())),
                      "splits": dict(Counter(splits.values())), "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                      "patients": db.execute("SELECT count(*) FROM patients").fetchone()[0],
                      "encounters": db.execute("SELECT count(*) FROM encounters").fetchone()[0],
                      "documents": db.execute("SELECT count(*) FROM clinical_documents").fetchone()[0],
                      "facts": db.execute("SELECT count(*) FROM clinical_facts").fetchone()[0],
                      "history_confirmations": db.execute("SELECT count(*) FROM document_confirmations").fetchone()[0]}
            db.execute("INSERT INTO dataset_metadata VALUES ('build_report',?)", (dumps(report),))
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("Database integrity validation failed")
            db.commit()
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            db.execute("PRAGMA journal_mode=DELETE")
        # Exclusive creation also protects against another process creating output during the build.
        with output.open("xb") as destination, staging.open("rb") as database:
            import shutil
            shutil.copyfileobj(database, destination)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Path to processed_data.zip")
    parser.add_argument("--output", type=Path, default=ROOT / "work/processed-data/simulation.db")
    args = parser.parse_args()
    report = build_database(args.source, args.output)
    print(dumps({"database": str(args.output.resolve()), **report}))


if __name__ == "__main__":
    main()
