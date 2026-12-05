from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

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
from src.domain.research.models import (
    ResearchBudget,
    ResearchRequest,
    ResearchResult,
    ResearchUsage,
    ResourceReservation,
)
from src.domain.research.policies import (
    LeaseLostError,
    ResearchBudgetExceededError,
    ResearchBudgetPolicy,
    ResearchCancellationRequestedError,
    ResearchDeadlineExceededError,
    ResearchLifecyclePolicy,
    ResearchPolicyError,
)


@pytest.fixture
def now():
    """Возвращает фиксированное время."""
    return datetime(
        2026,
        12,
        4,
        12,
        0,
        tzinfo=UTC,
    )


@pytest.fixture
def limits():
    """Создаёт effective limits."""
    return EffectiveLimits(
        max_cost_usd=Decimal("0.05"),
        max_tool_calls=20,
        deadline_seconds=120,
        max_total_tokens=50_000,
        max_llm_calls=10,
    )


@pytest.fixture
def accepted_run(now, limits):
    """Создаёт принятое исследование."""
    request = ResearchRequest(
        request_id=uuid4(),
        identity=ResearchIdentity(
            tenant_id=125,
            user_id=408,
        ),
        query="Analyze Spotify",
        requested_limits=ResearchLimits(),
        effective_limits=limits,
        payload_hash=b"a" * 32,
    )

    return ResearchLifecyclePolicy.create(
        run_id=uuid4(),
        request=request,
        now=now,
        graph_version="1",
        state_schema_version=1,
        model_policy_version="1",
    )


@pytest.fixture
def running_run(accepted_run, now):
    """Создаёт исследование, захваченное Worker."""
    return ResearchLifecyclePolicy.claim(
        accepted_run,
        worker_id="worker-01",
        now=now,
        lease_seconds=60,
        max_attempts=3,
    )


@pytest.fixture
def success_result():
    """Создаёт успешный результат исследования."""
    return ResearchResult(
        status=ResearchStatus.SUCCEEDED,
        result_kind=ResultKind.FULL,
        answer_json='{"text":"Research completed"}',
    )


def test_claim(accepted_run, now):
    """Проверяет захват принятого исследования."""
    run = ResearchLifecyclePolicy.claim(
        accepted_run,
        worker_id="worker-01",
        now=now,
        lease_seconds=60,
        max_attempts=3,
    )

    assert run.status == ResearchStatus.RUNNING

    assert run.attempt == 1
    assert run.fence == 1

    assert run.lease is not None
    assert run.lease.worker_id == "worker-01"
    assert run.lease.expires_at == now + timedelta(seconds=60)

    assert run.event_seq == 2

    # Исходный объект не был изменён.
    assert accepted_run.status == ResearchStatus.ACCEPTED


def test_claim_preserves_identity(accepted_run, running_run):
    """Проверяет неизменность identity после claim."""
    assert running_run.run_id == accepted_run.run_id
    assert running_run.identity == accepted_run.identity
    assert running_run.request_id == accepted_run.request_id


def test_claim_expired_run(accepted_run):
    """Проверяет запрет claim после deadline."""
    with pytest.raises(ResearchDeadlineExceededError):
        ResearchLifecyclePolicy.claim(
            accepted_run,
            worker_id="worker-01",
            now=accepted_run.deadline_at,
            lease_seconds=60,
            max_attempts=3,
        )


def test_claim_running_run(running_run, now):
    """Проверяет запрет повторного claim активного Run."""
    with pytest.raises(ResearchPolicyError):
        ResearchLifecyclePolicy.claim(
            running_run,
            worker_id="worker-02",
            now=now,
            lease_seconds=60,
            max_attempts=3,
        )


def test_lease_cannot_exceed_deadline(accepted_run, now):
    """Проверяет ограничение lease общим deadline."""
    run = ResearchLifecyclePolicy.claim(
        accepted_run,
        worker_id="worker-01",
        now=now + timedelta(seconds=100),
        lease_seconds=60,
        max_attempts=3,
    )

    assert run.lease.expires_at == run.deadline_at


