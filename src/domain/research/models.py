from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from src.domain.research.enums import (
    ResearchErrorCode,
    ResearchStatus,
    ResultKind,
)
from src.domain.research.identity import ResearchIdentity
from src.domain.research.limits import (
    EffectiveLimits,
    ResearchLimits,
)
from src.domain.research.validation import (
    MAX_INT64,
    normalize_query,
    validate_integer,
    validate_money,
    validate_uuid,
)

ZERO = Decimal(0)


def validate_aware_datetime(
    value: datetime,
    field_name: str,
) -> None:
    """Проверяет наличие timezone у даты и времени."""
    if not isinstance(value, datetime):
        raise ValueError(f"Invalid {field_name}")  # noqa: TRY004

    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")


@dataclass(frozen=True, slots=True)
class ResearchRequest:
    """Неизменяемые параметры принятого исследования."""

    request_id: UUID
    identity: ResearchIdentity

    query: str

    requested_limits: ResearchLimits
    effective_limits: EffectiveLimits

    payload_hash: bytes

    payload_schema_version: int = 1

    def __post_init__(self) -> None:
        """Проверяет инварианты принятого запроса."""
        validate_uuid(
            self.request_id,
            field_name="request_id",
        )

        if not isinstance(self.identity, ResearchIdentity):
            raise ValueError("Invalid research identity")  # noqa: TRY004

        if not isinstance(self.requested_limits, ResearchLimits):
            raise ValueError("Invalid requested limits")  # noqa: TRY004

        if not isinstance(self.effective_limits, EffectiveLimits):
            raise ValueError("Invalid effective limits")  # noqa: TRY004

        normalized_query = normalize_query(
            self.query,
            max_length=10_000,
        )

        object.__setattr__(
            self,
            "query",
            normalized_query,
        )

        if not isinstance(self.payload_hash, bytes) or len(self.payload_hash) != 32:
            raise ValueError("Invalid SHA-256 payload hash")

        validate_integer(
            self.payload_schema_version,
            field_name="payload_schema_version",
            minimum=1,
            maximum=MAX_INT64,
        )


@dataclass(frozen=True, slots=True)
class ResearchUsage:
    """Фактически подтверждённое использование ресурсов."""

    cost_usd: Decimal = ZERO

    tokens_in: int = 0
    tokens_out: int = 0

    llm_calls: int = 0
    tool_calls: int = 0

    estimated: bool = False

    usage_version: int = 1

    def __post_init__(self) -> None:
        """Проверяет значения использованных ресурсов."""
        validate_money(
            self.cost_usd,
            field_name="cost_usd",
        )

        for field_name, value in (
            ("tokens_in", self.tokens_in),
            ("tokens_out", self.tokens_out),
            ("llm_calls", self.llm_calls),
            ("tool_calls", self.tool_calls),
        ):
            validate_integer(
                value,
                field_name=field_name,
                minimum=0,
                maximum=MAX_INT64,
            )

        validate_integer(
            self.usage_version,
            field_name="usage_version",
            minimum=1,
            maximum=MAX_INT64,
        )

        if type(self.estimated) is not bool:
            raise ValueError("Invalid estimated flag")

        if self.total_tokens > MAX_INT64:
            raise ValueError("Total tokens overflow")

    @property
    def total_tokens(self) -> int:
        """Возвращает общее количество использованных токенов."""
        return self.tokens_in + self.tokens_out


@dataclass(frozen=True, slots=True)
class ResourceReservation:
    """Резерв ресурсов для одной или нескольких операций."""

    cost_usd: Decimal = ZERO
    tokens: int = 0
    llm_calls: int = 0

    def __post_init__(self) -> None:
        """Проверяет корректность резерва."""
        validate_money(
            self.cost_usd,
            field_name="reserved_cost_usd",
        )

        validate_integer(
            self.tokens,
            field_name="reserved_tokens",
            minimum=0,
            maximum=MAX_INT64,
        )

        validate_integer(
            self.llm_calls,
            field_name="reserved_llm_calls",
            minimum=0,
            maximum=MAX_INT64,
        )


