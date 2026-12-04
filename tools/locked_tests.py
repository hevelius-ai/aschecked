"""Fail when a pull request changes or defeats a locked test (S7-84; MIT, see LICENSE-CODE).

Usage:
    python tools/locked_tests.py BASE   run from the repository's root; BASE is the pull request's base branch
                                        (CI passes origin/$GITHUB_BASE_REF and runs the base branch's copy of this file)

Acceptance tests are locked once agreed: changing one is an owner decision. Two checks:

1. What changed. Every top-level statement of every tests/*.py file in BASE, and every statement in a locked class,
   is locked: it must stay as Python reads it (comments and blank lines may change). A definition, assignment or import
   the pull request adds may not bind a locked name again (other forms, such as `globals()`, are left to check 2). New
   tests are new functions, classes, methods, assignments or imports with new names. Also refused: a new statement that
   defines nothing (such as a module-level skip), a `pytestmark`, a conftest.py, a pytest settings file other than
   pyproject.toml (pytest.toml, .pytest.toml, pytest.ini, .pytest.ini, tox.ini, setup.cfg), a removed test file and
   changed [tool.pytest] settings.
2. Whether the locked tests still pass. BASE's own test files run with BASE's pyproject.toml named as pytest's only
   settings file, in a fresh git folder holding the pull request's other tracked files but no conftest.py or pytest
   settings file, with every PYTEST_ variable cleared. Anything the pull request adds to skip or replace a locked test
   is therefore not in this run.

A change the owner approved is listed in tests/locked-changes.txt, one per line, as `<path>::<name> <decision id>`:
a top-level name, `Class.test_method`, or `<path>::*` for a removed file. A line counts only in the pull request that
adds it, and must name something locked in BASE. An approved test is left out of the base run; an approved helper,
constant or class is run in its new form (or left out, if removed) inside the base tests, and nothing else changes.
"""

import ast
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from xml.etree import ElementTree

