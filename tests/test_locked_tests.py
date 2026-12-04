"""S7-84 checks of tools/locked_tests.py (owner, 4 Dec 2026; build loop 2.2). Written first and seen failing.

The script fails a pull request that changes a locked test (any top-level statement of a tests/*.py file in the base
branch), and runs the base branch's own test files against the pull request's product files, so an addition that skips
or replaces a locked test cannot make it pass. Each case builds a small git repository with a base commit, then edits
the working tree as a pull request would. Reworked in PR #13 review round 1 (HIGH 1 and 2, MEDIUM 3 to 5).
"""

import importlib.util
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "locked_tests.py"

BASE_TEST = '''"""Locked checks."""

import os
import os.path
from pathlib import Path

PHRASE = "fixed text"


def helper() -> str:
    return (Path(__file__).resolve().parent.parent / "product.txt").read_text(encoding="utf-8")


def test_one() -> None:
    # a comment
    assert PHRASE in helper()


class TestGroup:
    def test_inside(self) -> None:
        assert os.path.sep
'''

PYPROJECT = '[tool.pytest.ini_options]\ntestpaths = ["tests"]\naddopts = "-q"\n'


def load():
    spec = importlib.util.spec_from_file_location("locked_tests", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def commit(root: Path, message: str) -> None:
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", message)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text(BASE_TEST, encoding="utf-8")
    (tmp_path / "tests" / "data.txt").write_text("not python\n", encoding="utf-8")
    (tmp_path / "product.txt").write_text("the fixed text of the product\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".venv/\n", encoding="utf-8")
    git(tmp_path, "init", "-q", "-b", "base")
    commit(tmp_path, "base")
    return tmp_path


def edit(repo: Path, old: str, new: str, name: str = "tests/test_a.py") -> None:
    path = repo / name
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def append(repo: Path, text: str, name: str = "tests/test_a.py") -> None:
    path = repo / name
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def found(repo: Path) -> list[str]:
    problems, count = load().static_problems("base", repo)
    assert count == 1
    return problems


def base_run(repo: Path) -> int:
    return load().run_base_tests("base", repo)[0]


# The static check: what changed in the locked files.


def test_s7_84_unchanged_passes(repo: Path) -> None:
    # Round 1 MEDIUM 5: `import os` and `import os.path` both bind `os` in an unchanged file.
    assert found(repo) == []


def test_s7_84_new_test_and_comment_change_pass(repo: Path) -> None:
    edit(repo, "# a comment", "# a reworded comment")
    append(repo, "\n\nNEW_PHRASES = ('a',)\n\n\ndef test_two() -> None:\n    assert helper()\n")
    (repo / "tests" / "test_new.py").write_text("def test_new() -> None:\n    assert True\n", encoding="utf-8")
    assert found(repo) == []


def test_s7_84_changed_locked_test_fails(repo: Path) -> None:
    edit(repo, "    assert PHRASE in helper()", "    return\n    assert PHRASE in helper()")
    assert any("locked `test_one` changed" in line for line in found(repo))


def test_s7_84_changed_locked_constant_and_helper_fail(repo: Path) -> None:
    edit(repo, 'PHRASE = "fixed text"', 'PHRASE = "other"')
    edit(repo, '.read_text(encoding="utf-8")', '.read_text(encoding="utf-8") + PHRASE')
    problems = found(repo)
    assert any("locked `PHRASE` changed" in line for line in problems)
    assert any("locked `helper` changed" in line for line in problems)


def test_s7_84_removed_locked_test_fails(repo: Path) -> None:
    edit(repo, "def test_one() -> None:\n    # a comment\n    assert PHRASE in helper()\n", "")
    assert any("locked `test_one` removed" in line for line in found(repo))


def test_s7_84_redefined_locked_test_fails(repo: Path) -> None:
    # An addition only: a second definition later in the file replaces the locked one when Python loads it.
    append(repo, "\n\ndef test_one() -> None:\n    pass\n")
    assert any("locked `test_one` changed" in line for line in found(repo))
    # A new name defined twice: the second hides the first.
    append(repo, "\n\ndef test_new() -> None:\n    pass\n\n\ndef test_new() -> None:\n    assert True\n")
    assert any("`test_new` is defined more than once" in line for line in found(repo))


def test_s7_84_rebinding_by_import_or_augmented_assignment_fails(repo: Path) -> None:
    append(repo, "\nfrom os import path as helper\nPHRASE += ''\n")
    problems = found(repo)
    assert any("locked `helper` changed" in line for line in problems)
    assert any("locked `PHRASE` changed" in line for line in problems)


def test_s7_84_module_level_skip_and_pytestmark_fail(repo: Path) -> None:
    append(repo, "\nimport pytest\npytest.skip('x', allow_module_level=True)\npytestmark = [pytest.mark.skip]\n")
    problems = found(repo)
    assert any("a new top-level statement that defines nothing" in line for line in problems)
    assert any("`pytestmark` marks every test in the file" in line for line in problems)


def test_s7_84_new_method_in_a_locked_class_is_a_named_limit(repo: Path) -> None:
    # Known limit (round 1 MEDIUM 5): a class is compared whole, so a new method reads as a change to the class.
    edit(
        repo,
        "        assert os.path.sep\n",
        "        assert os.path.sep\n\n    def test_new(self) -> None:\n        pass\n",
    )
    assert any("locked `TestGroup` changed" in line for line in found(repo))


def test_s7_84_new_conftest_and_pytest_ini_fail(repo: Path) -> None:
    # Round 1 HIGH 2: pytest reads its settings from pytest.ini, tox.ini or setup.cfg before pyproject.toml.
    (repo / "tests" / "conftest.py").write_text("collect_ignore = ['test_a.py']\n", encoding="utf-8")
    (repo / "pytest.ini").write_text("[pytest]\naddopts = -k 'not test_one'\n", encoding="utf-8")
    problems = found(repo)
    assert any("tests/conftest.py: a conftest.py can skip or change locked tests" in line for line in problems)
    assert any("pytest.ini: a pytest settings file other than pyproject.toml" in line for line in problems)


def test_s7_84_ignored_files_are_not_read(repo: Path) -> None:
    # A local virtual environment holds packages' own conftest files; only files git would track count.
    (repo / ".venv").mkdir()
    (repo / ".venv" / "conftest.py").write_text("", encoding="utf-8")
    assert found(repo) == []


def test_s7_84_removed_test_file_fails(repo: Path) -> None:
    (repo / "tests" / "test_a.py").unlink()
    assert any("tests/test_a.py: locked test file removed" in line for line in found(repo))


def test_s7_84_pytest_settings_change_fails(repo: Path) -> None:
    edit(repo, 'addopts = "-q"', 'addopts = "-q --deselect tests/test_a.py::test_one"', name="pyproject.toml")
    assert any("the [tool.pytest] settings changed" in line for line in found(repo))


# Owner-approved changes, listed in tests/locked-changes.txt; round 1 MEDIUM 4: a line counts only in the pull request
# that adds it.


def test_s7_84_owner_listed_change_passes(repo: Path) -> None:
    edit(repo, 'PHRASE = "fixed text"', 'PHRASE = "new owner text"')
    append(repo, "\n\nPHRASE = 'again'\n")
    (repo / "tests" / "locked-changes.txt").write_text(
        "# approved\n\ntests/test_a.py::PHRASE S7-99\n", encoding="utf-8"
    )
    assert found(repo) == []


def test_s7_84_owner_listed_removals_pass(repo: Path) -> None:
    edit(repo, "def test_one() -> None:\n    # a comment\n    assert PHRASE in helper()\n", "")
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::test_one S7-99\n", encoding="utf-8")
    assert found(repo) == []
    (repo / "tests" / "test_a.py").unlink()
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::* S7-99\n", encoding="utf-8")
    assert found(repo) == []


def test_s7_84_an_approval_expires_after_its_pull_request(repo: Path) -> None:
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::PHRASE S7-99\n", encoding="utf-8")
    commit(repo, "approval merged")  # the repository is on branch `base`, so the approval is now in the base
    edit(repo, 'PHRASE = "fixed text"', 'PHRASE = "later change"')
    assert any("locked `PHRASE` changed" in line for line in found(repo))


def test_s7_84_malformed_owner_line_fails(repo: Path) -> None:
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::PHRASE\nPHRASE S7-99\n", encoding="utf-8")
    assert sum("write `<path>::<name> <decision id>`" in line for line in found(repo)) == 2


# The base run: the base branch's own test files, run against the pull request's product files (round 1 HIGH 1, 2).


def test_s7_84_base_tests_pass_on_an_unchanged_product(repo: Path) -> None:
    assert base_run(repo) == 0


def test_s7_84_skips_and_settings_added_by_the_pull_request_do_not_count(repo: Path) -> None:
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    # Each of these makes the pull request's own run skip or drop test_one; the base run ignores them all.
    append(repo, "\nimport pytest\n_skip = pytest.skip('x', allow_module_level=True)\n")
    (repo / "tests" / "conftest.py").write_text("collect_ignore = ['test_a.py']\n", encoding="utf-8")
    (repo / "pytest.ini").write_text("[pytest]\naddopts = -k 'not test_one'\n", encoding="utf-8")
    assert base_run(repo) == 1


def test_s7_84_base_run_clears_pytest_settings_from_the_environment(repo: Path, monkeypatch) -> None:
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k not_test_one")
    assert base_run(repo) == 1


def test_s7_84_base_run_leaves_out_owner_approved_tests(repo: Path) -> None:
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::test_one S7-99\n", encoding="utf-8")
    assert base_run(repo) == 0
    # An approved change to a helper or constant leaves out the whole file's base run, in that pull request only.
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::PHRASE S7-99\n", encoding="utf-8")
    assert base_run(repo) == 0


def test_s7_84_base_run_with_no_test_files_passes(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    git(tmp_path, "init", "-q", "-b", "base")
    commit(tmp_path, "base")
    assert load().run_base_tests("base", tmp_path) == (0, "no locked test files")


# The command.


def test_s7_84_main_compares_with_the_given_base(repo: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(repo)
    assert load().main(["base"]) == 0
    out = capsys.readouterr().out
    assert "locked tests: 1 test files in base, 0 problems; base tests passed" in out
    edit(repo, 'PHRASE = "fixed text"', 'PHRASE = "other"')
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    assert load().main(["base"]) == 1
    out = capsys.readouterr().out
    assert "locked `PHRASE` changed" in out and "1 problems; base tests failed" in out


def test_s7_84_main_without_a_base_says_so(capsys) -> None:
    assert load().main([]) == 0
    assert "not a pull request and no base given; nothing to compare" in capsys.readouterr().out


def test_s7_84_unreadable_base_fails(repo: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(repo)
    assert load().main(["no-such-branch"]) == 1
    assert "locked tests: cannot read no-such-branch" in capsys.readouterr().out


def test_s7_84_runs_as_a_script(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", [str(SCRIPT)])
    with pytest.raises(SystemExit) as stop:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stop.value.code == 0


def test_s7_84_ci_runs_the_base_branch_checker_in_the_required_test_job() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    test_job = ci.split("\n  test:\n", 1)[1].split("\n  history:\n", 1)[0]
    assert "fetch-depth: 0" in test_job
    step = test_job.split("- name: Locked tests unchanged", 1)[1]
    assert "shell: bash" in step
    # Round 1 MEDIUM 3: the base branch's copy of the checker runs when the base has one.
    assert 'git show "origin/$GITHUB_BASE_REF:tools/locked_tests.py" > "$RUNNER_TEMP/locked_tests.py"' in step
    assert 'python "$checker" "origin/$GITHUB_BASE_REF"' in step
    # The base branch comes from the runner's environment, never from `${{ }}` text inside the step.
    assert "${{" not in step and "github.base_ref" not in ci
