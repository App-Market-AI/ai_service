from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from uuid import UUID

import pytest

from src.domain.research.capacity import (
    CapacityLimits,
    CapacitySnapshot,
)
from src.domain.research.enums import ResearchStatus
from src.domain.research.validation import MAX_INT64
from src.domain.tenant.scheduling import (
    AgingPolicy,
    FairShareSchedulingPolicy,
    SchedulingCandidate,
    SchedulingCost,
    SchedulingPriority,
    TenantSchedulingState,
    TenantWeight,
    VirtualRuntime,
)

NOW = datetime(
    2026,
    12,
    6,
    0,
    0,
    tzinfo=UTC,
)


def make_capacity(
    *,
    pending: int = 10,
    active: int = 0,
    max_active: int = 5,
) -> CapacitySnapshot:
    """Создаёт snapshot доступной ёмкости."""
    return CapacitySnapshot(
        limits=CapacityLimits(
            max_active=max_active,
            max_pending_admission=20,
            max_outstanding=25,
        ),
        pending_runs=pending,
        active_runs=active,
    )


def make_tenant(
    tenant_id: int,
    *,
    weight: int = 1,
    virtual_runtime: str = "0",
    pending: int = 10,
    active: int = 0,
) -> TenantSchedulingState:
    """Создаёт состояние tenant для тестирования."""
    return TenantSchedulingState(
        tenant_id=tenant_id,
        capacity=make_capacity(
            pending=pending,
            active=active,
        ),
        weight=TenantWeight(weight),
        virtual_runtime=VirtualRuntime(
            Decimal(virtual_runtime),
        ),
    )


def make_candidate(
    run_number: int = 1,
    *,
    tenant_id: int = 125,
    max_total_tokens: int = 10_000,
    priority: SchedulingPriority = (SchedulingPriority.NORMAL),
    status: ResearchStatus = ResearchStatus.ACCEPTED,
    available_at: datetime = NOW,
    deadline_at: datetime = NOW + timedelta(seconds=120),
    attempt: int = 0,
    cancel_requested: bool = False,
) -> SchedulingCandidate:
    """Создаёт кандидата для планирования."""
    return SchedulingCandidate(
        run_id=UUID(int=run_number),
        tenant_id=tenant_id,
        status=status,
        created_at=NOW - timedelta(seconds=120),
        available_at=available_at,
        deadline_at=deadline_at,
        cost=SchedulingCost(max_total_tokens),
        attempt=attempt,
        cancel_requested=cancel_requested,
        priority=priority,
    )


@pytest.fixture
def policy():
    """Создаёт стандартную scheduling policy."""
    return FairShareSchedulingPolicy(
        aging=AgingPolicy(
            interval_seconds=30,
        ),
        max_attempts=3,
    )


@pytest.mark.parametrize(
    "weight",
    range(1, 11),
)
def test_valid_tenant_weight(weight):
    """Разрешает все поддерживаемые веса."""
    assert TenantWeight(weight).value == weight


@pytest.mark.parametrize(
    "weight",
    [0, -1, 11, True, False, 1.5, "2"],
)
def test_invalid_tenant_weight(weight):
    """Запрещает недопустимые веса."""
    with pytest.raises(ValueError):
        TenantWeight(weight)


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [
        (0, 1),
        (1, 1),
        (9_999, 1),
        (10_000, 1),
        (10_001, 2),
        (19_999, 2),
        (20_000, 2),
        (20_001, 3),
        (50_000, 5),
        (100_000, 10),
        (
            MAX_INT64,
            922_337_203_685_478,
        ),
    ],
)
def test_scheduling_cost_units(
    tokens,
    expected,
):
    """Проверяет вычисление стоимости назначения."""
    cost = SchedulingCost(
        max_total_tokens=tokens,
    )

    assert cost.units == expected


