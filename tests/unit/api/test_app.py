"""The assembled app: what `create_app` sets up from the settings and the package."""
import tomllib
from pathlib import Path

import pytest
from dependency_injector import providers
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.bootstrap.container import Container
from src.bootstrap.settings import Settings
from src.main import create_app

SITE = "https://planteai.org"
_PYPROJECT = Path(__file__).parents[3] / "pyproject.toml"


def _app(**settings: str) -> FastAPI:
    container = Container()
    container.settings.override(providers.Object(Settings(_env_file=None, secret_key="k" * 32, **settings)))
    return create_app(container)


def _preflight(client: TestClient, origin: str, headers: str = "authorization,content-type"):
    return client.options(
        "/garden",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": headers,
        },
    )


def test_the_openapi_version_is_the_one_in_pyproject() -> None:
    declared = tomllib.loads(_PYPROJECT.read_text())["project"]["version"]

    assert create_app().version == declared


def test_the_site_may_call_the_api_with_a_token() -> None:
    client = TestClient(_app(cors_origins=f"{SITE}, https://www.planteai.org"))

    for origin in (SITE, "https://www.planteai.org"):
        response = _preflight(client, origin)
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin


def test_another_origin_is_not_allowed() -> None:
    client = TestClient(_app(cors_origins=SITE))

    response = _preflight(client, "https://evil.example")

    assert "access-control-allow-origin" not in response.headers


def test_without_origins_there_is_no_cors() -> None:
    client = TestClient(_app())

    response = client.get("/health/liveness", headers={"Origin": SITE})

    assert "access-control-allow-origin" not in response.headers


def test_a_trailing_slash_in_an_origin_still_matches() -> None:
    # Browsers send the origin without it, so "https://planteai.org/" would never match
    client = TestClient(_app(cors_origins=f"{SITE}/"))

    assert _preflight(client, SITE).headers["access-control-allow-origin"] == SITE


def test_the_site_can_read_the_rate_limit_and_correlation_headers() -> None:
    client = TestClient(_app(cors_origins=SITE))

    response = client.get("/health/liveness", headers={"Origin": SITE})

    exposed = response.headers["access-control-expose-headers"]
    for header in ("X-Correlation-ID", "Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining"):
        assert header in exposed


def test_the_site_can_read_an_unexpected_error() -> None:
    # Starlette answers unexpected errors outside every middleware: without care, a 500 has no CORS
    # header, and the browser hides it from the site as a network failure
    app = _app(cors_origins=SITE)

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("boom")

    response = TestClient(app, raise_server_exceptions=False).get("/boom", headers={"Origin": SITE})

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "PLANTE_5000_INTERNAL_ERROR"
    assert response.headers["access-control-allow-origin"] == SITE


def test_the_site_can_read_a_rate_limit_refusal() -> None:
    # 15 logins a minute per IP; the empty body is refused, but counts
    client = TestClient(_app(cors_origins=SITE))

    responses = [client.post("/auth/login", headers={"Origin": SITE}) for _ in range(40)]

    refused = [response for response in responses if response.status_code == 429]
    assert refused
    assert all(response.headers["access-control-allow-origin"] == SITE for response in refused)


@pytest.mark.parametrize("origins", ["*", f"{SITE},*"])
def test_a_wildcard_origin_is_refused(origins: str) -> None:
    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        _app(cors_origins=origins)
