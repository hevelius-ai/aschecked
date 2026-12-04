"""S7-81 checks of docs/security-checks.md and its README link (owner, 4 Dec 2026, security lens proposal story 4).

Written before the page and seen failing. The page explains, in plain words, each check the server-routes and AI
sections of references/stacks.md make, names the public lists they draw on, and says AsChecked is not a security scan.
The OWASP editions and links were checked at owasp.org and genai.owasp.org on 4 Dec 2026.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "docs" / "security-checks.md"
STACKS = ROOT / "skills" / "aschecked" / "references" / "stacks.md"
README = ROOT / "README.md"

OWASP_LISTS = (
    "[OWASP Top 10:2025](https://top10.owasp.org/2025/)",
    "[OWASP Top 10 for LLM Applications 2026](https://genai.owasp.org/top-10-for-llm-applications-2026/)",
    "[OWASP Top 10 for Agentic Applications for 2026]"
    "(https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/)",
)


def flat(text: str) -> str:
    return " ".join(text.split())


def page() -> str:
    return PAGE.read_text(encoding="utf-8")


def labels(heading: str) -> list[str]:
    """The bold labels of a references/stacks.md section's bullets."""
    text = STACKS.read_text(encoding="utf-8")
    body = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.M | re.S).group(1)
    return [label.rstrip(":") for label in re.findall(r"^- \*\*(.+?)\*\*", body, re.M)]


def page_bullets(heading: str) -> dict[str, str]:
    body = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", page(), re.M | re.S)
    assert body, f"the page has no '## {heading}' part"
    return {label.rstrip(":"): flat(rest) for label, rest in re.findall(r"^- \*\*(.+?)\*\*(.*)$", body.group(1), re.M)}


def test_s7_81_page_lines() -> None:
    # One plain-words line per check of stories 1 and 2, in the same order, each saying why it matters.
    for heading in ("Server routes and APIs", "AI features and agents"):
        expected = labels(heading)
        assert expected, heading
        bullets = page_bullets(heading)
        assert list(bullets) == expected, heading
        for label, line in bullets.items():
            looks_for, _, why = line.partition(" Why it matters: ")
            assert looks_for.strip() and why.strip(), f"{label}: say what it looks for, then 'Why it matters: '"


def test_s7_81_when_each_part_applies() -> None:
    body = flat(page())
    assert "only when your project has its own server endpoints" in body
    assert "only when your product itself calls an AI model" in body


def test_s7_81_public_lists_named_with_links() -> None:
    body = page()
    for link in OWASP_LISTS:
        assert link in body, link
    assert "editions were checked at the OWASP sites on 4 Dec 2026" in flat(body)


def test_s7_81_page_not_a_scan() -> None:
    body = flat(page())
    assert "AsChecked is not a security scan, and it never says a project is safe." in body
    for word in ("secure", "safe to", "guarantee", "certif"):
        assert word not in body.replace("never says a project is safe", "").lower(), word


def test_s7_81_page_links_back_and_resolves() -> None:
    targets = re.findall(r"\]\(([^)\s]+)\)", page())
    assert "../README.md" in targets
    for target in targets:
        if not re.match(r"[a-z]+:", target):
            assert (PAGE.parent / target.split("#")[0]).resolve().exists(), target


def test_s7_81_readme_links_page() -> None:
    more = README.read_text(encoding="utf-8").split("\n## More\n", 1)[1].split("\n## ", 1)[0]
    assert "- [The security checks it makes, in plain words](docs/security-checks.md)." in more
