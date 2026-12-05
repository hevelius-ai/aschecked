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
   New statements in a locked file that change which tests pytest collects or what they see are refused too:
   `__test__`, `pytest_plugins`, a constructor in a locked test class, a fixture inside a locked class, an autouse
   fixture. New test files are not read (see the known limit).
2. Whether every locked test ran and passed: the outcome, not a list of ways to defeat a test. The locked tests are
   listed from BASE's code (each `test*` function and each `test*` method of a `Test*` class in a `test_*.py` or
   `*_test.py` file), and each must appear as passed, with no failure, error or skip, in pytest's JUnit report of two
   runs. A passed entry means pytest reported a pass (see the known limit). The base run runs BASE's own test files
   in a fresh git folder holding the pull request's other tracked files but no conftest.py or pytest settings file,
   so no test file the pull request adds or changes is in it. The head
   run runs the pull request's own copies of those files in its checkout, so an addition that stops a locked test
   from being collected fails in the pull request that adds it. Both run pytest isolated (`python -I`, so no file the
   pull request adds can replace pytest or load before it), with BASE's pyproject.toml as its only settings file, no
   conftest.py, and no PYTEST_ variable. A missing report fails, and so does a BASE that sets its own python_files,
   python_classes or python_functions, as its locked tests could not be listed.

A change the owner approved is listed in tests/locked-changes.txt, one per line, as `<path>::<name> <decision id>`:
a top-level name, `Class.test_method`, or `<path>::*` for a removed file. A line counts only in the pull request that
adds it, and must name something locked in BASE. An approved test is left out of both runs; an approved helper,
constant or class is run in its new form (or left out, if removed) inside the base tests, with the new statements it
uses (directly or through each other) placed just before it, and nothing else changes.

Known limit (owner decisions S7-84 D14, D16 and D18): code loaded into pytest's process can change what a locked test
sees or forge its result, and no outcome a test report shows can prove otherwise. That covers a plugin a new test file
loads (test_s7_84_known_limit_a_new_test_file_loads_a_plugin), product code a locked test imports
(test_s7_84_known_limit_product_code_that_rewrites_pytests_reports) and a new `pytest_generate_tests` that feeds a
locked test other values (test_s7_84_known_limit_code_that_changes_what_a_locked_test_receives). The common forms in a
locked file are refused above; every review reads test and product changes for the rest.
"""

import ast
import fnmatch
import os
import shutil
import subprocess
import symtable
import sys
import tempfile
import tomllib
from pathlib import Path
from xml.etree import ElementTree

OVERRIDES = "tests/locked-changes.txt"
SETTINGS_FILES = {"pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "tox.ini", "setup.cfg"}
LEFT_OUT_OF_BASE_RUN = SETTINGS_FILES | {"pyproject.toml", "conftest.py"}
TEST_FILES = ("test_*.py", "*_test.py")
COLLECTION_SETTINGS = ("python_files", "python_classes", "python_functions")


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
    """A function under a decorator call, or a name bound to a call, with `autouse=` set to anything but a false
    constant (`_auto = pytest.fixture(autouse=True)` makes an alias used as a decorator later)."""
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
        calls = [dec for dec in stmt.decorator_list if isinstance(dec, ast.Call)]
    elif isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Call):
        calls = [stmt.value]
    else:
        return False
    keywords = [k for dec in calls for k in dec.keywords if k.arg == "autouse"]
    return any(not (isinstance(k.value, ast.Constant) and not k.value.value) for k in keywords)


def is_fixture(stmt: ast.stmt) -> bool:
    """A function under a decorator named `fixture`, called or not (`@pytest.fixture`, `@fixture(scope=...)`)."""
    decorators = getattr(stmt, "decorator_list", [])
    targets = [dec.func if isinstance(dec, ast.Call) else dec for dec in decorators]
    return any(getattr(target, "attr", getattr(target, "id", "")) == "fixture" for target in targets)


def collection_problems(line: str, stmt: ast.stmt, name: str, full: str, prefix: str) -> list[str]:
    """A new statement that changes which tests pytest collects or what a locked class's tests see."""
    if name == "__test__":
        return [f"{line}: a new `{full}` changes which tests pytest collects"]
    if name == "pytest_plugins":
        return [f"{line}: `{full}` loads plugin code"]
    if prefix and name == "__init__" and prefix.split(".")[-2].startswith("Test"):
        return [f"{line}: a constructor in locked test class `{prefix[:-1]}` stops pytest collecting it"]
    if prefix and is_fixture(stmt):
        return [f"{line}: a new fixture `{full}` inside a locked class"]
    return []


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
            problems += collection_problems(line, stmt, name, full, prefix)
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
    future = isinstance(stmt, ast.ImportFrom) and stmt.module == "__future__"
    return (
        plain
        and bool(names)
        and not future
        and not any(name in locked or name.lower().startswith("test") or name in HOOKS for name in names)
        and not any(name.startswith(("__", "pytest_")) for name in names)
        and not is_autouse_fixture(stmt)
        and not is_fixture(stmt)
        and not rebinds_indirectly(stmt)
    )


