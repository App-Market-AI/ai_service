import argparse
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_PROTO_DIR = PROJECT_ROOT / "contracts" / "shared" / "proto"

DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "src" / "generated"


def generate_contracts(
    proto_dir: Path,
    output_dir: Path,
) -> None:
    """Генерирует Python protobuf и gRPC bindings."""
    proto_dir = proto_dir.resolve()

    output_dir = output_dir.resolve()

    if not proto_dir.is_dir():
        raise FileNotFoundError(f"Proto directory not found: {proto_dir}")

    proto_files = sorted(
        path.relative_to(proto_dir).as_posix() for path in proto_dir.rglob("*.proto")
    )

    if not proto_files:
        raise RuntimeError("No protobuf contracts found")

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    grpc_include_dir = files("grpc_tools").joinpath("_proto")

    command = [
        sys.executable,
        "-m",
        "grpc_tools.protoc",
        f"--proto_path={proto_dir}",
        f"--proto_path={grpc_include_dir}",
        f"--python_out={output_dir}",
        f"--pyi_out={output_dir}",
        f"--grpc_python_out={output_dir}",
        *proto_files,
    ]

    subprocess.run(
        command,
        cwd=proto_dir,
        check=True,
    )

    # Формируем Python-пакеты для сгенерированных контрактов.
    for generated_file in output_dir.rglob("*_pb2.py"):
        package_dir = generated_file.parent

        while package_dir != output_dir:
            init_file = package_dir / "__init__.py"

            init_file.touch(
                exist_ok=True,
            )

            package_dir = package_dir.parent

    print(f"Successfully generated {len(proto_files)} protobuf contracts")


def main() -> int:
    """Запускает генерацию protobuf-контрактов."""
    parser = argparse.ArgumentParser(
        description="Generate AppMarketAI protobuf contracts",
    )

    parser.add_argument(
        "--proto-dir",
        type=Path,
        default=DEFAULT_PROTO_DIR,
    )

    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
    )

    args = parser.parse_args()

    generate_contracts(
        proto_dir=args.proto_dir,
        output_dir=args.output_dir,
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
