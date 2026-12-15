from collections.abc import Sequence

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.errors import ServerErrorMiddleware

from src.shared.api.exception_handlers import handle_unexpected_error

_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
_REQUEST_HEADERS = ("Authorization", "Content-Type", "X-Correlation-ID")
# Without this list, the site's code cannot read them from the response
_RESPONSE_HEADERS = ("X-Correlation-ID", "Retry-After", "X-RateLimit-Limit", "X-RateLimit-Remaining")


def install_cors(app: FastAPI, origins: Sequence[str]) -> None:
    """
    Lets the pages of these origins call the API from the browser. Call it after adding every other
    middleware: CORS has to be the outermost, or the browser hides a 429 from the site. No
    credentials (cookies): the token goes in the `Authorization` header.
    """
    # Starlette answers unexpected errors outside every middleware, CORS included. Answering them
    # here as well, just inside CORS, lets the site read the 500.
    app.add_middleware(ServerErrorMiddleware, handler=handle_unexpected_error)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=_METHODS,
        allow_headers=_REQUEST_HEADERS,
        expose_headers=_RESPONSE_HEADERS,
    )
