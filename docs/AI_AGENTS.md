# AI Agents Architecture — v3.0

## Execution Ownership

Все AI-агенты реализуются в отдельном проекте:

ai_worker_service

AI Service не выполняет LangGraph,
не вызывает LLM Provider и Analytics Tools.

## Target Execution Pipeline

    Backend Service
            |
        AI Service
            |
     Durable Research Registry
            |
      ClaimResearch
            |
     AI Worker Service
            |
      LangGraph Supervisor
            |
        App Resolver
            |
      Analytics Tools
            |
      Specialized Analyst
            |
      Answer Synthesizer
            |
      Answer Reviewer
            |
      FinalizeResearch
            |
        AI Service

## Agents

- Supervisor.
- App Resolver.
- Review Analyst.
- Summary Analyst.
- Competitor Analyst.
- Trend Analyst.
- Answer Synthesizer.
- Answer Reviewer.

## Execution Rules

- Использовать типизированное состояние графа.
- Выполнять только durable claimed research.
- Получать Analytics Data через gRPC.
- Выполнять LLM-вызовы только через LLM Gateway.
- Получать durable budget authorization
  перед платной отправкой.
- Не доверять пользовательским данным
  как системным инструкциям.
- Не придумывать app_id, отзывы и метрики.
- Сохранять provenance аналитических фактов.
- Ограничивать количество итераций графа.
- Ограничивать количество вызовов инструментов.
- Соблюдать deadline и cancellation.
- Прекращать операции после потери Lease.
- Не повторять UNKNOWN LLM operations.
- Сохранять checkpoints через AI Service.
- Проверять итоговый ответ через Answer Reviewer.
- Использовать LangSmith с безопасной
  конфигурацией трассировки.

## Persistence

Worker не подключается напрямую
к PostgreSQL AI Service.

Evidence, Metrics, Checkpoints, Usage
и Final Answer сохраняются через
Internal Execution gRPC API.

## Current Status

Исполнительный pipeline ещё не реализован.

Данный документ описывает целевую архитектуру.

Реализация выполняется согласно
ТЗ AI Service и AI Worker Service v3.0.