@pytest.mark.parametrize(
    "tokens",
    [
        -1,
        True,
        False,
        1.5,
        "10000",
        MAX_INT64 + 1,
    ],
)
def test_invalid_scheduling_cost(tokens):
    """Запрещает некорректный token budget."""
    with pytest.raises(ValueError):
        SchedulingCost(tokens)


@pytest.mark.parametrize(
    ("tokens", "weight", "expected"),
    [
        (0, 1, "1.000000000000"),
        (10_000, 1, "1.000000000000"),
        (10_000, 2, "0.500000000000"),
        (10_000, 3, "0.333333333333"),
        (10_000, 6, "0.166666666667"),
        (50_000, 1, "5.000000000000"),
        (50_000, 2, "2.500000000000"),
        (50_000, 3, "1.666666666667"),
        (100_000, 5, "2.000000000000"),
        (100_000, 10, "1.000000000000"),
    ],
)
def test_virtual_runtime_charge(
    tokens,
    weight,
    expected,
):
    """Проверяет cost-based увеличение virtual runtime."""
    runtime = VirtualRuntime()

    updated = runtime.charge(
        cost=SchedulingCost(tokens),
        weight=TenantWeight(weight),
    )

    assert updated.value == Decimal(expected)

    assert runtime.value == Decimal(0)


@pytest.mark.parametrize(
    "value",
    [
        Decimal(-1),
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        Decimal("0.0000000000001"),
        Decimal(10000000000000000),
        "1.0",
        1,
    ],
)
def test_invalid_virtual_runtime(value):
    """Запрещает значения вне диапазона NUMERIC(28,12)."""
    with pytest.raises(ValueError):
        VirtualRuntime(value)


def test_virtual_runtime_context_independence():
    """Проверяет независимость от глобальной точности Decimal."""
    with localcontext() as context:
        context.prec = 5

        runtime = VirtualRuntime(
            Decimal("123456789.123456789123"),
        )

        updated = runtime.charge(
            cost=SchedulingCost(50_000),
            weight=TenantWeight(2),
        )

    assert updated.value == Decimal("123456791.623456789123")


def test_virtual_runtime_overflow():
    """Запрещает переполнение PostgreSQL NUMERIC."""
    runtime = VirtualRuntime(
        Decimal("9999999999999999.999999999999"),
    )

    with pytest.raises(ValueError):
        runtime.charge(
            cost=SchedulingCost(10_000),
            weight=TenantWeight(1),
        )


def test_idle_credit_is_limited():
    """Ограничивает накопленное преимущество idle tenant."""
    runtime = VirtualRuntime(
        Decimal(0),
    )

    updated = runtime.clamp_idle_credit(
        reference=VirtualRuntime(
            Decimal(100),
        ),
        max_credit=Decimal(2),
    )

    assert updated.value == Decimal(98)


def test_idle_credit_does_not_reduce_runtime():
    """Не уменьшает уже накопленное виртуальное время."""
    runtime = VirtualRuntime(
        Decimal(105),
    )

    updated = runtime.clamp_idle_credit(
        reference=VirtualRuntime(
            Decimal(100),
        ),
        max_credit=Decimal(2),
    )

    assert updated == runtime


def test_idle_credit_is_non_negative():
    """Не допускает отрицательное virtual runtime."""
    updated = VirtualRuntime().clamp_idle_credit(
        reference=VirtualRuntime(
            Decimal(1),
        ),
        max_credit=Decimal(2),
    )

    assert updated.value == Decimal(0)


def test_zero_idle_credit():
    """Выравнивает idle tenant с reference без преимущества."""
    updated = VirtualRuntime().clamp_idle_credit(
        reference=VirtualRuntime(
            Decimal(100),
        ),
        max_credit=Decimal(0),
    )

    assert updated.value == Decimal(100)


def test_invalid_idle_credit():
    """Запрещает отрицательный idle credit."""
    with pytest.raises(ValueError):
        VirtualRuntime().clamp_idle_credit(
            reference=VirtualRuntime(
                Decimal(100),
            ),
            max_credit=Decimal(-1),
        )


