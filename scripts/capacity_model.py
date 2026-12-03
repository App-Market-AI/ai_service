import argparse
from dataclasses import dataclass
from decimal import Decimal
from math import ceil

ZERO = Decimal(0)
ONE = Decimal(1)
SIXTY = Decimal(60)
MILLION = Decimal(1000000)


@dataclass(frozen=True, slots=True)
class CapacityInput:
    """Входные параметры расчёта ёмкости AI Service."""

    research_rps: Decimal = Decimal(1)

    average_execution_seconds: Decimal = Decimal(19)

    worker_max_active_runs: int = 50

    worker_target_utilization: Decimal = Decimal("0.7")

    average_analytics_calls: Decimal = Decimal("4.15")

    analytics_capacity_factor: Decimal = Decimal("1.25")

    average_llm_calls: Decimal = Decimal("2.95")

    average_input_tokens: int = 4000

    average_output_tokens: int = 1000

    input_price_per_million: Decimal = Decimal("0.30")

    output_price_per_million: Decimal = Decimal("1.00")

    average_postgres_transactions: Decimal = Decimal(26)

    heartbeat_seconds: int = 15

    def __post_init__(self) -> None:
        """Проверяет корректность входных параметров."""

        non_negative_values = {
            "research_rps": self.research_rps,
            "average_analytics_calls": self.average_analytics_calls,
            "average_llm_calls": self.average_llm_calls,
            "input_price_per_million": self.input_price_per_million,
            "output_price_per_million": self.output_price_per_million,
            "average_postgres_transactions": (self.average_postgres_transactions),
        }

        for name, value in non_negative_values.items():
            if not value.is_finite() or value < ZERO:
                raise ValueError(f"{name} must be finite and non-negative")

        if (
            not self.average_execution_seconds.is_finite()
            or self.average_execution_seconds <= ZERO
        ):
            raise ValueError("average_execution_seconds must be positive")

        if self.worker_max_active_runs <= 0:
            raise ValueError("worker_max_active_runs must be positive")

        if (
            not self.worker_target_utilization.is_finite()
            or not ZERO < self.worker_target_utilization <= ONE
        ):
            raise ValueError("worker_target_utilization must be in (0, 1]")

        if (
            not self.analytics_capacity_factor.is_finite()
            or self.analytics_capacity_factor < ONE
        ):
            raise ValueError("analytics_capacity_factor must be >= 1")

        if self.average_input_tokens < 0:
            raise ValueError("average_input_tokens must be non-negative")

        if self.average_output_tokens < 0:
            raise ValueError("average_output_tokens must be non-negative")

        if self.heartbeat_seconds <= 0:
            raise ValueError("heartbeat_seconds must be positive")


@dataclass(frozen=True, slots=True)
class CapacityResult:
    """Результат расчёта ёмкости сервиса."""

    research_rps: Decimal

    average_active_runs: Decimal

    effective_worker_capacity: Decimal

    required_worker_replicas: int

    analytics_rps: Decimal

    planned_analytics_rps: Decimal

    llm_rpm: Decimal

    llm_tpm: Decimal

    llm_cost_per_call: Decimal

    llm_cost_per_research: Decimal

    llm_cost_per_hour: Decimal

    postgres_execution_tps: Decimal

    heartbeat_rps: Decimal


def calculate_capacity(
    config: CapacityInput,
) -> CapacityResult:
    """Рассчитывает предварительную ёмкость AI Service."""

    average_active_runs = config.research_rps * config.average_execution_seconds

    effective_worker_capacity = (
        Decimal(config.worker_max_active_runs) * config.worker_target_utilization
    )

    required_worker_replicas = ceil(average_active_runs / effective_worker_capacity)

    analytics_rps = config.research_rps * config.average_analytics_calls

    planned_analytics_rps = analytics_rps * config.analytics_capacity_factor

    llm_rpm = config.research_rps * config.average_llm_calls * SIXTY

    average_total_tokens = config.average_input_tokens + config.average_output_tokens

    llm_tpm = llm_rpm * Decimal(average_total_tokens)

    input_cost = (
        Decimal(config.average_input_tokens) * config.input_price_per_million / MILLION
    )

    output_cost = (
        Decimal(config.average_output_tokens)
        * config.output_price_per_million
        / MILLION
    )

    llm_cost_per_call = input_cost + output_cost

    llm_cost_per_research = llm_cost_per_call * config.average_llm_calls

    llm_cost_per_hour = llm_cost_per_research * config.research_rps * Decimal(3600)

    postgres_execution_tps = config.research_rps * config.average_postgres_transactions

    heartbeat_rps = average_active_runs / Decimal(config.heartbeat_seconds)

    return CapacityResult(
        research_rps=config.research_rps,
        average_active_runs=average_active_runs,
        effective_worker_capacity=effective_worker_capacity,
        required_worker_replicas=required_worker_replicas,
        analytics_rps=analytics_rps,
        planned_analytics_rps=planned_analytics_rps,
        llm_rpm=llm_rpm,
        llm_tpm=llm_tpm,
        llm_cost_per_call=llm_cost_per_call,
        llm_cost_per_research=llm_cost_per_research,
        llm_cost_per_hour=llm_cost_per_hour,
        postgres_execution_tps=postgres_execution_tps,
        heartbeat_rps=heartbeat_rps,
    )


