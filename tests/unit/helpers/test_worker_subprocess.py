import pytest

from tests.helpers.worker_subprocess import extract_log_event


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            '{"event": "research_finalization_applied"}',
            "research_finalization_applied",
        ),
        (
            '{"event": "research_finalization_finished", "attempts": 2}',
            "research_finalization_finished",
        ),
        (
            "2026-12-08 05:08:50 [info     ] "  # noqa: ISC004
            "research_finalization_applied attempts=2 fence=1",
            "research_finalization_applied",
        ),
        (
            "2026-12-08 05:09:02 [warning  ] "  # noqa: ISC004
            "research_ownership_lost_during_finalization fence=1",
            "research_ownership_lost_during_finalization",
        ),
        (
            "2026-12-08 05:09:02 [debug    ] heartbeat_batch_completed batch_size=1",
            "heartbeat_batch_completed",
        ),
        (
            "[INFO] worker_components_started",
            "worker_components_started",
        ),
        (
            '{"message": "Missing event"}',
            None,
        ),
        (
            '{"event": 123}',
            None,
        ),
        (
            '{"event": null}',
            None,
        ),
        (
            "[]",
            None,
        ),
        (
            "null",
            None,
        ),
        (
            "Invalid log line",
            None,
        ),
        (
            "",
            None,
        ),
        (
            "Traceback (most recent call last):",
            None,
        ),
    ],
)
def test_extract_log_event(
    line: str,
    expected: str | None,
) -> None:
    """Проверяет извлечение события из поддерживаемых форматов."""
    assert extract_log_event(line) == expected