def test_eligible_candidate():
    """Разрешает назначение доступного ACCEPTED Run."""
    assert make_candidate().is_eligible(
        now=NOW,
        max_attempts=3,
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": ResearchStatus.RUNNING},
        {"status": ResearchStatus.SUCCEEDED},
        {"status": ResearchStatus.FAILED},
        {"status": ResearchStatus.CANCELLED},
        {
            "available_at": NOW + timedelta(seconds=1),
        },
        {
            "deadline_at": NOW,
        },
        {
            "deadline_at": NOW - timedelta(seconds=1),
        },
        {"attempt": 3},
        {"attempt": 4},
        {"cancel_requested": True},
    ],
)
def test_ineligible_candidate(overrides):
    """Исключает недоступные исследования."""
    candidate = make_candidate(
        **overrides,
    )

    assert not candidate.is_eligible(
        now=NOW,
        max_attempts=3,
    )


def test_last_available_attempt():
    """Разрешает последнюю доступную попытку."""
    candidate = make_candidate(
        attempt=2,
    )

    assert candidate.is_eligible(
        now=NOW,
        max_attempts=3,
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"tenant_id": 0},
        {"tenant_id": True},
        {"attempt": -1},
        {"attempt": True},
        {"attempt": 2**31},
        {"cancel_requested": 1},
        {"priority": 1},
        {
            "available_at": NOW.replace(tzinfo=None),
        },
        {
            "available_at": NOW - timedelta(seconds=121),
        },
        {
            "deadline_at": NOW - timedelta(seconds=120),
        },
    ],
)
def test_invalid_candidate(overrides):
    """Проверяет инварианты scheduling candidate."""
    with pytest.raises(ValueError):
        make_candidate(
            **overrides,
        )


def test_nil_candidate_uuid():
    """Запрещает nil UUID исследования."""
    with pytest.raises(ValueError):
        make_candidate(
            run_number=0,
        )


@pytest.mark.parametrize(
    ("priority", "wait_seconds", "expected"),
    [
        (
            SchedulingPriority.LOW,
            0,
            SchedulingPriority.LOW,
        ),
        (
            SchedulingPriority.LOW,
            29,
            SchedulingPriority.LOW,
        ),
        (
            SchedulingPriority.LOW,
            30,
            SchedulingPriority.NORMAL,
        ),
        (
            SchedulingPriority.LOW,
            59,
            SchedulingPriority.NORMAL,
        ),
        (
            SchedulingPriority.LOW,
            60,
            SchedulingPriority.HIGH,
        ),
        (
            SchedulingPriority.NORMAL,
            29,
            SchedulingPriority.NORMAL,
        ),
        (
            SchedulingPriority.NORMAL,
            30,
            SchedulingPriority.HIGH,
        ),
        (
            SchedulingPriority.HIGH,
            100,
            SchedulingPriority.HIGH,
        ),
    ],
)
def test_effective_priority(
    priority,
    wait_seconds,
    expected,
):
    """Проверяет повышение приоритета."""
    candidate = make_candidate(
        priority=priority,
        available_at=(
            NOW
            - timedelta(
                seconds=wait_seconds,
            )
        ),
    )

    result = AgingPolicy().effective_priority(
        candidate,
        now=NOW,
    )

    assert result == expected


def test_future_candidate_has_no_aging():
    """Не начисляет aging до available_at."""
    candidate = make_candidate(
        priority=SchedulingPriority.LOW,
        available_at=(NOW + timedelta(seconds=10)),
    )

    assert (
        AgingPolicy().effective_priority(
            candidate,
            now=NOW,
        )
        == SchedulingPriority.LOW
    )


@pytest.mark.parametrize(
    "interval",
    [0, -1, True, 1.5],
)
def test_invalid_aging_interval(interval):
    """Запрещает некорректный интервал aging."""
    with pytest.raises(ValueError):
        AgingPolicy(
            interval_seconds=interval,
        )


