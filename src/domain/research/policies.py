from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from src.domain.research.enums import (
    ResearchErrorCode,
    ResearchStatus,
)
from src.domain.research.lease import FencingToken
from src.domain.research.models import (
    ResearchBudget,
    ResearchLease,
    ResearchRequest,
    ResearchResult,
    ResearchRun,
    ResearchUsage,
    ResourceReservation,
    validate_aware_datetime,
)
from src.domain.research.state_machine import (
    ResearchStateMachine,
    ResearchTransition,
)


class ResearchPolicyError(RuntimeError):
    """Нарушение доменной политики исследования."""


class LeaseLostError(ResearchPolicyError):
    """Worker больше не владеет исследованием."""


class ResearchDeadlineExceededError(ResearchPolicyError):
    """Истёк deadline исследования."""


class ResearchCancellationRequestedError(ResearchPolicyError):
    """Запрошена отмена исследования."""


class ResearchBudgetExceededError(ResearchPolicyError):
    """Исчерпан ресурсный бюджет исследования."""


class ResearchLifecyclePolicy:
    """Управляет допустимыми изменениями состояния Run."""

    @staticmethod
    def create(
        *,
        run_id: UUID,
        request: ResearchRequest,
        now: datetime,
        graph_version: str,
        state_schema_version: int,
        model_policy_version: str,
    ) -> ResearchRun:
        """Формирует начальный snapshot исследования."""
        validate_aware_datetime(now, "now")

        return ResearchRun(
            run_id=run_id,
            request=request,
            budget=ResearchBudget(
                limits=request.effective_limits,
            ),
            status=ResearchStatus.ACCEPTED,
            created_at=now,
            available_at=now,
            deadline_at=now
            + timedelta(
                seconds=request.effective_limits.deadline_seconds,
            ),
            graph_version=graph_version,
            state_schema_version=state_schema_version,
            model_policy_version=model_policy_version,
        )

    @staticmethod
    def _validate_now(
        run: ResearchRun,
        now: datetime,
    ) -> None:
        """Проверяет время выполнения операции."""
        validate_aware_datetime(now, "now")

        if now < run.created_at:
            raise ResearchPolicyError("Invalid operation time")

    @staticmethod
    def _validate_transition(
        run: ResearchRun,
        target_status: ResearchStatus,
        reason: ResearchTransition,
    ) -> None:
        """Проверяет переход через существующую State Machine."""
        ResearchStateMachine.validate_transition(
            run.status,
            target_status,
            reason,
        )

    @classmethod
    def claim(
        cls,
        run: ResearchRun,
        *,
        worker_id: str,
        now: datetime,
        lease_seconds: int,
        max_attempts: int,
    ) -> ResearchRun:
        """Передаёт принятое исследование Worker."""
        cls._validate_now(run, now)

        if type(lease_seconds) is not int or lease_seconds <= 0:
            raise ValueError("Invalid lease_seconds")

        if type(max_attempts) is not int or max_attempts <= 0:
            raise ValueError("Invalid max_attempts")

        if run.status != ResearchStatus.ACCEPTED:
            raise ResearchPolicyError("Only accepted run can be claimed")

        if run.is_deadline_exceeded(now):
            raise ResearchDeadlineExceededError()

        if run.cancel_requested:
            raise ResearchCancellationRequestedError()

        if run.available_at > now:
            raise ResearchPolicyError("Research is not available yet")

        if run.attempt >= max_attempts:
            raise ResearchPolicyError("Research attempts exhausted")

        next_fence = (
            FencingToken(
                run.fence,
            )
            .next()
            .value
        )

        lease = ResearchLease(
            worker_id=worker_id,
            fence=next_fence,
            expires_at=min(
                now + timedelta(seconds=lease_seconds),
                run.deadline_at,
            ),
        )

        cls._validate_transition(
            run,
            ResearchStatus.RUNNING,
            ResearchTransition.CLAIM,
        )

        return replace(
            run,
            status=ResearchStatus.RUNNING,
            attempt=run.attempt + 1,
            fence=next_fence,
            lease=lease,
            started_at=run.started_at or now,
            event_seq=run.event_seq + 1,
        )

    @classmethod
    def ensure_lease(
        cls,
        run: ResearchRun,
        *,
        worker_id: str,
        fence: int,
        now: datetime,
    ) -> None:
        """Проверяет право Worker на изменение исследования."""
        cls._validate_now(run, now)

        if run.status != ResearchStatus.RUNNING:
            raise LeaseLostError("Research is not running")

        lease = run.lease

        if lease is None:
            raise LeaseLostError("Research lease is missing")

        if lease.worker_id != worker_id:
            raise LeaseLostError("Worker ownership mismatch")

        if lease.fence != fence or run.fence != fence:
            raise LeaseLostError("Stale fence")

        if not lease.is_active(now):
            raise LeaseLostError("Research lease expired")

        if run.is_deadline_exceeded(now):
            raise ResearchDeadlineExceededError()

    @classmethod
    def ensure_can_execute(
        cls,
        run: ResearchRun,
        *,
        worker_id: str,
        fence: int,
        now: datetime,
    ) -> None:
        """Проверяет возможность запуска новой операции."""
        cls.ensure_lease(
            run,
            worker_id=worker_id,
            fence=fence,
            now=now,
        )

        if run.cancel_requested:
            raise ResearchCancellationRequestedError()

    @classmethod
    def heartbeat(
        cls,
        run: ResearchRun,
        *,
        worker_id: str,
        fence: int,
        now: datetime,
        lease_seconds: int,
    ) -> ResearchRun:
        """Продлевает только действующий lease."""
        if type(lease_seconds) is not int or lease_seconds <= 0:
            raise ValueError("Invalid lease_seconds")

        cls.ensure_lease(
            run,
            worker_id=worker_id,
            fence=fence,
            now=now,
        )

        lease = run.lease

        if lease is None:
            raise LeaseLostError("Research lease is missing")

        expires_at = min(
            run.deadline_at,
            max(
                lease.expires_at,
                now + timedelta(seconds=lease_seconds),
            ),
        )

        return replace(
            run,
            lease=replace(
                lease,
                expires_at=expires_at,
            ),
        )

    @classmethod
    def _finish(
        cls,
        run: ResearchRun,
        *,
        result: ResearchResult,
        now: datetime,
    ) -> ResearchRun:
        """Проверяет и формирует терминальный snapshot."""
        if result.status == ResearchStatus.SUCCEEDED:
            reason = ResearchTransition.COMPLETE

        elif result.status == ResearchStatus.CANCELLED:
            reason = ResearchTransition.CANCEL

        elif result.error_code == ResearchErrorCode.DEADLINE_EXCEEDED:
            reason = ResearchTransition.EXPIRE

        else:
            reason = ResearchTransition.FAIL

        cls._validate_transition(
            run,
            result.status,
            reason,
        )

        ResearchStateMachine.validate_result(
            result.status,
            result.result_kind,
            result.error_code,
        )

        return replace(
            run,
            status=result.status,
            result=result,
            lease=None,
            finished_at=now,
            event_seq=run.event_seq + 1,
        )

    @classmethod
    def request_cancel(
        cls,
        run: ResearchRun,
        *,
        now: datetime,
    ) -> ResearchRun:
        """Запрашивает отмену исследования."""
        cls._validate_now(run, now)

        if run.status.is_terminal:
            return run

        if run.status == ResearchStatus.ACCEPTED:
            if run.is_deadline_exceeded(now):
                return cls._finish(
                    run,
                    result=ResearchResult(
                        status=ResearchStatus.FAILED,
                        error_code=(ResearchErrorCode.DEADLINE_EXCEEDED),
                    ),
                    now=now,
                )

            return cls._finish(
                replace(
                    run,
                    cancel_requested_at=now,
                ),
                result=ResearchResult(
                    status=ResearchStatus.CANCELLED,
                ),
                now=now,
            )

        if run.cancel_requested:
            return run

        # Running Run сохраняет lease и активный слот.
        # Worker или Sweeper завершит исследование позднее.
        return replace(
            run,
            cancel_requested_at=now,
            event_seq=run.event_seq + 1,
        )

    @classmethod
    def finalize(
        cls,
        run: ResearchRun,
        *,
        worker_id: str,
        fence: int,
        result: ResearchResult,
        now: datetime,
    ) -> ResearchRun:
        """Завершает исследование действующим Worker."""
        cls._validate_now(run, now)

        if run.status.is_terminal:
            return run

        # После истечения lease или deadline Worker
        # не может выполнять terminal write.
        cls.ensure_lease(
            run,
            worker_id=worker_id,
            fence=fence,
            now=now,
        )

        if run.cancel_requested:
            result = ResearchResult(
                status=ResearchStatus.CANCELLED,
            )

        elif result.status == ResearchStatus.CANCELLED:
            raise ResearchPolicyError("Cancellation was not requested")

        elif result.error_code == ResearchErrorCode.DEADLINE_EXCEEDED:
            raise ResearchPolicyError("Expired run must be finalized by sweeper")

        return cls._finish(
            run,
            result=result,
            now=now,
        )

    @classmethod
    def recover(
        cls,
        run: ResearchRun,
        *,
        now: datetime,
        max_attempts: int,
        backoff_seconds: int,
    ) -> ResearchRun:
        """Выполняет recovery по правилам Sweeper."""
        cls._validate_now(run, now)

        if type(max_attempts) is not int or max_attempts <= 0:
            raise ValueError("Invalid max_attempts")

        if type(backoff_seconds) is not int or backoff_seconds < 0:
            raise ValueError("Invalid backoff_seconds")

        if run.status.is_terminal:
            return run

        # Deadline всегда имеет наивысший приоритет.
        if run.is_deadline_exceeded(now):
            return cls._finish(
                run,
                result=ResearchResult(
                    status=ResearchStatus.FAILED,
                    error_code=ResearchErrorCode.DEADLINE_EXCEEDED,
                ),
                now=now,
            )

        if run.status != ResearchStatus.RUNNING:
            return run

        lease = run.lease

        if lease is None:
            raise ResearchPolicyError("Missing research lease")

        if lease.is_active(now):
            return run

        if run.cancel_requested:
            return cls._finish(
                run,
                result=ResearchResult(
                    status=ResearchStatus.CANCELLED,
                ),
                now=now,
            )

        if run.attempt >= max_attempts:
            return cls._finish(
                run,
                result=ResearchResult(
                    status=ResearchStatus.FAILED,
                    error_code=ResearchErrorCode.WORKER_LOST,
                ),
                now=now,
            )

        available_at = min(
            now + timedelta(seconds=backoff_seconds),
            run.deadline_at,
        )

        cls._validate_transition(
            run,
            ResearchStatus.ACCEPTED,
            ResearchTransition.RECOVER,
        )

        return replace(
            run,
            status=ResearchStatus.ACCEPTED,
            available_at=available_at,
            lease=None,
            event_seq=run.event_seq + 1,
        )