@pytest.mark.parametrize(
    ("worker_id", "fence"),
    [
        ("worker-02", 1),
        ("worker-01", 0),
        ("worker-01", 2),
    ],
)
def test_invalid_worker_ownership(
    running_run,
    now,
    worker_id,
    fence,
):
    """Проверяет fencing и принадлежность lease."""
    with pytest.raises(LeaseLostError):
        ResearchLifecyclePolicy.ensure_lease(
            running_run,
            worker_id=worker_id,
            fence=fence,
            now=now,
        )


def test_heartbeat(running_run, now):
    """Проверяет продление lease."""
    updated = ResearchLifecyclePolicy.heartbeat(
        running_run,
        worker_id="worker-01",
        fence=1,
        now=now + timedelta(seconds=15),
        lease_seconds=60,
    )

    assert updated.lease.expires_at == (now + timedelta(seconds=75))

    assert updated.fence == running_run.fence
    assert updated.attempt == running_run.attempt
    assert updated.event_seq == running_run.event_seq


def test_expired_lease_cannot_be_renewed(running_run, now):
    """Проверяет запрет восстановления истёкшего lease."""
    with pytest.raises(LeaseLostError):
        ResearchLifecyclePolicy.heartbeat(
            running_run,
            worker_id="worker-01",
            fence=1,
            now=now + timedelta(seconds=60),
            lease_seconds=60,
        )


def test_cancel_accepted(accepted_run, now):
    """Проверяет немедленную отмену ACCEPTED."""
    cancelled = ResearchLifecyclePolicy.request_cancel(
        accepted_run,
        now=now,
    )

    assert cancelled.status == ResearchStatus.CANCELLED
    assert cancelled.cancel_requested
    assert cancelled.result is not None
    assert cancelled.finished_at == now


def test_cancel_running(running_run, now):
    """Проверяет запрос отмены активного исследования."""
    updated = ResearchLifecyclePolicy.request_cancel(
        running_run,
        now=now,
    )

    assert updated.status == ResearchStatus.RUNNING
    assert updated.cancel_requested
    assert updated.lease == running_run.lease
    assert updated.finished_at is None


def test_repeated_cancel_is_idempotent(running_run, now):
    """Проверяет отсутствие повторного события отмены."""
    first = ResearchLifecyclePolicy.request_cancel(
        running_run,
        now=now,
    )

    second = ResearchLifecyclePolicy.request_cancel(
        first,
        now=now + timedelta(seconds=1),
    )

    assert second is first


def test_cancel_blocks_new_operations(running_run, now):
    """Проверяет запрет новых операций после отмены."""
    updated = ResearchLifecyclePolicy.request_cancel(
        running_run,
        now=now,
    )

    with pytest.raises(ResearchCancellationRequestedError):
        ResearchLifecyclePolicy.ensure_can_execute(
            updated,
            worker_id="worker-01",
            fence=1,
            now=now,
        )


def test_finalize_success(
    running_run,
    now,
    success_result,
):
    """Проверяет успешную финализацию."""
    result = ResearchLifecyclePolicy.finalize(
        running_run,
        worker_id="worker-01",
        fence=1,
        result=success_result,
        now=now + timedelta(seconds=10),
    )

    assert result.status == ResearchStatus.SUCCEEDED
    assert result.result == success_result
    assert result.lease is None
    assert result.finished_at is not None


def test_cancel_wins_over_success(
    running_run,
    now,
    success_result,
):
    """Проверяет приоритет отмены перед успехом."""
    cancelled = ResearchLifecyclePolicy.request_cancel(
        running_run,
        now=now,
    )

    result = ResearchLifecyclePolicy.finalize(
        cancelled,
        worker_id="worker-01",
        fence=1,
        result=success_result,
        now=now + timedelta(seconds=1),
    )

    assert result.status == ResearchStatus.CANCELLED
    assert result.result.answer_json is None