def test_selects_lowest_virtual_runtime(policy):
    """Выбирает tenant с минимальным virtual runtime."""
    decision = policy.select(
        scope_capacity=make_capacity(),
        tenants=[
            make_tenant(
                125,
                virtual_runtime="10",
            ),
            make_tenant(
                126,
                virtual_runtime="2",
            ),
        ],
        candidates=[
            make_candidate(
                1,
                tenant_id=125,
            ),
            make_candidate(
                2,
                tenant_id=126,
                max_total_tokens=50_000,
            ),
        ],
        now=NOW,
    )

    assert decision is not None

    assert decision.tenant.tenant_id == 126

    assert decision.candidate.run_id == UUID(int=2)

    assert decision.cost_units == 5

    assert decision.next_virtual_runtime.value == Decimal(7)


def test_tenant_at_active_limit_is_skipped(policy):
    """Пропускает tenant без свободной active capacity."""
    decision = policy.select(
        scope_capacity=make_capacity(
            max_active=10,
        ),
        tenants=[
            make_tenant(
                125,
                active=5,
                virtual_runtime="0",
            ),
            make_tenant(
                126,
                virtual_runtime="10",
            ),
        ],
        candidates=[
            make_candidate(
                1,
                tenant_id=125,
            ),
            make_candidate(
                2,
                tenant_id=126,
            ),
        ],
        now=NOW,
    )

    assert decision is not None

    assert decision.tenant.tenant_id == 126


def test_scope_capacity_exhausted(policy):
    """Не назначает Run при исчерпании capacity области."""
    decision = policy.select(
        scope_capacity=make_capacity(
            active=5,
        ),
        tenants=[
            make_tenant(125),
        ],
        candidates=[
            make_candidate(),
        ],
        now=NOW,
    )

    assert decision is None


def test_tenant_without_available_runs_is_skipped(policy):
    """Пропускает tenant с недоступными исследованиями."""
    decision = policy.select(
        scope_capacity=make_capacity(),
        tenants=[
            make_tenant(
                125,
                virtual_runtime="0",
            ),
            make_tenant(
                126,
                virtual_runtime="5",
            ),
        ],
        candidates=[
            make_candidate(
                1,
                tenant_id=125,
                available_at=(NOW + timedelta(seconds=10)),
            ),
            make_candidate(
                2,
                tenant_id=126,
            ),
        ],
        now=NOW,
    )

    assert decision is not None

    assert decision.tenant.tenant_id == 126


def test_tenant_tie_break(policy):
    """При равном runtime выбирает меньший tenant ID."""
    tenants = [
        make_tenant(126),
        make_tenant(125),
    ]

    candidates = [
        make_candidate(
            2,
            tenant_id=126,
        ),
        make_candidate(
            1,
            tenant_id=125,
        ),
    ]

    first = policy.select(
        scope_capacity=make_capacity(),
        tenants=tenants,
        candidates=candidates,
        now=NOW,
    )

    second = policy.select(
        scope_capacity=make_capacity(),
        tenants=reversed(tenants),
        candidates=reversed(candidates),
        now=NOW,
    )

    assert first is not None

    assert first.tenant.tenant_id == 125

    assert first == second


def test_candidate_tie_break(policy):
    """При равных параметрах выбирает меньший run_id."""
    first = make_candidate(1)
    second = make_candidate(2)

    decision = policy.select(
        scope_capacity=make_capacity(),
        tenants=[
            make_tenant(125),
        ],
        candidates=[
            second,
            first,
        ],
        now=NOW,
    )

    assert decision is not None

    assert decision.candidate == first


def test_high_priority_run_is_selected(policy):
    """Выбирает высокий приоритет внутри tenant."""
    normal = make_candidate(
        1,
        priority=SchedulingPriority.NORMAL,
        available_at=(NOW - timedelta(seconds=10)),
    )

    high = make_candidate(
        2,
        priority=SchedulingPriority.HIGH,
    )

    decision = policy.select(
        scope_capacity=make_capacity(),
        tenants=[
            make_tenant(125),
        ],
        candidates=[
            normal,
            high,
        ],
        now=NOW,
    )

    assert decision is not None

    assert decision.candidate == high