class ResearchBudgetPolicy:
    """Управляет резервированием и использованием ресурсов."""

    @staticmethod
    def _add_reservation(
        first: ResourceReservation,
        second: ResourceReservation,
    ) -> ResourceReservation:
        """Объединяет два резерва."""
        return ResourceReservation(
            cost_usd=first.cost_usd + second.cost_usd,
            tokens=first.tokens + second.tokens,
            llm_calls=first.llm_calls + second.llm_calls,
        )

    @staticmethod
    def _subtract_reservation(
        current: ResourceReservation,
        reservation: ResourceReservation,
    ) -> ResourceReservation:
        """Уменьшает резерв без отрицательных значений."""
        if (
            reservation.cost_usd > current.cost_usd
            or reservation.tokens > current.tokens
            or reservation.llm_calls > current.llm_calls
        ):
            raise ResearchPolicyError("Reservation exceeds held resources")

        return ResourceReservation(
            cost_usd=current.cost_usd - reservation.cost_usd,
            tokens=current.tokens - reservation.tokens,
            llm_calls=current.llm_calls - reservation.llm_calls,
        )

    @classmethod
    def reserve_llm(
        cls,
        budget: ResearchBudget,
        *,
        cost_usd: Decimal,
        tokens: int,
    ) -> ResearchBudget:
        """Резервирует ресурсы перед потенциальным LLM-вызовом."""
        reservation = ResourceReservation(
            cost_usd=cost_usd,
            tokens=tokens,
            llm_calls=1,
        )

        if reservation.tokens <= 0:
            raise ValueError("Token reservation must be positive")

        if budget.overrun:
            raise ResearchBudgetExceededError("Budget overrun detected")

        if reservation.cost_usd > budget.available_cost_usd:
            raise ResearchBudgetExceededError("Cost budget exhausted")

        if reservation.tokens > budget.available_tokens:
            raise ResearchBudgetExceededError("Token budget exhausted")

        if reservation.llm_calls > budget.available_llm_calls:
            raise ResearchBudgetExceededError("LLM call budget exhausted")

        return replace(
            budget,
            inflight=cls._add_reservation(
                budget.inflight,
                reservation,
            ),
        )

    @classmethod
    def release_unsent(
        cls,
        budget: ResearchBudget,
        *,
        reservation: ResourceReservation,
    ) -> ResearchBudget:
        """Освобождает резерв гарантированно неотправленной операции."""
        return replace(
            budget,
            inflight=cls._subtract_reservation(
                budget.inflight,
                reservation,
            ),
        )

    @classmethod
    def mark_unknown(
        cls,
        budget: ResearchBudget,
        *,
        reservation: ResourceReservation,
    ) -> ResearchBudget:
        """Переносит резерв операции с неизвестным исходом."""
        inflight = cls._subtract_reservation(
            budget.inflight,
            reservation,
        )

        unknown = cls._add_reservation(
            budget.unknown,
            reservation,
        )

        return replace(
            budget,
            inflight=inflight,
            unknown=unknown,
        )

    @classmethod
    def _settle(
        cls,
        budget: ResearchBudget,
        *,
        reservation: ResourceReservation,
        actual: ResearchUsage,
        from_unknown: bool,
    ) -> ResearchBudget:
        """Фиксирует подтверждённое использование ресурсов."""
        if reservation.llm_calls != 1:
            raise ResearchPolicyError("Expected a single LLM operation reservation")

        if actual.llm_calls != 1:
            raise ResearchPolicyError("Expected usage of a single LLM operation")

        if actual.tool_calls != 0:
            raise ResearchPolicyError("LLM settlement cannot contain tool usage")

        inflight = budget.inflight
        unknown = budget.unknown

        if from_unknown:
            unknown = cls._subtract_reservation(
                unknown,
                reservation,
            )

        else:
            inflight = cls._subtract_reservation(
                inflight,
                reservation,
            )

        usage = ResearchUsage(
            cost_usd=budget.usage.cost_usd + actual.cost_usd,
            tokens_in=budget.usage.tokens_in + actual.tokens_in,
            tokens_out=budget.usage.tokens_out + actual.tokens_out,
            llm_calls=budget.usage.llm_calls + actual.llm_calls,
            tool_calls=budget.usage.tool_calls,
            estimated=(budget.usage.estimated or actual.estimated),
            usage_version=budget.usage.usage_version + 1,
        )

        committed_cost = usage.cost_usd + inflight.cost_usd + unknown.cost_usd

        committed_tokens = usage.total_tokens + inflight.tokens + unknown.tokens

        committed_calls = usage.llm_calls + inflight.llm_calls + unknown.llm_calls

        overrun = (
            budget.overrun
            or actual.cost_usd > reservation.cost_usd
            or actual.total_tokens > reservation.tokens
            or committed_cost > budget.limits.max_cost_usd
            or committed_tokens > budget.limits.max_total_tokens
            or committed_calls > budget.limits.max_llm_calls
        )

        return ResearchBudget(
            limits=budget.limits,
            usage=usage,
            inflight=inflight,
            unknown=unknown,
            overrun=overrun,
        )

    @classmethod
    def settle_llm(
        cls,
        budget: ResearchBudget,
        *,
        reservation: ResourceReservation,
        actual: ResearchUsage,
    ) -> ResearchBudget:
        """Подтверждает использование ресурсов активной операции."""
        return cls._settle(
            budget,
            reservation=reservation,
            actual=actual,
            from_unknown=False,
        )

    @classmethod
    def reconcile_unknown(
        cls,
        budget: ResearchBudget,
        *,
        reservation: ResourceReservation,
        actual: ResearchUsage,
    ) -> ResearchBudget:
        """Сверяет ранее неизвестный исход LLM-операции."""
        return cls._settle(
            budget,
            reservation=reservation,
            actual=actual,
            from_unknown=True,
        )

    @staticmethod
    def consume_tool_call(
        budget: ResearchBudget,
    ) -> ResearchBudget:
        """Фиксирует использование единицы Analytics Tool budget."""
        if budget.available_tool_calls <= 0:
            raise ResearchBudgetExceededError("Tool call budget exhausted")

        usage = replace(
            budget.usage,
            tool_calls=budget.usage.tool_calls + 1,
            usage_version=budget.usage.usage_version + 1,
        )

        return replace(
            budget,
            usage=usage,
        )