@dataclass(frozen=True, slots=True)
class ResearchBudget:
    """Агрегированное состояние бюджета исследования."""

    limits: EffectiveLimits

    usage: ResearchUsage = field(
        default_factory=ResearchUsage,
    )

    inflight: ResourceReservation = field(
        default_factory=ResourceReservation,
    )

    unknown: ResourceReservation = field(
        default_factory=ResourceReservation,
    )

    overrun: bool = False

    def __post_init__(self) -> None:
        """Проверяет согласованность состояния бюджета."""
        if not isinstance(self.limits, EffectiveLimits):
            raise ValueError("Invalid effective limits")  # noqa: TRY004

        if not isinstance(self.usage, ResearchUsage):
            raise ValueError("Invalid research usage")  # noqa: TRY004

        if not isinstance(self.inflight, ResourceReservation):
            raise ValueError("Invalid inflight reservation")  # noqa: TRY004

        if not isinstance(self.unknown, ResourceReservation):
            raise ValueError("Invalid unknown reservation")  # noqa: TRY004

        if type(self.overrun) is not bool:
            raise ValueError("Invalid overrun flag")

        # Фактическое превышение бюджета допустимо хранить,
        # но запрещено скрывать его или обрезать до лимита.
        if self.is_exceeded and not self.overrun:
            raise ValueError("Exceeded budget must be marked as overrun")

    @property
    def committed_cost_usd(self) -> Decimal:
        """Возвращает потраченные и удерживаемые средства."""
        return self.usage.cost_usd + self.inflight.cost_usd + self.unknown.cost_usd

    @property
    def committed_tokens(self) -> int:
        """Возвращает использованные и зарезервированные токены."""
        return self.usage.total_tokens + self.inflight.tokens + self.unknown.tokens

    @property
    def committed_llm_calls(self) -> int:
        """Возвращает использованные и зарезервированные вызовы."""
        return self.usage.llm_calls + self.inflight.llm_calls + self.unknown.llm_calls

    @property
    def available_cost_usd(self) -> Decimal:
        """Возвращает доступный остаток денежного бюджета."""
        return max(
            ZERO,
            self.limits.max_cost_usd - self.committed_cost_usd,
        )

    @property
    def available_tokens(self) -> int:
        """Возвращает доступный остаток токенов."""
        return max(
            0,
            self.limits.max_total_tokens - self.committed_tokens,
        )

    @property
    def available_llm_calls(self) -> int:
        """Возвращает доступное количество LLM-вызовов."""
        return max(
            0,
            self.limits.max_llm_calls - self.committed_llm_calls,
        )

    @property
    def available_tool_calls(self) -> int:
        """Возвращает доступное количество Analytics Tools."""
        return max(
            0,
            self.limits.max_tool_calls - self.usage.tool_calls,
        )

    @property
    def is_exceeded(self) -> bool:
        """Определяет превышение хотя бы одного лимита."""
        return (
            self.committed_cost_usd > self.limits.max_cost_usd
            or self.committed_tokens > self.limits.max_total_tokens
            or self.committed_llm_calls > self.limits.max_llm_calls
            or self.usage.tool_calls > self.limits.max_tool_calls
        )


@dataclass(frozen=True, slots=True)
class ResearchLease:
    """Право конкретного Worker на выполнение исследования."""

    worker_id: str
    fence: int
    expires_at: datetime

    def __post_init__(self) -> None:
        """Проверяет инварианты lease."""
        if (
            not isinstance(self.worker_id, str)
            or not self.worker_id.strip()
            or len(self.worker_id) > 128
        ):
            raise ValueError("Invalid worker_id")

        validate_integer(
            self.fence,
            field_name="fence",
            minimum=1,
            maximum=MAX_INT64,
        )

        validate_aware_datetime(
            self.expires_at,
            "lease.expires_at",
        )

    def is_active(self, now: datetime) -> bool:
        """Проверяет, что lease ещё не истёк."""
        validate_aware_datetime(now, "now")

        return now < self.expires_at


