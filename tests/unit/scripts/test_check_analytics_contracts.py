import hashlib

import pytest

from scripts.check_analytics_contracts import (
    ANALYTICS_PROTO_PATH,
    REQUIRED_PROTO_FILES,
    calculate_sha256,
    collect_contract_hashes,
    compare_contracts,
)


def create_contract_directory(root):
    """Создаёт тестовый набор Analytics-контрактов."""
    directory = root / ANALYTICS_PROTO_PATH

    directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    for name in REQUIRED_PROTO_FILES:
        path = directory / name

        path.write_text(
            f'syntax = "proto3";\npackage analytics.v1;\n// {name}\n',
            encoding="utf-8",
        )

    return directory


def test_calculate_sha256(tmp_path):
    """Проверяет вычисление контрольной суммы."""
    path = tmp_path / "test.proto"

    content = b"package analytics.v1;"

    path.write_bytes(content)

    expected = hashlib.sha256(content).hexdigest()

    assert calculate_sha256(path) == expected


def test_collect_contract_hashes(tmp_path):
    """Собирает контрольные суммы обязательных контрактов."""
    create_contract_directory(tmp_path)

    hashes = collect_contract_hashes(tmp_path)

    assert set(hashes) == REQUIRED_PROTO_FILES

    assert all(len(digest) == 64 for digest in hashes.values())


def test_collect_contract_hashes_rejects_missing_directory(
    tmp_path,
):
    """Отклоняет отсутствующую директорию контрактов."""
    with pytest.raises(
        FileNotFoundError,
        match="Analytics proto directory not found",
    ):
        collect_contract_hashes(tmp_path)


def test_collect_contract_hashes_rejects_missing_contract(
    tmp_path,
):
    """Отклоняет отсутствие обязательного protobuf-файла."""
    directory = create_contract_directory(tmp_path)

    (directory / "reviews.proto").unlink()

    with pytest.raises(
        ValueError,
        match="reviews.proto",
    ):
        collect_contract_hashes(tmp_path)


def test_compare_identical_contracts(tmp_path):
    """Принимает полностью идентичные контракты."""
    reference_root = tmp_path / "analytics_service"

    candidate_root = tmp_path / "ai_worker"

    create_contract_directory(reference_root)

    create_contract_directory(candidate_root)

    violations = compare_contracts(
        reference=collect_contract_hashes(reference_root),
        candidate=collect_contract_hashes(candidate_root),
        service_name="ai_worker",
    )

    assert violations == ()


def test_compare_modified_contract(tmp_path):
    """Обнаруживает изменение существующего контракта."""
    reference_root = tmp_path / "analytics_service"

    candidate_root = tmp_path / "ai_worker"

    create_contract_directory(reference_root)

    directory = create_contract_directory(candidate_root)

    (directory / "reviews.proto").write_text(
        'syntax = "proto3";\npackage analytics.v1;\n// Modified contract\n',
        encoding="utf-8",
    )

    violations = compare_contracts(
        reference=collect_contract_hashes(reference_root),
        candidate=collect_contract_hashes(candidate_root),
        service_name="ai_worker",
    )

    assert violations == ("ai_worker: contract content mismatch: reviews.proto",)


def test_compare_missing_contract():
    """Обнаруживает отсутствие контракта у потребителя."""
    violations = compare_contracts(
        reference={
            "reviews.proto": "hash",
        },
        candidate={},
        service_name="ai_worker",
    )

    assert violations == ("ai_worker: missing contract reviews.proto",)


def test_compare_unexpected_contract():
    """Обнаруживает дополнительные контракты у потребителя."""
    violations = compare_contracts(
        reference={},
        candidate={
            "extra.proto": "hash",
        },
        service_name="ai_worker",
    )

    assert violations == ("ai_worker: unexpected contract extra.proto",)
