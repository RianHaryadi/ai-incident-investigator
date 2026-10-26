"""Export the FastAPI OpenAPI document to ``packages/contracts/openapi``.

The contract file is committed so the web app can generate TypeScript types
without running the backend. Importing ``app.main`` is safe: it does not open
database connections.

Usage (from the repository root)::

    python -m scripts.export_openapi
    python -m scripts.export_openapi --output /tmp/openapi.json

Inside the api container the repository ``packages`` directory is not part of
the image, so mount it and pass an explicit output path::

    docker compose -f infra/docker-compose.yml run --rm \
      -v "$PWD/packages/contracts/openapi:/contracts" \
      api python -m scripts.export_openapi --output /contracts/openapi.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

DEFAULT_OUTPUT = Path("packages/contracts/openapi/openapi.json")


def export_openapi(output: Path) -> Path:
    """Write the current application schema to ``output`` and return the path."""

    # Import lazily so ``--help`` works even without the API dependencies.
    from app.main import app

    schema = app.openapi()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"output path (default: {DEFAULT_OUTPUT})",
    )
    args = parser.parse_args(argv)

    written = export_openapi(args.output)
    print(f"wrote {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
