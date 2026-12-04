from dataclasses import dataclass
from decimal import Decimal

from src.domain.research.validation import (
    MAX_INT64,
    MAX_UINT32,
    MAX_UINT64,
    ResearchValidationError,
    canonical_money,
    validate_integer,
    validate_money,
)


@dataclass(frozen=True, slots=True)
class ResearchLimits:
    """Ограничения, явно переданные клиентом."""

    max_cost_usd: Decimal | None = None

    max_tool_calls: int | None = None

    deadline_seconds: int | None = None

    max_total_tokens: int | None = None

    def __post_init__(self) -> None:
        """Проверяет базовые инварианты клиентских ограничений."""
        if self.max_cost_usd is not None:
            validate_money(
                self.max_cost_usd,
                field_name="max_cost_usd",
            )

        if self.max_tool_calls is not None:
            validate_integer(
                self.max_tool_calls,
                field_name="max_tool_calls",
                minimum=0,
                maximum=MAX_UINT32,
            )

        if self.deadline_seconds is not None:
            validate_integer(
                self.deadline_seconds,
                field_name="deadline_seconds",
                minimum=1,
                maximum=MAX_UINT32,
            )

        if self.max_total_tokens is not None:
            validate_integer(
                self.max_total_tokens,
                field_name="max_total_tokens",
                minimum=0,
                maximum=MAX_UINT64,
            )

    def canonical_dict(
        self,
    ) -> dict[str, str | int | None]:
        """Возвращает канонические клиентские ограничения."""
        return {
            "max_cost_usd": (
                canonical_money(self.max_cost_usd)
                if self.max_cost_usd is not None
                else None
            ),
            "max_tool_calls": self.max_tool_calls,
            "deadline_seconds": self.deadline_seconds,
            "max_total_tokens": self.max_total_tokens,
        }


@dataclass(frozen=True, slots=True)
class EffectiveLimits:
    """Фактически разрешённые ограничения исследования."""

    max_cost_usd: Decimal

    max_tool_calls: int

    deadline_seconds: int

    max_total_tokens: int

    max_llm_calls: int

    def __post_init__(self) -> None:
        """Проверяет инварианты effective limits."""
        validate_money(
            self.max_cost_usd,
            field_name="max_cost_usd",
        )

        validate_integer(
            self.max_tool_calls,
            field_name="max_tool_calls",
            minimum=0,
            maximum=MAX_UINT32,
        )

        validate_integer(
            self.deadline_seconds,
            field_name="deadline_seconds",
            minimum=1,
            maximum=MAX_UINT32,
        )

        validate_integer(
            self.max_total_tokens,
            field_name="max_total_tokens",
            minimum=0,
            maximum=MAX_INT64,
        )

        validate_integer(
            self.max_llm_calls,
            field_name="max_llm_calls",
            minimum=0,
            maximum=MAX_UINT32,
        )

    def to_dict(self) -> dict[str, str | int]:
        """Создаёт сериализуемый snapshot ограничений."""
        return {
            "max_cost_usd": canonical_money(
                self.max_cost_usd,
            ),
            "max_tool_calls": self.max_tool_calls,
            "deadline_seconds": self.deadline_seconds,
            "max_total_tokens": self.max_total_tokens,
            "max_llm_calls": self.max_llm_calls,
        }


@dataclass(frozen=True, slots=True)
class LimitsPolicy:
    """Серверная политика ресурсных ограничений."""

    default_max_cost_usd: Decimal

    hard_max_cost_usd: Decimal

    default_max_tool_calls: int

    hard_max_tool_calls: int

    default_deadline_seconds: int

    hard_max_deadline_seconds: int

    default_max_total_tokens: int

    hard_max_total_tokens: int

    default_max_llm_calls: int

    hard_max_llm_calls: int

    require_explicit_budget: bool = True

    def __post_init__(self) -> None:
        """Проверяет согласованность серверной политики."""
        EffectiveLimits(
            max_cost_usd=self.default_max_cost_usd,
            max_tool_calls=self.default_max_tool_calls,
            deadline_seconds=self.default_deadline_seconds,
            max_total_tokens=self.default_max_total_tokens,
            max_llm_calls=self.default_max_llm_calls,
        )

        EffectiveLimits(
            max_cost_usd=self.hard_max_cost_usd,
            max_tool_calls=self.hard_max_tool_calls,
            deadline_seconds=self.hard_max_deadline_seconds,
            max_total_tokens=self.hard_max_total_tokens,
            max_llm_calls=self.hard_max_llm_calls,
        )

        for field_name, default, maximum in (
            (
                "max_cost_usd",
                self.default_max_cost_usd,
                self.hard_max_cost_usd,
            ),
            (
                "max_tool_calls",
                self.default_max_tool_calls,
                self.hard_max_tool_calls,
            ),
            (
                "deadline_seconds",
                self.default_deadline_seconds,
                self.hard_max_deadline_seconds,
            ),
            (
                "max_total_tokens",
                self.default_max_total_tokens,
                self.hard_max_total_tokens,
            ),
            (
                "max_llm_calls",
                self.default_max_llm_calls,
                self.hard_max_llm_calls,
            ),
        ):
            if default > maximum:
                raise ResearchValidationError(
                    field_name,
                    "default exceeds hard limit",
                )

    def resolve(
        self,
        limits: ResearchLimits,
    ) -> EffectiveLimits:
        """Вычисляет ограничения нового исследования."""
        if limits.max_cost_usd is not None:
            max_cost_usd = limits.max_cost_usd

        elif self.require_explicit_budget:
            max_cost_usd = Decimal(0)

        else:
            max_cost_usd = self.default_max_cost_usd

        max_tool_calls = (
            limits.max_tool_calls
            if limits.max_tool_calls is not None
            else self.default_max_tool_calls
        )

        deadline_seconds = (
            limits.deadline_seconds
            if limits.deadline_seconds is not None
            else self.default_deadline_seconds
        )

        max_total_tokens = (
            limits.max_total_tokens
            if limits.max_total_tokens is not None
            else self.default_max_total_tokens
        )

        for field_name, value, maximum in (
            (
                "max_cost_usd",
                max_cost_usd,
                self.hard_max_cost_usd,
            ),
            (
                "max_tool_calls",
                max_tool_calls,
                self.hard_max_tool_calls,
            ),
            (
                "deadline_seconds",
                deadline_seconds,
                self.hard_max_deadline_seconds,
            ),
            (
                "max_total_tokens",
                max_total_tokens,
                self.hard_max_total_tokens,
            ),
        ):
            if value > maximum:
                raise ResearchValidationError(
                    field_name,
                    "hard limit exceeded",
                )

        max_llm_calls = self.default_max_llm_calls

        # При нулевом token budget нельзя выполнять
        # LLM-операции, расходующие токены.
        if max_total_tokens == 0:
            max_llm_calls = 0

        return EffectiveLimits(
            max_cost_usd=max_cost_usd,
            max_tool_calls=max_tool_calls,
            deadline_seconds=deadline_seconds,
            max_total_tokens=max_total_tokens,
            max_llm_calls=max_llm_calls,
        )
