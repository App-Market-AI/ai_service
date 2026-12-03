from pydantic import BaseModel, Field


class GrpcSettings(BaseModel):
    """Настройки gRPC Server."""

    GRPC_HOST: str = Field(
        default="0.0.0.0",
        min_length=1,
    )

    GRPC_PORT: int = Field(
        default=40003,
        ge=40000,
        le=49999,
    )

    GRPC_MAX_CONCURRENT_RPCS: int = Field(
        default=100,
        gt=0,
    )

    GRPC_MAX_SEND_MESSAGE_LENGTH: int = Field(
        default=16 * 1024 * 1024,
        gt=0,
    )

    GRPC_MAX_RECEIVE_MESSAGE_LENGTH: int = Field(
        default=16 * 1024 * 1024,
        gt=0,
    )

    GRPC_SHUTDOWN_GRACE: float = Field(
        default=10.0,
        ge=0,
        allow_inf_nan=False,
    )

    GRPC_REFLECTION_ENABLED: bool = False

    GRPC_REQUEST_TIMEOUT_SECONDS: float = Field(
        default=5.0,
        gt=0,
        allow_inf_nan=False,
    )

    GRPC_HEALTH_CHECK_INTERVAL_SECONDS: float = Field(
        default=5.0,
        gt=0,
        allow_inf_nan=False,
    )

    GRPC_HEALTH_CHECK_TIMEOUT_SECONDS: float = Field(
        default=2.0,
        gt=0,
        allow_inf_nan=False,
    )

    GRPC_LOGGING_INTERCEPTOR_ENABLED: bool = True

    GRPC_LOG_HEALTH_REQUESTS: bool = False

    GRPC_HEALTH_CHECK_FAILURE_THRESHOLD: int = Field(
        default=1,
        ge=1,
        le=10,
    )

    GRPC_HEALTH_CHECK_SUCCESS_THRESHOLD: int = Field(
        default=1,
        ge=1,
        le=10,
    )

    @property
    def grpc_address(self) -> str:
        """Возвращает адрес прослушивания gRPC Server."""
        return f"{self.GRPC_HOST}:{self.GRPC_PORT}"


class StreamingSettings(BaseModel):
    """Настройки будущего WatchRun Streaming."""

    GRPC_WATCH_ENABLED: bool = False

    GRPC_MAX_WATCH_STREAMS: int = Field(
        default=2000,
        ge=1,
    )

    GRPC_MAX_WATCH_STREAMS_PER_TENANT: int = Field(
        default=50,
        ge=1,
    )

    GRPC_RESERVED_UNARY_RPCS: int = Field(
        default=100,
        ge=1,
    )

    WATCH_EVENT_BUFFER_SIZE: int = Field(
        default=100,
        ge=1,
    )

    WATCH_EVENT_PAGE_SIZE: int = Field(
        default=100,
        ge=1,
        le=1000,
    )

    WATCH_POLL_INTERVAL_SECONDS: float = Field(
        default=2.0,
        gt=0,
        allow_inf_nan=False,
    )

    WATCH_SEND_TIMEOUT_SECONDS: float = Field(
        default=10.0,
        gt=0,
        allow_inf_nan=False,
    )

    WATCH_MAX_DURATION_SECONDS: int = Field(
        default=300,
        ge=1,
    )
