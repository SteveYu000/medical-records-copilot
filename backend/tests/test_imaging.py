# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import io



import pytest

from PIL import Image

from sqlalchemy import select



from app.core.config import get_settings

from app.modules.imaging import client as imaging_client

from app.modules.imaging import image as imaging_image

from app.modules.imaging.errors import ImagingInvalid, ImagingRejected

from app.modules.imaging.models import ImagingStudy

from app.modules.identity.models import User

from app.modules.patients.models import Encounter





def png_bytes(width: int = 32, height: int = 32) -> bytes:

    buffer = io.BytesIO()

    Image.new("RGB", (width, height), (20, 30, 40)).save(buffer, format="PNG")

    return buffer.getvalue()





def fake_report(**overrides):

    report = {

        "findings": "右额叶见高密度影，周围水肿。",

        "impression": "右额叶脑出血。",

        "modality": "ct",

        "body_part": "head",

        "laterality": "right",

        "measurements": [],

        "uncertainty": [],

        "quality": "adequate",

        "degraded": False,

        "model": "fake-vision",

        "prompt_version": "imaging-report-v2",

        "request_id": "req-1",

        "latency_ms": 42,

        "raw_output": "{}",

    }

    report.update(overrides)

    return report





@pytest.fixture

def encounter_id(client):

    return client.get("/api/encounters").json()["items"][0]["id"]





def test_imaging_reports_503_when_endpoint_unreachable(client, encounter_id, monkeypatch):

    monkeypatch.setenv("RADAR_BASE_URL", "http://127.0.0.1:9")

    monkeypatch.setenv("RADAR_MODEL_NAME", "fake-vision")

    monkeypatch.setenv("RADAR_RETRY_ATTEMPTS", "0")

    get_settings.cache_clear()

    response = client.post(f"/api/encounters/{encounter_id}/imaging",

                           params={"kind": "ct", "filename": "scan.png"},

                           content=png_bytes(), headers={"content-type": "image/png"})

    assert response.status_code == 503





def test_imaging_lists_empty_for_encounter(client, encounter_id):

    assert client.get(f"/api/encounters/{encounter_id}/imaging").json() == []





def test_imaging_analyzes_and_is_idempotent(client, encounter_id, monkeypatch):

    calls = []



    async def fake(image, kind="ct", note=""):

        calls.append((image.sha256, kind, note))

        return fake_report()



    monkeypatch.setattr(imaging_client, "analyze", fake)

    payload = png_bytes()

    first = client.post(f"/api/encounters/{encounter_id}/imaging",

                        params={"kind": "ct", "filename": "scan.png", "note": "突发头痛"},

                        content=payload)

    assert first.status_code == 200, first.text

    body = first.json()

    assert body["reused"] is False

    assert body["study"]["findings"].startswith("右额叶")

    assert body["study"]["impression"] == "右额叶脑出血。"

    assert body["study"]["status"] == "draft"

    assert body["study"]["sha256"]

    assert body["text"].startswith("影像所见：")



    second = client.post(f"/api/encounters/{encounter_id}/imaging",

                         params={"kind": "ct", "filename": "scan.png", "note": "突发头痛"},

                         content=payload)

    assert second.status_code == 200, second.text

    assert second.json()["reused"] is True

    assert second.json()["study"]["id"] == body["study"]["id"]

    assert len(calls) == 1





def test_imaging_rejects_invalid_images_and_kinds(client, encounter_id):

    invalid = client.post(f"/api/encounters/{encounter_id}/imaging",

                          params={"kind": "ct", "filename": "scan.png"},

                          content=b"not an image")

    assert invalid.status_code == 422

    bad_kind = client.post(f"/api/encounters/{encounter_id}/imaging",

                           params={"kind": "pet", "filename": "scan.png"},

                           content=png_bytes())

    assert bad_kind.status_code == 422





def test_imaging_rejects_oversized_body_before_provider(client, encounter_id, monkeypatch):

    monkeypatch.setenv("RADAR_MAX_BYTES", str(1024 * 1024))

    get_settings.cache_clear()

    response = client.post(f"/api/encounters/{encounter_id}/imaging",

                           params={"kind": "ct", "filename": "scan.png"},

                           content=b"x" * (1024 * 1024 + 1))

    assert response.status_code == 413





def test_parse_report_accepts_json_and_heading_fallback():

    json_report = imaging_client.parse_report(

        '```json\n{"is_medical_image":true,"modality":"ct","body_part":"head","laterality":"left",'

        '"findings":["左侧基底节高密度影"],"impression":"脑出血","measurements":[],'

        '"uncertainty":["单层图像"],"quality":"adequate"}\n```')

    assert json_report["findings"] == "左侧基底节高密度影"

    assert json_report["impression"] == "脑出血"



    heading = imaging_client.parse_report("影像所见：右额叶低密度影。\n影像印象：脑梗死可能。")

    assert "低密度影" in heading["findings"]

    assert heading["impression"] == "脑梗死可能。"



    with pytest.raises(ImagingRejected):

        imaging_client.parse_report('{"is_medical_image": false, "findings": [], "impression": ""}')

    with pytest.raises(ImagingInvalid):

        imaging_client.parse_report("")





def test_image_preprocess_downscales_and_strips_metadata():

    prepared = imaging_image.prepare(png_bytes(3000, 1000), "scan.png", max_bytes=5 * 1024 * 1024,

                                     max_dimension=1024, jpeg_quality=88)

    assert prepared.mime == "image/jpeg"

    assert max(prepared.width, prepared.height) <= 1024

    assert (prepared.original_width, prepared.original_height) == (3000, 1000)

    assert prepared.content.startswith(b"\xff\xd8")





