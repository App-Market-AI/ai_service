# AI Service V2 — Python Runtime

## Document Information

- Task: B-01
- Specification: 1.1
- Status: Proposed

## Python

Supported runtime:

    Python 3.14.x

Python minor-version changes require
compatibility validation.

## Dependency Management

Poetry is used for dependency management.

pyproject.toml defines dependency constraints.

poetry.lock defines resolved dependency versions.

Both files are version-controlled.

## Dependency Groups

Main group:

    Production dependencies.

Dev group:

    Testing, formatting, linting,
    static analysis, security audit
    and protobuf generation.

Dev group is optional.

## Installation

Development:

    poetry sync --no-root --with dev

Production:

    poetry sync --no-root --only main

Production runtime does not require
pytest, ruff or grpcio-tools.

## Formatting

Ruff is the preferred formatter
and Python linter.

Black can be removed after confirming
that it is not required by existing workflows.

## PostgreSQL Driver

asyncpg is used as the asynchronous
PostgreSQL driver.

SQLAlchemy Async manages application persistence.

Driver replacement requires a separate
technical justification.

## Generated Contracts

Generated protobuf bindings are not
the source of truth.

Source contracts are version-controlled
through contracts/shared.

Generated bindings are created during
development and build workflows.

## Dependency Updates

Dependencies must not be updated
without a defined reason.

Updates require:

- Lock file validation.
- Runtime smoke tests.
- Related unit tests.
- Related integration tests.
- Security audit when applicable.

## Security Audit

Dependency vulnerabilities must be reviewed.

A failed audit cannot be ignored
without documenting the reason and mitigation.

## Acceptance

B-01 requires:

- Python 3.14 validation.
- Consistent Poetry lock.
- Clean production dependency installation.
- Clean development dependency installation.
- Runtime import validation.
- Development tools validation.
- Reproducible commands.
- Updated README.
