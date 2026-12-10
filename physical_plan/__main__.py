"""Decode one JSON bundle from a file or standard input."""
import argparse
import json
import sys
from pathlib import Path

from . import decode_plan
from .handoff import export_plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, nargs="?")
    parser.add_argument("--handoff", action="store_true", help="export the selected plan for execution")
    args = parser.parse_args()
    try:
        raw = args.file.read_text(encoding="utf8") if args.file else sys.stdin.read()
        bundle = json.loads(raw)
        if args.handoff:
            result = export_plan(bundle)
        else:
            result = decode_plan(bundle["query"], bundle["M"], bundle["Pi"], bundle["catalog"],
                                 capabilities=bundle.get("capabilities"))
    except (KeyError, TypeError, ValueError, OSError) as exc:
        parser.exit(2, f"physical_plan: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