def test_finalize_with_stale_fence(
    running_run,
    now,
    success_result,
):
    """Проверяет запрет финализации старым Worker."""
    with pytest.raises(LeaseLostError):
        ResearchLifecyclePolicy.finalize(
            running_run,
            worker_id="worker-01",
            fence=0,
            result=success_result,
            now=now,
        )


def test_finalize_with_expired_lease(
    running_run,
    now,
    success_result,
):
    """Проверяет запрет terminal write после lease expiry."""
    with pytest.raises(LeaseLostError):
        ResearchLifecyclePolicy.finalize(
            running_run,
            worker_id="worker-01",
            fence=1,
            result=success_result,
            now=now + timedelta(seconds=60),
        )


def test_sweeper_does_not_recover_active_lease(
    running_run,
    now,
):
    """Проверяет сохранение Run с действующим lease."""
    result = ResearchLifecyclePolicy.recover(
        running_run,
        now=now + timedelta(seconds=15),
        max_attempts=3,
        backoff_seconds=5,
    )

    assert result is running_run


def test_recover_expired_lease(running_run, now):
    """Проверяет повторное помещение Run в очередь."""
    recovered = ResearchLifecyclePolicy.recover(
        running_run,
        now=now + timedelta(seconds=60),
        max_attempts=3,
        backoff_seconds=5,
    )

    assert recovered.status == ResearchStatus.ACCEPTED
    assert recovered.lease is None
    assert recovered.attempt == 1
    assert recovered.fence == 1

    assert recovered.available_at == (now + timedelta(seconds=65))


def test_reclaim_increments_fence(running_run, now):
    """Проверяет новый fence после повторного claim."""
    recovered = ResearchLifecyclePolicy.recover(
        running_run,
        now=now + timedelta(seconds=60),
        max_attempts=3,
        backoff_seconds=0,
    )

    claimed = ResearchLifecyclePolicy.claim(
        recovered,
        worker_id="worker-02",
        now=now + timedelta(seconds=60),
        lease_seconds=60,
        max_attempts=3,
    )

    assert claimed.attempt == 2
    assert claimed.fence == 2
    assert claimed.lease.worker_id == "worker-02"

    with pytest.raises(LeaseLostError):
        ResearchLifecyclePolicy.ensure_lease(
            claimed,
            worker_id="worker-01",
            fence=1,
            now=now + timedelta(seconds=60),
        )


def test_sweeper_attempts_exhausted(running_run, now):
    """Проверяет завершение после исчерпания attempts."""
    result = ResearchLifecyclePolicy.recover(
        running_run,
        now=now + timedelta(seconds=60),
        max_attempts=1,
        backoff_seconds=0,
    )

    assert result.status == ResearchStatus.FAILED

    assert result.result.error_code == (ResearchErrorCode.WORKER_LOST)


def test_sweeper_cancelled_run(running_run, now):
    """Проверяет отмену Run с истёкшим lease."""
    cancelled = ResearchLifecyclePolicy.request_cancel(
        running_run,
        now=now,
    )

    result = ResearchLifecyclePolicy.recover(
        cancelled,
        now=now + timedelta(seconds=60),
        max_attempts=3,
        backoff_seconds=0,
    )

    assert result.status == ResearchStatus.CANCELLED


def test_deadline_wins_over_cancel(running_run, now):
    """Проверяет наивысший приоритет deadline."""
    cancelled = ResearchLifecyclePolicy.request_cancel(
        running_run,
        now=now,
    )

    result = ResearchLifecyclePolicy.recover(
        cancelled,
        now=cancelled.deadline_at,
        max_attempts=3,
        backoff_seconds=0,
    )

    assert result.status == ResearchStatus.FAILED

    assert result.result.error_code == (ResearchErrorCode.DEADLINE_EXCEEDED)


