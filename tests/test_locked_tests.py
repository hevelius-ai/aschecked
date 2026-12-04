"""S7-84 checks of tools/locked_tests.py (owner, 4 Dec 2026; build loop 2.2). Written first and seen failing.

The script fails a pull request that changes a locked test: any top-level statement of a tests/*.py file in the base
branch. Each case builds a small git repository with a base commit, then edits the working tree as a pull request would.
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

import re

PHRASE = "fixed text"


def helper() -> str:
    return PHRASE


def test_one() -> None:
    # a comment
    assert re.search("fixed", helper())
'''

PYPROJECT = '[tool.pytest.ini_options]\ntestpaths = ["tests"]\naddopts = "-q"\n'


def load():
    spec = importlib.util.spec_from_file_location("locked_tests", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text(BASE_TEST, encoding="utf-8")
    (tmp_path / "tests" / "data.txt").write_text("not python\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    git(tmp_path, "init", "-q", "-b", "base")
    git(tmp_path, "add", "-A")
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "base")
    return tmp_path


def edit(repo: Path, old: str, new: str, name: str = "tests/test_a.py") -> None:
    path = repo / name
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def found(repo: Path) -> list[str]:
    problems, count = load().problems("base", repo)
    assert count == 1
    return problems


def test_s7_84_unchanged_passes(repo: Path) -> None:
    assert found(repo) == []


def test_s7_84_new_test_and_comment_change_pass(repo: Path) -> None:
    edit(repo, "# a comment", "# a reworded comment")
    (repo / "tests" / "test_a.py").write_text(
        (repo / "tests" / "test_a.py").read_text(encoding="utf-8")
        + "\n\nNEW_PHRASES = ('a',)\n\n\ndef test_two() -> None:\n    assert helper()\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_new.py").write_text("def test_new() -> None:\n    assert True\n", encoding="utf-8")
    assert found(repo) == []


def test_s7_84_changed_locked_test_fails(repo: Path) -> None:
    edit(repo, '    assert re.search("fixed", helper())', '    return\n    assert re.search("fixed", helper())')
    assert any("locked `test_one` changed" in line for line in found(repo))


def test_s7_84_changed_locked_constant_and_helper_fail(repo: Path) -> None:
    edit(repo, 'PHRASE = "fixed text"', 'PHRASE = "other"')
    edit(repo, "    return PHRASE", "    return PHRASE + ''")
    problems = found(repo)
    assert any("locked `PHRASE` changed" in line for line in problems)
    assert any("locked `helper` changed" in line for line in problems)


def test_s7_84_removed_locked_test_fails(repo: Path) -> None:
    edit(repo, 'def test_one() -> None:\n    # a comment\n    assert re.search("fixed", helper())\n', "")
    assert any("locked `test_one` removed" in line for line in found(repo))


def test_s7_84_redefined_locked_test_fails(repo: Path) -> None:
    # An addition only: a second definition later in the file replaces the locked one when Python loads it.
    edit(
        repo,
        '    assert re.search("fixed", helper())\n',
        '    assert re.search("fixed", helper())\n\n\ndef test_one() -> None:\n    pass\n',
    )
    problems = found(repo)
    assert any("`test_one` is defined more than once" in line for line in problems)


def test_s7_84_rebinding_by_import_or_augmented_assignment_fails(repo: Path) -> None:
    edit(repo, "import re\n", "import re\nfrom os import path as helper\n")
    edit(repo, 'PHRASE = "fixed text"\n', 'PHRASE = "fixed text"\nPHRASE += ""\n')
    problems = found(repo)
    assert any("locked `helper` changed" in line for line in problems)
    assert any("locked `PHRASE` changed" in line for line in problems)


def test_s7_84_module_level_skip_and_pytestmark_fail(repo: Path) -> None:
    edit(
        repo,
        "import re\n",
        "import re\nimport pytest\npytest.skip('x', allow_module_level=True)\npytestmark = [pytest.mark.skip]\n",
    )
    problems = found(repo)
    assert any("a new top-level statement that defines nothing" in line for line in problems)
    assert any("`pytestmark` marks every test in the file" in line for line in problems)


def test_s7_84_new_conftest_fails(repo: Path) -> None:
    (repo / "tests" / "conftest.py").write_text("collect_ignore = ['test_a.py']\n", encoding="utf-8")
    assert any("tests/conftest.py: a conftest.py can skip or change locked tests" in line for line in found(repo))


def test_s7_84_ignored_conftest_is_not_read(repo: Path) -> None:
    # A local virtual environment holds packages' own conftest files; only files git would track count.
    (repo / ".gitignore").write_text(".venv/\n", encoding="utf-8")
    (repo / ".venv").mkdir()
    (repo / ".venv" / "conftest.py").write_text("", encoding="utf-8")
    assert found(repo) == []


def test_s7_84_removed_test_file_fails(repo: Path) -> None:
    (repo / "tests" / "test_a.py").unlink()
    assert any("tests/test_a.py: locked test file removed" in line for line in found(repo))


def test_s7_84_pytest_settings_change_fails(repo: Path) -> None:
    edit(repo, 'addopts = "-q"', 'addopts = "-q --deselect tests/test_a.py::test_one"', name="pyproject.toml")
    assert any("the [tool.pytest] settings changed" in line for line in found(repo))


def test_s7_84_owner_listed_change_passes(repo: Path) -> None:
    edit(repo, 'PHRASE = "fixed text"', 'PHRASE = "new owner text"')
    (repo / "tests" / "test_a.py").write_text(
        (repo / "tests" / "test_a.py").read_text(encoding="utf-8") + "\n\nPHRASE = 'again'\n", encoding="utf-8"
    )
    (repo / "tests" / "locked-changes.txt").write_text(
        "# owner-approved changes to locked tests\n\ntests/test_a.py::PHRASE S7-99\n", encoding="utf-8"
    )
    assert found(repo) == []


def test_s7_84_owner_listed_removed_test_passes(repo: Path) -> None:
    edit(repo, 'def test_one() -> None:\n    # a comment\n    assert re.search("fixed", helper())\n', "")
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::test_one S7-99\n", encoding="utf-8")
    assert found(repo) == []


def test_s7_84_owner_listed_removed_file_passes(repo: Path) -> None:
    (repo / "tests" / "test_a.py").unlink()
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::* S7-99\n", encoding="utf-8")
    assert found(repo) == []


def test_s7_84_malformed_owner_line_fails(repo: Path) -> None:
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::PHRASE\nPHRASE S7-99\n", encoding="utf-8")
    problems = found(repo)
    assert sum("write `<path>::<name> <decision id>`" in line for line in problems) == 2


def test_s7_84_main_compares_with_the_pull_request_base(repo: Path, monkeypatch, capsys) -> None:
    git(repo, "update-ref", "refs/remotes/origin/base", "HEAD")
    module = load()
    monkeypatch.setattr(module, "ROOT", repo)
    monkeypatch.setenv("GITHUB_BASE_REF", "base")
    assert module.main([]) == 0
    assert "locked tests: 1 test files in origin/base, 0 problems" in capsys.readouterr().out
    edit(repo, 'PHRASE = "fixed text"', 'PHRASE = "other"')
    assert module.main(["base"]) == 1
    out = capsys.readouterr().out
    assert "locked `PHRASE` changed" in out and "1 problems" in out


def test_s7_84_main_without_a_base_says_so(monkeypatch, capsys) -> None:
    monkeypatch.setenv("GITHUB_BASE_REF", "")
    assert load().main([]) == 0
    assert "not a pull request and no base given; nothing to compare" in capsys.readouterr().out


def test_s7_84_unreadable_base_fails(repo: Path, monkeypatch, capsys) -> None:
    module = load()
    monkeypatch.setattr(module, "ROOT", repo)
    assert module.main(["no-such-branch"]) == 1
    assert "locked tests: cannot read no-such-branch" in capsys.readouterr().out


def test_s7_84_runs_as_a_script(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_BASE_REF", "")
    monkeypatch.setattr(sys, "argv", [str(SCRIPT)])
    with pytest.raises(SystemExit) as stop:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stop.value.code == 0


def test_s7_84_ci_runs_the_check_in_the_required_test_job() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    test_job = ci.split("\n  test:\n", 1)[1].split("\n  history:\n", 1)[0]
    assert "fetch-depth: 0" in test_job
    assert "run: python tools/locked_tests.py" in test_job
    # The base branch comes from the runner's environment, never from `${{ }}` text inside the run line.
    assert "GITHUB_BASE_REF" not in ci and "github.base_ref" not in ci
