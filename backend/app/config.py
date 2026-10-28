from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_SECRET = "dev-only-change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite+pysqlite:///./dev.db"
    secret_key: str = DEFAULT_SECRET
    cookie_secure: bool = False

    # ── single-user mode ────────────────────────────────────────────────────────────────
    # This deployment belongs to one person, so a login screen is a door with no lock on it.
    # When true, get_current_user returns the owner account instead of reading a session cookie,
    # and the frontend never redirects to /login because /auth/me succeeds.
    #
    # SAFETY: this removes the ONLY access control. It is correct when the app is reachable only
    # over a private network (LAN or tailnet) and wrong the moment it is published on the public
    # internet. Set SINGLE_USER_EMAIL so the owner is unambiguous.
    single_user_mode: bool = False
    single_user_email: str = ""
    session_max_age: int = 60 * 60 * 24 * 7

    storage_dir: str = "./storage"
    max_upload_bytes: int = 5 * 1024 * 1024
    max_text_chars: int = 60_000

    llm_provider: str = "anthropic"
    llm_model: str = "claude-sonnet-5-5"
    anthropic_api_key: str = ""
    # DeepSeek's OpenAI-compatible API. The base URL is configurable so a compatible
    # gateway (or a local vLLM) can be pointed at without touching code.
    # KEPT THROUGH THE 2026-10-27 PORT: the regenerated upstream dropped this provider
    # entirely, which would have made the deployed app unable to reach any model.
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"

    environment: str = "development"
    cors_origins: str = "http://localhost:3000"
    enable_docs: bool = True
    trust_proxy_headers: bool = False

    rate_limit_enabled: bool = True
    rate_limit_login_per_15min: int = 10
    rate_limit_login_email_per_15min: int = 10
    rate_limit_register_per_hour: int = 10
    rate_limit_llm_per_hour: int = 30
    rate_limit_export_per_hour: int = 30
    rate_limit_account_per_hour: int = 5

    # ── discovery: job sources, search profiles, background polling ──────────────────
    discovery_enabled: bool = False  # run the background feed poller inside the API process
    discovery_interval_minutes: int = 30
    source_min_interval_minutes: int = 60
    digest_hour_utc: int = 1
    auto_analyse_max_per_run: int = 5
    max_feed_bytes: int = 2 * 1024 * 1024
    max_feed_items: int = 100
    fetch_timeout_seconds: float = 10.0
    max_sources_per_user: int = 20
    max_profiles_per_user: int = 20
    rate_limit_poll_per_hour: int = 20
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True

    upload_retention_days: int = 0  # 0 = keep original uploads until the user deletes them
    max_uncompressed_bytes: int = 50 * 1024 * 1024
    max_pdf_pages: int = 20

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()


def production_problems(s: Settings) -> list[str]:
    problems: list[str] = []
    if s.secret_key == DEFAULT_SECRET or len(s.secret_key) < 32:
        problems.append("SECRET_KEY must be a random value of at least 32 characters")
    if not s.cookie_secure:
        problems.append("COOKIE_SECURE must be true (serve over HTTPS)")
    if s.database_url.startswith("sqlite"):
        problems.append("DATABASE_URL must point to PostgreSQL")
    if s.enable_docs:
        problems.append("ENABLE_DOCS must be false")
    if not s.rate_limit_enabled:
        problems.append("RATE_LIMIT_ENABLED must be true")
    return problems
