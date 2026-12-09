"""Post-deployment smoke test (`python -m app.smoke`), run by an Argo CD
PostSync hook. Exits non-zero if the deployed release is not serving."""

from __future__ import annotations

import os
import sys
import time

import httpx


def main() -> int:
    base = os.getenv("SMOKE_BASE_URL", "http://frontend:8080").rstrip("/")
    expected_sha = os.getenv("APP_GIT_SHA", "")
    deadline = time.monotonic() + float(os.getenv("SMOKE_TIMEOUT_SECONDS", "90"))
    last_error = ""
    while time.monotonic() < deadline:
        try:
            with httpx.Client(timeout=5) as client:
                client.get(f"{base}/healthz").raise_for_status()
                version = client.get(f"{base}/api/v1/version").raise_for_status().json()
                client.get(f"{base}/api/v1/system/status").raise_for_status()
            if expected_sha and expected_sha != "unknown" and version.get("git_sha") != expected_sha:
                last_error = f"expected {expected_sha}, backend reports {version.get('git_sha')}"
            else:
                print(f"smoke test passed: {base} serves {version.get('git_sha')}")
                return 0
        except httpx.HTTPError as exc:
            last_error = str(exc)
        time.sleep(3)
    print(f"smoke test failed: {last_error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
