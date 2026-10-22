# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import json
import os
import subprocess

from app.modules.audio.processing import remux_for_playback


def test_compatibility_container_preserves_every_opus_packet(tmp_path, opus_audio):
    source, playback = tmp_path / "original.ogg", tmp_path / "playback.webm"
    source.write_bytes(opus_audio)
    remux_for_playback(source, playback)

    def packets(path):
        result = subprocess.run([os.environ.get("FFPROBE_BIN", "ffprobe"), "-v", "error",
                                 "-show_packets", "-show_data_hash", "sha256", "-of", "json", str(path)],
                                check=True, capture_output=True)
        return [packet["data_hash"] for packet in json.loads(result.stdout)["packets"]]

    original_packets = packets(source)
    assert original_packets and packets(playback) == original_packets
