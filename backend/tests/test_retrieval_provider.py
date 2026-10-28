# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

import importlib.util
from pathlib import Path

import pytest


@pytest.fixture
def common(monkeypatch):
    monkeypatch.setattr("dotenv.load_dotenv", lambda *args, **kwargs: False)
    scripts = Path(__file__).resolve().parents[1] / "app/modules/pdf检索/scripts"
    monkeypatch.syspath_prepend(str(scripts))
    spec = importlib.util.spec_from_file_location("retrieval_provider_common", scripts / "common.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_local_development_keeps_local_encoder_without_requiring_api_credentials(common, monkeypatch, tmp_path):
    monkeypatch.setenv("RAG_EMBEDDING_PROVIDER", "local")
    monkeypatch.setenv("SILICONFLOW_EMBEDDING_MODEL", "remote-only-model")
    monkeypatch.delenv("SILICONFLOW_API_KEY", raising=False)
    cfg = common.load_config()
    encoder = common.make_embedder(cfg, tmp_path)
    assert encoder.__class__.__name__ == "LocalBGEM3Encoder"
    assert encoder.model_id == cfg["embedding_model_id"]
    assert encoder._model is None


def test_api_deployment_keeps_siliconflow_encoder(common, monkeypatch, tmp_path):
    monkeypatch.setenv("RAG_EMBEDDING_PROVIDER", "siliconflow")
    monkeypatch.setenv("SILICONFLOW_EMBEDDING_MODEL", "remote-model")
    cfg = common.load_config()
    encoder = common.make_embedder(cfg, tmp_path)
    assert isinstance(encoder, common.SiliconFlowEmbedder)
    assert encoder.model_id == "remote-model"


def test_invalid_embedding_provider_is_rejected(common, monkeypatch):
    monkeypatch.setenv("RAG_EMBEDDING_PROVIDER", "unsupported")
    with pytest.raises(ValueError, match="RAG_EMBEDDING_PROVIDER"):
        common.load_config()
