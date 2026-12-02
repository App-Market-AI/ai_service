# builder

FROM python:3.14-slim AS build

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    POETRY_VERSION=2.3.2 \
    POETRY_NO_INTERACTION=1 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    POETRY_VIRTUALENVS_CREATE=true \
    POETRY_CACHE_DIR=/tmp/poetry_cache

WORKDIR /app

# Установка Poetry
RUN pip install --no-cache-dir "poetry==${POETRY_VERSION}"

# Копирование файлов зависимостей
COPY pyproject.toml poetry.lock ./

# Установка production-зависимостей
RUN poetry install \
    --only main \
    --no-root \
    --no-interaction \
    --no-ansi \
    && rm -rf "${POETRY_CACHE_DIR}"


# runtime

FROM python:3.14-slim AS run

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app:/app/src/generated" \
    VIRTUAL_ENV=/app/.venv \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Создание пользователя и рабочих директорий
RUN groupadd --gid 10001 app && \
    useradd --uid 10001 --gid app --no-create-home app && \
    mkdir -p /app/logs /app/storage && \
    chown -R app:app /app

# Копирование виртуального окружения
COPY --from=build /app/.venv /app/.venv

# Копирование исходного кода
COPY --chown=app:app src ./src
COPY --chown=app:app migrations ./migrations
COPY --chown=app:app alembic.ini ./

# Shared JSON Schemas для Kafka Events
COPY --chown=app:app contracts/shared/events ./contracts/shared/events

# Запуск от непривилегированного пользователя
USER app

EXPOSE 40003

STOPSIGNAL SIGTERM

CMD ["python", "-m", "src.main_api"]
