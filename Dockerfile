# =============================================================================
# builder
# =============================================================================
FROM python:3.12-slim AS builder

# Instala uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# Copia apenas os arquivos de dependência primeiro (cache layer)
COPY pyproject.toml uv.lock ./

# Instala dependências do env sem dev dependencies
RUN uv sync --frozen --no-dev

# =============================================================================
# runtime
# =============================================================================
FROM python:3.12-slim AS runtime

# Cria usuário não-root (boa prática de segurança)
# Fixed ids: the backup's restore gives the photos back to them (docker-compose.prod.yaml)
RUN groupadd --gid 10001 plante && useradd --uid 10001 --gid plante --no-create-home plante

WORKDIR /app

# Copia o venv gerado no builder
COPY --from=builder /app/.venv /app/.venv

# Copia o código fonte
COPY src/ ./src/
COPY migrations/ ./migrations/
COPY alembic.ini ./

# Garante que o venv tem prioridade no PATH
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# The only folders the app writes to: the photos (STORAGE_LOCAL_ROOT) and beat's schedule file. A named
# volume mounted on them starts with this owner.
RUN mkdir -p /app/data/images /app/data/beat && chown -R plante:plante /app/data

USER plante

EXPOSE 8000

# Default command: the API. docker-compose.prod.yaml runs the worker, the scheduler and the
# migrations from this same image.
# --proxy-headers only trusts the addresses in $FORWARDED_ALLOW_IPS (127.0.0.1 by default)
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
