import asyncio
from collections.abc import Collection
from typing import Any
from uuid import UUID

import asyncpg

from tests.helpers.finalization import read_research_state


async def wait_for_research_status(
    connection: asyncpg.Connection,
    *,
    run_id: UUID,
    expected_statuses: Collection[str],
    timeout_seconds: float = 15.0,
    polling_interval_seconds: float = 0.1,
) -> dict[str, Any]:
    """Ожидает перехода исследования в одно из допустимых состояний."""
    if not expected_statuses:
        raise ValueError(
            "Expected statuses must not be empty",
        )

    if timeout_seconds <= 0:
        raise ValueError(
            "Timeout must be positive",
        )

    if polling_interval_seconds <= 0:
        raise ValueError(
            "Polling interval must be positive",
        )

    last_status: str | None = None

    try:
        async with asyncio.timeout(timeout_seconds):
            while True:
                state = await read_research_state(
                    connection,
                    run_id=run_id,
                )

                last_status = state["run"]["status"]

                if last_status in expected_statuses:
                    return dict(state)

                await asyncio.sleep(
                    polling_interval_seconds,
                )

    except TimeoutError as error:
        raise AssertionError(
            f"Research {run_id} did not reach "
            f"statuses {expected_statuses}. "
            f"Last status: {last_status}",
        ) from error


def assert_cancelled_research(
    *,
    before: dict[str, Any],
    after: dict[str, Any],
) -> None:
    """Проверяет инварианты атомарно отменённого исследования."""
    previous_status = before["run"]["status"]

    assert previous_status in {
        "accepted",
        "running",
    }

    assert after["run"]["status"] == "cancelled"
    assert after["run"]["cancel_requested"] is True
    assert after["run"]["cancel_requested_at"] is not None
    assert after["run"]["finished_at"] is not None
    assert after["run"]["expires_at"] is not None

    assert after["run"]["error_code"] is None
    assert after["run"]["result_kind"] is None

    assert after["run"]["attempt"] == before["run"]["attempt"]
    assert after["run"]["fence"] == before["run"]["fence"]

    assert after["lease"] is None

    assert after["result"] is not None
    assert after["result"]["answer"] is None

    released_column = "pending_runs" if previous_status == "accepted" else "active_runs"

    preserved_column = (
        "active_runs" if previous_status == "accepted" else "pending_runs"
    )

    for scope in ("tenant", "shard"):
        assert after[scope][released_column] == before[scope][released_column] - 1

        assert after[scope][preserved_column] == before[scope][preserved_column]

    event_sequences = [event["seq"] for event in after["events"]]

    assert event_sequences == sorted(
        event_sequences,
    )

    assert len(event_sequences) == len(
        set(event_sequences),
    )

    terminal_events = [
        event for event in after["events"] if event["type"] == "run_finished"
    ]

    assert len(terminal_events) == 1

    assert terminal_events[0]["seq"] == after["run"]["event_seq"]
