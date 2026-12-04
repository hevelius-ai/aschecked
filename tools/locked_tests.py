"""Fail when a pull request changes a locked test (S7-84; MIT, see LICENSE-CODE).

Usage:
    python tools/locked_tests.py [BASE]   compare tests/ with BASE; by default the pull request's base branch,
                                          origin/$GITHUB_BASE_REF, which the CI runner sets on pull requests

Acceptance tests are locked once agreed: changing one is an owner decision. Every top-level statement of every
tests/*.py file in BASE is locked: it must stay as Python reads it (comments and blank lines may change), and no name
it defines may be bound again. New tests are new functions, classes, assignments or imports with new names. Also
refused: a new top-level statement that defines nothing (such as a module-level skip), a `pytestmark`, a conftest.py,
a removed test file and changed [tool.pytest] settings. A change the owner approved is listed in
tests/locked-changes.txt, one per line, as `<path>::<name> <decision id>` (`<path>::*` for a removed file).
"""

import ast
import os
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OVERRIDES = "tests/locked-changes.txt"


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", check=True
    ).stdout


def bound_names(stmt: ast.stmt) -> list[str]:
    """The names a top-level statement binds; none for a statement that only does something."""
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [stmt.name]
    if isinstance(stmt, (ast.Import, ast.ImportFrom)):
        return [(alias.asname or alias.name).split(".")[0] for alias in stmt.names]
    if isinstance(stmt, ast.Assign):
        targets = stmt.targets
    elif isinstance(stmt, (ast.AnnAssign, ast.AugAssign)):
        targets = [stmt.target]
    else:
        return []
    return [node.id for target in targets for node in ast.walk(target) if isinstance(node, ast.Name)]


def file_problems(path: str, base_source: str, head_source: str, allowed: set[str]) -> list[str]:
    base = ast.parse(base_source).body
    base_dumps = {ast.dump(stmt) for stmt in base}
    locked = {name for stmt in base for name in bound_names(stmt)}
    problems, seen = [], {}
    for stmt in ast.parse(head_source).body:
        names = bound_names(stmt)
        for name in names:
            seen[name] = seen.get(name, 0) + 1
        if ast.dump(stmt) in base_dumps:
            continue
        if not names:
            problems.append(f"{path}:{stmt.lineno}: a new top-level statement that defines nothing")
        for name in names:
            if name.startswith("pytestmark"):
                problems.append(f"{path}:{stmt.lineno}: `{name}` marks every test in the file")
            elif name in locked and f"{path}::{name}" not in allowed:
                problems.append(f"{path}:{stmt.lineno}: locked `{name}` changed")
    for name in sorted(locked - seen.keys()):
        if f"{path}::{name}" not in allowed:
            problems.append(f"{path}: locked `{name}` removed")
    for name, count in sorted(seen.items()):
        if count > 1 and f"{path}::{name}" not in allowed:
            problems.append(f"{path}: `{name}` is defined more than once")
    return problems


def owner_allowed(root: Path) -> tuple[set[str], list[str]]:
    allowed, problems = set(), []
    path = root / OVERRIDES
    if path.is_file():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            parts = line.split()
            if not parts or parts[0].startswith("#"):
                continue
            if len(parts) < 2 or "::" not in parts[0]:
                problems.append(f"{OVERRIDES}:{number}: write `<path>::<name> <decision id>`")
                continue
            allowed.add(parts[0])
    return allowed, problems


def pytest_settings(text: str) -> object:
    return tomllib.loads(text).get("tool", {}).get("pytest")


def problems(base: str, root: Path | None = None) -> tuple[list[str], int]:
    """Every problem with tests/ against BASE, and how many locked test files BASE holds."""
    root = root or ROOT
    allowed, found = owner_allowed(root)
    listed = git(root, "ls-tree", "-r", "--name-only", base, "--", "tests").splitlines()
    test_files = [path for path in listed if path.endswith(".py")]
    for path in test_files:
        head = root / path
        if not head.is_file():
            if f"{path}::*" not in allowed:
                found.append(f"{path}: locked test file removed")
            continue
        found += file_problems(path, git(root, "show", f"{base}:{path}"), head.read_text(encoding="utf-8"), allowed)
    for path in git(root, "ls-files", "--cached", "--others", "--exclude-standard").splitlines():
        if path.rsplit("/", 1)[-1] == "conftest.py":
            found.append(f"{path}: a conftest.py can skip or change locked tests")
    base_settings = pytest_settings(git(root, "show", f"{base}:pyproject.toml"))
    if base_settings != pytest_settings((root / "pyproject.toml").read_text(encoding="utf-8")):
        found.append("pyproject.toml: the [tool.pytest] settings changed")
    return found, len(test_files)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    branch = os.environ.get("GITHUB_BASE_REF", "")
    base = args[0] if args else (f"origin/{branch}" if branch else "")
    if not base:
        print("locked tests: not a pull request and no base given; nothing to compare")
        return 0
    try:
        found, count = problems(base)
    except (subprocess.CalledProcessError, SyntaxError, tomllib.TOMLDecodeError) as error:
        print(f"locked tests: cannot read {base}: {error}")
        return 1
    for line in found:
        print(line)
    print(f"locked tests: {count} test files in {base}, {len(found)} problems")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
