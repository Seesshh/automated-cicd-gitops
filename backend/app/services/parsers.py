"""Parsers for the report files produced by CI and by the local pipeline.

Reports may come from pull-request builds, so they are treated as untrusted:
XML goes through defusedxml, every file has a size cap, and stored text is
truncated.
"""

from __future__ import annotations

import contextlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from defusedxml import DefusedXmlException, ElementTree

MAX_REPORT_BYTES = 10 * 1024 * 1024
MAX_MESSAGE_CHARS = 4000
MAX_ISSUES = 200


class ReportError(ValueError):
    """Raised when a report file is missing, too large or malformed."""


@dataclass
class ParsedCase:
    suite: str
    name: str
    status: str  # passed | failed | skipped | error
    duration_ms: int
    message: str | None = None


@dataclass
class ParsedTests:
    total: int = 0
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    errors: int = 0
    duration_ms: int = 0
    cases: list[ParsedCase] = field(default_factory=list)


@dataclass
class ParsedQuality:
    error_count: int
    warning_count: int
    issues: list[dict[str, Any]]


def _read(path: Path) -> bytes:
    if not path.is_file():
        raise ReportError(f"report not found: {path.name}")
    if path.stat().st_size > MAX_REPORT_BYTES:
        raise ReportError(f"report too large: {path.name}")
    return path.read_bytes()


def _seconds_to_ms(value: str | None) -> int:
    try:
        return round(float(value or 0) * 1000)
    except ValueError:
        return 0


def parse_junit(path: Path) -> ParsedTests:
    """Parse JUnit XML as written by pytest (--junitxml) and Vitest (junit reporter)."""
    try:
        root = ElementTree.fromstring(_read(path))
    except (ElementTree.ParseError, DefusedXmlException) as exc:
        raise ReportError(f"invalid or unsafe JUnit XML in {path.name}: {exc}") from exc

    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    result = ParsedTests()
    for suite in suites:
        suite_name = suite.get("name") or "tests"
        for case in suite.findall("testcase"):
            name = case.get("name") or "unnamed"
            classname = case.get("classname") or suite_name
            duration = _seconds_to_ms(case.get("time"))
            status, message = "passed", None
            for tag, mapped in (("failure", "failed"), ("error", "error"), ("skipped", "skipped")):
                node = case.find(tag)
                if node is not None:
                    status = mapped
                    text = (node.get("message") or "") + "\n" + (node.text or "")
                    message = text.strip()[:MAX_MESSAGE_CHARS] or None
                    break
            result.cases.append(ParsedCase(classname, name, status, duration, message))
            result.duration_ms += duration

    result.total = len(result.cases)
    result.passed = sum(c.status == "passed" for c in result.cases)
    result.failed = sum(c.status == "failed" for c in result.cases)
    result.errors = sum(c.status == "error" for c in result.cases)
    result.skipped = sum(c.status == "skipped" for c in result.cases)
    return result


def _load_json(path: Path) -> Any:
    try:
        return json.loads(_read(path) or b"null")
    except json.JSONDecodeError as exc:
        raise ReportError(f"invalid JSON in {path.name}: {exc}") from exc


def parse_ruff(path: Path, base_dir: Path | None = None) -> ParsedQuality:
    """Parse `ruff check --output-format json`. Every Ruff finding is an error."""
    data = _load_json(path) or []
    if not isinstance(data, list):
        raise ReportError("Ruff report must be a JSON list")
    issues = []
    for item in data[:MAX_ISSUES]:
        filename = str(item.get("filename", ""))
        if base_dir:
            with contextlib.suppress(ValueError):
                filename = str(Path(filename).resolve().relative_to(base_dir.resolve()))
        location = item.get("location") or {}
        issues.append(
            {
                "file": filename,
                "line": location.get("row"),
                "rule": item.get("code"),
                "message": str(item.get("message", ""))[:500],
                "severity": "error",
            }
        )
    return ParsedQuality(error_count=len(data), warning_count=0, issues=issues)


def parse_eslint(path: Path, base_dir: Path | None = None) -> ParsedQuality:
    """Parse `eslint -f json` output (severity 2 = error, 1 = warning)."""
    data = _load_json(path) or []
    if not isinstance(data, list):
        raise ReportError("ESLint report must be a JSON list")
    errors = warnings = 0
    issues: list[dict[str, Any]] = []
    for file_result in data:
        errors += int(file_result.get("errorCount", 0))
        warnings += int(file_result.get("warningCount", 0))
        filename = str(file_result.get("filePath", ""))
        if base_dir:
            with contextlib.suppress(ValueError):
                filename = str(Path(filename).resolve().relative_to(base_dir.resolve()))
        for msg in file_result.get("messages", []):
            if len(issues) >= MAX_ISSUES:
                break
            issues.append(
                {
                    "file": filename,
                    "line": msg.get("line"),
                    "rule": msg.get("ruleId"),
                    "message": str(msg.get("message", ""))[:500],
                    "severity": "error" if msg.get("severity") == 2 else "warning",
                }
            )
    return ParsedQuality(error_count=errors, warning_count=warnings, issues=issues)


def parse_coverage(path: Path) -> float | None:
    """Line coverage % from coverage.py JSON (`--cov-report=json`) or a Vitest
    `coverage-summary.json`. Returns None when the file holds neither."""
    data = _load_json(path)
    if not isinstance(data, dict):
        return None
    totals = data.get("totals")
    if isinstance(totals, dict) and "percent_covered" in totals:
        return round(float(totals["percent_covered"]), 1)
    total = data.get("total")
    if isinstance(total, dict) and isinstance(total.get("lines"), dict):
        return round(float(total["lines"].get("pct", 0)), 1)
    return None