@dataclass(frozen=True, slots=True)
class ResearchResult:
    """Терминальный результат исследования."""

    status: ResearchStatus

    result_kind: ResultKind | None = None
    error_code: ResearchErrorCode | None = None

    # Неизменяемый JSON snapshot результата.
    # Структура Answer будет окончательно определена на этапе J.
    answer_json: str | None = None

    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Проверяет согласованность терминального результата."""
        if not isinstance(self.status, ResearchStatus):
            raise ValueError("Invalid result status")  # noqa: TRY004

        if not self.status.is_terminal:
            raise ValueError("Result status must be terminal")

        if self.status == ResearchStatus.SUCCEEDED:
            if not isinstance(self.result_kind, ResultKind):
                raise ValueError("Succeeded result requires result kind")

            if not isinstance(self.answer_json, str) or not self.answer_json.strip():
                raise ValueError("Succeeded result requires answer")

            if self.error_code is not None:
                raise ValueError("Unexpected error code")

        elif self.status == ResearchStatus.FAILED:
            if not isinstance(
                self.error_code,
                ResearchErrorCode,
            ):
                raise ValueError("Failed result requires error code")

            if self.result_kind is not None or self.answer_json is not None:
                raise ValueError("Unexpected successful result")

        elif (
            self.result_kind is not None
            or self.error_code is not None
            or self.answer_json is not None
        ):
            raise ValueError("Invalid cancelled result")


@dataclass(frozen=True, slots=True)
class ResearchRun:
    """Основная доменная сущность аналитического исследования."""

    run_id: UUID

    request: ResearchRequest
    budget: ResearchBudget

    status: ResearchStatus

    created_at: datetime
    available_at: datetime
    deadline_at: datetime

    graph_version: str
    state_schema_version: int
    model_policy_version: str

    attempt: int = 0
    fence: int = 0

    lease: ResearchLease | None = None

    started_at: datetime | None = None
    finished_at: datetime | None = None

    cancel_requested_at: datetime | None = None

    result: ResearchResult | None = None

    event_seq: int = 1

    def __post_init__(self) -> None:
        """Проверяет инварианты состояния исследования."""
        validate_uuid(
            self.run_id,
            field_name="run_id",
        )

        if not isinstance(self.status, ResearchStatus):
            raise ValueError("Invalid research status")  # noqa: TRY004

        if not isinstance(self.request, ResearchRequest):
            raise ValueError("Invalid research request")  # noqa: TRY004

        if not isinstance(self.budget, ResearchBudget):
            raise ValueError("Invalid research budget")  # noqa: TRY004

        if self.budget.limits != self.request.effective_limits:
            raise ValueError("Research limits mismatch")

        # Проверяем обязательные даты.
        for field_name, datetime_value in (
            ("created_at", self.created_at),
            ("available_at", self.available_at),
            ("deadline_at", self.deadline_at),
        ):
            validate_aware_datetime(
                datetime_value,
                field_name,
            )

        # Проверяем опциональные даты.
        for field_name, optional_datetime in (
            ("started_at", self.started_at),
            ("finished_at", self.finished_at),
            ("cancel_requested_at", self.cancel_requested_at),
        ):
            if optional_datetime is not None:
                validate_aware_datetime(
                    optional_datetime,
                    field_name,
                )

                if optional_datetime < self.created_at:
                    raise ValueError(f"{field_name} is before created_at")

        # Проверяем согласованность deadline с effective limits.
        expected_deadline = self.created_at + timedelta(
            seconds=self.request.effective_limits.deadline_seconds,
        )

        if self.deadline_at != expected_deadline:
            raise ValueError("Invalid research deadline")

        if self.available_at < self.created_at:
            raise ValueError("Invalid available_at")

        # Проверяем числовые счётчики.
        for field_name, integer_value in (
            ("attempt", self.attempt),
            ("fence", self.fence),
        ):
            validate_integer(
                integer_value,
                field_name=field_name,
                minimum=0,
                maximum=MAX_INT64,
            )

        validate_integer(
            self.event_seq,
            field_name="event_seq",
            minimum=1,
            maximum=MAX_INT64,
        )

        validate_integer(
            self.state_schema_version,
            field_name="state_schema_version",
            minimum=1,
            maximum=MAX_INT64,
        )

        if not self.graph_version.strip():
            raise ValueError("Invalid graph version")

        if not self.model_policy_version.strip():
            raise ValueError("Invalid model policy version")

        if self.attempt != self.fence:
            raise ValueError("Attempt and fence mismatch")

        # Проверяем инварианты активного исследования.
        if self.status == ResearchStatus.RUNNING:
            if not isinstance(self.lease, ResearchLease):
                raise ValueError("Running run requires lease")

            if self.started_at is None:
                raise ValueError("Running run requires started_at")

            if self.attempt < 1:
                raise ValueError("Invalid running attempt")

            if self.lease.fence != self.fence:
                raise ValueError("Lease fence mismatch")

            if self.lease.expires_at > self.deadline_at:
                raise ValueError("Lease exceeds deadline")

        elif self.lease is not None:
            raise ValueError("Only running run can contain a lease")

        # Проверяем инварианты терминального состояния.
        if self.status.is_terminal:
            if self.finished_at is None:
                raise ValueError("Terminal run requires finished_at")

            if not isinstance(self.result, ResearchResult):
                raise ValueError("Terminal run requires result")

            if self.result.status != self.status:
                raise ValueError("Result status mismatch")

        elif self.finished_at is not None or self.result is not None:
            raise ValueError("Non-terminal run contains terminal result")

        # Проверяем последовательность временных отметок.
        if (
            self.started_at is not None
            and self.finished_at is not None
            and self.finished_at < self.started_at
        ):
            raise ValueError("Invalid finished_at")

    @property
    def identity(self) -> ResearchIdentity:
        """Возвращает неизменяемую identity исследования."""
        return self.request.identity

    @property
    def tenant_id(self) -> int:
        """Возвращает идентификатор tenant."""
        return self.identity.tenant_id

    @property
    def user_id(self) -> int:
        """Возвращает идентификатор владельца исследования."""
        return self.identity.user_id

    @property
    def request_id(self) -> UUID:
        """Возвращает ключ идемпотентности запроса."""
        return self.request.request_id

    @property
    def cancel_requested(self) -> bool:
        """Определяет наличие запроса отмены."""
        return self.cancel_requested_at is not None

    def is_deadline_exceeded(self, now: datetime) -> bool:
        """Проверяет истечение deadline исследования."""
        validate_aware_datetime(now, "now")

        return now >= self.deadline_at