def test_aging_protects_low_priority_run(policy):
    """Позволяет старому LOW Run конкурировать с HIGH."""
    old_low = make_candidate(
        1,
        priority=SchedulingPriority.LOW,
        available_at=(NOW - timedelta(seconds=60)),
    )

    new_high = make_candidate(
        2,
        priority=SchedulingPriority.HIGH,
    )

    decision = policy.select(
        scope_capacity=make_capacity(),
        tenants=[
            make_tenant(125),
        ],
        candidates=[
            new_high,
            old_low,
        ],
        now=NOW,
    )

    assert decision is not None

    assert decision.candidate == old_low

    assert decision.effective_priority == SchedulingPriority.HIGH


def test_priority_does_not_override_tenant_fairness(policy):
    """Не позволяет приоритету нарушать tenant fairness."""
    decision = policy.select(
        scope_capacity=make_capacity(),
        tenants=[
            make_tenant(
                125,
                virtual_runtime="10",
            ),
            make_tenant(
                126,
                virtual_runtime="0",
            ),
        ],
        candidates=[
            make_candidate(
                1,
                tenant_id=125,
                priority=SchedulingPriority.HIGH,
            ),
            make_candidate(
                2,
                tenant_id=126,
                priority=SchedulingPriority.LOW,
            ),
        ],
        now=NOW,
    )

    assert decision is not None

    assert decision.tenant.tenant_id == 126


def simulate_scheduling(
    *,
    policy: FairShareSchedulingPolicy,
    weights: dict[int, int],
    token_budgets: dict[int, int],
    iterations: int,
) -> tuple[Counter[int], Counter[int]]:
    """Моделирует назначения при постоянной доступности Run."""
    tenants = {
        tenant_id: make_tenant(
            tenant_id,
            weight=weight,
        )
        for tenant_id, weight in weights.items()
    }

    assignments: Counter[int] = Counter()

    charged_units: Counter[int] = Counter()

    for iteration in range(iterations):
        candidates = [
            make_candidate(
                run_number=(iteration * len(tenants) + index + 1),
                tenant_id=tenant_id,
                max_total_tokens=token_budgets[tenant_id],
            )
            for index, tenant_id in enumerate(tenants)
        ]

        decision = policy.select(
            scope_capacity=make_capacity(),
            tenants=tenants.values(),
            candidates=candidates,
            now=NOW,
        )

        assert decision is not None

        tenant_id = decision.tenant.tenant_id

        assignments[tenant_id] += 1

        charged_units[tenant_id] += decision.cost_units

        tenants[tenant_id] = replace(
            tenants[tenant_id],
            virtual_runtime=(decision.next_virtual_runtime),
        )

    return assignments, charged_units


def test_equal_weight_and_cost(policy):
    """Распределяет одинаковые исследования поровну."""
    assignments, charged_units = simulate_scheduling(
        policy=policy,
        weights={
            125: 1,
            126: 1,
        },
        token_budgets={
            125: 10_000,
            126: 10_000,
        },
        iterations=100,
    )

    assert assignments[125] == 50
    assert assignments[126] == 50

    assert charged_units[125] == 50
    assert charged_units[126] == 50


def test_cost_based_fairness(policy):
    """Выравнивает оценочную стоимость назначений."""
    assignments, charged_units = simulate_scheduling(
        policy=policy,
        weights={
            125: 1,
            126: 1,
        },
        token_budgets={
            125: 10_000,
            126: 50_000,
        },
        iterations=120,
    )

    assert assignments[125] == 100
    assert assignments[126] == 20

    assert charged_units[125] == 100
    assert charged_units[126] == 100


