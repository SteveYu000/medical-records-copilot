# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Real Responses evaluation through actual application endpoints, with a NEW SQLite DB.

Run from backend: python -m evaluation.evaluate_completion --output ../work/completion-evaluation
Only public case excerpts are sent. No mock, target future text, or hidden active-section
draft is supplied to the model. Whole-insertion exact matching is scored afterwards.
The acceptance simulation is an optimistic oracle, not a clinical efficacy study.
"""
import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import time
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import httpx


def checked(response):
    if response.status_code >= 400:
        raise RuntimeError(f"Application request failed: HTTP {response.status_code}")
    return response.json()


def percentile(values, q):
    values = sorted(values)
    return round(values[max(0, math.ceil(len(values) * q) - 1)], 1) if values else None


def options(row, target):
    """Whole insertions only: the UI cannot accept just a matching prefix."""
    result, prefix, cursor = row["result"], row["prefix"], row["cursor"]
    if result.get("status") != "ready" or (row["mode"] == "candidates" and row["visible_ms"] >= 3000):
        return []
    edits = result.get("candidates", []) if row["mode"] == "candidates" else [
        {"text": result.get("text", ""), "replace_tail": ""}]
    answer = []
    for rank, edit in enumerate(edits):
        tail = edit.get("replace_tail", "")
        proposal = (prefix[:-len(tail)] if tail else prefix) + edit["text"]
        added = len(proposal) - cursor
        if added > 0 and target.startswith(proposal):
            actions = rank + 2 if row["mode"] == "candidates" else 1  # Down(s)+Enter / Tab
            answer.append({"added": added, "actions": actions, "rank": rank + 1,
                "mode": row["mode"], "text": edit["text"], "replace_tail": tail,
                "visible_ms": row["visible_ms"], "gain": added - actions})
    return answer


def replay(rows, cases, condition, pause_ms):
    baseline = typed = actions = accepted = probes = 0
    for case in cases:
        target, cursor = case["target"], 0
        baseline += len(target)
        grouped = {}
        for row in rows:
            if row["case_id"] == case["id"] and row["condition"] == condition:
                grouped.setdefault(row["cursor"], []).append(row)
        for position, entries in sorted(grouped.items()):
            if position < cursor:
                continue
            typed += position - cursor
            cursor = position
            probes += 1
            choices = [c for entry in entries for c in options(entry, target)
                       if c["visible_ms"] <= pause_ms and c["gain"] > 0]
            if choices:
                # Optimistic oracle: physician recognizes the most useful correct suggestion.
                chosen = max(choices, key=lambda c: (c["gain"], -c["visible_ms"]))
                cursor += chosen["added"]
                actions += chosen["actions"]
                accepted += 1
        typed += len(target) - cursor
    return {"baseline_characters": baseline, "manually_typed_characters": typed,
        "characters_saved": baseline - typed, "characters_saved_pct": round((baseline - typed) / baseline * 100, 1),
        "selection_actions": actions, "proxy_actions_reduced_pct": round((baseline - typed - actions) / baseline * 100, 1),
        "accepted_insertions": accepted, "visited_probes": probes, "pause_ms": pause_ms}


async def run(args, dataset, output):
    database = output / "evaluation.db"
    if database.exists() and not args.resume:
        raise SystemExit("Use a new output directory: evaluation.db already exists")
    old_manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8")) if args.resume else None
    cases = dataset["cases"][:args.cases]
    if old_manifest and (old_manifest["dataset_sha256"] != hashlib.sha256(Path(args.dataset).read_bytes()).hexdigest()
                         or old_manifest["probes_per_case"] != args.probes
                         or old_manifest["cases"] != [case["id"] for case in cases]):
        raise SystemExit("Resume requires the same dataset, cases and probes")
    # Set before importing ANY application configuration or database modules.
    os.environ.update(DATABASE_URL="sqlite:///" + database.as_posix(), APP_ENV="development",
        STORAGE_ROOT=(output / "audio").as_posix(), TASK_MODE="local", ASR_PROVIDER="demo",
        COOKIE_SECURE="false", REASONABLENESS_ENABLED="false", REASONABLENESS_WEB_ENABLE="false",
        PDF_RETRIEVAL_URL="", CACHE_ENABLED="false")
    from sqlalchemy import select

    from app.core.config import get_settings
    from app.core.db import Base, all_models, new_id, session_factory
    from app.modules.identity.models import User
    from app.modules.identity.service import hash_password
    from app.modules.patients.models import Encounter, Patient
    from app.modules.text_model.adapters import PROMPT_VERSION

    settings = get_settings()
    if settings.text_model_provider != "http" or settings.text_model_protocol != "responses" or not settings.text_model_name:
        raise SystemExit("Configure a real Responses model; template/mock evaluation is disallowed")
    provider_sha256 = hashlib.sha256(Path(__file__).resolve().parents[1].joinpath(
        "app/modules/text_model/adapters.py").read_bytes()).hexdigest()
    if old_manifest and (old_manifest["model"] != settings.text_model_name
                         or old_manifest["prompt_version"] != PROMPT_VERSION
                         or old_manifest.get("provider_source_sha256") != provider_sha256):
        raise SystemExit("Resume requires the same model, prompt and provider source")
    all_models()
    factory = session_factory()
    Base.metadata.create_all(factory.kw["bind"])
    password = uuid.uuid4().hex
    with factory.begin() as db:
        user = db.scalar(select(User).where(User.username == "evaluation"))
        if user:
            user.password_hash = hash_password(password)
        else:
            db.add(User(username="evaluation", name="公开病例评估", department="evaluation", role="admin",
                        password_hash=hash_password(password)))
    from app.main import app

    rows = [json.loads(line) for line in (output / "responses.jsonl").read_text(encoding="utf-8").splitlines()] if args.resume else []
    manifest = {"created_at": old_manifest["created_at"] if old_manifest else datetime.now(UTC).isoformat(), "model": settings.text_model_name,
        "endpoint": settings.text_model_base_url.split("?")[0], "protocol": "responses",
        "reasoning_effort": settings.text_model_reasoning_effort, "prompt_version": PROMPT_VERSION,
        "provider_source_sha256": provider_sha256,
        "dataset_sha256": hashlib.sha256(Path(args.dataset).read_bytes()).hexdigest(),
        "cases": [case["id"] for case in cases], "probes_per_case": args.probes,
        "conditions": ["prefix_only", "patient_facts"], "host": platform.system(),
        "measurement": "Real model + in-process HTTP app. Excludes browser/network-to-app/rendering. Adds debounce 150/600 ms arithmetically.",
        "selection": "Whole insertion exact reference match; best positive net saving (oracle). Characters are not pinyin keystrokes."}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver",
                                 trust_env=False, timeout=150) as client:
        checked(await client.post("/api/auth/login", json={"username": "evaluation", "password": password}))
        for case in cases:
            for condition in manifest["conditions"]:
                existing = [r for r in rows if r["case_id"] == case["id"] and r["condition"] == condition]
                if len(existing) == args.probes * 2:
                    continue
                if existing:
                    raise SystemExit("Partial condition cannot resume; choose a new output directory")
                with factory.begin() as db:
                    patient = Patient(external_id=new_id(), hospital_no=new_id(), name="公开病例-" + case["id"],
                                      sex="unknown", birth_date="1900-01-01")
                    db.add(patient)
                    db.flush()
                    encounter = Encounter(external_id=new_id(), patient_id=patient.id, department=case["department"],
                        ward="evaluation", bed=case["id"], admitted_at="2026-10-17", synced_at=time.time())
                    db.add(encounter)
                    db.flush()
                    encounter_id = encounter.id
                if condition == "patient_facts":
                    fact_ids = []
                    for observation in case["observations"]:
                        fact = checked(await client.post(f"/api/encounters/{encounter_id}/facts", json={
                            "statement": observation, "section": case["section"], "concept": "公开病例观察"}))
                        checked(await client.post(f"/api/facts/{fact['id']}/decision", json={"status": "confirmed"}))
                        fact_ids.append(fact["id"])
                    checked(await client.post("/api/fact-snapshots", json={
                        "encounter_id": encounter_id, "expected_version": 0, "fact_ids": fact_ids}))
                doc = checked(await client.post(f"/api/encounters/{encounter_id}/documents", json={
                    "document_type": "transfer" if case["section"] == "course" else "rounds", "client_key": new_id()}))
                if case["section"] not in {s["id"] for s in doc["sections"]}:
                    raise RuntimeError("Evaluation section missing in template")
                session, target = new_id(), case["target"]
                # Fixed evenly spaced probes, selected before seeing model outputs.
                positions = sorted({max(2, round(len(target) * i / (args.probes + 1))) for i in range(1, args.probes + 1)})
                for seq, cursor in enumerate(positions, 1):
                    context = {"editor_session_id": session, "input_seq": seq, "local_version": seq,
                        "document_revision": doc["revision"], "section_id": case["section"],
                        "prefix": target[:cursor], "suffix": "", "cursor": cursor + 1,
                        "snapshot_id": doc["snapshot_id"], "document_sections": []}

                    async def one(mode, doc=doc, context=context, case=case, condition=condition, cursor=cursor, target=target):
                        start = time.monotonic()
                        response = await client.post(f"/api/documents/{doc['id']}/completion/{mode}", json={
                            **context, "request_id": new_id(), "remaining_budget_ms": 2850})
                        elapsed = round((time.monotonic() - start) * 1000, 1)
                        if response.status_code >= 400:
                            raise RuntimeError(f"Completion endpoint failed: HTTP {response.status_code}")
                        value = response.json() if mode == "candidates" else json.loads(response.text.strip().splitlines()[-1])
                        row = {"case_id": case["id"], "condition": condition, "cursor": cursor,
                            "prefix": context["prefix"], "mode": mode, "app_ms": elapsed,
                            "visible_ms": elapsed + (150 if mode == "candidates" else 600), "result": value}
                        row["exact_options"] = options(row, target)
                        with (output / "responses.jsonl").open("a", encoding="utf-8") as file:
                            file.write(json.dumps(row, ensure_ascii=False) + "\n")
                        return row
                    pair = await asyncio.gather(one("candidates"), one("continuation"))
                    rows.extend(pair)
                    print(json.dumps({"case": case["id"], "condition": condition, "probe": seq,
                        "statuses": [r["result"]["status"] for r in pair],
                        "app_ms": [r["app_ms"] for r in pair]}, ensure_ascii=True), flush=True)
    summary = {"manifest": manifest, "request_count": len(rows), "latency": {}, "replay": {}}
    for mode in ("candidates", "continuation"):
        subset = [r for r in rows if r["mode"] == mode]
        summary["latency"][mode] = {"requests": len(subset),
            "statuses": dict(Counter(r["result"]["status"] for r in subset)),
            "app_p50_ms": percentile([r["app_ms"] for r in subset], .5),
            "app_p95_ms": percentile([r["app_ms"] for r in subset], .95),
            "visible_p95_ms": percentile([r["visible_ms"] for r in subset], .95),
            "max_app_ms": max((r["app_ms"] for r in subset), default=None),
            "late_candidates_discarded": sum(r["mode"] == "candidates" and r["visible_ms"] >= 3000 and r["result"]["status"] == "ready" for r in subset),
            "exact_match_probes": sum(bool(r["exact_options"]) for r in subset)}
    for condition in manifest["conditions"]:
        summary["replay"][condition] = [replay(rows, cases, condition, pause) for pause in (800, 2000, 120000)]
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    factory.kw["bind"].dispose()
    print(json.dumps({"output": str(output), "requests": len(rows), "latency": summary["latency"],
                      "replay": summary["replay"]}, ensure_ascii=True), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=str(Path(__file__).with_name("public_cases.json")))
    parser.add_argument("--output", required=True)
    parser.add_argument("--probes", type=int, default=12)
    parser.add_argument("--cases", type=int, default=4)
    parser.add_argument("--resume", action="store_true", help="Resume completed case/condition groups from this evaluator")
    args = parser.parse_args()
    if not 1 <= args.probes <= 40 or not 1 <= args.cases <= 4:
        parser.error("Use 1–40 probes per case and 1–4 cases")
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    asyncio.run(run(args, json.loads(Path(args.dataset).read_text(encoding="utf-8")), output))


if __name__ == "__main__":
    main()