def test_expired_accepted_run(accepted_run):
    """Проверяет завершение просроченного ACCEPTED."""
    result = ResearchLifecyclePolicy.recover(
        accepted_run,
        now=accepted_run.deadline_at,
        max_attempts=3,
        backoff_seconds=0,
    )

    assert result.status == ResearchStatus.FAILED

    assert result.result.error_code == (ResearchErrorCode.DEADLINE_EXCEEDED)


@pytest.fixture
def budget(limits):
    """Создаёт начальный ресурсный бюджет."""
    return ResearchBudget(
        limits=limits,
    )


@pytest.fixture
def reservation():
    """Создаёт резерв одного LLM-вызова."""
    return ResourceReservation(
        cost_usd=Decimal("0.005"),
        tokens=5000,
        llm_calls=1,
    )


@pytest.fixture
def reserved_budget(budget, reservation):
    """Создаёт бюджет с активной операцией."""
    return ResearchBudgetPolicy.reserve_llm(
        budget,
        cost_usd=reservation.cost_usd,
        tokens=reservation.tokens,
    )


def test_reserve_llm(reserved_budget):
    """Проверяет резервирование ресурсов."""
    assert reserved_budget.inflight.cost_usd == (Decimal("0.005"))

    assert reserved_budget.available_cost_usd == (Decimal("0.045"))

    assert reserved_budget.available_tokens == 45_000
    assert reserved_budget.available_llm_calls == 9


def test_reserve_exact_cost_limit(budget):
    """Проверяет допустимость точного остатка бюджета."""
    updated = ResearchBudgetPolicy.reserve_llm(
        budget,
        cost_usd=Decimal("0.05"),
        tokens=1000,
    )

    assert updated.available_cost_usd == Decimal(0)


@pytest.mark.parametrize(
    ("cost_usd", "tokens"),
    [
        (Decimal("0.050000001"), 1000),
        (Decimal("0.01"), 50_001),
    ],
)
def test_reserve_above_limit(budget, cost_usd, tokens):
    """Проверяет отклонение превышения ресурсных лимитов."""
    with pytest.raises(ResearchBudgetExceededError):
        ResearchBudgetPolicy.reserve_llm(
            budget,
            cost_usd=cost_usd,
            tokens=tokens,
        )


def test_zero_token_reservation(budget):
    """Проверяет запрет некорректного token reservation."""
    with pytest.raises(ValueError):
        _ = ResearchBudgetPolicy.reserve_llm(
            budget,
            cost_usd=Decimal(0),
            tokens=0,
        )


def test_zero_budget_rejects_paid_call(budget):
    """Проверяет запрет платных операций без бюджета."""
    budget = replace(
        budget,
        limits=replace(
            budget.limits,
            max_cost_usd=Decimal(0),
        ),
    )

    with pytest.raises(ResearchBudgetExceededError):
        ResearchBudgetPolicy.reserve_llm(
            budget,
            cost_usd=Decimal("0.001"),
            tokens=1000,
        )


def test_llm_call_limit(budget):
    """Проверяет ограничение числа LLM-вызовов."""
    for _ in range(10):
        budget = ResearchBudgetPolicy.reserve_llm(
            budget,
            cost_usd=Decimal(0),
            tokens=1,
        )

    assert budget.available_llm_calls == 0

    with pytest.raises(ResearchBudgetExceededError):
        _ = ResearchBudgetPolicy.reserve_llm(
            budget,
            cost_usd=Decimal(0),
            tokens=1,
        )


def test_release_unsent(reserved_budget, reservation):
    """Проверяет освобождение неотправленного резерва."""
    updated = ResearchBudgetPolicy.release_unsent(
        reserved_budget,
        reservation=reservation,
    )

    assert updated.inflight == ResourceReservation()

    assert updated.available_cost_usd == Decimal("0.05")
    assert updated.available_tokens == 50_000
    assert updated.available_llm_calls == 10


def test_release_missing_reservation(budget, reservation):
    """Проверяет запрет освобождения отсутствующего резерва."""
    with pytest.raises(ResearchPolicyError):
        ResearchBudgetPolicy.release_unsent(
            budget,
            reservation=reservation,
        )