def module_reads(source: str) -> set[str]:
    """The names a top-level statement reads from its module, from Python's symbol table: names read at the top level,
    names a function body reads that are not its own locals or arguments (owner decision S7-84 D17A), and every name a
    class body reads, since a class body reads the module's name until it assigns its own (`FILE = FILE`)."""
    names: set[str] = set()

    def walk(table: symtable.SymbolTable) -> None:
        kind = table.get_type()  # a string in Python 3.12, a string enum from 3.13
        reads_module = kind in ("module", "class")
        names.update(
            s.get_name() for s in table.get_symbols() if (s.is_referenced() if reads_module else s.is_global())
        )
        for child in table.get_children():
            walk(child)

    walk(symtable.symtable(source, "<locked>", "exec"))
    return names


def with_approved(base_source: str, head_source: str, names: set[str]) -> str:
    """BASE's test file with each approved top-level statement replaced by the pull request's (or removed), and the
    pull request's new imports and helpers placed just before the first approved statement, so an approved helper
    finds what it uses and they find BASE's constants above them."""
    lines, head_lines = base_source.splitlines(keepends=True), head_source.splitlines(keepends=True)
    base_body, head_body = ast.parse(base_source).body, ast.parse(head_source).body

    def span(stmt: ast.stmt) -> tuple[int, int]:
        decorators = [node.lineno for node in getattr(stmt, "decorator_list", [])]
        return min([stmt.lineno, *decorators]) - 1, stmt.end_lineno

    def text(stmt: ast.stmt) -> str:
        return "".join(head_lines[slice(*span(stmt))])

    newest = {name: stmt for stmt in head_body for name in bound_names(stmt)}
    locked = set(counts(base_body))
    edits, approved = [], []
    for stmt in base_body:
        hit = [name for name in bound_names(stmt) if name in names]
        if hit:
            new = newest.get(hit[0])
            edits.append((*span(stmt), text(new) if new else ""))
            approved += [new] if new else []
    # Only the new statements the approved ones use, directly or through each other, come in: an unused statement that
    # runs code when the file loads stays out of the base run.
    candidates = [stmt for stmt in head_body if helper_for_approval(stmt, locked)]
    used = set().union(*(module_reads(text(stmt)) for stmt in approved))
    chosen: list[ast.stmt] = []
    while True:
        more = [stmt for stmt in candidates if stmt not in chosen and used & set(bound_names(stmt))]
        if not more:
            break
        chosen += more
        used |= set().union(*(module_reads(text(stmt)) for stmt in more))
    added = [text(stmt) for stmt in candidates if stmt in chosen]
    at = min((start for start, _, _ in edits), default=len(lines))
    edits.append((at, at, "".join(f"{block}\n\n" for block in added)))
    for start, end, new_text in sorted(edits, key=lambda edit: (edit[0], edit[1]), reverse=True):
        lines[start:end] = [new_text]
    return "".join(lines)


def approvals(root: Path, base: str) -> tuple[list[str], dict[str, set[str]], set[str]]:
    """What the owner approved, as pytest arguments that leave approved tests and files out, the approved helpers to
    patch per file, and the ids of the tests and files left out."""
    allowed, _ = owner_allowed(root, base)
    leave_out, patch, skip = [], {}, set()
    for entry in sorted(allowed):
        path, name = entry.split("::", 1)
        if name == "*":
            leave_out.append(f"--ignore={path}")
            skip.add(path)
        elif name.rsplit(".", 1)[-1].startswith("test_"):
            test = f"{path}::{name.replace('.', '::')}"
            leave_out.append(f"--deselect={test}")
            skip.add(test)
        else:
            patch.setdefault(path, set()).add(name)
    return leave_out, patch, skip


def tests_in(path: str, source: str) -> dict[tuple[str, str], str]:
    """The tests pytest collects from a file under its default names: (JUnit classname, test name) -> test id."""
    found = {}

    def walk(body: list[ast.stmt], classname: str, test_id: str) -> None:
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and stmt.name.startswith("test"):
                found[(classname, stmt.name)] = f"{test_id}::{stmt.name}"
            elif isinstance(stmt, ast.ClassDef) and stmt.name.startswith("Test"):
                walk(stmt.body, f"{classname}.{stmt.name}", f"{test_id}::{stmt.name}")

    walk(ast.parse(source).body, path.removesuffix(".py").replace("/", "."), path)
    return found


def locked_tests(root: Path, base: str, skip: set[str]) -> dict[tuple[str, str], str]:
    """Every locked test: each test in BASE's test files, less the tests and files the owner approved."""
    expected = {}
    for path in base_test_files(root, base):
        name = path.rsplit("/", 1)[-1]
        if path in skip or not any(fnmatch.fnmatch(name, pattern) for pattern in TEST_FILES):
            continue
        for key, test_id in tests_in(path, base_file(root, base, path)).items():
            if test_id not in skip:
                expected[key] = test_id
    return expected


