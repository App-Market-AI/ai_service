from datetime import UTC, datetime

from ai.v1 import ai_service_pb2
from google.protobuf.timestamp_pb2 import Timestamp

from src.application.schemas import (
    AnswerDTO,
    CancelRunResponseDTO,
    CitationDTO,
    ClaimDTO,
    DateRangeDTO,
    GetRunResponseDTO,
    MetricDTO,
    RunEventDTO,
    StartResearchResponseDTO,
    UsageDTO,
)
from src.domain.research.enums import (
    ResearchStatus,
    ResultKind,
)
from src.domain.research.validation import canonical_money

_RUN_STATUS_MAPPING = {
    ResearchStatus.ACCEPTED: ai_service_pb2.ACCEPTED,
    ResearchStatus.RUNNING: ai_service_pb2.RUNNING,
    ResearchStatus.SUCCEEDED: ai_service_pb2.SUCCEEDED,
    ResearchStatus.FAILED: ai_service_pb2.FAILED,
    ResearchStatus.CANCELLED: ai_service_pb2.CANCELLED,
}


_RESULT_KIND_MAPPING = {
    ResultKind.FULL: ai_service_pb2.FULL,
    ResultKind.PARTIAL: ai_service_pb2.PARTIAL,
    ResultKind.NO_DATA: ai_service_pb2.NO_DATA,
    ResultKind.OUT_OF_SCOPE: ai_service_pb2.OUT_OF_SCOPE,
    ResultKind.CLARIFY: ai_service_pb2.CLARIFY,
}


def format_datetime(value: datetime) -> Timestamp:
    """Преобразует timezone-aware datetime в Protobuf Timestamp."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Datetime must be timezone-aware")

    timestamp = Timestamp()

    timestamp.FromDatetime(
        value.astimezone(UTC),
    )

    return timestamp


class ResearchResponseMapper:
    """Преобразует результаты Use Cases в protobuf."""

    @staticmethod
    def map_start_research(
        response: StartResearchResponseDTO,
    ) -> ai_service_pb2.StartResearchResponse:
        """Формирует результат создания исследования."""
        return ai_service_pb2.StartResearchResponse(
            run_id=str(response.run_id),
            status=_RUN_STATUS_MAPPING[response.status],
        )

    @staticmethod
    def map_cancel_run(
        response: CancelRunResponseDTO,
    ) -> ai_service_pb2.CancelRunResponse:
        """Формирует результат запроса отмены."""
        return ai_service_pb2.CancelRunResponse(
            status=_RUN_STATUS_MAPPING[response.status],
            cancel_requested=response.cancel_requested,
        )

    @staticmethod
    def map_date_range(
        response: DateRangeDTO,
    ) -> ai_service_pb2.DateRange:
        """Преобразует диапазон дат."""
        return ai_service_pb2.DateRange(
            date_from=response.date_from.isoformat(),
            date_to=response.date_to.isoformat(),
        )

    @staticmethod
    def map_usage(
        response: UsageDTO,
    ) -> ai_service_pb2.Usage:
        """Преобразует использование ресурсов без потери точности."""
        return ai_service_pb2.Usage(
            tokens_in=response.tokens_in,
            tokens_out=response.tokens_out,
            cost_usd=canonical_money(response.cost_usd),
            llm_calls=response.llm_calls,
            tool_calls=response.tool_calls,
            unknown_reserved_usd=canonical_money(
                response.unknown_reserved_usd,
            ),
            estimated=response.estimated,
            usage_version=response.usage_version,
            unknown_reserved_tokens=(response.unknown_reserved_tokens),
        )

    @staticmethod
    def map_citation(
        response: CitationDTO,
    ) -> ai_service_pb2.Citation:
        """Преобразует ссылку на источник."""
        return ai_service_pb2.Citation(
            evidence_id=response.evidence_id,
            app_id=response.app_id,
            review_id=response.review_id,
            version=response.version,
            quote=response.quote,
            source_deleted=response.source_deleted,
        )

    @staticmethod
    def map_claim(
        response: ClaimDTO,
    ) -> ai_service_pb2.Claim:
        """Преобразует утверждение аналитического ответа."""
        return ai_service_pb2.Claim(
            claim_id=response.claim_id,
            text=response.text,
            evidence_ids=response.evidence_ids,
            metric_ids=response.metric_ids,
        )

    def map_metric(
        self,
        response: MetricDTO,
    ) -> ai_service_pb2.Metric:
        """Преобразует аналитическую метрику."""
        metric = ai_service_pb2.Metric(
            metric_id=response.metric_id,
            name=response.name,
            value=format(response.value, "f"),
            unit=response.unit,
            data_version=response.data_version,
            app_id=response.app_id,
            country=response.country,
            language=response.language,
            source_rpc=response.source_rpc,
        )

        if response.period is not None:
            metric.period.CopyFrom(
                self.map_date_range(response.period),
            )

        if response.snapshot_id is not None:
            metric.snapshot_id = response.snapshot_id

        if response.observed_at is not None:
            metric.observed_at.CopyFrom(
                format_datetime(response.observed_at),
            )

        return metric

    def map_answer(
        self,
        response: AnswerDTO,
    ) -> ai_service_pb2.Answer:
        """Преобразует структурированный аналитический ответ."""
        answer = ai_service_pb2.Answer(
            text=response.text,
            citations=[self.map_citation(citation) for citation in response.citations],
            metrics=[self.map_metric(metric) for metric in response.metrics],
            claims=[self.map_claim(claim) for claim in response.claims],
            limitations=response.limitations,
            clarification_questions=(response.clarification_questions),
        )

        if response.period is not None:
            answer.period.CopyFrom(
                self.map_date_range(response.period),
            )

        if response.requested_period is not None:
            answer.requested_period.CopyFrom(
                self.map_date_range(
                    response.requested_period,
                ),
            )

        return answer

    def map_get_run(
        self,
        response: GetRunResponseDTO,
    ) -> ai_service_pb2.GetRunResponse:
        """Формирует текущее состояние исследования."""
        run = ai_service_pb2.ResearchRun(
            run_id=str(response.run_id),
            status=_RUN_STATUS_MAPPING[response.status],
            warnings=response.warnings,
            event_seq=response.event_seq,
            cancel_requested=response.cancel_requested,
        )

        run.deadline_at.CopyFrom(
            format_datetime(response.deadline_at),
        )

        if response.result_kind is not None:
            run.result_kind = _RESULT_KIND_MAPPING[response.result_kind]

        if response.error_code is not None:
            run.error_code = response.error_code.value

        if response.answer is not None:
            run.answer.CopyFrom(
                self.map_answer(response.answer),
            )

        if response.usage is not None:
            run.usage.CopyFrom(
                self.map_usage(response.usage),
            )

        if response.expires_at is not None:
            run.expires_at.CopyFrom(
                format_datetime(response.expires_at),
            )

        return ai_service_pb2.GetRunResponse(
            run=run,
        )

    @staticmethod
    def map_run_event(
        response: RunEventDTO,
    ) -> ai_service_pb2.RunEvent:
        """Преобразует событие исследования."""
        event = ai_service_pb2.RunEvent(
            run_id=str(response.run_id),
            seq=response.seq,
            type=response.event_type,
            payload_json=response.payload_json,
        )

        event.created_at.CopyFrom(
            format_datetime(response.created_at),
        )

        return event
