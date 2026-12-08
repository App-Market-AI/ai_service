import argparse
import hashlib
from pathlib import Path

ANALYTICS_PROTO_PATH = Path(
    "contracts/shared/proto/analytics/v1",
)


REQUIRED_PROTO_FILES = frozenset(
    {
        "apps.proto",
        "context.proto",
        "reviews.proto",
        "system.proto",
    },
)


def calculate_sha256(path: Path) -> str:
    """Вычисляет SHA-256 содержимого protobuf-файла."""
    return hashlib.sha256(
        path.read_bytes(),
    ).hexdigest()


def collect_contract_hashes(
    service_root: Path,
) -> dict[str, str]:
    """Собирает контрольные суммы Analytics protobuf-контрактов."""
    proto_directory = service_root / ANALYTICS_PROTO_PATH

    if not proto_directory.is_dir():
        raise FileNotFoundError(
            f"Analytics proto directory not found: {proto_directory}",
        )

    files = {
        path.relative_to(proto_directory).as_posix(): path
        for path in proto_directory.rglob("*.proto")
        if path.is_file()
    }

    missing_files = REQUIRED_PROTO_FILES - files.keys()

    if missing_files:
        raise ValueError(
            "Required Analytics contracts are missing: "
            + ", ".join(sorted(missing_files)),
        )

    return {name: calculate_sha256(path) for name, path in sorted(files.items())}


def compare_contracts(
    *,
    reference: dict[str, str],
    candidate: dict[str, str],
    service_name: str,
) -> tuple[str, ...]:
    """Возвращает различия между наборами protobuf-контрактов."""
    violations: list[str] = []

    for name in sorted(reference.keys() - candidate.keys()):
        violations.append(
            f"{service_name}: missing contract {name}",
        )

    for name in sorted(candidate.keys() - reference.keys()):
        violations.append(
            f"{service_name}: unexpected contract {name}",
        )

    for name in sorted(reference.keys() & candidate.keys()):
        if reference[name] != candidate[name]:
            violations.append(
                f"{service_name}: contract content mismatch: {name}",
            )

    return tuple(violations)


def main() -> int:
    """Проверяет идентичность Analytics-контрактов трёх сервисов."""
    parser = argparse.ArgumentParser(
        description="Check Analytics protobuf contract consistency",
    )

    parser.add_argument(
        "--ai-service-root",
        required=True,
        type=Path,
    )

    parser.add_argument(
        "--ai-worker-root",
        required=True,
        type=Path,
    )

    parser.add_argument(
        "--analytics-service-root",
        required=True,
        type=Path,
    )

    args = parser.parse_args()

    services = {
        "ai_service": args.ai_service_root.resolve(),
        "ai_worker": args.ai_worker_root.resolve(),
        "analytics_service": args.analytics_service_root.resolve(),
    }

    try:
        hashes = {
            name: collect_contract_hashes(root) for name, root in services.items()
        }

    except (OSError, ValueError) as error:
        print(f"Analytics contract verification failed: {error}")

        return 1

    reference = hashes["analytics_service"]

    violations: list[str] = []

    for service_name in ("ai_service", "ai_worker"):
        violations.extend(
            compare_contracts(
                reference=reference,
                candidate=hashes[service_name],
                service_name=service_name,
            ),
        )

    print("=" * 70)
    print("ANALYTICS PROTOBUF CONTRACT VERIFICATION")
    print("=" * 70)

    for name, digest in reference.items():
        print(f"{name}: {digest}")

    if violations:
        print("\nContract violations:")

        for violation in violations:
            print(f"  - {violation}")

        print("\nANALYTICS CONTRACT VERIFICATION FAILED")

        return 1

    print("\nai_service: PASSED")
    print("ai_worker: PASSED")
    print("analytics_service: PASSED")

    print("\nANALYTICS CONTRACT VERIFICATION PASSED")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
