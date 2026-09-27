"""Smoke test the deployed demo with fictional data only."""

import json
import re
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080").rstrip("/")


def request(path, method="GET", body=None, expected=200):
    payload = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = Request(BASE + path, data=payload, headers=headers, method=method)
    try:
        with urlopen(req, timeout=15) as response:
            status = response.status
            raw = response.read()
            content_type = response.headers.get("Content-Type", "")
    except HTTPError as exc:
        status = exc.code
        raw = exc.read()
        content_type = exc.headers.get("Content-Type", "")
    assert status == expected, (path, status, expected, raw[:500])
    return json.loads(raw) if "application/json" in content_type else raw.decode("utf-8")


health = request("/health")
assert health == {
    "status": "ok", "demo_auth": True, "chat_configured": False, "asr_configured": False,
}
html = request("/")
assert "<div id=\"root\"></div>" in html
js_path = re.search(r'src="([^"]+\.js)"', html).group(1)
js = request(js_path)
assert "神志清楚" in js

encounter = request("/api/encounters", "POST", {
    "patient_ref": f"VM-DEMO-{int(time.time())}", "department": "全科",
})
encounter_id = encounter["id"]
transcript = request(f"/api/encounters/{encounter_id}/transcripts", "POST", {
    "text": "虚构患者胸痛三天，神志清楚，计划查心电图。",
})
transcript_id = transcript["id"]

event_base = f"/api/encounters/{encounter_id}/events"
complaint = request(event_base + "/manual", "POST", {
    "transcript_id": transcript_id, "type": "chief_complaint", "text": "胸痛三天",
    "source_quote": "胸痛三天", "polarity": "positive", "certainty": "confirmed",
})
plan = request(event_base + "/manual", "POST", {
    "transcript_id": transcript_id, "type": "test", "text": "心电图",
    "source_quote": "心电图", "status": "planned",
})
assert plan["status"] == "planned"
request(event_base + "/manual", "POST", {
    "transcript_id": transcript_id, "type": "test", "text": "心电图",
    "source_quote": "心电图", "status": "ordered",
}, expected=400)
for event in (complaint, plan):
    reviewed = request(f"{event_base}/{event['id']}", "PATCH", {"review_status": "confirmed"})
    assert reviewed["review_status"] == "confirmed"

candidates = request("/api/completions/candidates", "POST", {
    "prefix": "神志", "section": "查体",
})
assert {item["insert_text"] for item in candidates} == {"清楚", "不清"}
request(f"/api/encounters/{encounter_id}/extract", "POST", expected=503)

draft_task = request(f"/api/encounters/{encounter_id}/drafts", "POST")
assert draft_task["status"] == "completed", draft_task
drafts = request(f"/api/encounters/{encounter_id}/drafts")
assert len(drafts) == 1
draft = drafts[0]
assert "胸痛三天" in draft["content"]
assert "心电图" in draft["content"]
assert len(draft["evidence_map"]) >= 2
quality = request(f"/api/encounters/{encounter_id}/drafts/{draft['id']}/quality")
assert isinstance(quality, list)
confirmed = request(
    f"/api/encounters/{encounter_id}/drafts/{draft['id']}/confirm", "POST",
    {"expected_version": draft["version"]},
)
assert confirmed["confirmed"] is True

print(json.dumps({
    "result": "passed", "encounter_id": encounter_id,
    "checks": ["health", "frontend", "encounter", "transcript", "event review",
               "order guard", "candidate terms", "AI fallback", "draft evidence",
               "quality", "confirmation"],
}, ensure_ascii=False))
