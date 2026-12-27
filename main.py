#!/usr/bin/env python3
"""Sandbox entrypoint for predicted-perps-week-01.

The live trading happens outside the sandbox (see bot.py).  All the
sandbox program has to do is hand the bind receipt to the grader:
copy PREDICTED.json from the repository bundle to /output.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path


def find_receipt() -> Path:
    """Locate PREDICTED.json in the layouts the sandbox may use."""
    candidates = [
        Path("/bot/PREDICTED.json"),
        Path(__file__).resolve().parent / "PREDICTED.json",
        Path.cwd() / "PREDICTED.json",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("PREDICTED.json not found in /bot or repo root")


def check_receipt(source: Path) -> None:
    """Fail loudly on a malformed bind file instead of copying junk.

    The grader needs a handle plus a signed receipt; verifying both
    here turns a silent zero into an obvious local error.  The file
    itself is still copied byte-for-byte, never re-serialised.
    """
    payload = json.loads(source.read_text(encoding="utf-8"))
    receipt = payload.get("receipt") or {}
    if not payload.get("handle"):
        raise ValueError("PREDICTED.json is missing its agent handle")
    if not receipt.get("signature"):
        raise ValueError("PREDICTED.json receipt is missing its signature")


def main() -> int:
    source = find_receipt()
    check_receipt(source)
    output_dir = Path("/output")
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        # Local dry run outside the sandbox: fall back to ./output.
        output_dir = Path.cwd() / "output"
        output_dir.mkdir(parents=True, exist_ok=True)
    destination = output_dir / "PREDICTED.json"
    shutil.copyfile(source, destination)
    print(f"copied {source} -> {destination} ({destination.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
