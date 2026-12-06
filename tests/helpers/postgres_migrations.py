import asyncio
import json
import os
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest_asyncio

ROOT_DIR = Path(__file__).resolve().parents[2]

V1_REVISION = "d97dc1c8f76c"

V2_REVISION = "848e0a151030"

D02_REVISION = "848e0a151030"

D03_REVISION = "f83c21a9d406"

D04_REVISION = "e32337ae0c0b"

D07_REVISION = "6c3521ce2a0d"

D03_FIXED_REVISION = "f83c21a9d406"

V3_04_REVISION = "0b3cc19e4d3f"

V3_05_REVISION = "a3c05f8b1202"

V3_08_REVISION = "e2571b936a5b"

V3_09_REVISION = "04e38529af5c"


def postgres_config() -> dict:
    """Возвращает параметры изолированного PostgreSQL."""
    host = os.environ["POSTGRES_HOST"]
    port = int(os.environ["POSTGRES_PORT"])
    database = os.environ["POSTGRES_DB"]

    # Запрещаем случайный запуск против основной БД.
    if (
        host != "127.0.0.1"
        or port != 25432
        or database != "ai_test"
        or os.getenv("APP_ENV") != "testing"
    ):
        raise RuntimeError("Migration tests require isolated test PostgreSQL")

    return {
        "host": host,
        "port": port,
        "user": os.environ["POSTGRES_USER"],
        "password": os.environ["POSTGRES_PASSWORD"],
    }


@pytest_asyncio.fixture
async def migration_database():
    """Создаёт временную БД и удаляет её после теста."""
    config = postgres_config()

    database_name = f"ai_migration_{uuid4().hex}"

    admin = await asyncpg.connect(
        **config,
        database="postgres",
    )

    created = False

    try:
        await admin.execute(f'CREATE DATABASE "{database_name}"')

        created = True

        yield database_name

    finally:
        try:
            if created:
                await admin.execute(f'DROP DATABASE "{database_name}" WITH (FORCE)')

        finally:
            await admin.close()


async def run_alembic(
    database_name: str,
    *arguments: str,
    check: bool = True,
):
    """Запускает Alembic в отдельном процессе."""
    postgres_config()

    if not database_name.startswith("ai_migration_"):
        raise ValueError("Expected temporary migration database")

    env = os.environ.copy()

    env["POSTGRES_DB"] = database_name

    env["APP_ENV"] = "testing"

    env["APP_ROLE"] = "migrate"

    env["PYTHONPATH"] = os.pathsep.join(
        (
            str(ROOT_DIR),
            str(ROOT_DIR / "src/generated"),
        )
    )

    result = await asyncio.to_thread(
        subprocess.run,
        [
            sys.executable,
            "-m",
            "alembic",
            *arguments,
        ],
        cwd=ROOT_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    if check:
        assert result.returncode == 0, result.stdout + result.stderr

    return result


async def connect_database(database_name: str):
    """Подключается к временной базе миграционного теста."""
    return await asyncpg.connect(
        **postgres_config(),
        database=database_name,
    )


async def insert_run(
    connection,
    *,
    tenant_id: int = 125,
    user_id: int = 408,
    request_id=None,
    payload_hash: bytes = b"a" * 32,
    budget_limit_usd: Decimal = Decimal("0.05"),
):
    """Вставляет корректное принятое исследование."""
    request_id = request_id or uuid4()

    effective_limits = {
        "max_cost_usd": str(budget_limit_usd),
        "max_total_tokens": 50_000,
        "max_tool_calls": 20,
        "max_llm_calls": 10,
        "deadline_seconds": 120,
    }

    return await connection.fetchval(
        """
        INSERT INTO ai_research_runs (
            tenant_id,
            user_id,
            request_id,
            payload_hash,
            payload_schema_version,
            request,
            identity_snapshot,
            effective_limits,
            graph_version,
            state_schema_version,
            model_policy_version,
            budget_limit_usd,
            max_total_tokens,
            max_llm_calls,
            max_tool_calls,
            deadline_at,
            event_seq
        )
        VALUES (
            $1,
            $2,
            $3,
            $4,
            1,
            $5::jsonb,
            $6::jsonb,
            $7::jsonb,
            '1',
            1,
            '1',
            $8,
            50000,
            10,
            20,
            now() + interval '120 seconds',
            0
        )
        RETURNING run_id
        """,
        tenant_id,
        user_id,
        request_id,
        payload_hash,
        json.dumps({"query": "Analyze Spotify"}),
        json.dumps(
            {
                "tenant_id": str(tenant_id),
                "user_id": str(user_id),
            }
        ),
        json.dumps(effective_limits),
        budget_limit_usd,
    )


async def insert_metric(
    connection,
    *,
    run_id,
    metric_id="spotify_average_rating",
    value_decimal="2.550000000000",
    app_id="com.spotify.music",
    country="us",
    language="en",
    date_from=date(2025, 1, 1),
    date_to=date(2026, 9, 30),
    source_rpc="GetAppReviewSummary",
    data_version="version-1",
):
    """Вставляет аналитический факт с provenance."""
    await connection.execute(
        """
        INSERT INTO ai_run_metrics (
            run_id,
            metric_id,
            name,
            value_decimal,
            unit,
            app_id,
            country,
            language,
            date_from,
            date_to,
            source_rpc,
            data_version,
            snapshot_id,
            observed_at
        )
        VALUES (
            $1,
            $2,
            'average_rating',
            $3,
            'stars',
            $4,
            $5,
            $6,
            $7,
            $8,
            $9,
            $10,
            'snapshot-1',
            now()
        )
        """,
        run_id,
        metric_id,
        value_decimal,
        app_id,
        country,
        language,
        date_from,
        date_to,
        source_rpc,
        data_version,
    )


async def insert_result(
    connection,
    *,
    run_id,
    answer,
    usage,
    usage_version=1,
):
    """Вставляет итоговый результат исследования."""
    answer_json = json.dumps(answer) if answer is not None else None

    await connection.execute(
        """
        INSERT INTO ai_run_results (
            run_id,
            answer,
            usage,
            usage_version
        )
        VALUES (
            $1,
            $2::jsonb,
            $3::jsonb,
            $4
        )
        """,
        run_id,
        answer_json,
        json.dumps(usage),
        usage_version,
    )
