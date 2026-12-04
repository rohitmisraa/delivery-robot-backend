"""Server-only settings. Environment prefix: ROBOT_."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ROBOT_", extra="ignore")

    server_mode: str = "lan"
    public_base_url: str = "http://127.0.0.1:8000"
    jwt_secret: str = "dev-secret-change-me"
    db_path: str = "data/robot.db"
    log_dir: str = "logs"
    auth_required: bool | None = None
    device_token_ttl_s: int = 0
    rate_sensor_hz: float = 20
    rate_sensor_burst: float = 40
    rate_frame_hz: float = 10
    rate_frame_burst: float = 20
    rate_public_per_min: float = 60
    rate_public_burst: float = 20
    rate_login_per_min: float = 10
    retention_days: int = 30
    alert_webhook_url: str = ""
    fallback_mode: str = "hold"
    start_threads: bool = True
    vision_enabled: bool = True
    model_path: str = "models/yolov8n.onnx"
    bind_host: str = "127.0.0.1"
    bind_port: int = 8000
    session_ttl_s: int = 12 * 3600
    max_frame_bytes: int = 100_000
    max_ws_clients: int = 8
    proto_version: int = 1
    seed_admin_user: str = ""
    seed_admin_password: str = ""
    seed_markers: bool = True
    lease_ttl_ms: int = 3000
    # Internet links (VPS, phone hotspot) have 0.3-1 s round trips. 0 keeps the shared config
    # value; the VPS sets these so manual input and commands survive one slow round trip.
    manual_ttl_ms: int = 0
    cmd_ttl_ms: int = 0
    device_online_ms: int = 1000

    def auth_on(self) -> bool:
        if self.auth_required is None:
            return self.server_mode == "vps"
        return bool(self.auth_required)


def load_settings(overrides: dict | None = None) -> Settings:
    settings = Settings()
    if not overrides:
        return settings
    known = set(Settings.model_fields)
    clean = {k: v for k, v in overrides.items() if k in known}
    return settings.model_copy(update=clean)


def assert_bind_safe(settings: Settings, host: str | None = None) -> None:
    host = host if host is not None else settings.bind_host
    loopback = host in ("127.0.0.1", "localhost", "::1")
    if not loopback and not settings.auth_on():
        raise RuntimeError(
            "Refusing to bind a public interface while operator auth is disabled"
        )
