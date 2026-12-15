"""What reaches the log, and in which format, for the API and the workers."""
import json
import logging
from collections.abc import Iterator

import pytest
import structlog
from celery import signals

from src.bootstrap import celery_config
from src.bootstrap.log_config import configure_logging
from src.bootstrap.settings import Settings

_APP = "src.modules.garden"


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    """The configuration is global: puts back what the other tests run with."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    config = structlog.get_config()
    structlog.contextvars.clear_contextvars()
    yield
    structlog.contextvars.clear_contextvars()
    structlog.configure(**config)
    root.handlers[:] = handlers
    root.setLevel(level)


def _settings(**values: str) -> Settings:
    return Settings(_env_file=None, **values)


def _lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    return [json.loads(line) for line in capsys.readouterr().err.splitlines()]


def test_json_logs_carry_the_event_its_fields_and_the_request(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(_settings(log_format="json"))
    structlog.contextvars.bind_contextvars(correlation_id="req-1")

    structlog.stdlib.get_logger(_APP).warning("quota.refund_failed", user_id="42")

    [line] = _lines(capsys)
    assert line.pop("timestamp")
    assert line == {
        "event": "quota.refund_failed",
        "user_id": "42",
        "level": "warning",
        "logger": _APP,
        "correlation_id": "req-1",
    }


def test_library_logs_come_out_in_the_same_format(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(_settings(log_format="json"))

    try:
        raise RuntimeError("boom")
    except RuntimeError:
        logging.getLogger("uvicorn.error").exception("Exception in %s", "ASGI application")

    [line] = _lines(capsys)
    assert line["event"] == "Exception in ASGI application"
    assert line["level"] == "error"
    assert "RuntimeError: boom" in str(line["exception"])


@pytest.mark.parametrize("level", ["INFO", "DEBUG"])
def test_the_provider_key_in_a_url_never_reaches_the_log(level: str, capsys: pytest.CaptureFixture[str]) -> None:
    # httpx logs every URL it calls at INFO, and PlantNet takes its key in the query
    configure_logging(_settings(log_format="json", log_level=level))

    logging.getLogger("httpx").info("HTTP Request: POST https://my-api.plantnet.org/?api-key=secret")
    logging.getLogger("httpcore.connection").debug("api-key=secret")

    assert _lines(capsys) == []


def test_a_library_warning_is_kept(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(_settings(log_format="json"))

    logging.getLogger("botocore").warning("clock skew")

    assert [line["event"] for line in _lines(capsys)] == ["clock skew"]


def test_uvicorn_access_lines_are_off(capsys: pytest.CaptureFixture[str]) -> None:
    # `api.request_completed` already covers each request, without the query (signed image links)
    configure_logging(_settings(log_format="json"))

    logging.getLogger("uvicorn.access").info("GET /images/a.jpg?sig=secret 200")

    assert _lines(capsys) == []


def test_the_level_holds_back_what_is_below_it(capsys: pytest.CaptureFixture[str]) -> None:
    # Uvicorn gives this one a level of its own before loading the app
    logging.getLogger("uvicorn.error").setLevel(logging.INFO)
    configure_logging(_settings(log_format="json", log_level="ERROR"))

    log = structlog.stdlib.get_logger(_APP)
    log.info("quiet")
    log.error("loud")
    logging.getLogger("botocore").warning("quiet too")
    logging.getLogger("uvicorn.error").info("quiet as well")

    assert [line["event"] for line in _lines(capsys)] == ["loud"]


def test_the_console_format_is_for_people(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(_settings())

    structlog.stdlib.get_logger(_APP).info("plante.startup")

    output = capsys.readouterr().err
    assert "plante.startup" in output
    assert not output.startswith("{")


def test_the_worker_logs_like_the_api(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    # Celery sets up its own logging unless something answers this signal
    monkeypatch.setattr(celery_config, "get_settings", lambda: _settings(log_format="json"))

    signals.setup_logging.send(sender=None)
    logging.getLogger("celery.app.trace").info("Task garden.break_missed_streaks succeeded")

    assert [line["event"] for line in _lines(capsys)] == ["Task garden.break_missed_streaks succeeded"]
