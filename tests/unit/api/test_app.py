"""The assembled app: what `create_app` sets up from the settings and the package."""
import tomllib
from pathlib import Path

from src.main import create_app

_PYPROJECT = Path(__file__).parents[3] / "pyproject.toml"


def test_the_openapi_version_is_the_one_in_pyproject() -> None:
    declared = tomllib.loads(_PYPROJECT.read_text())["project"]["version"]

    assert create_app().version == declared
