"""Checks of the quick-check prompt and its report page (owner's D3A, 29 Nov 2026). Written before the files.

The prompt is the one the S7-71 test ran against AsChecked, published unchanged; the page reports using both together.
"""

import hashlib
import re
from pathlib import Path

from test_readme import flat, outside_names_in, slug, tracked_files

ROOT = Path(__file__).resolve().parent.parent
PROMPT = ROOT / "paste" / "quick-check-prompt.md"
PAGE = ROOT / "docs" / "with-a-quick-check-prompt.md"

# SHA-256 of the prompt as frozen before the first test run (Windows line endings, no final line break).
FROZEN_PROMPT_SHA256 = "25986c019f1fc8cca9ed4235389f3bb38b960c3433b08ee8d318accc66670762"

# The owner approved this headline word for word (D3A, 29 Nov 2026).
HEADLINE = (
    "AsChecked and a quick-check prompt look for problems in different ways, so together they miss less. On two real "
    "projects, over three rounds, they found all 18 confirmed serious problems that any review found: AsChecked alone "
    "found 17, the prompt alone 14. On 13 apps with planted problems, both found the most serious problem in every "
    "run, and neither raised a false alarm on the 3 apps built correctly. The apps and the two projects are our own."
)

# The owner's two real projects are described by type only. Like the outside projects, they are known here only by
# the SHA-256 of each name in lower case (joined by one space, and with no spaces).
OWN_PROJECT_NAME_HASHES = {
    "4d3ab68e2af3c5bd6505d169cfb4036d5019bc67f066e76501271693c0bcb1ea",
    "ed49446f07a2ace39992253abad35b309037518df31f8a0a8a75434ff932f1db",
    "966f1f259945b25013f072ff7ae905a40ed1ca59979b181753b6425b75092f59",
    "d51e22e5c77888f721751ea1f5ef93e60c5ea6a96f39eeebb0a964b3f83f6bd7",
}

SECTIONS = [
    "When to use which",
    "How to run the quick-check prompt",
    "How to merge the two reports",
    "The prompt's limits",
    "How we tested it",
    "Detailed results",
]


def page() -> str:
    return PAGE.read_text(encoding="utf-8")


def section(heading: str) -> str:
    return flat(page().split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0])


def test_prompt_file_is_the_prompt_as_tested() -> None:
    text = PROMPT.read_bytes().decode("utf-8")
    assert "\r" not in text, "the repository keeps LF line endings"
    assert hashlib.sha256(text.replace("\n", "\r\n").encode("utf-8")).hexdigest() == FROZEN_PROMPT_SHA256
    assert len(text.split()) == 589


def test_page_opens_with_the_approved_headline() -> None:
    title, rest = page().split("\n\n", 1)
    assert title == "# AsChecked with a quick-check prompt"
    assert flat(rest.split("\n\n", 1)[0]) == HEADLINE


def test_page_sections_in_order() -> None:
    headings = re.findall(r"^## (.+)$", page(), re.M)
    assert headings == SECTIONS, headings


def test_when_to_use_which() -> None:
    body = section("When to use which")
    for phrase in (
        "**While you build:** the quick-check prompt",
        "**Before real people, money or personal data:** AsChecked",
        "**For an app going public:** both, side by side",
        "**Someone else's project, or a folder with real keys:** AsChecked only",
    ):
        assert phrase in body, phrase


def test_how_to_run_and_merge() -> None:
    run = section("How to run the quick-check prompt")
    assert "[`paste/quick-check-prompt.md`](../paste/quick-check-prompt.md)" in run
    merge = section("How to merge the two reports")
    for phrase in (
        "in separate sessions",
        "the same version",
        "merge these into one list, the same problem once, most harmful first",
        "the same problem in the same place counts once",
        "Ignore the prompt's opening verdict",
    ):
        assert phrase in merge, phrase


def test_prompt_limits_are_stated() -> None:
    body = section("The prompt's limits")
    for phrase in (
        "listed the names in the home folder once",
        "key-like values",
        "only on your own project",
        "no real keys",
        "opens with a verdict",
    ):
        assert phrase in body, phrase


def test_figures_are_stated() -> None:
    body = section("Detailed results")
    for phrase in (
        "43, 43, 43",
        "42, 42, 42",
        "39 of 39",
        "0 of 9",
        "6, 13, 13",
        "13, 11, 12",
        "15, 15, 15",
        "$1.03",
        "$0.60",
        "$1.63",
    ):
        assert phrase in body, phrase
    tested = section("How we tested it")
    for phrase in ("589 words", "`25986c019f1f`", "Claude Fable 5.2 at medium effort", "108 counted runs"):
        assert phrase in tested, phrase


def test_page_keeps_the_wording_rules() -> None:
    body = flat(page()).lower()
    for phrase in ("is safe", "are safe", "secure", "audit", "certificate", "security scan", "guarantee"):
        assert not re.search(rf"\b{phrase}", body), phrase


def test_page_holds_nothing_private() -> None:
    body = page()
    for phrase in ("claude.ai/", "records/", "aschecked-records", ":\\", "C:/", "~/", "S7-"):
        assert phrase not in body, phrase


def test_no_tracked_file_names_an_own_project() -> None:
    files = tracked_files()
    assert PAGE in files and PROMPT in files
    for number, path in enumerate(files):
        relative = path.relative_to(ROOT).as_posix()
        assert not outside_names_in(relative, OWN_PROJECT_NAME_HASHES, set()), f"tracked file {number}: its path"
        hits = outside_names_in(path.read_text(encoding="utf-8", errors="ignore"), OWN_PROJECT_NAME_HASHES, set())
        assert not hits, f"{relative}: {hits[:3]}"


def test_page_links_resolve_and_the_readme_and_testing_page_link_it() -> None:
    body = page()
    targets = re.findall(r"\]\(([^)\s]+)\)", body)
    local = [t for t in targets if not re.match(r"[a-z]+:", t)]
    assert "../README.md" in local
    for target in local:
        path, _, anchor = target.partition("#")
        file = PAGE if not path else (PAGE.parent / path).resolve()
        assert file.exists(), target
        if anchor:
            anchors = {slug(h) for h in re.findall(r"^#{1,6} (.+)$", file.read_text(encoding="utf-8"), re.M)}
            assert anchor in anchors, target
    assert "(docs/with-a-quick-check-prompt.md)" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert "(with-a-quick-check-prompt.md)" in (ROOT / "docs" / "how-we-tested.md").read_text(encoding="utf-8")
