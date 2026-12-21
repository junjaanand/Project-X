"""CI / Day 14 guard ensuring zero floating-point money calculations in Python or TypeScript."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

PYTHON_MONEY_DIRS = [
    REPO_ROOT / "apps/api/app/engine",
    REPO_ROOT / "apps/api/app/modules",
    REPO_ROOT / "apps/api/app/services",
    REPO_ROOT / "apps/api/app/api",
    REPO_ROOT / "apps/api/app/schemas",
]

# Non-financial ReportLab layout files where geometric point floats are allowed
PYTHON_FLOAT_LITERAL_ALLOWLIST = {
    (REPO_ROOT / "apps/api/app/engine/invoice_pdf.py").resolve(),
}

TS_MONEY_DIRS = [
    REPO_ROOT / "apps/web/src/core/money",
    REPO_ROOT / "apps/web/src/core/pos",
    REPO_ROOT / "apps/web/src/core/offline",
    REPO_ROOT / "apps/web/src/modules/receipts",
    REPO_ROOT / "apps/web/src/modules/layouts",
    REPO_ROOT / "apps/web/src/modules/settings",
]

TS_FORBIDDEN_PATTERNS = [
    (re.compile(r"\b(?:Number\.)?parseFloat\s*\("), "parseFloat(...) is forbidden in money/POS code"),
    (re.compile(r"\.toFixed\s*\("), ".toFixed(...) is forbidden in money/POS code; use BigInt helpers"),
    (re.compile(r"\bMath\.(?:round|floor|ceil)\s*\("), "Math rounding is forbidden in money/POS code"),
]


def scan_python() -> list[str]:
    violations: list[str] = []
    for root in PYTHON_MONEY_DIRS:
        if not root.exists():
            continue
        for py_file in sorted(root.rglob("*.py")):
            resolved = py_file.resolve()
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_file))
            allow_literals = resolved in PYTHON_FLOAT_LITERAL_ALLOWLIST
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id == "float":
                        violations.append(
                            f"{py_file.relative_to(REPO_ROOT)}:{node.lineno}: "
                            "float() call forbidden in API financial/service layers"
                        )
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == "math":
                            violations.append(
                                f"{py_file.relative_to(REPO_ROOT)}:{node.lineno}: "
                                "import math forbidden in API financial/service layers"
                            )
                elif isinstance(node, ast.ImportFrom) and node.module == "math":
                    violations.append(
                        f"{py_file.relative_to(REPO_ROOT)}:{node.lineno}: "
                        "from math import ... forbidden in API financial/service layers"
                    )
                elif (
                    not allow_literals
                    and isinstance(node, ast.Constant)
                    and isinstance(node.value, float)
                ):
                    violations.append(
                        f"{py_file.relative_to(REPO_ROOT)}:{node.lineno}: "
                        f"float literal {node.value!r} forbidden; use Decimal('{node.value}')"
                    )
    return violations


def scan_typescript() -> list[str]:
    violations: list[str] = []
    for root in TS_MONEY_DIRS:
        if not root.exists():
            continue
        for ts_file in sorted(root.rglob("*")):
            if ts_file.suffix not in (".ts", ".tsx"):
                continue
            if ts_file.name.endswith(".test.ts") or ts_file.name.endswith(".test.tsx"):
                continue
            lines = ts_file.read_text(encoding="utf-8").splitlines()
            for idx, line in enumerate(lines, start=1):
                for pattern, reason in TS_FORBIDDEN_PATTERNS:
                    if pattern.search(line):
                        violations.append(
                            f"{ts_file.relative_to(REPO_ROOT)}:{idx}: {reason} -> {line.strip()}"
                        )
    return violations


def main() -> int:
    violations = scan_python() + scan_typescript()
    if violations:
        print("Floating-point money violations detected:", file=sys.stderr)
        for v in violations:
            print(f"  - {v}", file=sys.stderr)
        return 1
    print("check_no_float_money: OK (0 floating-point money violations across Python & TypeScript)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
