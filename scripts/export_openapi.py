#!/usr/bin/env python3
"""Export the FastAPI OpenAPI 3.1 document to docs/openapi.json."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from ledgerlens.main import app  # noqa: E402


def main() -> int:
    out = ROOT / "docs" / "openapi.json"
    out.write_text(
        json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