def test_confirm_and_import_fact(client, encounter_id, monkeypatch):

    async def fake(image, kind="ct", note=""):

        return fake_report()



    monkeypatch.setattr(imaging_client, "analyze", fake)

    created = client.post(f"/api/encounters/{encounter_id}/imaging",

                          params={"kind": "ct", "filename": "scan.png"}, content=png_bytes()).json()

    study_id = created["study"]["id"]



    imported = client.post(f"/api/imaging/{study_id}/import-fact")

    assert imported.status_code == 409



    confirmed = client.post(f"/api/imaging/{study_id}/decision", json={"status": "confirmed"})

    assert confirmed.status_code == 200, confirmed.text

    assert confirmed.json()["status"] == "confirmed"



    imported = client.post(f"/api/imaging/{study_id}/import-fact")

    assert imported.status_code == 200, imported.text

    assert imported.json()["section"] == "objective"

    assert imported.json()["source"]["study_id"] == study_id

    again = client.post(f"/api/imaging/{study_id}/import-fact")

    assert again.status_code == 200

    assert again.json()["id"] == imported.json()["id"]





def test_review_uses_only_confirmed_imaging_evidence(client, environment, monkeypatch):

    async def fake(image, kind="ct", note=""):

        return fake_report()



    monkeypatch.setattr(imaging_client, "analyze", fake)

    encounter_id = client.get("/api/encounters").json()["items"][0]["id"]

    created = client.post(f"/api/encounters/{encounter_id}/imaging",

                          params={"kind": "ct", "filename": "scan.png"}, content=png_bytes()).json()

    study_id = created["study"]["id"]



    with environment.begin() as db:

        doctor = db.scalar(select(User).where(User.username == "doctor"))

        encounter = db.get(Encounter, encounter_id)

        from app.modules.documents.models import ClinicalDocument

        import time

        document = ClinicalDocument(

            encounter_id=encounter.id, owner_id=doctor.id, client_key=f"imaging-review-{time.time_ns()}",

            document_type="admission", revision=3,

            sections=[{"id": "assessment", "title": "诊断", "editor_json": {"type": "doc"},

                       "text": "诊断：脑出血。患者诉头痛3小时。", "bindings": []}],

            pending_note="", updated_at=time.time())

        db.add(document)

        db.flush()

        document_id = document.id



    # Draft imaging must not count as evidence.

    draft = client.post(f"/api/documents/{document_id}/reasonableness").json()

    assert "triad_missing_imaging" in {item["code"] for item in draft["findings"]}

    assert draft["imaging_evidence"] is None



    assert client.post(f"/api/imaging/{study_id}/decision", json={"status": "confirmed"}).status_code == 200

    reviewed = client.post(f"/api/documents/{document_id}/reasonableness?force=true").json()

    codes = {item["code"] for item in reviewed["findings"]}

    assert "triad_missing_imaging" not in codes

    assert reviewed["imaging_evidence"][0]["id"] == study_id

    assert reviewed["provenance"]["imaging_sources"] == 1

    assert any(node["source"] == "imaging" for node in reviewed["evidence_graph"]["nodes"])





def test_review_flags_imaging_diagnosis_conflict(client, environment, monkeypatch):

    async def fake(image, kind="ct", note=""):

        return fake_report(findings="颅内未见明确出血灶。", impression="未见出血。")



    monkeypatch.setattr(imaging_client, "analyze", fake)

    encounter_id = client.get("/api/encounters").json()["items"][0]["id"]

    created = client.post(f"/api/encounters/{encounter_id}/imaging",

                          params={"kind": "ct", "filename": "scan.png"}, content=png_bytes()).json()

    study_id = created["study"]["id"]

    assert client.post(f"/api/imaging/{study_id}/decision", json={"status": "confirmed"}).status_code == 200



    from app.modules.documents.models import ClinicalDocument

    import time

    with environment.begin() as db:

        doctor = db.scalar(select(User).where(User.username == "doctor"))

        encounter = db.get(Encounter, encounter_id)

        document = ClinicalDocument(

            encounter_id=encounter.id, owner_id=doctor.id, client_key=f"imaging-conflict-{time.time_ns()}",

            document_type="admission", revision=4,

            sections=[{"id": "assessment", "title": "诊断", "editor_json": {"type": "doc"},

                       "text": "诊断：脑出血。患者诉头痛3小时。", "bindings": []}],

            pending_note="", updated_at=time.time())

        db.add(document)

        db.flush()

        document_id = document.id



    result = client.post(f"/api/documents/{document_id}/reasonableness").json()

    conflict = next(item for item in result["findings"] if item["code"] == "triad_imaging_conflict")

    assert conflict["severity"] == "red"

    assert conflict["evidence"][0]["kind"] == "imaging"

    assert conflict["evidence"][0]["ref"] == study_id





def test_review_bundle_excludes_rejected(client, environment, encounter_id):

    with environment.begin() as db:

        doctor = db.scalar(select(User).where(User.username == "doctor"))

        study = ImagingStudy(encounter_id=encounter_id, actor_id=doctor.id, kind="ct",

                             findings="x", impression="y", status="rejected", sha256="abc")

        db.add(study)

        db.flush()

    assert client.get(f"/api/encounters/{encounter_id}/imaging").json()[0]["status"] == "rejected"

