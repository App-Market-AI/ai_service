# ============================================================
# Python and Poetry
# ============================================================

ARG PYTHON_IMAGE=python:3.14-slim

FROM ${PYTHON_IMAGE} AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    POETRY_VERSION=2.3.2 \
    POETRY_NO_INTERACTION=1 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_VIRTUALENVS_CREATE=true \
    POETRY_CACHE_DIR=/tmp/poetry_cache

WORKDIR /app

# Устанавливаем Poetry только в build-окружение.
RUN pip install --no-cache-dir "poetry==${POETRY_VERSION}"

COPY pyproject.toml poetry.lock ./


# ============================================================
# Production Dependencies
# ============================================================

FROM base AS production-deps

# Устанавливаем только production-зависимости.
RUN poetry check --lock \
    && poetry sync \
    --only main \
    --no-root \
    --no-interaction \
    --no-ansi \
    && rm -rf "${POETRY_CACHE_DIR}"


# ============================================================
# Protobuf Builder
# ============================================================

FROM base AS contracts-builder

# grpcio-tools находится в development dependencies.
RUN poetry sync \
    --only dev \
    --no-root \
    --no-interaction \
    --no-ansi \
    && rm -rf "${POETRY_CACHE_DIR}"

# Копируем исходные protobuf-контракты.
COPY contracts/shared/proto ./contracts/shared/proto

COPY scripts/generate_contracts.py ./scripts/generate_contracts.py

# Генерируем Python и gRPC bindings в чистой директории.
RUN poetry run python scripts/generate_contracts.py \
    --proto-dir /app/contracts/shared/proto \
    --output-dir /app/generated


# ============================================================
# Production Runtime
# ============================================================

FROM ${PYTHON_IMAGE} AS run

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app:/app/src/generated" \
    VIRTUAL_ENV=/app/.venv \
    PATH="/app/.venv/bin:$PATH" \
    APP_ROLE=api \
    LOG_OUTPUT=stdout \
    LOG_JSON=true

WORKDIR /app

# Создаём непривилегированного пользователя.
RUN groupadd --gid 10001 app \
    && useradd \
    --uid 10001 \
    --gid app \
    --create-home \
    --shell /usr/sbin/nologin \
    app \
    && mkdir -p /app/logs /app/storage \
    && chown app:app /app/logs /app/storage

# Копируем только production virtual environment.
COPY --from=production-deps \
    /app/.venv \
    /app/.venv

# Копируем исходный код приложения.
COPY src ./src

# Копируем protobuf bindings, созданные во время сборки.
COPY --from=contracts-builder \
    /app/generated \
    /app/src/generated

# Копируем Alembic migrations.
COPY migrations ./migrations

COPY alembic.ini ./

# Runtime diagnostics.
COPY scripts/check_runtime.py ./scripts/check_runtime.py

USER 10001:10001

EXPOSE 40003

STOPSIGNAL SIGTERM

CMD ["python", "-m", "src.main_api"]
