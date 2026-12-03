class ResearchError(Exception):
    """Базовое исключение домена исследований."""


class InvalidResearchTransitionError(ResearchError):
    """Недопустимый переход между состояниями исследования."""


class InvalidResearchStateError(ResearchError):
    """Нарушение инвариантов состояния исследования."""
