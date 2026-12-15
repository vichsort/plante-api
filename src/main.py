import inspect
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version

import structlog
from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware

from src.bootstrap.connections import close_connections
from src.bootstrap.container import Container
from src.bootstrap.log_config import configure_logging
from src.bootstrap.settings import check_startup_settings
from src.bootstrap.wiring import wire
from src.shared.adapters import CircuitBreaker
from src.shared.api import (
    COMMON_ERROR_RESPONSES,
    AuditMiddleware,
    CorrelationIdMiddleware,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
    images_router,
    install_authentication,
    install_cors,
    install_image_links,
    register_exception_handlers,
)

log = structlog.stdlib.get_logger()

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    container = app.state.container
    check_startup_settings(container.settings())

    # init/shutdown_resources só retornam awaitable quando há Resources assíncronos
    if inspect.isawaitable(result := container.init_resources()):
        await result
    log.info("plante.startup")

    yield

    if inspect.isawaitable(result := container.shutdown_resources()):
        await result
    await close_connections(container)

    log.info("plante.shutdown")


def create_app(container: Container | None = None) -> FastAPI:
    if container is None:
        container = Container()
    wire(container)

    app = FastAPI(
        title="PlantE API",
        description="Sistema de identificação e gestão botânica",
        version=version("plante-api"),  # the one in pyproject.toml
        lifespan=lifespan,
    )

    app.state.container = container
    install_authentication(app, container.identity.token_service)
    install_image_links(app, container.adapters.image_storage)

    # Middlewares (registrados na ordem interna -> externa)
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        RateLimitMiddleware,
        redis_provider=container.adapters.redis,
        token_decoder=container.identity.token_service().owner_of,
        # Após uma falha do Redis, só o contador em memória por 30s antes de tentar de novo
        redis_breaker=CircuitBreaker("Redis", failure_threshold=1, recovery_timeout_seconds=30.0),
    )
    app.add_middleware(AuditMiddleware)
    app.add_middleware(CorrelationIdMiddleware)
    if origins := container.settings().cors_origin_list:
        install_cors(app, origins)

    register_exception_handlers(app)

    from src.bootstrap import probes
    from src.modules.achievements import api as achievements
    from src.modules.garden import api as garden
    from src.modules.health import api as health
    from src.modules.identification import api as identification
    from src.modules.identity import api as identity
    for domain in (identity, identification, garden, health, achievements):
        app.include_router(domain.router, responses=COMMON_ERROR_RESPONSES)
    app.include_router(images_router, responses=COMMON_ERROR_RESPONSES)
    # Probes ficam fora do rate limit, então não documentam os erros comuns (ex.: 429)
    app.include_router(probes.router)

    return app

app = create_app()
# Here and not in `create_app`: it is the process's configuration, and tests build other apps
configure_logging(app.state.container.settings())
