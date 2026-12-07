import json
import re
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from src.domain.research.enums import (
    ResearchErrorCode,
    ResearchStatus,
    ResultKind,
)
from src.domain.research.finalization import (
    FinalizationStatus,
)
from src.domain.research.validation import (
    MAX_INT64,
    MAX_UINT32,
    validate_aware_datetime,
    validate_integer,
    validate_uuid,
)

MAX_RESULT_JSON_BYTES = 1_048_576

MAX_WARNINGS = 100

WARNING_CODE_PATTERN = re.compile(r"[A-Z][A-Z0-9_]{0,63}")


def _reject_json_constant(value: str) -> None:
    """Запрещает нестандартные JSON-значения."""
    raise ValueError(
        f"Unsupported JSON constant: {value}",
    )


def _normalize_result_json(value: str) -> str:
    """Проверяет и нормализует итоговый JSON исследования."""
    if not isinstance(value, str):
        raise ValueError(  # noqa: TRY004
            "Research result must be a JSON string",
        )

    try:
        if len(value.encode("utf-8")) > MAX_RESULT_JSON_BYTES:
            raise ValueError(
                "Research result exceeds size limit",
            )

        parsed: object = json.loads(
            value,
            parse_constant=_reject_json_constant,
        )

        if not isinstance(parsed, dict):
            raise ValueError(  # noqa: TRY004
                "Research result must be a JSON object",
            )

        normalized = json.dumps(
            parsed,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )

        encoded = normalized.encode("utf-8")

        if len(encoded) > MAX_RESULT_JSON_BYTES:
            raise ValueError(
                "Research result exceeds size limit",
            )

        # PostgreSQL JSONB не поддерживает нулевой символ.
        if r"\u0000" in normalized:
            raise ValueError(
                "Research result contains null character",
            )

    except (
        ValueError,
        TypeError,
        UnicodeError,
        RecursionError,
    ) as error:
        raise ValueError(
            "Invalid research result JSON",
        ) from error

    return normalized


@dataclass(frozen=True, slots=True)
class ResearchFinalizationContextDTO:
    """Идентифицирует команду финализации исследования."""

    worker_id: str

    run_id: UUID

    tenant_id: int

    fence: int

    finalization_request_id: UUID

    def __post_init__(self) -> None:
        """Проверяет идентификаторы команды."""
        if (
            not isinstance(self.worker_id, str)
            or not 1 <= len(self.worker_id) <= 128
            or not all(33 <= ord(character) <= 126 for character in self.worker_id)
        ):
            raise ValueError(
                "Invalid worker identifier",
            )

        validate_uuid(
            self.run_id,
            field_name="run_id",
        )

        validate_uuid(
            self.finalization_request_id,
            field_name="finalization_request_id",
        )

        validate_integer(
            self.tenant_id,
            field_name="tenant_id",
            minimum=1,
            maximum=MAX_INT64,
        )

        validate_integer(
            self.fence,
            field_name="fence",
            minimum=1,
            maximum=MAX_INT64,
        )


@dataclass(frozen=True, slots=True)
class CompleteResearchDTO:
    """Содержит команду успешного завершения исследования."""

    context: ResearchFinalizationContextDTO

    result_kind: ResultKind

    result_json: str

    result_schema_version: int

    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Проверяет содержимое успешного результата."""
        if not isinstance(
            self.context,
            ResearchFinalizationContextDTO,
        ):
            raise ValueError(  # noqa: TRY004
                "Invalid finalization context",
            )

        if not isinstance(self.result_kind, ResultKind):
            raise ValueError(  # noqa: TRY004
                "Invalid research result kind",
            )

        validate_integer(
            self.result_schema_version,
            field_name="result_schema_version",
            minimum=1,
            maximum=MAX_UINT32,
        )

        if not isinstance(self.warnings, tuple):
            raise ValueError(  # noqa: TRY004
                "Warnings must be immutable",
            )

        if len(self.warnings) > MAX_WARNINGS:
            raise ValueError(
                "Too many research warnings",
            )

        if any(
            not isinstance(warning, str)
            or WARNING_CODE_PATTERN.fullmatch(warning) is None
            for warning in self.warnings
        ):
            raise ValueError(
                "Invalid research warning code",
            )

        if len(set(self.warnings)) != len(self.warnings):
            raise ValueError(
                "Duplicate research warning code",
            )

        object.__setattr__(
            self,
            "result_json",
            _normalize_result_json(self.result_json),
        )

        object.__setattr__(
            self,
            "warnings",
            tuple(sorted(self.warnings)),
        )


@dataclass(frozen=True, slots=True)
class FailResearchDTO:
    """Содержит команду завершения исследования с ошибкой."""

    context: ResearchFinalizationContextDTO

    error_code: ResearchErrorCode

    def __post_init__(self) -> None:
        """Проверяет контекст и доменную причину ошибки."""
        if not isinstance(
            self.context,
            ResearchFinalizationContextDTO,
        ):
            raise ValueError(  # noqa: TRY004
                "Invalid finalization context",
            )

        if not isinstance(
            self.error_code,
            ResearchErrorCode,
        ):
            raise ValueError(  # noqa: TRY004
                "Invalid research error code",
            )

        if self.error_code == ResearchErrorCode.DEADLINE_EXCEEDED:
            raise ValueError(
                "Deadline failure requires expiration transition",
            )


@dataclass(frozen=True, slots=True)
class ResearchFinalizationResultDTO:
    """Хранит подтверждённый результат команды финализации."""

    run_id: UUID

    tenant_id: int

    fence: int

    finalization_request_id: UUID

    status: FinalizationStatus

    run_status: ResearchStatus | None = None

    finalized_at: datetime | None = None

    event_seq: int | None = None

    def __post_init__(self) -> None:
        """Проверяет согласованность результата финализации."""
        validate_uuid(
            self.run_id,
            field_name="run_id",
        )

        validate_uuid(
            self.finalization_request_id,
            field_name="finalization_request_id",
        )

        validate_integer(
            self.tenant_id,
            field_name="tenant_id",
            minimum=1,
            maximum=MAX_INT64,
        )

        validate_integer(
            self.fence,
            field_name="fence",
            minimum=1,
            maximum=MAX_INT64,
        )

        if not isinstance(self.status, FinalizationStatus):
            raise ValueError(  # noqa: TRY004
                "Invalid finalization status",
            )

        if self.status == FinalizationStatus.APPLIED:
            if (
                self.run_status
                not in (
                    ResearchStatus.SUCCEEDED,
                    ResearchStatus.FAILED,
                )
                or self.finalized_at is None
                or self.event_seq is None
            ):
                raise ValueError(
                    "Applied finalization requires terminal metadata",
                )

            validate_aware_datetime(
                self.finalized_at,
                "finalized_at",
            )

            validate_integer(
                self.event_seq,
                field_name="event_seq",
                minimum=1,
                maximum=MAX_INT64,
            )

        elif (
            self.run_status is not None
            or self.finalized_at is not None
            or self.event_seq is not None
        ):
            raise ValueError(
                "Rejected finalization cannot contain terminal metadata",
            )


type ResearchFinalizationDTO = CompleteResearchDTO | FailResearchDTO
