#!/usr/bin/env python3
"""
Wave 2 Packet 2.7 (ADR-064) — builds data/p2p_golden_pack.json from
already-existing, already-generated KB test cases (core/p2p_golden_pack.py
owns the real logic; this script is the CLI entry point).

Run: .venv/bin/python3 scripts/build_p2p_golden_pack.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from core.p2p_golden_pack import build_pack, validate_pack  # noqa: E402

OUTPUT_PATH = Path(__file__).parent.parent / "data" / "p2p_golden_pack.json"


def main() -> int:
    pack = build_pack()
    violations = validate_pack(pack)

    OUTPUT_PATH.write_text(json.dumps(pack, indent=2, ensure_ascii=False))

    print(f"Wrote {OUTPUT_PATH} — {len(pack['tests'])} tests included, "
          f"{pack['_meta']['excluded_count']} excluded, {len(pack['gaps'])} gaps tracked.")
    print(f"Test type counts: {pack['_meta']['test_type_counts']}")
    if violations:
        print(f"\n{len(violations)} known violation(s) — recorded honestly, not silently fixed:")
        for v in violations:
            print(f"  - {v}")
        return 1
    print("\nZero violations — pack passes the full exit-proof criteria.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