OVERRIDES = "tests/locked-changes.txt"
SETTINGS_FILES = {"pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "tox.ini", "setup.cfg"}
LEFT_OUT_OF_BASE_RUN = SETTINGS_FILES | {"pyproject.toml", "conftest.py"}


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
    return git(root, "ls-tree", "-r", "--name-only", base, "--", "tests").splitlines()


def bound_names(stmt: ast.stmt) -> list[str]:
    """The names a statement binds by definition, assignment or import; none for one that only does something."""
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


def class_header(stmt: ast.ClassDef) -> str:
    """A class without its body: name, bases, keywords and decorators."""
    bare = ast.ClassDef(
        name=stmt.name,
        bases=stmt.bases,
        keywords=stmt.keywords,
        body=[],
        decorator_list=stmt.decorator_list,
        type_params=stmt.type_params,
    )
    return ast.dump(bare)


def locked_names(body: list[ast.stmt], prefix: str = "") -> set[str]:
    """Every locked name in a body: top-level names, and `Class.member` for the members of each class."""
    names = set()
    for stmt in body:
        for name in bound_names(stmt):
            names.add(prefix + name)
        if isinstance(stmt, ast.ClassDef):
            names |= locked_names(stmt.body, f"{prefix}{stmt.name}.")
    return names


HOOKS = {
    *(f"{when}_{scope}" for when in ("setup", "teardown") for scope in ("module", "function", "method", "class")),
    *("setup", "teardown", "setUp", "tearDown", "setUpClass", "tearDownClass", "setUpModule", "tearDownModule"),
}
INDIRECT = {"globals", "locals", "vars", "setattr", "delattr", "exec", "eval", "__import__"}


def is_autouse_fixture(stmt: ast.stmt) -> bool:
    """A function under a decorator call with `autouse=` set to anything but a false constant."""
    if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    calls = [dec for dec in stmt.decorator_list if isinstance(dec, ast.Call)]
    keywords = [k for dec in calls for k in dec.keywords if k.arg == "autouse"]
    return any(not (isinstance(k.value, ast.Constant) and not k.value.value) for k in keywords)


def rebinds_indirectly(stmt: ast.stmt) -> bool:
    """Code run when the file loads that can bind names without a plain definition: `globals()`, `setattr`, `:=`."""
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
        parts = [*stmt.decorator_list, *stmt.args.defaults, *[d for d in stmt.args.kw_defaults if d]]
    elif isinstance(stmt, ast.ClassDef):
        parts = [*stmt.decorator_list, *stmt.bases, *[k.value for k in stmt.keywords]]
    else:
        parts = [stmt]
    for node in (node for part in parts for node in ast.walk(part)):
        if isinstance(node, ast.NamedExpr):
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in INDIRECT:
            return True
        if isinstance(node, ast.Attribute) and node.attr in ("__dict__", "modules"):
            return True
    return False


def counts(body: list[ast.stmt]) -> dict[str, int]:
    found = {}
    for stmt in body:
        for name in bound_names(stmt):
            found[name] = found.get(name, 0) + 1
    return found


def body_problems(path: str, base: list[ast.stmt], head: list[ast.stmt], allowed: set[str], prefix: str = "") -> list:
    base_dumps = {ast.dump(stmt) for stmt in base}
    base_classes = {stmt.name: stmt for stmt in base if isinstance(stmt, ast.ClassDef)}
    base_counts, head_counts = counts(base), counts(head)
    locked = set(base_counts)
    where = f"statement in `{prefix[:-1]}`" if prefix else "top-level statement"
    problems = []
    for stmt in head:
        names = bound_names(stmt)
        if ast.dump(stmt) in base_dumps:
            continue
        line = f"{path}:{stmt.lineno}"
        if not names:
            problems.append(f"{line}: a new {where} that defines nothing")
        if rebinds_indirectly(stmt):
            problems.append(f"{line}: a new statement that rebinds names indirectly")
        for name in names:
            full = prefix + name
            old = base_classes.get(name)
            if name in HOOKS:
                problems.append(f"{line}: a new setup or teardown hook `{full}`")
            elif is_autouse_fixture(stmt):
                problems.append(f"{line}: a new autouse fixture `{full}` runs around every test")
            if name.startswith("pytestmark"):
                problems.append(f"{line}: `{full}` marks every test in the {'class' if prefix else 'file'}")
            elif name not in locked or f"{path}::{full}" in allowed:
                continue
            elif isinstance(stmt, ast.ClassDef) and old and class_header(old) == class_header(stmt):
                problems += body_problems(path, old.body, stmt.body, allowed, f"{full}.")
            else:
                problems.append(f"{line}: locked `{full}` changed")
    for name in sorted(locked):
        allowed_here = f"{path}::{prefix}{name}" in allowed
        if name not in head_counts and not allowed_here:
            problems.append(f"{path}: locked `{prefix}{name}` removed")
        elif head_counts.get(name, 0) > base_counts[name] and not allowed_here:
            problems.append(f"{path}: locked `{prefix}{name}` is defined more than once")
    for name, count in sorted(head_counts.items()):
        if name not in locked and count > 1:
            problems.append(f"{path}: `{prefix}{name}` is defined more than once")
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
    sources = {path: git(root, "show", f"{base}:{path}") for path in test_files}
    for entry in sorted(allowed):
        path, name = entry.split("::", 1)
        names = locked_names(ast.parse(sources[path]).body) if path in sources else set()
        member = "." in name and not name.rsplit(".", 1)[1].startswith("test_")
        if member or (name != "*" and name not in names) or (name == "*" and path not in sources):
            found.append(f"{OVERRIDES}: `{entry}` names nothing locked in the base")
    for path in test_files:
        head = root / path
        if not head.is_file():
            if f"{path}::*" not in allowed:
                found.append(f"{path}: locked test file removed")
            continue
        base_body, head_body = ast.parse(sources[path]).body, ast.parse(head.read_text(encoding="utf-8")).body
        found += body_problems(path, base_body, head_body, allowed)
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


def helper_for_approval(stmt: ast.stmt, locked: set[str]) -> bool:
    """A new statement an approved helper may need: an import or a definition with only new, non-test names."""
    names = bound_names(stmt)
    plain = isinstance(
        stmt, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Assign)
    )
    return (
        plain
        and bool(names)
        and not any(name in locked or name.lower().startswith("test") or name in HOOKS for name in names)
        and not is_autouse_fixture(stmt)
        and not rebinds_indirectly(stmt)
    )


