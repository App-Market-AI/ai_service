from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from src.domain.research.enums import (
    ResearchErrorCode,
    ResearchStatus,
    ResultKind,
)
from src.domain.research.validation import (
    MAX_INT64,
    MAX_UINT32,
    MAX_UINT64,
    ResearchValidationError,
    validate_integer,
    validate_money,
    validate_uuid,
)


def validate_datetime(value: datetime) -> None:
    """Проверяет наличие timezone у даты и времени."""
    if not isinstance(value, datetime):
        raise ValueError("Expected datetime")  # noqa: TRY004

    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Datetime must be timezone-aware")


@dataclass(frozen=True, slots=True)
class StartResearchResponseDTO:
    """Результат принятия аналитического исследования."""

    run_id: UUID
    status: ResearchStatus

    def __post_init__(self) -> None:
        validate_uuid(
            self.run_id,
            field_name="run_id",
        )

        if not isinstance(self.status, ResearchStatus):
            raise ResearchValidationError(
                "status",
                "invalid research status",
            )


@dataclass(frozen=True, slots=True)
class CancelRunResponseDTO:
    """Результат запроса отмены исследования."""

    status: ResearchStatus
    cancel_requested: bool

    def __post_init__(self) -> None:
        if not isinstance(self.status, ResearchStatus):
            raise ResearchValidationError(
                "status",
                "invalid research status",
            )

        if type(self.cancel_requested) is not bool:
            raise ResearchValidationError(
                "cancel_requested",
                "must be boolean",
            )


@dataclass(frozen=True, slots=True)
class DateRangeDTO:
    """Представляет диапазон дат аналитических данных."""

    date_from: date
    date_to: date

    def __post_init__(self) -> None:
        if self.date_from > self.date_to:
            raise ValueError("Invalid date range")


@dataclass(frozen=True, slots=True)
class UsageDTO:
    """Представляет использование ресурсов исследования."""

    tokens_in: int = 0
    tokens_out: int = 0

    cost_usd: Decimal = Decimal(0)

    llm_calls: int = 0
    tool_calls: int = 0

    unknown_reserved_usd: Decimal = Decimal(0)

    estimated: bool = False
    usage_version: int = 1
    unknown_reserved_tokens: int = 0

    def __post_init__(self) -> None:
        for field_name, value in (
            ("tokens_in", self.tokens_in),
            ("tokens_out", self.tokens_out),
            (
                "unknown_reserved_tokens",
                self.unknown_reserved_tokens,
            ),
        ):
            validate_integer(
                value,
                field_name=field_name,
                minimum=0,
                maximum=MAX_UINT64,
            )

        for field_name, value in (
            ("llm_calls", self.llm_calls),
            ("tool_calls", self.tool_calls),
        ):
            validate_integer(
                value,
                field_name=field_name,
                minimum=0,
                maximum=MAX_UINT32,
            )

        validate_integer(
            self.usage_version,
            field_name="usage_version",
            minimum=1,
            maximum=MAX_UINT32,
        )

        validate_money(
            self.cost_usd,
            field_name="cost_usd",
        )

        validate_money(
            self.unknown_reserved_usd,
            field_name="unknown_reserved_usd",
        )


@dataclass(frozen=True, slots=True)
class CitationDTO:
    """Ссылка на проверенный источник аналитических данных."""

    evidence_id: str
    app_id: str
    review_id: str
    version: str
    quote: str

    source_deleted: bool = False


@dataclass(frozen=True, slots=True)
class MetricDTO:
    """Структурированная аналитическая метрика."""

    metric_id: str
    name: str
    value: Decimal
    unit: str
    data_version: str

    app_id: str
    country: str
    language: str
    source_rpc: str

    period: DateRangeDTO | None = None

    snapshot_id: str | None = None
    observed_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.value.is_finite():
            raise ValueError("Metric value must be finite")

        if self.observed_at is not None:
            validate_datetime(self.observed_at)


@dataclass(frozen=True, slots=True)
class ClaimDTO:
    """Утверждение аналитического ответа и его источники."""

    claim_id: str
    text: str

    evidence_ids: tuple[str, ...] = ()
    metric_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AnswerDTO:
    """Структурированный результат аналитического исследования."""

    text: str

    citations: tuple[CitationDTO, ...] = ()
    metrics: tuple[MetricDTO, ...] = ()
    claims: tuple[ClaimDTO, ...] = ()

    period: DateRangeDTO | None = None
    requested_period: DateRangeDTO | None = None

    limitations: tuple[str, ...] = ()
    clarification_questions: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class GetRunResponseDTO:
    """Текущее состояние аналитического исследования."""

    run_id: UUID
    status: ResearchStatus
    deadline_at: datetime

    result_kind: ResultKind | None = None
    error_code: ResearchErrorCode | None = None

    answer: AnswerDTO | None = None
    usage: UsageDTO | None = None

    warnings: tuple[str, ...] = ()

    event_seq: int = 0
    cancel_requested: bool = False

    expires_at: datetime | None = None

    def __post_init__(self) -> None:
        validate_uuid(
            self.run_id,
            field_name="run_id",
        )

        validate_datetime(self.deadline_at)

        if self.expires_at is not None:
            validate_datetime(self.expires_at)

        validate_integer(
            self.event_seq,
            field_name="event_seq",
            minimum=0,
            maximum=MAX_INT64,
        )

        if not isinstance(self.status, ResearchStatus):
            raise ValueError("Invalid research status")  # noqa: TRY004

        if self.result_kind is not None and not isinstance(
            self.result_kind, ResultKind
        ):
            raise ValueError("Invalid result kind")

        if self.error_code is not None and not isinstance(
            self.error_code,
            ResearchErrorCode,
        ):
            raise ValueError("Invalid research error code")

        if self.status == ResearchStatus.SUCCEEDED:
            if self.answer is None:
                raise ValueError("Succeeded run must contain an answer")

            if self.result_kind is None:
                raise ValueError("Succeeded run must contain result kind")

        else:
            if self.answer is not None:
                raise ValueError("Only succeeded run can contain an answer")

            if self.result_kind is not None:
                raise ValueError("Unexpected result kind")

        if self.status == ResearchStatus.FAILED:
            if self.error_code is None:
                raise ValueError("Failed run must contain error code")

        elif self.error_code is not None:
            raise ValueError("Unexpected research error code")

        if self.status.is_terminal and self.usage is None:
            raise ValueError("Terminal run must contain usage")


@dataclass(frozen=True, slots=True)
class RunEventDTO:
    """Событие аналитического исследования."""

    run_id: UUID
    seq: int
    event_type: str
    payload_json: str
    created_at: datetime

    def __post_init__(self) -> None:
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

        validate_datetime(self.created_at)

        if not self.event_type.strip():
            raise ValueError("Event type must not be empty")
