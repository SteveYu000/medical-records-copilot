from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_env: str = "development"
    database_url: str = "sqlite:///./data/dev.db"
    storage_root: Path = Path("data/audio")
    redis_url: str = "redis://localhost:6379/0"
    task_mode: str = "local"  # local CLI worker or celery; never run ASR in HTTP requests
    asr_provider: str = "qwen_flash"
    asr_model: str = "qwen3-asr-flash"
    asr_aligner: str = "Qwen/Qwen3-ForcedAligner-0.6B"
    asr_device: str = "cuda:0"
    asr_language: str = "auto"
    asr_slice_seconds: int = 240
    asr_api_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    asr_api_key: str = Field(default="", repr=False)
    dashscope_api_key: str = Field(default="", repr=False)
    asr_api_timeout_seconds: int = 120
    asr_api_slice_seconds: int = 60
    asr_api_enable_itn: bool = False
    session_hours: int = 8
    session_idle_seconds: int = 1800
    cookie_secure: bool = False
    trusted_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080,http://127.0.0.1:8080"
    max_recording_seconds: int = 3600
    max_chunk_bytes: int = 2 * 1024 * 1024
    max_audio_bytes: int = 40 * 1024 * 1024
    recording_lease_seconds: int = 120
    job_lease_seconds: int = 180
    job_max_attempts: int = 3
    task_dispatch_limit: int = 8
    task_redelivery_seconds: int = 300
    db_pool_size: int = 10
    db_max_overflow: int = 5
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    text_model_provider: str = "disabled"  # http enables model-only completion; template is a disabled legacy alias
    text_model_protocol: str = "responses"  # completion uses the OpenAI Responses API
    text_model_base_url: str = "http://127.0.0.1:8002/v1"
    text_model_name: str = ""
    text_model_api_key: str = Field(default="", repr=False)
    text_model_timeout_seconds: int = 120
    text_model_max_concurrency: int = 4
    text_model_reasoning_effort: str = "none"
    text_model_output_format: str = "json_schema"
    text_model_trust_env: bool = False
    completion_candidate_timeout_ms: int = 3000
    completion_local_enabled: bool = True
    completion_stream_enabled: bool = True
    completion_memory_min_accepts: int = 3
    completion_memory_confidence: float = 0.45
    completion_memory_context_chars: int = 24
    completion_memory_cache_seconds: int = 30
    completion_corpus_enabled: bool = True
    completion_corpus_path: str = "data/completion_corpus.json"
    completion_corpus_min_count: int = 8
    completion_corpus_confidence: float = 0.35
    pdf_retrieval_url: str = ""
    cache_enabled: bool = True
    knowledge_cache_ttl_seconds: int = 300
    cache_max_value_bytes: int = 262144
    # 病历合理性审查（每 N 秒一轮，默认 5 分钟）；间隔可按科室覆盖，如 "神经外科:300,内科:600"
    reasonableness_enabled: bool = True
    review_interval_seconds: int = 300
    review_interval_by_department: str = ""
    review_topk_children: int = 10
    review_top_parents: int = 5
    review_score_samples: int = 3
    review_score_concurrency: int = 8
    review_score_prefilter: int = 15  # 粗筛后参与评分的父块数 M（N→M）
    review_score_batch: int = 10  # 每批评分的父块数（整批一次打分）
    review_guideline_cache_ttl_seconds: int = 300
    review_min_score: float = 0.68  # 稠密相似度预筛阈值（cosine；当前 S4 过滤改用 RRF）
    review_min_score_fallback: float = 0.62  # 一段全低于阈值时的二段阈值（HyKGE 二段检索）
    review_min_rrf: float = 0.12  # RRF 相关度阈值（0–1）；低于该值的父块被过滤
    # 二级检索（网络爬虫，移植 HyKGE search_web）：本地指南 RAG 无依据时，抓 A+医学百科实体摘要
    reasonableness_web_enable: bool = False
    # Supplement local guidelines with web evidence for the primary diagnosis
    # even when the local corpus returns generic neighbors.
    reasonableness_web_supplement: bool = False
    reasonableness_web_sim_threshold: float = 0.2  # 查询—摘要 相似度阈值（HyKGE WEB_Filter_SIM_THRESHOLD）
    reasonableness_web_timeout_seconds: float = 8.0
    reasonableness_web_proxy: str = ""  # 可选，如 http://user:pass@host:port
    reasonableness_web_cache_file: str = ""  # 默认 data/web_description_cache.json
    reasonableness_web_max_entities: int = 10
    # 影像输入（多模态）：RADAR 等影像推理服务，POST <base>/analyze multipart file -> {findings, impression}
    radar_enabled: bool = True
    radar_base_url: str = ""
    radar_model_name: str = ""  # 留空则取 TEXT_MODEL_NAME
    radar_api_key: str = ""
    radar_timeout_seconds: int = 120
    radar_max_bytes: int = 64 * 1024 * 1024
    reasonableness_grade_good: int = 85
    reasonableness_grade_fair: int = 70

    @model_validator(mode="after")
    def production_config(self):
        if self.task_mode not in {"local", "celery"} or self.asr_provider not in {"demo", "qwen", "qwen_flash"}:
            raise ValueError("Invalid task_mode or asr_provider")
        if not 5 <= self.asr_api_timeout_seconds <= 600 or not 1 <= self.asr_api_slice_seconds <= 180:
            raise ValueError("Invalid ASR API timeout or slice duration")
        if self.asr_provider == "qwen_flash":
            from urllib.parse import urlsplit

            endpoint = urlsplit(self.asr_api_base_url)
            if endpoint.scheme not in {"https", "http"} or not endpoint.hostname or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
                raise ValueError("ASR API requires a valid base URL without credentials, query or fragment")
            if not self.asr_model.strip():
                raise ValueError("ASR API requires a model name")
        if self.text_model_provider not in {"disabled", "template", "http"}:
            raise ValueError("Invalid text_model_provider")
        if self.text_model_protocol not in {"responses", "chat"}:
            raise ValueError("Invalid text_model_protocol")
        if self.text_model_output_format not in {"json_schema", "json_object"}:
            raise ValueError("Invalid text_model_output_format")
        if self.text_model_reasoning_effort not in {"", "none", "minimal", "low", "medium", "high"}:
            raise ValueError("Invalid text_model_reasoning_effort")
        if not 4 <= self.text_model_timeout_seconds <= 600 or not 1 <= self.text_model_max_concurrency <= 64:
            raise ValueError("Invalid text model timeout or concurrency")
        if not 1 <= self.completion_candidate_timeout_ms <= 15000:
            raise ValueError("Invalid completion deadline")
        if not 1 <= self.completion_memory_min_accepts <= 100:
            raise ValueError("Invalid completion memory minimum accepts")
        if not 0 <= self.completion_memory_confidence <= 1:
            raise ValueError("Invalid completion memory confidence")
        if not 4 <= self.completion_memory_context_chars <= 120:
            raise ValueError("Invalid completion memory context size")
        if not 1 <= self.completion_memory_cache_seconds <= 3600:
            raise ValueError("Invalid completion memory cache seconds")
        if not 1 <= self.completion_corpus_min_count <= 1000:
            raise ValueError("Invalid completion corpus minimum count")
        if not 0 <= self.completion_corpus_confidence <= 1:
            raise ValueError("Invalid completion corpus confidence")
        if self.text_model_provider == "http" and (not self.text_model_name or not self.text_model_base_url.startswith(("http://", "https://"))):
            raise ValueError("HTTP text model requires a base URL and model name")
        if not 30 <= self.review_interval_seconds <= 86400:
            raise ValueError("Invalid review_interval_seconds")
        if not 1 <= self.review_top_parents <= 20 or not 1 <= self.review_score_samples <= 9:
            raise ValueError("Invalid review_top_parents or review_score_samples")
        if not 1 <= self.review_topk_children <= 100 or not 1 <= self.review_score_concurrency <= 32:
            raise ValueError("Invalid review_topk_children or review_score_concurrency")
        if not 1 <= self.review_score_prefilter <= 200 or not 1 <= self.review_score_batch <= 50:
            raise ValueError("Invalid review_score_prefilter or review_score_batch")
        if not 0 <= self.reasonableness_grade_fair <= self.reasonableness_grade_good <= 100:
            raise ValueError("Invalid reasonableness grade thresholds")
        if not 0 <= self.review_min_score_fallback <= self.review_min_score <= 1:
            raise ValueError("Invalid review similarity thresholds (0<=fallback<=min<=1)")
        if not 0 <= self.review_min_rrf <= 1:
            raise ValueError("Invalid review_min_rrf (0<=rrf<=1)")
        if not 0 <= self.reasonableness_web_sim_threshold <= 1:
            raise ValueError("Invalid reasonableness_web_sim_threshold (0..1)")
        if self.reasonableness_web_proxy and not self.reasonableness_web_proxy.startswith(("http://", "https://")):
            raise ValueError("Invalid reasonableness_web_proxy")
        if self.radar_base_url and not self.radar_base_url.startswith(("http://", "https://")):
            raise ValueError("Invalid radar_base_url")
        if self.app_env == "production":
            if not self.cookie_secure or self.database_url.startswith("sqlite"):
                raise ValueError("Production requires PostgreSQL and COOKIE_SECURE=true")
            if self.asr_provider == "demo":
                raise ValueError("Demo ASR must not be enabled in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
