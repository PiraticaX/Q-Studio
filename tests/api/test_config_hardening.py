"""Configuration hardening: development conveniences never activate on a deployed URL."""
import pytest

from qstudio_api.config import Settings


def make(monkeypatch, **env):
    for k in ("QSTUDIO_ENV", "QSTUDIO_PUBLIC_URL", "QSTUDIO_SECRET_KEY", "QSTUDIO_COOKIE_SECURE", "QSTUDIO_EMAIL_BACKEND"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@127.0.0.1/none")
    return Settings()


def test_dev_tools_only_on_loopback(monkeypatch):
    assert make(monkeypatch, QSTUDIO_ENV="development", QSTUDIO_PUBLIC_URL="http://localhost:8000").dev_tools_enabled
    assert not make(monkeypatch, QSTUDIO_ENV="development", QSTUDIO_PUBLIC_URL="https://studio.example.com").dev_tools_enabled
    assert not make(monkeypatch, QSTUDIO_ENV="staging", QSTUDIO_PUBLIC_URL="http://localhost:8000").dev_tools_enabled


def test_insecure_default_key_refused_when_deployed(monkeypatch):
    s = make(monkeypatch, QSTUDIO_ENV="development", QSTUDIO_PUBLIC_URL="https://studio.example.com")
    with pytest.raises(RuntimeError):
        _ = s.secret_key


@pytest.mark.parametrize("env", ["staging", "production"])
def test_deployed_environments_are_hardened(monkeypatch, env):
    s = make(monkeypatch, QSTUDIO_ENV=env, QSTUDIO_PUBLIC_URL="https://studio.example.com",
             QSTUDIO_SECRET_KEY="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=", QSTUDIO_COOKIE_SECURE="false")
    assert s.is_production
    with pytest.raises(RuntimeError, match="COOKIE_SECURE"):
        s.validate()