def test_unknown_reservation_is_held(
    reserved_budget,
    reservation,
):
    """Проверяет сохранение бюджета при неизвестном исходе."""
    updated = ResearchBudgetPolicy.mark_unknown(
        reserved_budget,
        reservation=reservation,
    )

    assert updated.inflight == ResourceReservation()
    assert updated.unknown == reservation

    assert updated.available_cost_usd == reserved_budget.available_cost_usd

    assert updated.available_tokens == reserved_budget.available_tokens

    assert updated.available_llm_calls == reserved_budget.available_llm_calls


def test_settle_llm(reserved_budget, reservation):
    """Проверяет учёт фактического использования."""
    actual = ResearchUsage(
        cost_usd=Decimal("0.003"),
        tokens_in=2000,
        tokens_out=500,
        llm_calls=1,
    )

    updated = ResearchBudgetPolicy.settle_llm(
        reserved_budget,
        reservation=reservation,
        actual=actual,
    )

    assert updated.usage.cost_usd == Decimal("0.003")
    assert updated.usage.total_tokens == 2500

    assert updated.inflight == ResourceReservation()

    assert updated.available_cost_usd == Decimal("0.047")
    assert updated.available_tokens == 47_500
    assert updated.available_llm_calls == 9

    assert updated.usage.usage_version == 2
    assert not updated.overrun


def test_reconcile_unknown(reserved_budget, reservation):
    """Проверяет сверку ранее неизвестного результата."""
    unknown_budget = ResearchBudgetPolicy.mark_unknown(
        reserved_budget,
        reservation=reservation,
    )

    updated = ResearchBudgetPolicy.reconcile_unknown(
        unknown_budget,
        reservation=reservation,
        actual=ResearchUsage(
            cost_usd=Decimal("0.002"),
            tokens_in=1000,
            tokens_out=500,
            llm_calls=1,
        ),
    )

    assert updated.unknown == ResourceReservation()

    assert updated.usage.cost_usd == Decimal("0.002")
    assert updated.available_cost_usd == Decimal("0.048")


def test_actual_usage_exceeds_reservation(
    reserved_budget,
    reservation,
):
    """Проверяет сохранение фактического превышения резерва."""
    updated = ResearchBudgetPolicy.settle_llm(
        reserved_budget,
        reservation=reservation,
        actual=ResearchUsage(
            cost_usd=Decimal("0.007"),
            tokens_in=4000,
            tokens_out=2000,
            llm_calls=1,
        ),
    )

    assert updated.usage.cost_usd == Decimal("0.007")
    assert updated.usage.total_tokens == 6000
    assert updated.overrun


def test_overrun_blocks_new_reservations(
    reserved_budget,
    reservation,
):
    """Проверяет запрет новых LLM-вызовов после overrun."""
    updated = ResearchBudgetPolicy.settle_llm(
        reserved_budget,
        reservation=reservation,
        actual=ResearchUsage(
            cost_usd=Decimal("0.06"),
            tokens_in=1000,
            tokens_out=500,
            llm_calls=1,
        ),
    )

    with pytest.raises(ResearchBudgetExceededError):
        _ = ResearchBudgetPolicy.reserve_llm(
            updated,
            cost_usd=Decimal(0),
            tokens=1000,
        )


def test_consume_tool_call(budget):
    """Проверяет расходование Analytics Tool budget."""
    updated = ResearchBudgetPolicy.consume_tool_call(
        budget,
    )

    assert updated.usage.tool_calls == 1
    assert updated.available_tool_calls == 19


def test_tool_limit_exhausted(budget):
    """Проверяет ограничение количества Analytics Tools."""
    for _ in range(20):
        budget = ResearchBudgetPolicy.consume_tool_call(
            budget,
        )

    assert budget.available_tool_calls == 0

    with pytest.raises(ResearchBudgetExceededError):
        ResearchBudgetPolicy.consume_tool_call(budget)