def test_weighted_fairness(policy):
    """Распределяет ресурсы пропорционально весам."""
    assignments, charged_units = simulate_scheduling(
        policy=policy,
        weights={
            125: 1,
            126: 2,
        },
        token_budgets={
            125: 50_000,
            126: 50_000,
        },
        iterations=300,
    )

    assert assignments[125] == 100
    assert assignments[126] == 200

    assert charged_units[125] == 500
    assert charged_units[126] == 1000


def test_weight_compensates_scheduling_cost(policy):
    """Учитывает одновременно стоимость и вес tenant."""
    assignments, charged_units = simulate_scheduling(
        policy=policy,
        weights={
            125: 1,
            126: 5,
        },
        token_budgets={
            125: 10_000,
            126: 50_000,
        },
        iterations=100,
    )

    assert assignments[125] == 50
    assert assignments[126] == 50

    assert charged_units[125] == 50
    assert charged_units[126] == 250


def test_three_tenant_cost_fairness(policy):
    """Выравнивает стоимость между тремя tenants."""
    assignments, charged_units = simulate_scheduling(
        policy=policy,
        weights={
            125: 1,
            126: 1,
            127: 1,
        },
        token_budgets={
            125: 10_000,
            126: 50_000,
            127: 100_000,
        },
        iterations=130,
    )

    assert assignments[125] == 100
    assert assignments[126] == 20
    assert assignments[127] == 10

    assert charged_units[125] == 100
    assert charged_units[126] == 100
    assert charged_units[127] == 100


def test_low_weight_tenant_is_not_starved(policy):
    """Проверяет назначения tenant с минимальным весом."""
    assignments, _ = simulate_scheduling(
        policy=policy,
        weights={
            125: 1,
            126: 10,
        },
        token_budgets={
            125: 10_000,
            126: 10_000,
        },
        iterations=110,
    )

    assert assignments[125] == 10
    assert assignments[126] == 100


def test_empty_queue(policy):
    """Возвращает None при отсутствии исследований."""
    decision = policy.select(
        scope_capacity=make_capacity(),
        tenants=[
            make_tenant(125),
        ],
        candidates=[],
        now=NOW,
    )

    assert decision is None


def test_selection_does_not_mutate_state(policy):
    """Не изменяет состояние до успешного Claim."""
    tenant = make_tenant(
        125,
        virtual_runtime="10",
    )

    candidate = make_candidate(
        max_total_tokens=50_000,
    )

    decision = policy.select(
        scope_capacity=make_capacity(),
        tenants=[tenant],
        candidates=[candidate],
        now=NOW,
    )

    assert decision is not None

    assert tenant.virtual_runtime.value == Decimal(10)

    assert tenant.capacity.pending_runs == 10

    assert tenant.capacity.active_runs == 0

    assert candidate.status == ResearchStatus.ACCEPTED

    assert decision.next_virtual_runtime.value == Decimal(15)


def test_duplicate_tenants_rejected(policy):
    """Запрещает неоднозначный набор tenants."""
    tenant = make_tenant(125)

    with pytest.raises(
        ValueError,
        match="Duplicate scheduling tenant",
    ):
        policy.select(
            scope_capacity=make_capacity(),
            tenants=[tenant, tenant],
            candidates=[
                make_candidate(),
            ],
            now=NOW,
        )


def test_duplicate_candidates_rejected(policy):
    """Запрещает дублирование Run в наборе кандидатов."""
    candidate = make_candidate()

    with pytest.raises(
        ValueError,
        match="Duplicate scheduling candidate",
    ):
        policy.select(
            scope_capacity=make_capacity(),
            tenants=[
                make_tenant(125),
            ],
            candidates=[
                candidate,
                candidate,
            ],
            now=NOW,
        )


def test_candidate_without_tenant_is_skipped(policy):
    """Игнорирует кандидата неизвестного tenant."""
    decision = policy.select(
        scope_capacity=make_capacity(),
        tenants=[
            make_tenant(125),
        ],
        candidates=[
            make_candidate(
                tenant_id=126,
            ),
        ],
        now=NOW,
    )

    assert decision is None
