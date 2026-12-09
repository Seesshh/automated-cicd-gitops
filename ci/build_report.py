#!/usr/bin/env python3
"""Assemble the `pipeline-report` artefact that the backend ingests.

Usage: build_report.py <collected-dir> <output-dir>

<collected-dir> holds the per-job report artefacts downloaded by the `report`
job (merge-multiple), laid out as backend/, frontend/, images/, deploy/.
Missing parts are fine: a failed job uploads nothing. The output is the same
tree plus manifest.json (schema_version 1), which the backend requires.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

KNOWN = [
    "backend/junit.xml",
    "backend/coverage.json",
    "backend/ruff.json",
    "frontend/junit.xml",
    "frontend/coverage-summary.json",
    "frontend/eslint.json",
]


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    files: list[str] = []
    for rel in KNOWN:
        if (src / rel).is_file():
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src / rel, out / rel)
            files.append(rel)
    for sub in ("images", "deploy"):
        for f in sorted((src / sub).glob("*.json")) if (src / sub).is_dir() else []:
            json.loads(f.read_text())  # fail the job early on malformed JSON
            (out / sub).mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, out / sub / f.name)
            files.append(f"{sub}/{f.name}")
    manifest = {
        "schema_version": 1,
        "run_id": os.environ.get("GITHUB_RUN_ID"),
        "run_attempt": int(os.environ.get("GITHUB_RUN_ATTEMPT", "1")),
        "sha": os.environ.get("GITHUB_SHA"),
        "ref": os.environ.get("GITHUB_REF"),
        "jobs": json.loads(os.environ.get("JOB_RESULTS", "{}")),
        "files": files,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"pipeline-report: {len(files)} file(s) -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
