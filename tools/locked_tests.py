"""Fail when a pull request changes or defeats a locked test (S7-84; MIT, see LICENSE-CODE).

Usage:
    python tools/locked_tests.py BASE   run from the repository's root; BASE is the pull request's base branch
                                        (CI passes origin/$GITHUB_BASE_REF and runs the base branch's copy of this file)

Acceptance tests are locked once agreed: changing one is an owner decision. Two checks:

1. What changed. Every top-level statement of every tests/*.py file in BASE is locked: it must stay as Python reads it
   (comments and blank lines may change), and no statement the pull request adds may bind a locked name again. New
   tests are new functions, classes, assignments or imports with new names. Also refused: a new top-level statement
   that defines nothing (such as a module-level skip), a `pytestmark`, a conftest.py, a pytest settings file other
   than pyproject.toml, a removed test file and changed [tool.pytest] settings. A class is compared whole, so a new
   method in a locked class counts as a change to it.
2. Whether the locked tests still pass. BASE's own test files and pyproject.toml are run, in a fresh folder holding
   the pull request's other tracked files, with no conftest.py or pytest settings file from the pull request and with
   pytest's settings cleared from the environment. Anything the pull request adds to skip or replace a locked test is
   left out of this run.

A change the owner approved is listed in tests/locked-changes.txt, one per line, as `<path>::<name> <decision id>`
(`<path>::*` for a removed file). A line counts only in the pull request that adds it. An approved test is left out of
the base run; an approved helper or constant leaves out its whole file's base run.
"""

import ast
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

OVERRIDES = "tests/locked-changes.txt"
SETTINGS_FILES = {"pytest.ini", "tox.ini", "setup.cfg", "conftest.py"}
LEFT_OUT_OF_BASE_RUN = SETTINGS_FILES | {"pyproject.toml"}


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", check=True
    ).stdout


def base_file(root: Path, base: str, path: str) -> str:
    """A file's text in BASE, or "" when BASE does not hold it."""
    listed = git(root, "ls-tree", "--name-only", base, "--", path).splitlines()
    return git(root, "show", f"{base}:{path}") if listed else ""


def tracked(root: Path) -> list[str]:
    return git(root, "ls-files", "--cached", "--others", "--exclude-standard").splitlines()


def base_test_files(root: Path, base: str) -> list[str]:
    return [path for path in git(root, "ls-tree", "-r", "--name-only", base, "--", "tests").splitlines()]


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
    problems, seen, added = [], set(), {}
    for stmt in ast.parse(head_source).body:
        names = bound_names(stmt)
        seen.update(names)
        if ast.dump(stmt) in base_dumps:
            continue
        if not names:
            problems.append(f"{path}:{stmt.lineno}: a new top-level statement that defines nothing")
        for name in names:
            added[name] = added.get(name, 0) + 1
            if name.startswith("pytestmark"):
                problems.append(f"{path}:{stmt.lineno}: `{name}` marks every test in the file")
            elif name in locked and f"{path}::{name}" not in allowed:
                problems.append(f"{path}:{stmt.lineno}: locked `{name}` changed")
    for name in sorted(locked - seen):
        if f"{path}::{name}" not in allowed:
            problems.append(f"{path}: locked `{name}` removed")
    for name, count in sorted(added.items()):
        if name not in locked and count > 1:
            problems.append(f"{path}: `{name}` is defined more than once")
    return problems


def owner_allowed(root: Path, base: str) -> tuple[set[str], list[str]]:
    """The approvals this pull request adds (lines not already in BASE's list), and any malformed lines."""
    path = root / OVERRIDES
    head_lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    old = set(base_file(root, base, OVERRIDES).splitlines())
    allowed, problems = set(), []
    for number, line in enumerate(head_lines, 1):
        parts = line.split()
        if not parts or parts[0].startswith("#") or line in old:
            continue
        if len(parts) < 2 or "::" not in parts[0]:
            problems.append(f"{OVERRIDES}:{number}: write `<path>::<name> <decision id>`")
            continue
        allowed.add(parts[0])
    return allowed, problems


def pytest_settings(text: str) -> object:
    return tomllib.loads(text).get("tool", {}).get("pytest")


def static_problems(base: str, root: Path) -> tuple[list[str], int]:
    """Every change to the locked files against BASE, and how many locked test files BASE holds."""
    allowed, found = owner_allowed(root, base)
    test_files = [path for path in base_test_files(root, base) if path.endswith(".py")]
    for path in test_files:
        head = root / path
        if not head.is_file():
            if f"{path}::*" not in allowed:
                found.append(f"{path}: locked test file removed")
            continue
        found += file_problems(path, git(root, "show", f"{base}:{path}"), head.read_text(encoding="utf-8"), allowed)
    for path in tracked(root):
        name = path.rsplit("/", 1)[-1]
        if name == "conftest.py":
            found.append(f"{path}: a conftest.py can skip or change locked tests")
        elif name in SETTINGS_FILES and "/" not in path:
            found.append(f"{path}: a pytest settings file other than pyproject.toml")
    if pytest_settings(base_file(root, base, "pyproject.toml")) != pytest_settings(
        (root / "pyproject.toml").read_text(encoding="utf-8")
    ):
        found.append("pyproject.toml: the [tool.pytest] settings changed")
    return found, len(test_files)


def run_base_tests(base: str, root: Path) -> tuple[int, str]:
    """Run BASE's own test files against the pull request's other files; the exit code and pytest's last line."""
    allowed, _ = owner_allowed(root, base)
    files = base_test_files(root, base)
    if not any(path.endswith(".py") for path in files):
        return 0, "no locked test files"
    leave_out = []
    for entry in sorted(allowed):
        path, name = entry.split("::", 1)
        whole_file = name == "*" or not name.startswith("test_")
        leave_out += [f"--ignore={path}"] if whole_file else [f"--deselect={entry}"]
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        for path in tracked(root):
            source = root / path
            if path.startswith("tests/") or path.rsplit("/", 1)[-1] in LEFT_OUT_OF_BASE_RUN or not source.is_file():
                continue
            (work / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, work / path)
        for path in [*files, "pyproject.toml"]:
            (work / path).parent.mkdir(parents=True, exist_ok=True)
            (work / path).write_text(base_file(root, base, path), encoding="utf-8")
        # Some locked tests list the tracked files with git, so the folder is a git repository with every file added.
        git(work, "init", "-q")
        git(work, "add", "-A")
        env = {key: value for key, value in os.environ.items() if not key.startswith("PYTEST_")}
        run = subprocess.run(
            [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *leave_out, "tests"],
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    lines = run.stdout.strip().splitlines()
    # Exit code 5 is "no tests collected": fine only when owner approvals left every locked test out.
    passed = run.returncode == 0 or (run.returncode == 5 and bool(leave_out))
    return (0 if passed else 1), (lines[-1] if lines else run.stderr.strip())


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print("locked tests: not a pull request and no base given; nothing to compare")
        return 0
    base, root = args[0], Path.cwd()
    try:
        found, count = static_problems(base, root)
        code, summary = run_base_tests(base, root)
    except (subprocess.CalledProcessError, SyntaxError, tomllib.TOMLDecodeError) as error:
        print(f"locked tests: cannot read {base}: {error}")
        return 1
    for line in found:
        print(line)
    print(f"base tests: {summary}")
    verdict = "passed" if code == 0 else "failed"
    print(f"locked tests: {count} test files in {base}, {len(found)} problems; base tests {verdict}")
    return 1 if found or code else 0


if __name__ == "__main__":
    sys.exit(main())
