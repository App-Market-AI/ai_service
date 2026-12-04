from src.core.config import AppSettings
from src.domain.research.limits import LimitsPolicy


def create_limits_policy(
    config: AppSettings,
) -> LimitsPolicy:
    """Создаёт доменную политику из конфигурации приложения."""
    return LimitsPolicy(
        default_max_cost_usd=(config.DEFAULT_RUN_MAX_COST_USD),
        hard_max_cost_usd=(config.MAX_RUN_COST_USD),
        default_max_tool_calls=(config.DEFAULT_RUN_MAX_TOOL_CALLS),
        hard_max_tool_calls=(config.MAX_RUN_TOOL_CALLS),
        default_deadline_seconds=(config.DEFAULT_RUN_DEADLINE_SECONDS),
        hard_max_deadline_seconds=(config.MAX_RUN_DEADLINE_SECONDS),
        default_max_total_tokens=(config.DEFAULT_RUN_MAX_TOTAL_TOKENS),
        hard_max_total_tokens=(config.MAX_RUN_TOTAL_TOKENS),
        default_max_llm_calls=(config.DEFAULT_RUN_MAX_LLM_CALLS),
        hard_max_llm_calls=(config.MAX_RUN_LLM_CALLS),
        require_explicit_budget=(config.REQUIRE_EXPLICIT_RUN_BUDGET),
    )
