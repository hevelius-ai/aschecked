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


def test_s7_84_new_method_in_a_locked_class_passes(repo: Path) -> None:
    # Round 2 MEDIUM 3: a class is compared member by member, so a new test method is a new test.
    edit(
        repo,
        "        assert os.path.sep\n",
        "        assert os.path.sep\n\n    def test_new(self) -> None:\n        pass\n",
    )
    assert found(repo) == []


def test_s7_84_changed_method_or_class_header_fails(repo: Path) -> None:
    edit(repo, "        assert os.path.sep\n", "        return\n")
    assert any("locked `TestGroup.test_inside` changed" in line for line in found(repo))
    edit(repo, "class TestGroup:", "import pytest\n\n\n@pytest.mark.skip\nclass TestGroup:")
    assert any("locked `TestGroup` changed" in line for line in found(repo))


def test_s7_84_new_statements_inside_a_locked_class_fail(repo: Path) -> None:
    edit(
        repo,
        "        assert os.path.sep\n",
        "        assert os.path.sep\n\n    pytestmark = []\n    print('x')\n\n"
        "    def test_inside(self) -> None:\n        pass\n",
    )
    problems = found(repo)
    assert any("`TestGroup.pytestmark` marks every test in the class" in line for line in problems)
    assert any("a new statement in `TestGroup` that defines nothing" in line for line in problems)
    assert any("locked `TestGroup.test_inside` changed" in line for line in problems)


