from ai.v1 import ai_service_pb2

from src.application.schemas.research_request import (
    DEFAULT_QUERY_MAX_LENGTH,
    CancelRunDTO,
    GetRunDTO,
    StartResearchDTO,
    WatchRunDTO,
)
from src.domain.research.limits import ResearchLimits
from src.domain.research.validation import (
    ResearchValidationError,
    normalize_query,
    parse_money,
)
from src.presentation.grpc.interceptors.context import (
    RequestContext,
)


class ResearchRequestMapper:
    """Преобразует protobuf-запросы в Application DTO."""

    def __init__(
        self,
        *,
        max_query_length: int = DEFAULT_QUERY_MAX_LENGTH,
    ) -> None:
        if not 1 <= max_query_length <= DEFAULT_QUERY_MAX_LENGTH:
            raise ValueError("Invalid maximum query length")

        self._max_query_length = max_query_length

    @staticmethod
    def _validate_context_method(
        context: RequestContext,
        method_name: str,
    ) -> None:
        """Проверяет соответствие контекста вызываемому RPC."""
        expected_method = f"/ai.v1.AIService/{method_name}"

        if context.rpc_method != expected_method:
            raise RuntimeError("Request context RPC mismatch")

    @staticmethod
    def map_limits(
        limits: ai_service_pb2.Limits,
    ) -> ResearchLimits:
        """Преобразует protobuf Limits с сохранением presence."""
        max_cost_usd = (
            parse_money(
                limits.max_cost_usd,
                field_name="max_cost_usd",
            )
            if limits.HasField("max_cost_usd")
            else None
        )

        max_tool_calls = (
            limits.max_tool_calls if limits.HasField("max_tool_calls") else None
        )

        deadline_seconds = (
            limits.deadline_seconds if limits.HasField("deadline_seconds") else None
        )

        max_total_tokens = (
            limits.max_total_tokens if limits.HasField("max_total_tokens") else None
        )

        return ResearchLimits(
            max_cost_usd=max_cost_usd,
            max_tool_calls=max_tool_calls,
            deadline_seconds=deadline_seconds,
            max_total_tokens=max_total_tokens,
        )

    def map_start_research(
        self,
        request: ai_service_pb2.StartResearchRequest,
        context: RequestContext,
    ) -> StartResearchDTO:
        """Формирует валидированный запрос создания Run."""
        self._validate_context_method(
            context,
            "StartResearch",
        )

        if context.request_id is None:
            raise RuntimeError("Request context has no request_id")

        query = normalize_query(
            request.query,
            max_length=self._max_query_length,
        )

        limits = (
            self.map_limits(request.limits)
            if request.HasField("limits")
            else ResearchLimits()
        )

        return StartResearchDTO(
            request_id=context.request_id,
            identity=context.identity,
            query=query,
            limits=limits,
        )

    def map_get_run(
        self,
        request: ai_service_pb2.GetRunRequest,
        context: RequestContext,
    ) -> GetRunDTO:
        """Формирует запрос получения Run."""
        self._validate_context_method(
            context,
            "GetRun",
        )

        if context.run_id is None:
            raise RuntimeError("Request context has no run_id")

        return GetRunDTO(
            run_id=context.run_id,
            identity=context.identity,
        )

    def map_cancel_run(
        self,
        request: ai_service_pb2.CancelRunRequest,
        context: RequestContext,
    ) -> CancelRunDTO:
        """Формирует запрос отмены Run."""
        self._validate_context_method(
            context,
            "CancelRun",
        )

        if context.run_id is None:
            raise RuntimeError("Request context has no run_id")

        return CancelRunDTO(
            run_id=context.run_id,
            identity=context.identity,
        )

    def map_watch_run(
        self,
        request: ai_service_pb2.WatchRunRequest,
        context: RequestContext,
    ) -> WatchRunDTO:
        """Формирует запрос получения событий Run."""
        self._validate_context_method(
            context,
            "WatchRun",
        )

        if context.run_id is None:
            raise RuntimeError("Request context has no run_id")

        if request.after_seq < 0:
            raise ResearchValidationError(
                "after_seq",
                "must not be negative",
            )

        return WatchRunDTO(
            run_id=context.run_id,
            identity=context.identity,
            after_seq=request.after_seq,
        )
