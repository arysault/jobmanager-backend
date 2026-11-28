"""Export the OpenAPI contract to openapi.json (no database needed)."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_OUTPUT = ROOT / "openapi.json"


def render() -> str:
    from app.main import create_app

    schema = create_app().openapi()
    return json.dumps(schema, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 if the file is stale")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)

    content = render()
    if args.check:
        if not args.output.exists() or args.output.read_bytes() != content.encode("utf-8"):
            print(
                f"{args.output} is stale or missing; run: uv run python scripts/export_openapi.py",
                file=sys.stderr,
            )
            return 1
        return 0

    with args.output.open("w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    return 0


if __name__ == "__main__":
    sys.exit(main())
