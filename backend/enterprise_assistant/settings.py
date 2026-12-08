from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings):
        # Explicit constructor arguments (tests/operator code) remain highest priority.
        # Local configuration wins over injected environment variables.
        return init_settings, dotenv_settings, env_settings, file_secret_settings

    app_env: Literal["development", "test", "production"] = "development"
    openrouter_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    openrouter_model: str = ""
    gemini_model: str = ""
    application_database_url: SecretStr | None = None
    qdrant_url: str = ""
    qdrant_api_key: SecretStr | None = None
    redis_url: SecretStr | None = None
    request_timeout_seconds: int = Field(default=30, ge=1, le=300)
    max_llm_calls: int = Field(default=12, ge=1, le=30)
    max_repair_attempts: int = Field(default=2, ge=0, le=5)

    jwt_secret: SecretStr | None = None
    jwt_ttl_minutes: int = Field(default=30, ge=1, le=120)

    llm_primary_provider: Literal["openrouter", "gemini"] = "openrouter"
    llm_allow_fallback: bool = False
    llm_max_input_chars: int = Field(default=50000, ge=1000, le=200000)
    llm_max_output_tokens: int = Field(default=2000, ge=100, le=16000)
    llm_max_reported_tokens: int = Field(default=24000, ge=100, le=200000)
    intent_prompt_file: str = ""

    memory_history_turns: int = Field(default=8, ge=1, le=20)
    memory_history_chars: int = Field(default=12000, ge=1000, le=50000)

    sql_max_rows: int = Field(default=200, ge=1, le=1000)
    sql_max_schema_chars: int = Field(default=22000, ge=1000, le=100000)
    sql_max_result_chars: int = Field(default=60000, ge=1000, le=200000)

    embedding_model_path: str = ""
    embedding_model_version: str = ""
    embedding_query_prefix: str = ""
    embedding_passage_prefix: str = ""
    rag_max_chunks: int = Field(default=5000, ge=100, le=20000)
    rag_top_k: int = Field(default=8, ge=1, le=20)
    rag_enable_external_context: bool = False

    hybrid_allow_cross_source: bool = False

    writing_allow_external_evidence: bool = False
    chat_api_enabled: bool = False

    admin_api_enabled: bool = False

    rate_limit_enabled: bool = False
    login_requests_per_minute: int = Field(default=10, ge=1, le=1000)
    user_requests_per_minute: int = Field(default=30, ge=1, le=1000)

    tenant_concurrent_turns: int = Field(default=8, ge=1, le=100)
    user_concurrent_turns: int = Field(default=1, ge=1, le=10)
    concurrency_lease_seconds: int = Field(default=900, ge=600, le=3600)
