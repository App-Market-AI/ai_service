import json
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from src.domain.research.models import validate_aware_datetime
from src.domain.research.validation import (
    MAX_INT64,
    validate_integer,
    validate_uuid,
)

MAX_EVENT_PAYLOAD_BYTES = 4096


class ResearchEventType(StrEnum):
    """Типы durable событий исследования."""

    RUN_ACCEPTED = "run_accepted"
    RUN_STARTED = "run_started"

    STAGE_STARTED = "stage_started"
    STAGE_FINISHED = "stage_finished"

    WARNING = "warning"

    RUN_REQUEUED = "run_requeued"
    RUN_FINISHED = "run_finished"


@dataclass(frozen=True, slots=True)
class ResearchEvent:
    """Неизменяемое событие аналитического исследования."""

    run_id: UUID

    seq: int

    event_type: ResearchEventType

    payload_json: str

    created_at: datetime

    def __post_init__(self) -> None:
        """Проверяет инварианты durable события."""
        validate_uuid(
            self.run_id,
            field_name="run_id",
        )

        validate_integer(
            self.seq,
            field_name="seq",
            minimum=1,
            maximum=MAX_INT64,
        )

        if not isinstance(
            self.event_type,
            ResearchEventType,
        ):
            raise ValueError("Invalid research event type")  # noqa: TRY004

        validate_aware_datetime(
            self.created_at,
            "created_at",
        )

        if not isinstance(self.payload_json, str):
            raise ValueError("Event payload must be a JSON string")  # noqa: TRY004

        try:
            payload = json.loads(
                self.payload_json,
                parse_constant=self._reject_constant,
            )

            if not isinstance(payload, dict):
                raise ValueError("Event payload must be a JSON object")  # noqa: TRY004

            normalized_payload = json.dumps(
                payload,
                ensure_ascii=False,
                sort_keys=True,
                allow_nan=False,
            )

            payload_size = len(normalized_payload.encode("utf-8"))

        except (
            ValueError,
            TypeError,
            UnicodeError,
            RecursionError,
        ) as exc:
            raise ValueError("Invalid event payload") from exc

        if payload_size > MAX_EVENT_PAYLOAD_BYTES:
            raise ValueError("Event payload exceeds size limit")

        object.__setattr__(
            self,
            "payload_json",
            normalized_payload,
        )

    @staticmethod
    def _reject_constant(value: str) -> None:
        """Запрещает нестандартные JSON-значения."""
        raise ValueError(f"Unsupported JSON constant: {value}")
