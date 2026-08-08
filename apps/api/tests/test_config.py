"""Settings parsing.

`CORS_ORIGINS` is a list field fed from a dotenv file, which pydantic-settings would
otherwise try to JSON-decode before any validator runs — so the documented
`CORS_ORIGINS=http://localhost:3000` used to raise a SettingsError at import time.
"""

from __future__ import annotations

import pytest

from app.core.config import Settings


def _settings(**overrides) -> Settings:
    # _env_file=None keeps the developer's real .env out of the test.
    return Settings(_env_file=None, **overrides)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("http://localhost:3000", ["http://localhost:3000"]),
        (
            "http://localhost:3000,https://si.tesseract.gg",
            ["http://localhost:3000", "https://si.tesseract.gg"],
        ),
        (
            " http://a.test , http://b.test ",
            ["http://a.test", "http://b.test"],
        ),
        ("", []),
    ],
)
def test_cors_origins_accepts_a_comma_separated_string(raw, expected):
    assert _settings(cors_origins=raw).cors_origins == expected


def test_cors_origins_accepts_a_real_list():
    assert _settings(cors_origins=["http://a.test"]).cors_origins == ["http://a.test"]


def test_sync_database_url_swaps_the_driver_for_alembic():
    settings = _settings(
        database_url="postgresql+asyncpg://u:p@localhost:5433/tesseract_si"
    )
    assert settings.sync_database_url == (
        "postgresql+psycopg://u:p@localhost:5433/tesseract_si"
    )


def test_oauth_configuration_flags_require_both_halves():
    assert _settings(google_client_id="id").google_oauth_configured is False
    assert _settings(google_client_secret="secret").google_oauth_configured is False
    assert (
        _settings(
            google_client_id="id", google_client_secret="secret"
        ).google_oauth_configured
        is True
    )
    assert (
        _settings(meta_app_id="id", meta_app_secret="secret").meta_oauth_configured
        is True
    )


def test_ai_is_disabled_without_an_api_key():
    assert _settings(anthropic_api_key="").ai_enabled is False
    assert _settings(anthropic_api_key="sk-ant-x").ai_enabled is True
