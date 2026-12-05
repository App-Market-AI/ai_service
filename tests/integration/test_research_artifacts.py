import json
import os
from datetime import date
from decimal import Decimal
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio

from tests.helpers.postgres_migrations import (
    D03_REVISION,
    D04_REVISION,
    connect_database,
    insert_run,
    run_alembic,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("RUN_RESEARCH_ARTIFACT_TESTS") != "1",
        reason="Research artifact tests require PostgreSQL",
    ),
]


@pytest_asyncio.fixture
async def artifacts_database(migration_database):
    """Создаёт БД с актуальной схемой D-04."""
    await run_alembic(
        migration_database,
        "upgrade",
        D04_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        yield connection

    finally:
        await connection.close()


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


async def insert_event(
    connection,
    *,
    run_id,
    seq=1,
    event_type="run_accepted",
    payload=None,
):
    """Вставляет durable событие исследования."""
    if payload is None:
        payload = {"status": "accepted"}

    await connection.execute(
        """
        INSERT INTO ai_run_events (
            run_id,
            seq,
            type,
            payload
        )
        VALUES (
            $1,
            $2,
            $3,
            $4::jsonb
        )
        """,
        run_id,
        seq,
        event_type,
        json.dumps(payload),
    )


async def test_artifacts_upgrade_from_d03(
    migration_database,
):
    """Проверяет обновление существующей схемы D-03."""
    await run_alembic(
        migration_database,
        "upgrade",
        D03_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        run_id = await insert_run(
            connection,
        )

        await connection.execute(
            """
            INSERT INTO ai_run_events (
                run_id,
                seq,
                type,
                payload
            )
            VALUES (
                $1,
                1,
                'run_accepted',
                '{}'::jsonb
            )
            """,
            run_id,
        )

        await connection.execute(
            """
            UPDATE ai_research_runs
            SET event_seq = 1
            WHERE run_id = $1
            """,
            run_id,
        )

        # Приводим capacity counters в согласованное состояние.
        await connection.execute(
            """
            INSERT INTO ai_tenant_capacity (
                tenant_id,
                pending_runs,
                max_active,
                max_pending_admission,
                max_outstanding
            )
            VALUES (125, 1, 5, 20, 25)
            """
        )

        await connection.execute(
            """
            UPDATE ai_global_capacity
            SET pending_runs = 1
            WHERE singleton_id = 1
            """
        )

    finally:
        await connection.close()

    await run_alembic(
        migration_database,
        "upgrade",
        D04_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        revision = await connection.fetchval("SELECT version_num FROM alembic_version")

        assert revision == D04_REVISION

        metric_table = await connection.fetchval(
            """
            SELECT to_regclass(
                'public.ai_run_metrics'
            )::text
            """
        )

        assert metric_table == "ai_run_metrics"

        # Проверяем сохранение ранее существовавшего события.
        event_type = await connection.fetchval(
            """
            SELECT type
            FROM ai_run_events
            WHERE run_id = $1
              AND seq = 1
            """,
            run_id,
        )

        assert event_type == "run_accepted"

        answer_nullable = await connection.fetchval(
            """
            SELECT is_nullable
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ai_run_results'
              AND column_name = 'answer'
            """
        )

        assert answer_nullable == "YES"

    finally:
        await connection.close()


async def test_artifacts_downgrade_and_reupgrade(
    migration_database,
):
    """Проверяет обратимость миграции на пустой БД."""
    await run_alembic(
        migration_database,
        "upgrade",
        D04_REVISION,
    )

    await run_alembic(
        migration_database,
        "downgrade",
        D03_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        metrics_table = await connection.fetchval(
            """
            SELECT to_regclass(
                'public.ai_run_metrics'
            )::text
            """
        )

        assert metrics_table is None

        answer_nullable = await connection.fetchval(
            """
            SELECT is_nullable
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ai_run_results'
              AND column_name = 'answer'
            """
        )

        assert answer_nullable == "NO"

    finally:
        await connection.close()

    await run_alembic(
        migration_database,
        "upgrade",
        D04_REVISION,
    )


async def test_downgrade_preserves_existing_metrics(
    migration_database,
    artifacts_database,
):
    """Проверяет запрет отката с потерей метрик."""
    run_id = await insert_run(
        artifacts_database,
    )

    await insert_metric(
        artifacts_database,
        run_id=run_id,
    )

    result = await run_alembic(
        migration_database,
        "downgrade",
        D03_REVISION,
        check=False,
    )

    assert result.returncode != 0

    assert "Unsafe research artifacts downgrade: metrics exist" in result.stderr

    saved = await artifacts_database.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_run_metrics
        WHERE run_id = $1
        """,
        run_id,
    )

    assert saved == 1

    revision = await artifacts_database.fetchval(
        "SELECT version_num FROM alembic_version"
    )

    assert revision == D04_REVISION


async def test_upgrade_preserves_legacy_results(
    migration_database,
):
    """Проверяет безопасный отказ при старых результатах."""
    await run_alembic(
        migration_database,
        "upgrade",
        D03_REVISION,
    )

    connection = await connect_database(
        migration_database,
    )

    try:
        run_id = await insert_run(
            connection,
        )

        await connection.execute(
            """
            INSERT INTO ai_run_results (
                run_id,
                answer,
                usage
            )
            VALUES (
                $1,
                '{"text": "Legacy answer"}'::jsonb,
                '{"cost_usd": "0.01"}'::jsonb
            )
            """,
            run_id,
        )

        result = await run_alembic(
            migration_database,
            "upgrade",
            D04_REVISION,
            check=False,
        )

        assert result.returncode != 0

        assert (
            "Legacy results require explicit usage version migration" in result.stderr
        )

        saved = await connection.fetchval(
            """
            SELECT answer ->> 'text'
            FROM ai_run_results
            WHERE run_id = $1
            """,
            run_id,
        )

        assert saved == "Legacy answer"

        revision = await connection.fetchval("SELECT version_num FROM alembic_version")

        assert revision == D03_REVISION

    finally:
        await connection.close()


async def test_artifact_constraints_are_installed(
    artifacts_database,
):
    """Проверяет наличие и валидацию всех ограничений D-04."""
    expected = {
        "ai_run_events": {
            "sequence_positive",
            "event_type_valid",
            "payload_object",
            "payload_size",
        },
        "ai_run_results": {
            "answer_object",
            "usage_object",
            "usage_version_positive",
            "finalized_at_valid",
        },
        "ai_run_metrics": {
            "identifiers_valid",
            "decimal_valid",
            "locale_valid",
            "period_valid",
            "provenance_valid",
        },
    }

    rows = await artifacts_database.fetch(
        """
        SELECT
            relation.relname AS table_name,
            constraint_data.conname AS constraint_name,
            constraint_data.convalidated AS validated

        FROM pg_constraint AS constraint_data

        JOIN pg_class AS relation
          ON relation.oid = constraint_data.conrelid

        JOIN pg_namespace AS namespace
          ON namespace.oid = relation.relnamespace

        WHERE constraint_data.contype = 'c'

          AND namespace.nspname = 'public'

          AND relation.relname IN (
              'ai_run_events',
              'ai_run_results',
              'ai_run_metrics'
          )
        """
    )

    actual = {
        (
            row["table_name"],
            row["constraint_name"],
        ): row["validated"]
        for row in rows
    }

    for table_name, constraint_names in expected.items():
        for constraint_name in constraint_names:
            full_name = f"ck_{table_name}_{constraint_name}"

            assert (table_name, full_name) in actual, f"Missing constraint: {full_name}"

            assert actual[(table_name, full_name)], (
                f"Constraint is not validated: {full_name}"
            )


async def test_artifacts_metadata_matches_database(
    migration_database,
):
    """Проверяет согласованность ORM metadata с актуальной БД."""
    await run_alembic(
        migration_database,
        "upgrade",
        "head",
    )

    await run_alembic(
        migration_database,
        "check",
    )


async def test_event_sequence_conflict(
    artifacts_database,
):
    """Проверяет запрет повторного sequence одного Run."""
    run_id = await insert_run(
        artifacts_database,
    )

    await insert_event(
        artifacts_database,
        run_id=run_id,
        seq=1,
    )

    with pytest.raises(
        asyncpg.UniqueViolationError,
    ) as exc:
        await insert_event(
            artifacts_database,
            run_id=run_id,
            seq=1,
        )

    assert exc.value.sqlstate == "23505"


async def test_event_sequence_is_per_run(
    artifacts_database,
):
    """Проверяет независимость sequence разных Run."""
    first_run_id = await insert_run(
        artifacts_database,
    )

    second_run_id = await insert_run(
        artifacts_database,
    )

    await insert_event(
        artifacts_database,
        run_id=first_run_id,
        seq=1,
    )

    await insert_event(
        artifacts_database,
        run_id=second_run_id,
        seq=1,
    )

    count = await artifacts_database.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_run_events
        WHERE seq = 1
        """
    )

    assert count == 2


async def test_event_replay_order(
    artifacts_database,
):
    """Проверяет упорядоченное чтение событий после cursor."""
    run_id = await insert_run(
        artifacts_database,
    )

    for seq in range(1, 6):
        await insert_event(
            artifacts_database,
            run_id=run_id,
            seq=seq,
        )

    rows = await artifacts_database.fetch(
        """
        SELECT seq
        FROM ai_run_events
        WHERE run_id = $1
          AND seq > $2
        ORDER BY seq
        LIMIT 2
        """,
        run_id,
        2,
    )

    assert [row["seq"] for row in rows] == [3, 4]


@pytest.mark.parametrize(
    "seq",
    [0, -1],
)
async def test_event_sequence_positive(
    artifacts_database,
    seq,
):
    """Проверяет ограничение положительного sequence."""
    run_id = await insert_run(
        artifacts_database,
    )

    with pytest.raises(
        asyncpg.CheckViolationError,
    ) as exc:
        await insert_event(
            artifacts_database,
            run_id=run_id,
            seq=seq,
        )

    assert exc.value.constraint_name == ("ck_ai_run_events_sequence_positive")


@pytest.mark.parametrize(
    "event_type",
    [
        "",
        "RUN_ACCEPTED",
        "invalid-event",
        "x" * 65,
    ],
)
async def test_invalid_event_type(
    artifacts_database,
    event_type,
):
    """Проверяет допустимый формат типа события."""
    run_id = await insert_run(
        artifacts_database,
    )

    with pytest.raises(
        asyncpg.CheckViolationError,
    ) as exc:
        await insert_event(
            artifacts_database,
            run_id=run_id,
            event_type=event_type,
        )

    assert exc.value.constraint_name == ("ck_ai_run_events_event_type_valid")


@pytest.mark.parametrize(
    "payload",
    [
        [],
        "invalid",
        123,
    ],
)
async def test_event_payload_object(
    artifacts_database,
    payload,
):
    """Проверяет обязательный JSON object."""
    run_id = await insert_run(
        artifacts_database,
    )

    with pytest.raises(
        asyncpg.CheckViolationError,
    ) as exc:
        await insert_event(
            artifacts_database,
            run_id=run_id,
            payload=payload,
        )

    assert exc.value.constraint_name == ("ck_ai_run_events_payload_object")


@pytest.mark.parametrize(
    "payload",
    [
        {"text": "x" * 4096},
        {"text": "я" * 3000},
    ],
)
async def test_event_payload_size(
    artifacts_database,
    payload,
):
    """Проверяет ограничение UTF-8 размера JSON payload."""
    run_id = await insert_run(
        artifacts_database,
    )

    with pytest.raises(
        asyncpg.CheckViolationError,
    ) as exc:
        await insert_event(
            artifacts_database,
            run_id=run_id,
            payload=payload,
        )

    assert exc.value.constraint_name == ("ck_ai_run_events_payload_size")


@pytest.mark.parametrize(
    ("status", "error_code"),
    [
        ("failed", "internal_error"),
        ("cancelled", None),
    ],
)
async def test_terminal_usage_without_answer(
    artifacts_database,
    status,
    error_code,
):
    """Проверяет сохранение расходов неуспешного Run."""
    run_id = await insert_run(
        artifacts_database,
    )

    usage = {
        "tokens_in": 1000,
        "tokens_out": 500,
        "cost_usd": "0.003123456",
        "llm_calls": 1,
        "tool_calls": 2,
        "unknown_reserved_usd": "0",
        "unknown_reserved_tokens": 0,
        "estimated": False,
        "usage_version": 2,
    }

    async with artifacts_database.transaction():
        # Имитируем корректный RUNNING snapshot.
        await artifacts_database.execute(
            """
            UPDATE ai_research_runs
            SET
                status = 'running',
                attempt = 1,
                fence = 1,
                worker_id = 'worker-01',
                started_at = now(),
                lease_until = LEAST(
                    deadline_at,
                    now() + interval '60 seconds'
                )
            WHERE run_id = $1
            """,
            run_id,
        )

        # Переводим исследование в terminal status.
        await artifacts_database.execute(
            """
            UPDATE ai_research_runs
            SET
                status = $2::run_status,
                error_code = $3,
                worker_id = NULL,
                lease_until = NULL,

                budget_spent_usd = 0.003123456,

                tokens_in = 1000,
                tokens_out = 500,
                llm_calls = 1,
                tool_calls = 2,

                usage_version = 2,

                cancel_requested = (
                    $2::run_status = 'cancelled'
                ),

                cancel_requested_at = CASE
                    WHEN $2::run_status = 'cancelled'
                        THEN now()
                    ELSE NULL
                END,

                finished_at = now(),

                expires_at = now() + interval '30 days'

            WHERE run_id = $1
            """,
            run_id,
            status,
            error_code,
        )

        await insert_result(
            artifacts_database,
            run_id=run_id,
            answer=None,
            usage=usage,
            usage_version=2,
        )

    row = await artifacts_database.fetchrow(
        """
        SELECT
            answer IS NULL AS answer_is_null,
            usage,
            usage_version
        FROM ai_run_results
        WHERE run_id = $1
        """,
        run_id,
    )

    assert row["answer_is_null"] is True

    assert row["usage_version"] == 2

    saved_usage = json.loads(row["usage"])

    assert Decimal(saved_usage["cost_usd"]) == Decimal("0.003123456")

    assert saved_usage["tokens_in"] == 1000
    assert saved_usage["tokens_out"] == 500


async def test_result_unique_per_run(
    artifacts_database,
):
    """Проверяет единственность итоговой записи."""
    run_id = await insert_run(
        artifacts_database,
    )

    await insert_result(
        artifacts_database,
        run_id=run_id,
        answer={"text": "Research completed"},
        usage={},
    )

    with pytest.raises(
        asyncpg.UniqueViolationError,
    ):
        await insert_result(
            artifacts_database,
            run_id=run_id,
            answer={"text": "Duplicate result"},
            usage={},
        )


@pytest.mark.parametrize(
    (
        "answer",
        "usage",
        "usage_version",
        "constraint_name",
    ),
    [
        (
            "invalid answer",
            {},
            1,
            "answer_object",
        ),
        (
            {},
            [],
            1,
            "usage_object",
        ),
        (
            {},
            {},
            0,
            "usage_version_positive",
        ),
    ],
)
async def test_result_constraints(
    artifacts_database,
    answer,
    usage,
    usage_version,
    constraint_name,
):
    """Проверяет структуру результата и usage version."""
    run_id = await insert_run(
        artifacts_database,
    )

    with pytest.raises(
        asyncpg.CheckViolationError,
    ) as exc:
        await insert_result(
            artifacts_database,
            run_id=run_id,
            answer=answer,
            usage=usage,
            usage_version=usage_version,
        )

    assert exc.value.constraint_name == (f"ck_ai_run_results_{constraint_name}")


async def test_json_null_answer_is_rejected(
    artifacts_database,
):
    """Проверяет различие SQL NULL и JSONB null."""
    run_id = await insert_run(
        artifacts_database,
    )

    with pytest.raises(
        asyncpg.CheckViolationError,
    ) as exc:
        await artifacts_database.execute(
            """
            INSERT INTO ai_run_results (
                run_id,
                answer,
                usage
            )
            VALUES (
                $1,
                'null'::jsonb,
                '{}'::jsonb
            )
            """,
            run_id,
        )

    assert exc.value.constraint_name == ("ck_ai_run_results_answer_object")


async def test_metric_decimal_precision(
    artifacts_database,
):
    """Проверяет сохранение аналитической точности."""
    run_id = await insert_run(
        artifacts_database,
    )

    expected = "0.230769230769230769"

    await insert_metric(
        artifacts_database,
        run_id=run_id,
        value_decimal=expected,
    )

    saved = await artifacts_database.fetchval(
        """
        SELECT value_decimal
        FROM ai_run_metrics
        WHERE run_id = $1
        """,
        run_id,
    )

    assert saved == expected

    assert Decimal(saved) == Decimal(expected)


async def test_metric_id_unique_per_run(
    artifacts_database,
):
    """Проверяет уникальность идентификатора метрики."""
    run_id = await insert_run(
        artifacts_database,
    )

    await insert_metric(
        artifacts_database,
        run_id=run_id,
        metric_id="rating",
        value_decimal="2.55",
    )

    with pytest.raises(
        asyncpg.UniqueViolationError,
    ):
        await insert_metric(
            artifacts_database,
            run_id=run_id,
            metric_id="rating",
            value_decimal="4.95",
        )


async def test_metric_id_can_repeat_across_runs(
    artifacts_database,
):
    """Проверяет независимость метрик разных исследований."""
    first_run_id = await insert_run(
        artifacts_database,
        tenant_id=125,
    )

    second_run_id = await insert_run(
        artifacts_database,
        tenant_id=126,
    )

    await insert_metric(
        artifacts_database,
        run_id=first_run_id,
        metric_id="rating",
    )

    await insert_metric(
        artifacts_database,
        run_id=second_run_id,
        metric_id="rating",
    )

    count = await artifacts_database.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_run_metrics
        WHERE metric_id = 'rating'
        """
    )

    assert count == 2


async def test_metric_scopes(
    artifacts_database,
):
    """Проверяет сохранение app, locale и period."""
    run_id = await insert_run(
        artifacts_database,
    )

    await insert_metric(
        artifacts_database,
        run_id=run_id,
        metric_id="spotify_us",
        app_id="com.spotify.music",
        country="us",
        value_decimal="2.55",
    )

    await insert_metric(
        artifacts_database,
        run_id=run_id,
        metric_id="spotify_gb",
        app_id="com.spotify.music",
        country="gb",
        value_decimal="3.10",
    )

    await insert_metric(
        artifacts_database,
        run_id=run_id,
        metric_id="youtube_us",
        app_id="com.google.android.apps.youtube.music",
        country="us",
        value_decimal="3.05",
    )

    rows = await artifacts_database.fetch(
        """
        SELECT
            metric_id,
            app_id,
            country,
            language,
            value_decimal,
            date_from,
            date_to,
            source_rpc,
            data_version
        FROM ai_run_metrics
        WHERE run_id = $1
        ORDER BY metric_id
        """,
        run_id,
    )

    metrics = {row["metric_id"]: row for row in rows}

    assert len(metrics) == 3

    assert metrics["spotify_us"]["country"] == "us"
    assert metrics["spotify_gb"]["country"] == "gb"

    assert metrics["youtube_us"]["app_id"] == "com.google.android.apps.youtube.music"

    assert metrics["spotify_us"]["value_decimal"] == "2.55"

    assert metrics["spotify_us"]["date_from"] == date(2025, 1, 1)

    assert metrics["spotify_us"]["data_version"] == "version-1"


@pytest.mark.parametrize(
    ("overrides", "constraint_name"),
    [
        (
            {"metric_id": ""},
            "identifiers_valid",
        ),
        (
            {"app_id": ""},
            "identifiers_valid",
        ),
        (
            {"value_decimal": "NaN"},
            "decimal_valid",
        ),
        (
            {"value_decimal": "Infinity"},
            "decimal_valid",
        ),
        (
            {"value_decimal": "1e-10"},
            "decimal_valid",
        ),
        (
            {"value_decimal": "9" * 129},
            "decimal_valid",
        ),
        (
            {"country": "USA"},
            "locale_valid",
        ),
        (
            {"language": ""},
            "locale_valid",
        ),
        (
            {"date_from": None},
            "period_valid",
        ),
        (
            {
                "date_from": date(2026, 10, 1),
                "date_to": date(2026, 9, 30),
            },
            "period_valid",
        ),
        (
            {"source_rpc": ""},
            "provenance_valid",
        ),
        (
            {"data_version": ""},
            "provenance_valid",
        ),
    ],
)
async def test_metric_constraints(
    artifacts_database,
    overrides,
    constraint_name,
):
    """Проверяет числовые значения и provenance метрик."""
    run_id = await insert_run(
        artifacts_database,
    )

    with pytest.raises(
        asyncpg.CheckViolationError,
    ) as exc:
        await insert_metric(
            artifacts_database,
            run_id=run_id,
            **overrides,
        )

    assert exc.value.constraint_name == (f"ck_ai_run_metrics_{constraint_name}")


@pytest.mark.parametrize(
    "artifact_type",
    ["event", "result", "metric"],
)
async def test_artifact_requires_existing_run(
    artifacts_database,
    artifact_type,
):
    """Проверяет запрет дочерних записей без ResearchRun."""
    unknown_run_id = uuid4()

    with pytest.raises(
        asyncpg.ForeignKeyViolationError,
    ) as exc:
        match artifact_type:
            case "event":
                await insert_event(
                    artifacts_database,
                    run_id=unknown_run_id,
                )

            case "result":
                await insert_result(
                    artifacts_database,
                    run_id=unknown_run_id,
                    answer=None,
                    usage={},
                )

            case "metric":
                await insert_metric(
                    artifacts_database,
                    run_id=unknown_run_id,
                )

            case _:
                raise AssertionError("Unknown artifact type")

    assert exc.value.sqlstate == "23503"


async def test_artifacts_cascade_delete(
    artifacts_database,
):
    """Проверяет каскадное удаление дочерних записей."""
    run_id = await insert_run(
        artifacts_database,
    )

    await insert_event(
        artifacts_database,
        run_id=run_id,
    )

    await insert_metric(
        artifacts_database,
        run_id=run_id,
    )

    await insert_result(
        artifacts_database,
        run_id=run_id,
        answer=None,
        usage={},
    )

    await artifacts_database.execute(
        """
        DELETE FROM ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    for table_name in (
        "ai_run_events",
        "ai_run_results",
        "ai_run_metrics",
    ):
        count = await artifacts_database.fetchval(
            f"""
            SELECT COUNT(*)
            FROM {table_name}
            WHERE run_id = $1
            """,
            run_id,
        )

        assert count == 0


async def test_atomic_budget_and_event_commit(
    artifacts_database,
):
    """Проверяет совместный commit бюджета и события."""
    run_id = await insert_run(
        artifacts_database,
    )

    async with artifacts_database.transaction():
        seq = await artifacts_database.fetchval(
            """
            UPDATE ai_research_runs
            SET
                budget_reserved_usd = 0.010123456,
                tokens_reserved = 2000,
                llm_calls_reserved = 1,
                event_seq = event_seq + 1
            WHERE run_id = $1
            RETURNING event_seq
            """,
            run_id,
        )

        await insert_event(
            artifacts_database,
            run_id=run_id,
            seq=seq,
            event_type="stage_started",
            payload={
                "stage": "llm_analysis",
            },
        )

    run = await artifacts_database.fetchrow(
        """
        SELECT
            budget_reserved_usd,
            tokens_reserved,
            llm_calls_reserved,
            event_seq
        FROM ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    event = await artifacts_database.fetchrow(
        """
        SELECT seq, type
        FROM ai_run_events
        WHERE run_id = $1
        """,
        run_id,
    )

    assert run["budget_reserved_usd"] == (Decimal("0.010123456"))

    assert run["tokens_reserved"] == 2000

    assert run["llm_calls_reserved"] == 1

    assert run["event_seq"] == event["seq"]

    assert event["type"] == "stage_started"


async def test_budget_rollback_on_event_conflict(
    artifacts_database,
):
    """Проверяет откат бюджета при ошибке вставки события."""
    run_id = await insert_run(
        artifacts_database,
    )

    async with artifacts_database.transaction():
        await artifacts_database.execute(
            """
            UPDATE ai_research_runs
            SET event_seq = 1
            WHERE run_id = $1
            """,
            run_id,
        )

        await insert_event(
            artifacts_database,
            run_id=run_id,
            seq=1,
        )

    with pytest.raises(
        asyncpg.UniqueViolationError,
    ):
        async with artifacts_database.transaction():
            await artifacts_database.execute(
                """
                UPDATE ai_research_runs
                SET
                    budget_reserved_usd = 0.02,
                    tokens_reserved = 1000,
                    llm_calls_reserved = 1,
                    event_seq = event_seq + 1
                WHERE run_id = $1
                """,
                run_id,
            )

            # Намеренно используем уже существующий sequence.
            await insert_event(
                artifacts_database,
                run_id=run_id,
                seq=1,
            )

    run = await artifacts_database.fetchrow(
        """
        SELECT
            budget_reserved_usd,
            tokens_reserved,
            llm_calls_reserved,
            event_seq
        FROM ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    assert run["budget_reserved_usd"] == Decimal(0)

    assert run["tokens_reserved"] == 0

    assert run["llm_calls_reserved"] == 0

    assert run["event_seq"] == 1

    count = await artifacts_database.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_run_events
        WHERE run_id = $1
        """,
        run_id,
    )

    assert count == 1


async def test_terminal_transaction_rollback(
    artifacts_database,
):
    """Проверяет откат terminal snapshot при ошибке события."""
    run_id = await insert_run(
        artifacts_database,
    )

    with pytest.raises(
        asyncpg.CheckViolationError,
    ):
        async with artifacts_database.transaction():
            await artifacts_database.execute(
                """
                UPDATE ai_research_runs
                SET
                    status = 'cancelled',
                    cancel_requested = true,
                    cancel_requested_at = now(),
                    finished_at = now(),
                    expires_at = now() + interval '30 days',
                    event_seq = event_seq + 1
                WHERE run_id = $1
                """,
                run_id,
            )

            await insert_result(
                artifacts_database,
                run_id=run_id,
                answer=None,
                usage={
                    "cost_usd": "0",
                    "tokens_in": 0,
                    "tokens_out": 0,
                    "usage_version": 1,
                },
            )

            # Имитируем ошибку после записи результата.
            await insert_event(
                artifacts_database,
                run_id=run_id,
                seq=1,
                event_type="run_finished",
                payload={
                    "invalid": "x" * 4096,
                },
            )

    run = await artifacts_database.fetchrow(
        """
        SELECT
            status,
            finished_at,
            expires_at,
            cancel_requested,
            event_seq
        FROM ai_research_runs
        WHERE run_id = $1
        """,
        run_id,
    )

    assert run["status"] == "accepted"

    assert run["finished_at"] is None

    assert run["expires_at"] is None

    assert run["cancel_requested"] is False

    assert run["event_seq"] == 0

    result_count = await artifacts_database.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_run_results
        WHERE run_id = $1
        """,
        run_id,
    )

    event_count = await artifacts_database.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_run_events
        WHERE run_id = $1
        """,
        run_id,
    )

    assert result_count == 0

    assert event_count == 0


@pytest.mark.parametrize(
    "force_failure",
    [False, True],
)
async def test_atomic_admission_records(
    artifacts_database,
    force_failure,
):
    """Проверяет атомарное сохранение Run, capacity и события."""
    tenant_id = 125
    request_id = uuid4()

    async def execute_admission():
        async with artifacts_database.transaction():
            # Соблюдаем global -> tenant -> run lock order.
            await artifacts_database.fetchrow(
                """
                SELECT singleton_id
                FROM ai_global_capacity
                WHERE singleton_id = 1
                FOR UPDATE
                """
            )

            await artifacts_database.execute(
                """
                INSERT INTO ai_tenant_capacity (
                    tenant_id,
                    max_active,
                    max_pending_admission,
                    max_outstanding
                )
                VALUES ($1, 5, 20, 25)
                ON CONFLICT (tenant_id) DO NOTHING
                """,
                tenant_id,
            )

            await artifacts_database.fetchrow(
                """
                SELECT tenant_id
                FROM ai_tenant_capacity
                WHERE tenant_id = $1
                FOR UPDATE
                """,
                tenant_id,
            )

            await artifacts_database.execute(
                """
                UPDATE ai_global_capacity
                SET pending_runs = pending_runs + 1
                WHERE singleton_id = 1
                """
            )

            await artifacts_database.execute(
                """
                UPDATE ai_tenant_capacity
                SET pending_runs = pending_runs + 1
                WHERE tenant_id = $1
                """,
                tenant_id,
            )

            run_id = await insert_run(
                artifacts_database,
                tenant_id=tenant_id,
                request_id=request_id,
            )

            await artifacts_database.execute(
                """
                UPDATE ai_research_runs
                SET event_seq = 1
                WHERE run_id = $1
                """,
                run_id,
            )

            await insert_event(
                artifacts_database,
                run_id=run_id,
                seq=0 if force_failure else 1,
                event_type="run_accepted",
            )

    if force_failure:
        with pytest.raises(
            asyncpg.CheckViolationError,
        ):
            await execute_admission()

    else:
        await execute_admission()

    expected_count = 0 if force_failure else 1

    run_count = await artifacts_database.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_research_runs
        WHERE tenant_id = $1
          AND request_id = $2
        """,
        tenant_id,
        request_id,
    )

    event_count = await artifacts_database.fetchval(
        """
        SELECT COUNT(*)
        FROM ai_run_events AS event
        JOIN ai_research_runs AS run
          ON run.run_id = event.run_id
        WHERE run.request_id = $1
          AND run.tenant_id = $2
        """,
        request_id,
        tenant_id,
    )

    global_pending = await artifacts_database.fetchval(
        """
        SELECT pending_runs
        FROM ai_global_capacity
        WHERE singleton_id = 1
        """
    )

    tenant_pending = await artifacts_database.fetchval(
        """
        SELECT COALESCE(SUM(pending_runs), 0)
        FROM ai_tenant_capacity
        WHERE tenant_id = $1
        """,
        tenant_id,
    )

    assert run_count == expected_count

    assert event_count == expected_count

    assert global_pending == expected_count

    assert tenant_pending == expected_count
