# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Read/API load profile. Audio burst users require a dedicated account pool."""
import csv
import hashlib
import os
import uuid
from pathlib import Path

from gevent.queue import Queue
from locust import HttpUser, between, task
from locust.exception import StopUser

accounts = Queue()
if os.environ.get("LOAD_ACCOUNTS_CSV"):
    with Path(os.environ["LOAD_ACCOUNTS_CSV"]).open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            accounts.put(row)


class PatientUser(HttpUser):
    weight = 9
    wait_time = between(3, 8)

    def on_start(self):
        self.account = accounts.get_nowait() if not accounts.empty() else {
            "username": os.environ.get("LOAD_USERNAME", "doctor"),
            "password": os.environ.get("LOAD_PASSWORD", "demo-change-me"),
        }
        response = self.client.post("/api/auth/login", json=self.account, name="login")
        if response.status_code != 200:
            raise StopUser()
        self.encounters = self.client.get("/api/encounters?limit=20", name="patient-list").json().get("items", [])

    @task(5)
    def patient_list(self):
        self.client.get("/api/encounters?limit=20", name="patient-list")

    @task(2)
    def detail(self):
        if self.encounters:
            encounter_id = self.encounters[0]["id"]
            self.client.get(f"/api/encounters/{encounter_id}", name="patient-detail")
            self.client.get(f"/api/encounters/{encounter_id}/rounds", name="round-history")


class AudioBurstUser(PatientUser):
    weight = 1
    wait_time = between(20, 40)

    def on_start(self):
        # Distinct account per recording user is required by the one-capture-per-doctor rule.
        if accounts.empty() or not os.environ.get("LOAD_AUDIO_OGG"):
            raise StopUser()
        super().on_start()
        self.audio = Path(os.environ["LOAD_AUDIO_OGG"]).read_bytes()
        self.checksum = hashlib.sha256(self.audio).hexdigest()

    @task(3)
    def submit_short_recording(self):
        if not self.encounters:
            return
        round_response = self.client.post("/api/rounds", name="round-create", json={
            "encounter_id": self.encounters[0]["id"], "client_key": uuid.uuid4().hex,
        })
        if round_response.status_code != 201:
            return
        item_round = round_response.json()
        record_response = self.client.post("/api/recordings", name="recording-start", json={
            "round_id": item_round["id"], "client_key": uuid.uuid4().hex,
        })
        if record_response.status_code != 201:
            return
        recording_id = record_response.json()["id"]
        prefix = f"/api/recordings/{recording_id}"
        uploaded = self.client.put(prefix + "/chunks/0", name="chunk-upload", data=self.audio,
                                   headers={"X-Content-SHA256": self.checksum, "Content-Type": "application/octet-stream"})
        if uploaded.status_code != 200:
            self.client.post(prefix + "/abort", name="recording-abort")
            return
        self.client.post(prefix + "/stop", name="recording-stop", json={
            "expected_chunks": 1, "duration_ms": int(os.environ.get("LOAD_AUDIO_MS", "1000")),
        })
        self.client.post(prefix + "/complete", name="audio-commit")
        self.client.get(prefix + "/jobs", name="job-status")
