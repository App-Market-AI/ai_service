import ast
from pathlib import Path

import pytest

POSTGRES_ROOT = Path(
    "src/infrastructure/postgres",
)


def find_postgres_modules() -> list[Path]:
    """Возвращает все Python-модули PostgreSQL."""
    return sorted(
        POSTGRES_ROOT.rglob("*.py"),
    )


@pytest.mark.parametrize(
    "path",
    find_postgres_modules(),
    ids=str,
)
def test_postgres_does_not_use_raw_text(
    path: Path,
) -> None:
    """Запрещает использование SQL text в PostgreSQL-слое."""
    tree = ast.parse(
        path.read_text(
            encoding="utf-8",
        ),
        filename=str(path),
    )

    violations: set[int] = set()

    text_aliases: set[str] = {
        "text",
    }

    # Определяем псевдонимы импортированной функции text.
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):  # noqa: SIM102
            if node.module and node.module.startswith("sqlalchemy"):
                for alias in node.names:
                    if alias.name == "text":
                        text_aliases.add(
                            alias.asname or alias.name,
                        )

    # Проверяем вызовы запрещённой функции.
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        function = node.func

        if isinstance(function, ast.Name):
            if function.id in text_aliases:
                violations.add(node.lineno)

        elif isinstance(function, ast.Attribute) and function.attr == "text":
            violations.add(node.lineno)

    assert not violations, f"Raw SQL is forbidden in {path}: lines {sorted(violations)}"