def custom_collection(pyproject: str) -> str:
    """The first pytest setting in BASE that changes which names pytest collects, or ""."""
    settings = pytest_settings(pyproject) or {}
    tables = [settings, settings.get("ini_options", {})]
    names = [name for name in COLLECTION_SETTINGS for table in tables if name in table]
    return names[0] if names else ""


def did_not_pass(report: Path, expected: dict[tuple[str, str], str]) -> list[str]:
    """The locked tests the JUnit report does not show as passed: absent, failed, errored or skipped (an expected
    failure is a skip there). A test run more than once, as with parametrize, must pass every time."""
    passed: dict[tuple[str, str], bool] = {}
    if report.is_file():
        for case in ElementTree.parse(report).getroot().iter("testcase"):
            key = (case.get("classname", ""), case.get("name", "").split("[", 1)[0])
            clean = not any(child.tag in ("failure", "error", "skipped") for child in case)
            passed[key] = passed.get(key, True) and clean
    return [test_id for key, test_id in sorted(expected.items()) if not passed.get(key, False)]


def run_pytest(work: Path, settings: str, args: list[str], expected: dict[tuple[str, str], str]) -> tuple[int, str]:
    """Run pytest in a folder with BASE's settings only and check the outcome: every locked test passed."""
    folder = Path(tempfile.mkdtemp())
    (folder / "pyproject.toml").write_text(settings, encoding="utf-8")
    report = folder / "report.xml"
    env = {key: value for key, value in os.environ.items() if not key.startswith("PYTEST_")}
    # Isolated (-I): the folder pytest starts in is not on the import path, so no file the pull request adds (a
    # pytest.py, a sitecustomize.py) can run in place of pytest or before it. -B: no bytecode written in the checkout
    # (-I ignores PYTHONDONTWRITEBYTECODE).
    command = [sys.executable, "-I", "-B", "-m", "pytest", "-c", str(folder / "pyproject.toml"), "--rootdir", "."]
    run = subprocess.run(
        [*command, "-p", "no:cacheprovider", "--noconftest", f"--junitxml={report}", *args],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    missing = did_not_pass(report, expected)
    shutil.rmtree(folder, ignore_errors=True)
    summary = ["pytest printed nothing", *(run.stdout.strip() or run.stderr.strip()).splitlines()][-1]
    if missing:
        listed = ", ".join(missing[:5]) + (", ..." if len(missing) > 5 else "")
        return 1, f"{summary}; locked tests that did not pass: {len(missing)} of {len(expected)} ({listed})"
    # Exit code 5 is "no tests collected": fine only when no locked test is left to run.
    return (0 if run.returncode in (0, 5) else 1), f"{summary}; {len(expected)} locked tests passed"


def run_base_tests(base: str, root: Path) -> tuple[int, str]:
    """Run BASE's own test files against the pull request's other files; the exit code and a summary."""
    files = base_test_files(root, base)
    if not any(path.endswith(".py") for path in files):
        return 0, "no locked test files"
    settings = base_file(root, base, "pyproject.toml")
    custom = custom_collection(settings)
    if custom:
        return 1, f"the base sets its own {custom}, so its locked tests cannot be listed"
    leave_out, patch, skip = approvals(root, base)
    expected = locked_tests(root, base, skip)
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
        return run_pytest(work, settings, [*leave_out, "tests"], expected)


def run_head_tests(base: str, root: Path) -> tuple[int, str]:
    """Run the pull request's own copies of BASE's test files in its checkout, with BASE's settings."""
    settings = base_file(root, base, "pyproject.toml")
    custom = custom_collection(settings)
    if custom:
        return 1, f"the base sets its own {custom}, so its locked tests cannot be listed"
    leave_out, _, skip = approvals(root, base)
    expected = locked_tests(root, base, skip)
    if not expected:
        return 0, "no locked tests left to run"
    files = sorted({test_id.split("::", 1)[0] for test_id in expected.values()})
    # A locked file the pull request removed without approval is a missing argument: pytest stops, and every locked
    # test fails the outcome check.
    return run_pytest(root, settings, [*leave_out, *files], expected)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print("locked tests: not a pull request and no base given; nothing to compare")
        return 0
    base, root = args[0], Path.cwd()
    try:
        found, count = static_problems(base, root)
        code, summary = run_base_tests(base, root)
        head_code, head_summary = run_head_tests(base, root)
    except (subprocess.CalledProcessError, SyntaxError, tomllib.TOMLDecodeError) as error:
        print(f"locked tests: cannot read {base}: {error}")
        return 1
    for line in found:
        print(line)
    print(f"base tests: {summary}")
    print(f"head tests: {head_summary}")
    verdicts = ["passed" if result == 0 else "failed" for result in (code, head_code)]
    print(
        f"locked tests: {count} test files in {base}, {len(found)} problems; "
        f"base tests {verdicts[0]}; head tests {verdicts[1]}"
    )
    return 1 if found or code or head_code else 0


if __name__ == "__main__":
    sys.exit(main())
