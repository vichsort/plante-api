"""What the API refuses to start with, and what it only warns about."""
import pytest
from structlog.testing import capture_logs

from src.bootstrap.settings import Settings, check_startup_settings

STRONG_KEY = "k" * 32


@pytest.mark.parametrize("key", ["dev_secret_key_change_in_production", "your_secret_key_here", "short"])
def test_a_placeholder_or_short_secret_key_stops_the_api(key: str) -> None:
    # Arrange: the key signs the access tokens and the image links; a known one lets anyone forge them
    settings = Settings(_env_file=None, secret_key=key)

    # Act & Assert
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        check_startup_settings(settings)


def test_a_log_email_backend_with_verification_on_is_only_a_warning() -> None:
    # Arrange: fine in development (the code is in the log), a locked sign-up in production
    settings = Settings(_env_file=None, secret_key=STRONG_KEY, email_backend="log", email_verification_required=True)

    # Act
    with capture_logs() as logs:
        check_startup_settings(settings)

    # Assert
    assert [entry["event"] for entry in logs] == ["settings.verification_codes_only_in_log"]


def test_sound_settings_pass_quietly() -> None:
    # Arrange
    settings = Settings(_env_file=None, secret_key=STRONG_KEY, email_backend="smtp")

    # Act
    with capture_logs() as logs:
        check_startup_settings(settings)

    # Assert
    assert logs == []
