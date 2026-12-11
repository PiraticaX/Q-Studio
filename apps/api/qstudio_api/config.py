"""Centralised configuration loaded from environment variables (12-factor)."""
from __future__ import annotations

import base64
import os
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    v = os.environ.get(name)
    return default if v in (None, "") else int(v)


@dataclass
class Settings:
    env: str = field(default_factory=lambda: os.environ.get("QSTUDIO_ENV", "development"))
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", ""))
    public_url: str = field(default_factory=lambda: os.environ.get("QSTUDIO_PUBLIC_URL", "http://localhost:8000"))
    api_prefix: str = "/api/v1"
    secret_key_b64: str = field(default_factory=lambda: os.environ.get("QSTUDIO_SECRET_KEY", ""))
    cors_origins: list[str] = field(default_factory=lambda: [o.strip() for o in os.environ.get(
        "QSTUDIO_CORS_ORIGINS", "").split(",") if o.strip()])
    session_days: int = field(default_factory=lambda: _int("QSTUDIO_SESSION_DAYS", 14))
    cookie_secure: bool = field(default_factory=lambda: _bool("QSTUDIO_COOKIE_SECURE", False))
    email_verification_required: bool = field(default_factory=lambda: _bool("QSTUDIO_EMAIL_VERIFICATION", True))
    email_backend: str = field(default_factory=lambda: os.environ.get("QSTUDIO_EMAIL_BACKEND", "console"))
    email_from: str = field(default_factory=lambda: os.environ.get("QSTUDIO_EMAIL_FROM", "Q-Studio <no-reply@localhost>"))
    smtp_host: str = field(default_factory=lambda: os.environ.get("SMTP_HOST", ""))
    smtp_port: int = field(default_factory=lambda: _int("SMTP_PORT", 587))
    smtp_user: str = field(default_factory=lambda: os.environ.get("SMTP_USER", ""))
    smtp_password: str = field(default_factory=lambda: os.environ.get("SMTP_PASSWORD", ""))
    outbox_dir: Path = field(default_factory=lambda: Path(os.environ.get("QSTUDIO_OUTBOX_DIR", REPO_ROOT / "var" / "outbox")))
    storage_backend: str = field(default_factory=lambda: os.environ.get("QSTUDIO_STORAGE_BACKEND", "local"))
    storage_dir: Path = field(default_factory=lambda: Path(os.environ.get("QSTUDIO_STORAGE_DIR", REPO_ROOT / "var" / "objects")))
    s3_bucket: str = field(default_factory=lambda: os.environ.get("QSTUDIO_S3_BUCKET", ""))
    aws_region: str = field(default_factory=lambda: os.environ.get("AWS_REGION", "ap-south-1"))
    google_client_id: str = field(default_factory=lambda: os.environ.get("GOOGLE_CLIENT_ID", ""))
    google_client_secret: str = field(default_factory=lambda: os.environ.get("GOOGLE_CLIENT_SECRET", ""))
    # Deprecated compatibility flag. Google is an additional sign-in method;
    # production email/password accounts are verified once at registration.
    google_only_auth: bool = field(default_factory=lambda: _bool("QSTUDIO_GOOGLE_ONLY_AUTH", False))
    stripe_secret_key: str = field(default_factory=lambda: os.environ.get("STRIPE_SECRET_KEY", ""))
    stripe_webhook_secret: str = field(default_factory=lambda: os.environ.get("STRIPE_WEBHOOK_SECRET", ""))
    stripe_prices: str = field(default_factory=lambda: os.environ.get("STRIPE_PRICE_IDS", ""))  # plan=price_xxx,...
    razorpay_key_id: str = field(default_factory=lambda: os.environ.get("RAZORPAY_KEY_ID", ""))
    razorpay_key_secret: str = field(default_factory=lambda: os.environ.get("RAZORPAY_KEY_SECRET", ""))
    razorpay_webhook_secret: str = field(default_factory=lambda: os.environ.get("RAZORPAY_WEBHOOK_SECRET", ""))
    razorpay_plans: str = field(default_factory=lambda: os.environ.get("RAZORPAY_PLAN_IDS", ""))
    rate_limit_per_minute: int = field(default_factory=lambda: _int("QSTUDIO_RATE_LIMIT_PER_MINUTE", 600))
    auth_rate_limit_per_minute: int = field(default_factory=lambda: _int("QSTUDIO_AUTH_RATE_LIMIT_PER_MINUTE", 20))
    max_upload_bytes: int = field(default_factory=lambda: _int("QSTUDIO_MAX_UPLOAD_BYTES", 20 * 1024 * 1024))
    inline_file_bytes: int = field(default_factory=lambda: _int("QSTUDIO_INLINE_FILE_BYTES", 1024 * 1024))
    inline_result_bytes: int = field(default_factory=lambda: _int("QSTUDIO_INLINE_RESULT_BYTES", 512 * 1024))
    web_dist: Path = field(default_factory=lambda: Path(os.environ.get("QSTUDIO_WEB_DIST", REPO_ROOT / "apps" / "web" / "dist")))
    serve_web: bool = field(default_factory=lambda: _bool("QSTUDIO_SERVE_WEB", True))
    trust_proxy: bool = field(default_factory=lambda: _bool("QSTUDIO_TRUST_PROXY", False))
    crypto_policy_version: str = field(default_factory=lambda: os.environ.get("QSTUDIO_CRYPTO_POLICY_VERSION", "2026-12"))
    manifest_signing_key_id: str = field(default_factory=lambda: os.environ.get("QSTUDIO_MANIFEST_SIGNING_KEY_ID", ""))
    manifest_signing_private_key_b64: str = field(default_factory=lambda: os.environ.get("QSTUDIO_MANIFEST_SIGNING_PRIVATE_KEY_B64", ""))
    manifest_signing_public_key_b64: str = field(default_factory=lambda: os.environ.get("QSTUDIO_MANIFEST_SIGNING_PUBLIC_KEY_B64", ""))

    @property
    def is_production(self) -> bool:
        """Hardened mode: any deployed environment (staging and production)."""
        return self.env in ("production", "staging")

    @property
    def dev_tools_enabled(self) -> bool:
        """Development conveniences (e-mail outbox endpoint, insecure default key) are available only
        in development mode *and* when the public URL is a loopback address, so a misconfigured
        internet-facing deployment can never expose verification or reset tokens."""
        from urllib.parse import urlparse
        host = (urlparse(self.public_url).hostname or "").lower()
        return self.env in ("development", "test") and host in ("localhost", "127.0.0.1", "::1")

    @property
    def secret_key(self) -> bytes:
        if not self.secret_key_b64:
            if not self.dev_tools_enabled:
                raise RuntimeError("QSTUDIO_SECRET_KEY must be set outside local development")
            return b"dev-only-insecure-key-32-bytes!!"
        key = base64.b64decode(self.secret_key_b64)
        if len(key) != 32:
            raise RuntimeError("QSTUDIO_SECRET_KEY must be 32 bytes, base64-encoded")
        return key

    def validate(self) -> None:
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is required")
        if self.is_production:
            _ = self.secret_key
            if not self.cookie_secure:
                raise RuntimeError("QSTUDIO_COOKIE_SECURE must be true in production")
            if self.email_backend == "console":
                raise RuntimeError("Configure QSTUDIO_EMAIL_BACKEND=smtp in production")
            if self.google_only_auth and not self.google_enabled:
                raise RuntimeError("QSTUDIO_GOOGLE_ONLY_AUTH requires GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET")

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)



settings = Settings()