def with_approved(base_source: str, head_source: str, names: set[str]) -> str:
    """BASE's test file with each approved top-level statement replaced by the pull request's (or removed), and the
    pull request's new imports and helpers added after BASE's imports, so an approved helper finds what it uses."""
    lines, head_lines = base_source.splitlines(keepends=True), head_source.splitlines(keepends=True)
    base_body, head_body = ast.parse(base_source).body, ast.parse(head_source).body

    def span(stmt: ast.stmt) -> tuple[int, int]:
        decorators = [node.lineno for node in getattr(stmt, "decorator_list", [])]
        return min([stmt.lineno, *decorators]) - 1, stmt.end_lineno

    def text(stmt: ast.stmt) -> str:
        return "".join(head_lines[slice(*span(stmt))])

    newest = {name: stmt for stmt in head_body for name in bound_names(stmt)}
    locked = set(counts(base_body))
    edits = []
    for stmt in base_body:
        hit = [name for name in bound_names(stmt) if name in names]
        if hit:
            new = newest.get(hit[0])
            edits.append((*span(stmt), text(new) if new else ""))
    imports = [stmt.end_lineno for stmt in base_body if isinstance(stmt, (ast.Import, ast.ImportFrom))]
    added = [text(stmt) for stmt in head_body if helper_for_approval(stmt, locked)]
    at = max(imports, default=0)
    edits.append((at, at, "".join(f"\n{block}" for block in added)))
    for start, end, new_text in sorted(edits, key=lambda edit: (edit[0], edit[1]), reverse=True):
        lines[start:end] = [new_text]
    return "".join(lines)


def run_base_tests(base: str, root: Path) -> tuple[int, str]:
    """Run BASE's own test files against the pull request's other files; the exit code and pytest's last line."""
    allowed, _ = owner_allowed(root, base)
    files = base_test_files(root, base)
    if not any(path.endswith(".py") for path in files):
        return 0, "no locked test files"
    leave_out, patch = [], {}
    for entry in sorted(allowed):
        path, name = entry.split("::", 1)
        if name == "*":
            leave_out.append(f"--ignore={path}")
        elif name.rsplit(".", 1)[-1].startswith("test_"):
            leave_out.append(f"--deselect={path}::{name.replace('.', '::')}")
        else:
            patch.setdefault(path, set()).add(name)
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        for path in tracked(root):
            source = root / path
            if path.startswith("tests/") or path.rsplit("/", 1)[-1] in LEFT_OUT_OF_BASE_RUN or not source.is_file():
                continue
            (work / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, work / path)
        for path in [*files, "pyproject.toml"]:
            text = base_file(root, base, path)
            head = root / path
            if path in patch and head.is_file():
                text = with_approved(text, head.read_text(encoding="utf-8"), patch[path])
            (work / path).parent.mkdir(parents=True, exist_ok=True)
            (work / path).write_text(text, encoding="utf-8")
        # Some locked tests list the tracked files with git, so the folder is a git repository with every file added.
        git(work, "init", "-q")
        git(work, "add", "-A")
        env = {key: value for key, value in os.environ.items() if not key.startswith("PYTEST_")}
        report = Path(tempfile.mkdtemp()) / "base-run.xml"
        command = [sys.executable, "-m", "pytest", "-c", "pyproject.toml", "--rootdir", ".", "-p", "no:cacheprovider"]
        run = subprocess.run(
            [*command, f"--junitxml={report}", *leave_out, "tests"],
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    # A locked test that is skipped or expected to fail did not run: a skip that slipped into BASE is caught here.
    not_run = len(ElementTree.parse(report).getroot().findall(".//testcase/skipped")) if report.is_file() else 0
    shutil.rmtree(report.parent, ignore_errors=True)
    lines = run.stdout.strip().splitlines()
    summary = lines[-1] if lines else run.stderr.strip()
    # Exit code 5 is "no tests collected": fine only when owner approvals left every locked test out.
    passed = (run.returncode == 0 or (run.returncode == 5 and bool(leave_out))) and not not_run
    if not_run:
        summary += f"; locked tests not run: {not_run} skipped or expected to fail"
    return (0 if passed else 1), summary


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
