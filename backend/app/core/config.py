from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "智能健康管理 API"
    app_env: str = "development"
    api_prefix: str = "/api"
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: str = ""
    database_url: str = "sqlite:///./health_assistant.db"
    database_startup_retries: int = Field(default=10, ge=1, le=60)
    database_startup_retry_seconds: float = Field(default=1.0, gt=0, le=30)
    upload_dir: str = "./uploads"
    auth_token_secret: str = "dev-health-assistant-change-me"
    auth_token_ttl_seconds: int = Field(default=3600, ge=60, le=86400)
    auth_refresh_ttl_seconds: int = Field(default=604800, ge=3600, le=2592000)
    ai_rate_limit_requests: int = Field(default=20, ge=1, le=1000)
    ai_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    login_rate_limit_requests: int = Field(default=30, ge=1, le=1000)
    refresh_rate_limit_requests: int = Field(default=60, ge=1, le=1000)
    upload_rate_limit_requests: int = Field(default=20, ge=1, le=1000)
    entry_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    metrics_token: str = ""
    log_level: str = "INFO"
    log_json: bool = True
    assistant_name: str = "健康助手 AI"
    assistant_role: str = "本项目的医疗健康资料整理助手"
    assistant_scope: str = "个人健康档案、体检报告、药品记录、药品说明书和项目健康知识库"
    vector_db_url: str = ""
    vector_collection: str = "health_documents_bge_m3"
    local_llm_base_url: str = "http://localhost:11434"
    local_llm_provider: Literal["ollama", "llama_cpp"] = "ollama"
    local_llm_chat_base_url: str = ""
    local_llm_api_key: SecretStr = SecretStr("")
    local_llm_model: str = "qwen3:14b"
    fast_llm_model: str = "qwen2.5:7b"
    local_llm_enabled: bool = False
    embedding_model: str = "bge-m3"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    reranker_enabled: bool = False
    reranker_cache_dir: str = "/Volumes/SHARE/health-assistant-models"
    web_search_enabled: bool = True
    web_search_url: str = "http://127.0.0.1:8080/search"
    web_search_timeout_seconds: int = 8
    web_search_max_results: int = 5
    web_search_domains: str = "gov.cn,nhc.gov.cn,nmpa.gov.cn,who.int,cdc.gov,mayoclinic.org,medlineplus.gov"
    ocr_python: str = "/usr/bin/python"
    ocr_output_dir: str = "./uploads/ocr"
    ocr_timeout_seconds: int = 600
    ocr_medicine_timeout_seconds: int = Field(default=300, ge=30, le=1200)
    ocr_medicine_use_orientation: bool = False
    ocr_medicine_crop_model: Literal["off", "mobile", "server"] = "off"
    ocr_max_side: int = Field(default=2400, ge=640, le=4800)
    ocr_max_image_pixels: int = Field(default=40_000_000, ge=1_000_000, le=100_000_000)
    ocr_max_pending_jobs: int = Field(default=2, ge=1, le=20)
    ocr_max_active_jobs: int = Field(default=2, ge=1, le=20)
    ocr_max_owner_jobs: int = Field(default=2, ge=1, le=20)
    ocr_max_owner_active_jobs: int = Field(default=1, ge=1, le=20)
    ocr_idle_poll_max_seconds: float = Field(default=5.0, ge=0.5, le=30)
    ocr_worker_enabled: bool = True
    ocr_use_orientation: bool = True
    ocr_use_unwarping: bool = True
    ocr_save_engine_result: bool = False
    ocr_cpu_threads: int = Field(default=4, ge=1, le=32)
    leaflet_output_dir: str = "./uploads/leaflets"
    leaflet_browser_timeout_seconds: int = 30
    leaflet_browser_ready_timeout_seconds: int = 8
    leaflet_browser_user_data_dir: str = "./runtime/leaflet-browser"
    leaflet_browser_executable_path: str = ""
    leaflet_browser_headless: bool = True
    leaflet_browser_max_retries: int = 1
    leaflet_admin_user_ids: str = ""
    wechat_app_id: str = ""
    wechat_app_secret: str = ""
    notifications_enabled: bool = False
    notification_templates: str = "{}"
    notification_field_mapping: str = '{}'
    notification_page: str = "pages-sub/medicine_manage/medicine_manage"
    notification_poll_seconds: int = Field(default=30, ge=1, le=3600)
    notification_http_timeout_seconds: int = Field(default=10, ge=1, le=60)
    notification_max_attempts: int = Field(default=3, ge=1, le=10)
    notification_batch_size: int = Field(default=100, ge=1, le=1000)
    rag_min_score: float = 1.0
    rag_top_k: int = 4
    rag_candidate_k: int = 20
    rag_vector_cache_seconds: int = Field(default=60, ge=0, le=600)
    rag_vector_hnsw_ef: int = Field(default=128, ge=16, le=4096)
    rag_hnsw_m: int = Field(default=16, ge=4, le=64)
    rag_hnsw_ef_construct: int = Field(default=100, ge=16, le=4096)
    redis_url: str = ""
    rag_shared_cache_seconds: int = Field(default=600, ge=0, le=3600)

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    @property
    def cors_origin_list(self) -> list[str]:
        if self.cors_origins == "*":
            return ["*"]
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def leaflet_admin_user_id_list(self) -> list[str]:
        return [user_id.strip() for user_id in self.leaflet_admin_user_ids.split(",") if user_id.strip()]

    def validate_runtime(self) -> None:
        if self.local_llm_provider == "llama_cpp":
            chat_url = self.local_llm_chat_base_url.strip()
            parsed_chat_url = urlsplit(chat_url)
            if parsed_chat_url.scheme not in ("http", "https") or not parsed_chat_url.hostname:
                raise ValueError("LOCAL_LLM_CHAT_BASE_URL must be an absolute HTTP(S) URL when llama.cpp is selected")
        if self.app_env == "production":
            if (len(self.auth_token_secret) < 32 or self.auth_token_secret.startswith(("dev-", "change-me", "<"))):
                raise ValueError("Production requires a generated AUTH_TOKEN_SECRET of at least 32 characters")
            if "*" in self.cors_origin_list:
                raise ValueError("Production CORS_ORIGINS must contain explicit origins or be empty")
            if self.metrics_token and len(self.metrics_token) < 32:
                raise ValueError("Production METRICS_TOKEN must contain at least 32 characters")

settings = Settings()
