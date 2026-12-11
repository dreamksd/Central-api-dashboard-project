"""Application settings, loaded once from environment variables / `.env`.

This module is the ONLY place that reads the environment (see CLAUDE.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MOCK_CENTRAL_BASE_URL = "https://mock-central.invalid"

# Look for `.env` in the repo root first (monorepo layout), then the CWD.
_ENV_FILES = (Path(__file__).resolve().parents[3] / ".env", Path(".env"))


@dataclass(frozen=True)
class TrafficPort:
    device: str
    port: str
    group: str  # wired | wireless
    label: str


def parse_traffic_ports(value: str) -> list[TrafficPort]:
    ports = []
    for entry in (e.strip() for e in value.split(",")):
        if not entry:
            continue
        parts = [p.strip() for p in entry.split(":")]
        if len(parts) != 4 or parts[2] not in ("wired", "wireless") or not all(parts):
            raise ValueError(
                f"TRAFFIC_PORTS entry {entry!r} must be DEVICE:PORT:wired|wireless:LABEL"
            )
        ports.append(TrafficPort(*parts))
    return ports


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILES, env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    # ---- App ----
    app_env: str = "development"
    log_level: str = "INFO"
    enable_api_docs: bool = True
    cors_origins: str = ""

    # ---- Database ----
    database_url: str | None = None  # full override (tests / local dev)
    postgres_host: str = "db"
    postgres_port: int = 5432
    postgres_db: str = "central_dashboard"
    postgres_user: str = "central_dashboard"
    postgres_password: SecretStr = SecretStr("")

    # ---- Auth ----
    jwt_secret: SecretStr = SecretStr("")
    jwt_access_ttl_min: int = 30
    jwt_refresh_ttl_days: int = 7
    cookie_secure: bool = True
    admin_username: str = "admin"
    admin_password: SecretStr = SecretStr("")
    login_max_failures: int = 5
    login_lock_minutes: int = 10

    # ---- Data source ----
    use_mock_data: bool = True
    mock_seed: int = 42
    mock_site_count: int = Field(4, ge=1, le=10)
    mock_switch_count: int = Field(180, ge=10)
    mock_gateway_count: int = Field(4, ge=2)
    mock_ap_count: int = Field(650, ge=1)
    mock_rate_limit_prob: float = Field(0.02, ge=0.0, le=1.0)

    # ---- HPE GreenLake / New Central ----
    hpe_token_url: str = "https://sso.common.cloud.hpe.com/as/token.oauth2"
    hpe_client_id: SecretStr = SecretStr("")
    hpe_client_secret: SecretStr = SecretStr("")
    central_base_url: str = ""
    token_refresh_margin_s: int = 300

    central_page_size: int = 1000
    central_timeout_s: float = 30.0
    central_max_rps: float = 5.0  # account-wide hard limit is 10 req/s
    central_max_retries: int = 6
    central_backoff_base_s: float = 1.0
    central_backoff_max_s: float = 60.0
    central_max_pages: int = 500
    # Skip low-priority jobs when the hourly quota remaining falls below this percentage.
    central_quota_reserve_pct: float = 15.0
    # How interface-trends byte samples are interpreted: per-interval deltas or cumulative counters
    central_trend_bytes_mode: str = "delta"

    # ---- Poller ----
    poll_sites_interval_s: int = 600
    poll_devices_interval_s: int = 120
    poll_clients_interval_s: int = 300
    poll_alerts_interval_s: int = 60
    poll_traffic_interval_s: int = 300
    poll_all_ports_interval_s: int = 3600
    poll_apps_interval_s: int = 900
    # Monitored traffic ports: comma-separated DEVICE:PORT:GROUP:LABEL (GROUP = wired|wireless)
    traffic_ports: str = (
        "DC1-CORE:1/3/11:wired:유선트래픽-01,DC1-CORE:1/4/11:wireless:무선트래픽-01,"
        "DC2-CORE:1/3/11:wired:유선트래픽-02,DC2-CORE:1/4/11:wireless:무선트래픽-02"
    )
    app_top_n_store: int = 50
    poller_concurrency: int = 5

    # ---- Retention ----
    retention_days: int = 30
    event_retention_days: int = 180
    poll_run_retention_days: int = 14

    # ---- Classification (regex vs device name) ----
    switch_core_regex: str = r"(?i)^(?:(?P<building>[A-Z0-9]+)(?:-[A-Z0-9]+)*-)?CORE(?:-?\d+)?$"
    switch_agg_regex: str = r"(?i)^(?P<building>[A-Z0-9]+)-AGG-\d+$"
    switch_access_regex: str = r"(?i)^(?P<building>[A-Z0-9]+)-ACC-\d+$"
    ap_name_regex: str = r"(?i)^(?P<building>[A-Z0-9]+)-(?P<floor>[A-Z0-9]+)-AP-\d+$"
    gateway_ubt_regex: str = r"(?i)^UBT-\d+$"
    gateway_wireless_regex: str = r"(?i)^WLC-\d+$"
    uplink_port_desc_regex: str = r"(?i)(uplink|to[-_ ]?(core|agg))"

    @field_validator("traffic_ports")
    @classmethod
    def _check_traffic_ports(cls, v: str) -> str:
        parse_traffic_ports(v)
        return v

    @field_validator("central_trend_bytes_mode")
    @classmethod
    def _check_trend_mode(cls, v: str) -> str:
        if v not in {"delta", "counter"}:
            raise ValueError("CENTRAL_TREND_BYTES_MODE must be 'delta' or 'counter'")
        return v

    @model_validator(mode="after")
    def _check_live_mode(self) -> Settings:
        if not self.use_mock_data:
            missing = [
                name
                for name, value in (
                    ("HPE_CLIENT_ID", self.hpe_client_id.get_secret_value()),
                    ("HPE_CLIENT_SECRET", self.hpe_client_secret.get_secret_value()),
                    ("CENTRAL_BASE_URL", self.central_base_url),
                )
                if not value
            ]
            if missing:
                raise ValueError(f"Live mode (USE_MOCK_DATA=false) requires: {', '.join(missing)}")
        return self

    # ---- Derived values ----
    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            url = self.database_url
            if url.startswith("postgresql://"):
                url = "postgresql+asyncpg://" + url.removeprefix("postgresql://")
            return url
        pw = quote_plus(self.postgres_password.get_secret_value())
        return (
            f"postgresql+asyncpg://{quote_plus(self.postgres_user)}:{pw}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def effective_central_base_url(self) -> str:
        return MOCK_CENTRAL_BASE_URL if self.use_mock_data else self.central_base_url.rstrip("/")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def traffic_port_list(self) -> list[TrafficPort]:
        return parse_traffic_ports(self.traffic_ports)

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    def job_intervals(self) -> dict[str, int]:
        return {
            "poll_sites": self.poll_sites_interval_s,
            "poll_devices": self.poll_devices_interval_s,
            "poll_clients": self.poll_clients_interval_s,
            "poll_alerts": self.poll_alerts_interval_s,
            "poll_traffic": self.poll_traffic_interval_s,
            "poll_all_ports": self.poll_all_ports_interval_s,
            "poll_apps": self.poll_apps_interval_s,
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
