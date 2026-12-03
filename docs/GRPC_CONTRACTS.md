# GRPC ARCHITECTURE

Входящие запросы обрабатываются асинхронным gRPC Server.

Текущие настройки по умолчанию:

- Host: 0.0.0.0.
- Port: 40003.
- Maximum concurrent RPCs: 100.
- Maximum send message size: 16 MiB.
- Maximum receive message size: 16 MiB.
- Graceful shutdown: 10 секунд.
- Reflection: disabled.

Все параметры должны получаться из AppSettings.

Не дублируй настройки в исходном коде.

Текущий сервер содержит регистрацию AIService, Health Check и опционального Reflection.

Корректность реализации сервера, interceptor и graceful shutdown необходимо подтверждать тестами.

Текущий protobuf-контракт:

```text
ai.v1.AIService
    └── StartResearch
```

StartResearchRequest содержит:

- request_id.
- query.
- tenant_id.
- user_id.
- limits.

StartResearchResponse содержит:

- run_id.
- status.

RunStatus:

- RUN_STATUS_UNSPECIFIED.
- ACCEPTED.
- RUNNING.
- SUCCEEDED.
- FAILED.
- CANCELLED.

StartResearch пока не реализован.

Сообщение Limits пока не содержит полей.

Не придумывай дополнительные поля, методы или статусы без изменения соответствующего контракта в рамках согласованной задачи.

# ANALYTICS SERVICE INTEGRATION

Контракт Analytics Service расположен в:

contracts/shared/proto/analytics/v1/reviews.proto

Доступные RPC сервиса ReviewAnalyticsService:

```text
ReviewAnalyticsService
├── SemanticSearch
├── GetPublishedReview
└── GetAppReviewSummary
```

SemanticSearch используется для семантического поиска отзывов с фильтрами по приложению, стране, языку и рейтингу.

GetPublishedReview используется для получения состояния опубликованного отзыва по review_id.

GetAppReviewSummary используется для получения агрегированной статистики по точному app_id.

Не предполагай, что GetPublishedReview возвращает полный текст отзыва: проверяй поля PublishedReviewResponse.

Клиент Analytics Service и интеграция с LangGraph должны разрабатываться на основании существующих protobuf-контрактов.

# PROTOBUF AND CONTRACTS

Общие межсервисные контракты находятся в Git Submodule:

contracts/shared/

Сгенерированный Python-код находится в:

src/generated/

Правила:

1. Не редактируй сгенерированные protobuf-файлы вручную.
2. Не создавай дублирующие protobuf-контракты.
3. Не изменяй Git Submodule без соответствующей задачи.
4. Не нарушай обратную совместимость существующих контрактов.
5. Проверяй оригинальные .proto-файлы перед использованием RPC.
6. После согласованного изменения контрактов используй существующий Makefile для генерации.
7. Учитывай, что наличие сгенерированных контрактов других сервисов не означает разрешение на прямое взаимодействие с ними.

Для импортов сгенерированных модулей необходимо учитывать src/generated в Python Path.
