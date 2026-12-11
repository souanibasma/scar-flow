"""Central configuration. Every secret comes from scar-flow/.env (or the process environment)."""
import re
from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore", env_ignore_empty=True)

    database_url: str = "postgresql+psycopg://scarflow:scarflow@localhost:5433/scarflow"
    app_secret_key: str = ""
    cookie_secure: bool = False
    app_url: str = "http://localhost:8000"  # public address of SCAR FLOW, used in OAuth redirects and emails

    google_client_id: str = ""
    google_client_secret: str = ""

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    timezone: str = "Africa/Tunis"
    auto_sync_minutes: int = 10

    shopify_enabled: bool = False
    shopify_store_domain: str = "ca9263.myshopify.com"
    shopify_client_id: str = ""
    shopify_client_secret: str = ""
    shopify_access_token: str = ""  # legacy custom apps (created before 2026) only
    shopify_api_version: str = "2026-10"
    shopify_public_url: str = "https://scartn.shop"

    # Extra hosts a delivery connector may reach over http / private network. Empty in normal use.
    delivery_allowed_private_hosts: str = ""

    ai_enabled: bool = False
    ai_provider: str = "anthropic"
    ai_api_key: str = ""
    ai_model: str = "claude-opus-5-5"
    ai_effort: str = "medium"

    @model_validator(mode="after")
    def check(self):
        if len(self.app_secret_key) < 32:
            raise ValueError("APP_SECRET_KEY is missing or shorter than 32 characters. Run: python scripts/init_env.py")
        if self.shopify_enabled:
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.myshopify\.com", self.shopify_store_domain):
                raise ValueError("SHOPIFY_STORE_DOMAIN must be the xxx.myshopify.com domain, not the public website")
            if not re.fullmatch(r"\d{4}-\d{2}", self.shopify_api_version):
                raise ValueError("SHOPIFY_API_VERSION must look like 2026-10")
            if not self.shopify_access_token and not (self.shopify_client_id and self.shopify_client_secret):
                raise ValueError("SHOPIFY_ENABLED=true requires SHOPIFY_CLIENT_ID and SHOPIFY_CLIENT_SECRET")
        if bool(self.google_client_id) != bool(self.google_client_secret):
            raise ValueError("Google sign-in needs both GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET")
        if not re.fullmatch(r"https?://[^/\s]+", self.app_url):
            raise ValueError("APP_URL must look like http://localhost:8000 (no path, no trailing slash)")
        if self.ai_enabled:
            if self.ai_provider != "anthropic":
                raise ValueError("AI_PROVIDER must be 'anthropic' (other providers: see backend/app/integrations/ai/base.py)")
            if not self.ai_api_key:
                raise ValueError("AI_ENABLED=true requires AI_API_KEY")
        return self


    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def smtp_enabled(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)


@lru_cache
def settings() -> Settings:
    return Settings()