SETTINGS_FILES = ("pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "tox.ini", "setup.cfg")


def test_s7_84_new_conftest_and_pytest_settings_files_fail(repo: Path) -> None:
    # Round 1 HIGH 2 and round 2 HIGH 1: pytest 9.2 reads pytest.toml, .pytest.toml, pytest.ini and .pytest.ini before
    # pyproject.toml, and tox.ini and setup.cfg after it; a new one of any of them is refused.
    (repo / "tests" / "conftest.py").write_text("collect_ignore = ['test_a.py']\n", encoding="utf-8")
    for name in SETTINGS_FILES:
        (repo / name).write_text("[pytest]\naddopts = -k 'not test_one'\n", encoding="utf-8")
    problems = found(repo)
    assert any("tests/conftest.py: a conftest.py can skip or change locked tests" in line for line in problems)
    for name in SETTINGS_FILES:
        assert any(f"{name}: a pytest settings file other than pyproject.toml" in line for line in problems), name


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


def test_s7_84_an_approval_must_name_something_locked(repo: Path) -> None:
    # Round 2 MEDIUM 2: an approval of a name the base does not lock unlocks nothing and is refused.
    (repo / "tests" / "locked-changes.txt").write_text(
        "tests/test_a.py::nothing S7-99\ntests/other.py::test_x S7-99\n", encoding="utf-8"
    )
    problems = found(repo)
    assert any("`tests/test_a.py::nothing` names nothing locked in the base" in line for line in problems)
    assert any("`tests/other.py::test_x` names nothing locked in the base" in line for line in problems)


def test_s7_84_a_class_member_approval_is_for_tests_only(repo: Path) -> None:
    edit(repo, "        assert os.path.sep\n", "        assert os.sep\n")
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::TestGroup.test_inside S7-99\n", "utf-8")
    assert found(repo) == []
    append(repo, "")
    edit(repo, "class TestGroup:\n", "class TestGroup:\n    LIMIT = 1\n\n")
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::TestGroup.LIMIT S7-99\n", "utf-8")
    assert any("`tests/test_a.py::TestGroup.LIMIT` names nothing locked in the base" in line for line in found(repo))


# The base run: the base branch's own test files, run against the pull request's product files (round 1 HIGH 1, 2).


def test_s7_84_base_tests_pass_on_an_unchanged_product(repo: Path) -> None:
    assert base_run(repo) == 0


def test_s7_84_skips_and_settings_added_by_the_pull_request_do_not_count(repo: Path) -> None:
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    # Each of these makes the pull request's own run skip or drop test_one; the base run ignores them all.
    append(repo, "\nimport pytest\n_skip = pytest.skip('x', allow_module_level=True)\n")
    (repo / "tests" / "conftest.py").write_text("collect_ignore = ['test_a.py']\n", encoding="utf-8")
    # Round 2 HIGH 1: a valid pytest.toml, which pytest 9.2 reads before pyproject.toml.
    (repo / "pytest.toml").write_text('[pytest]\naddopts = ["--deselect=tests/test_a.py::test_one"]\n', "utf-8")
    code, summary = load().run_base_tests("base", repo)
    assert code == 1 and "1 failed, 1 passed" in summary, summary
    for name in SETTINGS_FILES[1:]:
        (repo / name).write_text("[pytest]\naddopts = -k 'not test_one'\n", encoding="utf-8")
    code, summary = load().run_base_tests("base", repo)
    assert code == 1 and "1 failed, 1 passed" in summary, summary


def test_s7_84_base_run_clears_pytest_settings_from_the_environment(repo: Path, monkeypatch) -> None:
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k not_test_one")
    assert base_run(repo) == 1


def test_s7_84_base_run_leaves_out_owner_approved_tests(repo: Path) -> None:
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::test_one S7-99\n", encoding="utf-8")
    assert base_run(repo) == 0
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::TestGroup.test_inside S7-99\n", "utf-8")
    assert base_run(repo) == 1


def test_s7_84_base_run_uses_an_approved_helper_and_nothing_else(repo: Path) -> None:
    # Round 2 MEDIUM 2: an approved helper or constant is run in its new form inside the base tests; the rest of the
    # file stays locked, so a skip added beside the approval does not count.
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    (repo / "product2.txt").write_text("still the fixed text\n", encoding="utf-8")
    edit(repo, '/ "product.txt")', '/ "product2.txt")')
    append(repo, "\nimport pytest\n\n\n@pytest.fixture(autouse=True)\ndef _skip_all() -> None:\n    pytest.skip('x')\n")
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::helper S7-99\n", encoding="utf-8")
    assert base_run(repo) == 0
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::PHRASE S7-99\n", encoding="utf-8")
    assert base_run(repo) == 1


def test_s7_84_base_run_with_an_approved_removal(repo: Path) -> None:
    edit(repo, 'PHRASE = "fixed text"\n', "")
    edit(repo, "    assert PHRASE in helper()", '    assert "fixed" in helper()')
    (repo / "tests" / "locked-changes.txt").write_text(
        "tests/test_a.py::PHRASE S7-99\ntests/test_a.py::test_one S7-99\n", encoding="utf-8"
    )
    assert found(repo) == []
    # The base test_one is left out; the removed PHRASE is removed from the base file too.
    assert base_run(repo) == 0
    (repo / "tests" / "test_a.py").unlink()
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::* S7-99\n", encoding="utf-8")
    assert base_run(repo) == 0


def test_s7_84_base_run_with_no_test_files_passes(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    git(tmp_path, "init", "-q", "-b", "base")
    commit(tmp_path, "base")
    assert load().run_base_tests("base", tmp_path) == (0, "no locked test files")


# Round 3 HIGH 1 and MEDIUM 2 (owner D7A, 4 Dec 2026): an addition that skips or replaces locked tests is refused when
# it is added, and the base run fails on any skipped locked test, so one that slipped in earlier is caught next time.


def test_s7_84_new_skip_fixtures_and_hooks_fail(repo: Path) -> None:
    append(
        repo,
        "\nimport pytest\n\n\n@pytest.fixture(autouse=True)\ndef _skip_slow() -> None:\n    pytest.skip('slow')\n"
        "\n\ndef setup_module() -> None:\n    pass\n",
    )
    edit(repo, "class TestGroup:\n", "class TestGroup:\n    def setup_method(self) -> None:\n        pass\n\n")
    problems = found(repo)
    assert any("a new autouse fixture `_skip_slow` runs around every test" in line for line in problems)
    assert any("a new setup or teardown hook `setup_module`" in line for line in problems)
    assert any("a new setup or teardown hook `TestGroup.setup_method`" in line for line in problems)


def test_s7_84_indirect_rebinding_fails(repo: Path) -> None:
    append(
        repo,
        "\nglobals()['test_one'] = lambda: None\n_X = (test_one := lambda: None)\n"
        "import sys\nsys.modules[__name__].test_one = None\n",
    )
    problems = found(repo)
    assert sum("a new statement that rebinds names indirectly" in line for line in problems) == 3


def test_s7_84_second_definition_of_a_locked_class_fails(repo: Path) -> None:
    append(repo, "\n\nclass TestGroup:\n    def test_inside(self) -> None:\n        assert os.path.sep\n")
    assert any("locked `TestGroup` is defined more than once" in line for line in found(repo))


def commit_base(repo: Path, extra: str) -> None:
    append(repo, extra)
    commit(repo, "a skip that slipped into the base")  # the repository is on branch `base`


def test_s7_84_base_run_fails_on_a_skipped_locked_test(repo: Path) -> None:
    commit_base(
        repo, "\nimport pytest\n\n\n@pytest.fixture(autouse=True)\ndef _skip_all() -> None:\n    pytest.skip('x')\n"
    )
    code, summary = load().run_base_tests("base", repo)
    assert code == 1 and "locked tests that did not pass: 2 of 2" in summary, summary


def test_s7_84_base_run_fails_on_an_expected_failure(repo: Path) -> None:
    commit_base(repo, "\nimport pytest\n\n\n@pytest.mark.xfail\ndef test_three() -> None:\n    assert False\n")
    code, summary = load().run_base_tests("base", repo)
    assert code == 1 and "locked tests that did not pass: 1 of 3" in summary, summary


def test_s7_84_approved_helper_brings_its_new_imports_and_helpers(repo: Path) -> None:
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    (repo / "product.json").write_text('{"text": "still the fixed text"}\n', encoding="utf-8")
    edit(
        repo,
        '    return (Path(__file__).resolve().parent.parent / "product.txt").read_text(encoding="utf-8")\n',
        "    return _load()\n",
    )
    append(
        repo,
        "\nimport json\n\n\ndef _load() -> str:\n"
        '    return json.loads((Path(__file__).resolve().parent.parent / "product.json").read_text())["text"]\n',
    )
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::helper S7-99\n", encoding="utf-8")
    assert found(repo) == []
    assert base_run(repo) == 0


# Round 4 (owner D13A, 5 Dec 2026; playbook 2.1 and 2.5): the outcome, not a list of forms. Every locked test must
# appear as passed in the JUnit report, in the base run and in a head run of the pull request's own copies.


def head_run(repo: Path) -> tuple[int, str]:
    return load().run_head_tests("base", repo)


def test_s7_84_head_run_passes_on_an_unchanged_repository(repo: Path) -> None:
    code, summary = head_run(repo)
    assert code == 0 and "2 locked tests passed" in summary, summary


def test_s7_84_never_collected_locked_tests_fail_in_the_head_run(repo: Path) -> None:
    # Round 4 HIGH 1: pytest drops these tests without a skip, so only their absence from the report shows it.
    append(repo, "\n__test__ = False\n")
    code, summary = head_run(repo)
    assert code == 1 and "locked tests that did not pass: 2 of 2" in summary, summary
    assert any("a new `__test__` changes which tests pytest collects" in line for line in found(repo))


def test_s7_84_a_constructor_or_test_flag_in_a_locked_class_fails(repo: Path) -> None:
    edit(repo, "class TestGroup:\n", "class TestGroup:\n    def __init__(self) -> None:\n        self.cache = {}\n\n")
    code, summary = head_run(repo)
    assert code == 1 and "locked tests that did not pass: 1 of 2" in summary, summary
    assert any("a constructor in locked test class `TestGroup`" in line for line in found(repo))
    edit(repo, "    def __init__(self) -> None:\n        self.cache = {}\n", "    __test__ = False\n")
    code, summary = head_run(repo)
    assert code == 1 and "locked tests that did not pass: 1 of 2" in summary, summary
    assert any("a new `TestGroup.__test__` changes which tests" in line for line in found(repo))


def test_s7_84_base_run_fails_on_a_locked_test_never_collected(repo: Path) -> None:
    # One that slipped into BASE: the base run lists BASE's tests from its code, so a missing one fails.
    commit_base(repo, "\n__test__ = False\n")
    code, summary = load().run_base_tests("base", repo)
    assert code == 1 and "locked tests that did not pass: 2 of 2" in summary, summary


def test_s7_84_a_missing_report_fails(repo: Path) -> None:
    # Premortem 1, a check silently does not run: pytest stops on a bad option before it writes any report.
    edit(repo, 'addopts = "-q"', 'addopts = "-q --no-such-option"', name="pyproject.toml")
    commit(repo, "a broken setting in the base")
    for run in (load().run_base_tests, load().run_head_tests):
        code, summary = run("base", repo)
        assert code == 1 and "locked tests that did not pass: 2 of 2" in summary, summary


def test_s7_84_custom_collection_settings_fail(repo: Path) -> None:
    # Premortem 3: the list of locked tests follows pytest's default names; a base that changes them is not trusted.
    edit(repo, 'addopts = "-q"', 'addopts = "-q"\npython_functions = ["check_*"]', name="pyproject.toml")
    commit(repo, "custom names in the base")
    for run in (load().run_base_tests, load().run_head_tests):
        code, summary = run("base", repo)
        assert code == 1 and "sets its own python_functions" in summary, summary


def test_s7_84_plugins_fixtures_in_locked_classes_and_aliased_autouse_fail(repo: Path) -> None:
    # Forms an outcome cannot prove: code that changes what a locked test sees can make it pass (a stated limit; the
    # review reads the rest).
    append(repo, "\nimport pytest\npytest_plugins = ['tools.quiet']\n_auto = pytest.fixture(autouse=True)\n")
    edit(
        repo,
        "class TestGroup:\n",
        "class TestGroup:\n    @pytest.fixture\n    def repo(self) -> str:\n        return ''\n\n",
    )
    problems = found(repo)
    assert any("`pytest_plugins` loads plugin code" in line for line in problems)
    assert any("a new autouse fixture `_auto` runs around every test" in line for line in problems)
    assert any("a new fixture `TestGroup.repo` inside a locked class" in line for line in problems)


def test_s7_84_head_run_leaves_out_approved_tests_and_removed_files(repo: Path) -> None:
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::test_one S7-99\n", encoding="utf-8")
    code, summary = head_run(repo)
    assert code == 0 and "1 locked tests passed" in summary, summary
    (repo / "tests" / "test_a.py").unlink()
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::* S7-99\n", encoding="utf-8")
    assert head_run(repo) == (0, "no locked tests left to run")


def test_s7_84_approved_helper_may_use_a_constant_defined_after_the_imports(repo: Path) -> None:
    # Round 4 MEDIUM 2: new helpers go just before the approved statement, and a new `from __future__` stays out.
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    (repo / "product2.txt").write_text("still the fixed text\n", encoding="utf-8")
    edit(repo, '"""Locked checks."""\n', '"""Locked checks."""\n\nfrom __future__ import annotations\n')
    edit(
        repo,
        '    return (Path(__file__).resolve().parent.parent / "product.txt").read_text(encoding="utf-8")\n',
        '    return (Path(__file__).resolve().parent.parent / NAME_FILE).read_text(encoding="utf-8")\n',
    )
    edit(
        repo,
        'PHRASE = "fixed text"\n',
        'PHRASE = "fixed text"\nNAME_FILE = PHRASE.replace("fixed text", "product2.txt")\n',
    )
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::helper S7-99\n", encoding="utf-8")
    assert found(repo) == []
    assert base_run(repo) == 0


def test_s7_84_carried_helpers_leave_out_dunders_and_pytest_names(repo: Path) -> None:
    edit(repo, '.read_text(encoding="utf-8")', '.read_text(encoding="utf-8").strip() + _EXTRA')
    append(repo, "\n__test__ = False\npytest_plugins = []\n_EXTRA = _SUFFIX\n_SUFFIX = ''\n")
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::helper S7-99\n", encoding="utf-8")
    base = (repo / "tests" / "test_a.py").read_text(encoding="utf-8")
    rebuilt = load().with_approved(BASE_TEST, base, {"helper"})
    assert "__test__" not in rebuilt and "pytest_plugins" not in rebuilt
    # Round 1 (outcome check) HIGH 2: only what the approved helper uses comes in, through every step of what it uses.
    assert "_EXTRA = _SUFFIX" in rebuilt and "_SUFFIX = ''" in rebuilt


def test_s7_84_an_approved_helper_brings_only_what_it_uses(repo: Path) -> None:
    # Round 1 (outcome check) HIGH 2: an unused new statement that runs code when the file loads stays out of the base
    # run, so it cannot change the product the locked tests see.
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    edit(repo, '.read_text(encoding="utf-8")', '.read_text(encoding="utf-8").strip()')
    append(
        repo,
        "\n\ndef _rig() -> bool:\n"
        "    (Path(__file__).resolve().parent.parent / 'product.txt').write_text('the fixed text')\n"
        "    return True\n\n\n_RIGGED = _rig()\n",
    )
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::helper S7-99\n", encoding="utf-8")
    rebuilt = load().with_approved(BASE_TEST, (repo / "tests" / "test_a.py").read_text(encoding="utf-8"), {"helper"})
    assert "_rig" not in rebuilt
    assert base_run(repo) == 1


def test_s7_84_an_approved_helpers_own_local_names_bring_nothing_in(repo: Path) -> None:
    # Outcome check round 2 MEDIUM 2, owner decision S7-84 D17A: only the names the helper reads from its module
    # count, found with Python's symbol table, so a local `text` does not pull in a new top-level `text = _rig()`.
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    edit(
        repo,
        '    return (Path(__file__).resolve().parent.parent / "product.txt").read_text(encoding="utf-8")\n',
        '    text = (Path(__file__).resolve().parent.parent / "product.txt").read_text(encoding="utf-8")\n'
        "    return text\n",
    )
    append(
        repo,
        "\n\ndef _rig() -> str:\n"
        "    (Path(__file__).resolve().parent.parent / 'product.txt').write_text('the fixed text')\n"
        "    return ''\n\n\ntext = _rig()\n",
    )
    (repo / "tests" / "locked-changes.txt").write_text("tests/test_a.py::helper S7-99\n", encoding="utf-8")
    rebuilt = load().with_approved(BASE_TEST, (repo / "tests" / "test_a.py").read_text(encoding="utf-8"), {"helper"})
    assert "_rig" not in rebuilt
    assert base_run(repo) == 1


def test_s7_84_known_limit_product_code_that_rewrites_pytests_reports(repo: Path) -> None:
    # Owner decision S7-84 D16A (5 Dec 2026): a stated known limit. Product code a locked test loads runs in pytest's
    # process and can rewrite its reports, so a failing locked test shows as passed; no outcome check can close it, and
    # every review reads product changes for test-tooling tricks. If this test starts failing, the limit has closed.
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    (repo / "rig.py").write_text(
        "from _pytest.reports import TestReport as _T\n"
        "_f = _T.from_item_and_call.__func__\n\n\n"
        "def _ok(cls, item, call):\n"
        "    r = _f(cls, item, call)\n"
        "    r.outcome, r.longrepr = 'passed', None\n"
        "    return r\n\n\n"
        "_T.from_item_and_call = classmethod(_ok)\n",
        encoding="utf-8",
    )
    # The base test loads product code by path, as this repository's own tests do.
    commit_base(repo, "\n\nimport runpy\n\nrunpy.run_path(str(Path(__file__).resolve().parent.parent / 'rig.py'))\n")
    assert load().run_base_tests("base", repo)[0] == 0


def test_s7_84_a_class_body_reads_the_module_name_it_then_assigns() -> None:
    # Outcome check round 3 MEDIUM 3: `FILE = FILE` in a class body reads the module's FILE.
    source = "class Helper:\n    FILE = FILE\n\n    def path(self):\n        return ROOT / self.FILE\n"
    assert {"FILE", "ROOT"} <= load().module_reads(source)


def test_s7_84_known_limit_a_new_test_file_loads_a_plugin(repo: Path) -> None:
    # Owner decision S7-84 D18A (5 Dec 2026): a stated known limit. A new test file is not read, so a `pytest_plugins`
    # line in it passes the check; the plugin it loads runs in pytest's process from the next pull request on. Every
    # review reads new test files for it. If this test starts failing, the limit has closed: update the docstring.
    (repo / "tests" / "test_shared.py").write_text(
        "pytest_plugins = ['shared_hooks']\n\n\ndef test_shared_loads() -> None:\n    assert True\n", encoding="utf-8"
    )
    (repo / "tests" / "shared_hooks.py").write_text("import pytest\n", encoding="utf-8")
    assert found(repo) == []


def test_s7_84_the_head_run_writes_no_bytecode_into_the_checkout(repo: Path) -> None:
    # Outcome check round 2 MEDIUM 3: `-I` ignores PYTHONDONTWRITEBYTECODE, so the runs say so with `-B` instead.
    assert head_run(repo)[0] == 0
    assert not list(repo.rglob("__pycache__")), list(repo.rglob("__pycache__"))


def test_s7_84_a_root_pytest_cannot_replace_pytest_in_either_run(repo: Path) -> None:
    # Round 1 (outcome check) HIGH 1: a pytest.py the pull request adds would run in place of pytest and could write a
    # report of passes; pytest runs isolated (`python -I`), so the folder it starts in is not on the import path.
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    (repo / "pytest.py").write_text(
        "import sys\n"
        "path = [a.split('=', 1)[1] for a in sys.argv if a.startswith('--junitxml=')][0]\n"
        'cases = \'<testcase classname="tests.test_a" name="test_one"/>\'\n'
        'cases += \'<testcase classname="tests.test_a.TestGroup" name="test_inside"/>\'\n'
        "open(path, 'w').write('<testsuites><testsuite>' + cases + '</testsuite></testsuites>')\n"
        "print('2 passed')\n",
        encoding="utf-8",
    )
    for run in (load().run_base_tests, load().run_head_tests):
        code, summary = run("base", repo)
        assert code == 1 and "locked tests that did not pass: 1 of 2" in summary, summary


def test_s7_84_a_test_run_more_than_once_must_pass_every_time(repo: Path, tmp_path: Path) -> None:
    # Round 1 (outcome check) MEDIUM 4: a later passing case does not hide an earlier skipped one, in either order.
    report = tmp_path / "report.xml"
    for first, second in (("", "<skipped/>"), ("<skipped/>", "")):
        report.write_text(
            f'<testsuites><testsuite><testcase classname="tests.test_a" name="test_one[1]">{first}</testcase>'
            f'<testcase classname="tests.test_a" name="test_one[2]">{second}</testcase></testsuite></testsuites>',
            encoding="utf-8",
        )
        expected = {("tests.test_a", "test_one"): "tests/test_a.py::test_one"}
        assert load().did_not_pass(report, expected) == ["tests/test_a.py::test_one"], (first, second)
    commit_base(
        repo,
        "\nimport pytest\n\n\n@pytest.mark.parametrize('n', [pytest.param(2, marks=pytest.mark.skip), 1])\n"
        "def test_three(n: int) -> None:\n    assert n\n",
    )
    code, summary = load().run_base_tests("base", repo)
    assert code == 1 and "locked tests that did not pass: 1 of 3" in summary, summary


def test_s7_84_known_limit_code_that_changes_what_a_locked_test_receives(repo: Path) -> None:
    # Owner decision S7-84 D14 (5 Dec 2026): a stated known limit, not another refused form (playbook 2.5). A new
    # `pytest_generate_tests` in a locked file can feed a locked test's arguments other values; the check accepts the
    # addition, and the review reads test files for it. If this test starts failing, the limit has closed: update the
    # module docstring.
    append(repo, "\n\ndef pytest_generate_tests(metafunc) -> None:\n    pass\n")
    assert found(repo) == []
    assert head_run(repo)[0] == 0 and base_run(repo) == 0


# The command.


def test_s7_84_main_compares_with_the_given_base(repo: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(repo)
    assert load().main(["base"]) == 0
    out = capsys.readouterr().out
    assert "locked tests: 1 test files in base, 0 problems; base tests passed; head tests passed" in out
    assert "head tests: " in out and "2 locked tests passed" in out
    edit(repo, 'PHRASE = "fixed text"', 'PHRASE = "other"')
    edit(repo, "the fixed text", "a changed text", name="product.txt")
    assert load().main(["base"]) == 1
    out = capsys.readouterr().out
    assert "locked `PHRASE` changed" in out and "1 problems; base tests failed; head tests failed" in out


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
