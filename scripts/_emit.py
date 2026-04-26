#!/usr/bin/env python3
"""Emit one check result as a single-line JSON object.

Usage:
  _emit.py <check> <status> <evidence> <fix>

status: ok | warn | high | unknown
"""
import json
import sys


def main() -> int:
    if len(sys.argv) != 5:
        print("usage: _emit.py <check> <status> <evidence> <fix>", file=sys.stderr)
        return 2
    check, status, evidence, fix = sys.argv[1:5]
    if status not in ("ok", "warn", "high", "unknown"):
        print(f"invalid status: {status}", file=sys.stderr)
        return 2
    print(json.dumps(
        {"check": check, "status": status, "evidence": evidence, "fix": fix},
        ensure_ascii=False,
    ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
