"""Verify both gate outcomes on isolated data, including the JSON and JUnit contracts."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


def run(db: Path, *args: str, expected: int = 0) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "buglens", "--db", str(db), *args],
        cwd=ROOT, capture_output=True, encoding="utf-8", timeout=30,
    )
    if result.returncode != expected:
        raise SystemExit(f"{args} returned {result.returncode}: {result.stderr or result.stdout}")
    return result.stdout


def main() -> None:
    with TemporaryDirectory() as directory:
        db = Path(directory) / "release.db"
        gate = ("gate", "--release", "rc1", "--require-checklist")
        run(db, "check", "add", "--release", "rc1", "--item", "Run regression suite")
        blocked = json.loads(run(db, *gate, "--format", "json", expected=1))
        if blocked["blockers"] != ["checklist"] or blocked["passed"]:
            raise SystemExit("Expected the unfinished checklist to block rc1")
        print("BLOCKED  rc1  checklist")
        run(db, "check", "done", "--release", "rc1", "--id", "1")
        suite = ET.fromstring(run(db, *gate, "--format", "junit"))
        if suite.get("failures") != "0" or not suite.findall("testcase"):
            raise SystemExit("Expected passing JUnit checks after verification")
        print("PASS     rc1  all blocking checks passed")
        run(db, "import", str(ROOT / "examples/sample.csv"), "--strict")
        result = json.loads(run(db, *gate, "--format", "json", expected=1))
        if "open_s1" not in result["blockers"]:
            raise SystemExit("An S1 regression must block rc1 even with a completed checklist")
        print("BLOCKED  rc1  open_s1")


if __name__ == "__main__":
    main()