def print_capacity(result: CapacityResult) -> None:
    """Выводит результаты расчёта в терминал."""

    print("\nAI Service V2 — Capacity Model")
    print("=" * 60)

    print(f"Research RPS: {result.research_rps:.2f}")

    print(f"Average active runs: {result.average_active_runs:.2f}")

    print(f"Effective worker capacity: {result.effective_worker_capacity:.2f}")

    print(f"Required worker replicas: {result.required_worker_replicas}")

    print("-" * 60)

    print(f"Analytics RPS: {result.analytics_rps:.2f}")

    print(f"Planned Analytics RPS: {result.planned_analytics_rps:.2f}")

    print("-" * 60)

    print(f"LLM RPM: {result.llm_rpm:,.2f}")

    print(f"LLM TPM: {result.llm_tpm:,.0f}")

    print(f"LLM cost per call: ${result.llm_cost_per_call:.6f}")

    print(f"LLM cost per research: ${result.llm_cost_per_research:.6f}")

    print(f"LLM cost per hour: ${result.llm_cost_per_hour:.4f}")

    print("-" * 60)

    print(f"PostgreSQL execution TPS: {result.postgres_execution_tps:.2f}")

    print(f"Heartbeat RPS: {result.heartbeat_rps:.2f}")

    print("=" * 60)


def main() -> None:
    """Запускает расчёт ёмкости из командной строки."""

    parser = argparse.ArgumentParser(
        description="Calculate AI Service capacity",
    )

    parser.add_argument(
        "--research-rps",
        type=Decimal,
        default=Decimal(1),
    )

    parser.add_argument(
        "--execution-seconds",
        type=Decimal,
        default=Decimal(19),
    )

    parser.add_argument(
        "--worker-concurrency",
        type=int,
        default=50,
    )

    parser.add_argument(
        "--worker-utilization",
        type=Decimal,
        default=Decimal("0.7"),
    )

    parser.add_argument(
        "--analytics-calls",
        type=Decimal,
        default=Decimal("4.15"),
    )

    parser.add_argument(
        "--analytics-factor",
        type=Decimal,
        default=Decimal("1.25"),
    )

    parser.add_argument(
        "--llm-calls",
        type=Decimal,
        default=Decimal("2.95"),
    )

    parser.add_argument(
        "--input-tokens",
        type=int,
        default=4000,
    )

    parser.add_argument(
        "--output-tokens",
        type=int,
        default=1000,
    )

    parser.add_argument(
        "--input-price",
        type=Decimal,
        default=Decimal("0.30"),
    )

    parser.add_argument(
        "--output-price",
        type=Decimal,
        default=Decimal("1.00"),
    )

    parser.add_argument(
        "--postgres-transactions",
        type=Decimal,
        default=Decimal(26),
    )

    parser.add_argument(
        "--heartbeat-seconds",
        type=int,
        default=15,
    )

    args = parser.parse_args()

    try:
        config = CapacityInput(
            research_rps=args.research_rps,
            average_execution_seconds=args.execution_seconds,
            worker_max_active_runs=args.worker_concurrency,
            worker_target_utilization=args.worker_utilization,
            average_analytics_calls=args.analytics_calls,
            analytics_capacity_factor=args.analytics_factor,
            average_llm_calls=args.llm_calls,
            average_input_tokens=args.input_tokens,
            average_output_tokens=args.output_tokens,
            input_price_per_million=args.input_price,
            output_price_per_million=args.output_price,
            average_postgres_transactions=(args.postgres_transactions),
            heartbeat_seconds=args.heartbeat_seconds,
        )

    except ValueError as exc:
        parser.error(str(exc))

    result = calculate_capacity(config)

    print_capacity(result)


if __name__ == "__main__":
    main()
