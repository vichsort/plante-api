"""
The log format and what reaches it, for every process: the API, the worker, the scheduler and the
maintainer's command. Everything goes through the standard library's `logging`, so the libraries'
lines (uvicorn, Celery) come out in the same format as ours.
"""
import logging

import structlog
from structlog.typing import Processor

from src.bootstrap.settings import Settings

# Who may log below WARNING. A closed list, because libraries write secrets in their INFO and DEBUG
# lines: httpx logs every URL it calls, and PlantNet takes its key in the query.
_VERBOSE_LOGGERS = ("src", "__main__", "uvicorn", "celery")


def configure_logging(settings: Settings) -> None:
    level = logging.getLevelNamesMapping()[settings.log_level]
    # Every line gets these, ours and the libraries'
    shared: list[Processor] = [
        structlog.contextvars.merge_contextvars,  # correlation_id
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
    ]
    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            *shared,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )

    rendering: list[Processor] = (
        [structlog.processors.format_exc_info, structlog.processors.JSONRenderer(ensure_ascii=False)]
        if settings.log_format == "json"
        else [structlog.dev.ConsoleRenderer()]
    )
    handler = logging.StreamHandler()
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=shared,
            processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, *rendering],
        )
    )

    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(max(level, logging.WARNING))
    for name in _VERBOSE_LOGGERS:
        logger = logging.getLogger(name)
        logger.handlers.clear()  # uvicorn installs its own before loading the app
        logger.propagate = True
        logger.setLevel(level)
    logging.getLogger("uvicorn.error").setLevel(logging.NOTSET)  # uvicorn sets it; follow `uvicorn`
    # `api.request_completed` already covers each request, and without the query, where the signed
    # image links carry their signature
    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.propagate = False
