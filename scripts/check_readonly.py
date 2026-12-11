#!/usr/bin/env python3
"""Static guard for the HPE Central read-only policy (CLAUDE.md §2.1). Run in CI.

Checks (AST based, no imports of the app needed):
  1. In code that talks to Central (central/, collectors/, scheduler/, mock/), no call to an
     HTTP write method (.post/.put/.patch/.delete/.request/.send/.stream) except the
     single allow-listed OAuth2 token request in central/auth.py.
  2. No `method="POST"|"PUT"|"PATCH"|"DELETE"` keyword arguments there either.
  3. The dashboard API layer (api/, services/) never imports app.central.
Exit code 1 on any violation.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "backend" / "app"
CENTRAL_DIRS = ("central", "collectors", "scheduler", "mock")
API_DIRS = ("api", "services")
WRITE_ATTRS = {"post", "put", "patch", "delete", "request", "send", "stream"}
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# (relative file, function name) pairs allowed to issue the OAuth2 token POST.
ALLOWED = {("central/auth.py", "_fetch")}


def _enclosing_functions(tree: ast.AST) -> dict[ast.AST, str]:
    owner: dict[ast.AST, str] = {}
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
            for node in ast.walk(fn):
                owner.setdefault(node, fn.name)
    return owner


def check_central_file(path: Path, rel: str) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    owner = _enclosing_functions(tree)
    problems = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in WRITE_ATTRS:
            if (rel, owner.get(node, "<module>")) not in ALLOWED:
                problems.append(f"{rel}:{node.lineno}: forbidden call .{func.attr}()")
        for kw in node.keywords:
            if (kw.arg == "method" and isinstance(kw.value, ast.Constant)
                    and str(kw.value.value).upper() in WRITE_METHODS):
                problems.append(f"{rel}:{node.lineno}: forbidden method={kw.value.value!r}")
    return problems


def check_api_file(path: Path, rel: str) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    problems = []
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        problems += [f"{rel}:{node.lineno}: API layer must not import {n}"
                     for n in names if n == "app.central" or n.startswith("app.central.")]
    return problems


def main() -> int:
    problems: list[str] = []
    for d in CENTRAL_DIRS:
        for path in sorted((ROOT / d).rglob("*.py")):
            problems += check_central_file(path, path.relative_to(ROOT).as_posix())
    for d in API_DIRS:
        for path in sorted((ROOT / d).rglob("*.py")):
            problems += check_api_file(path, path.relative_to(ROOT).as_posix())
    if problems:
        print("Read-only policy violations:")
        print("\n".join(f"  {p}" for p in problems))
        return 1
    print("check_readonly: OK (only GET + OAuth2 token POST in Central code paths)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
