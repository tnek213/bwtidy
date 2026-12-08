"""The architecture pages map the code, name only paths that exist and are all in the site's nav.

The pages are docs/architecture.md and every page under docs/architecture/. Together they name
every backend package and every module directly under backend/src/bwtidy as well as every
frontend directory under frontend/src. A module inside a package need not be named.
"""

import re
import tomllib
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "docs"
PACKAGE = ROOT / "backend" / "src" / "bwtidy"
FRONTEND = ROOT / "frontend" / "src"
NAV = ROOT / "zensical.toml"
## a path on a page is relative to one of these
BASES = (ROOT, ROOT / "backend", PACKAGE, FRONTEND, DOCS)
TOP_DIRS = ("backend/", "frontend/", "docs/", "dev/", "scripts/")
SOURCE_SUFFIXES = (".py", ".ts", ".tsx", ".md", ".yaml", ".yml", ".toml", ".json", ".html")
PATH = re.compile(r"[\w.-]+(?:/[\w.-]+)*/?")


def architecture_pages(docs: Path) -> list[Path]:
    """The overview and its topic pages."""
    return [docs / "architecture.md", *sorted((docs / "architecture").glob("*.md"))]


def inline_code(pages: Iterable[Path]) -> set[str]:
    """The backtick spans of the pages outside their code blocks."""
    named: set[str] = set()
    for page in pages:
        text = re.sub(r"^```.*?^```", "", page.read_text(), flags=re.DOTALL | re.MULTILINE)
        named.update(re.findall(r"`([^`\n]+)`", text))
    return named


def looks_like_file(span: str) -> bool:
    if not PATH.fullmatch(span):
        return False
    return span.startswith(TOP_DIRS) or span.endswith(SOURCE_SUFFIXES)


def unnamed_backend(named: set[str], package: Path) -> list[str]:
    """The packages (as `name/`) and the top-level modules that no page names."""
    packages = [
        f"{path.name}/"
        for path in package.iterdir()
        if path.is_dir() and not path.name.startswith(("_", "."))
    ]
    modules = [path.name for path in package.glob("*.py") if path.name != "__init__.py"]
    return sorted(name for name in packages + modules if name not in named)


def unnamed_frontend(named: set[str], frontend: Path) -> list[str]:
    """The directories under frontend/src (as `name/`) that no page names."""
    directories = [f"{path.name}/" for path in frontend.iterdir() if path.is_dir()]
    return sorted(directory for directory in directories if directory not in named)


def missing_paths(named: set[str], bases: Iterable[Path]) -> list[str]:
    """The paths the pages name that exist under none of the bases."""
    bases = list(bases)
    paths = sorted(span for span in named if looks_like_file(span))
    return [path for path in paths if not any((base / path).exists() for base in bases)]


def nav_entries(nav: object) -> set[str]:
    """Every page that a nav of zensical.toml lists, at any depth."""
    if isinstance(nav, str):
        return {nav}
    if isinstance(nav, list):
        return set().union(*(nav_entries(entry) for entry in nav))
    if isinstance(nav, dict):
        return set().union(*(nav_entries(entry) for entry in nav.values()))
    return set()


def pages_outside_nav(docs: Path, config: Path) -> list[str]:
    """The architecture pages, relative to docs, that the nav of the config leaves out."""
    listed = nav_entries(tomllib.loads(config.read_text())["project"]["nav"])
    pages = [page.relative_to(docs).as_posix() for page in architecture_pages(docs)]
    return [page for page in pages if page not in listed]


def test_every_backend_package_and_top_level_module_is_named() -> None:
    named = inline_code(architecture_pages(DOCS))
    missing = unnamed_backend(named, PACKAGE)
    assert not missing, f"no architecture page names {missing}"


def test_every_frontend_directory_is_named() -> None:
    named = inline_code(architecture_pages(DOCS))
    missing = unnamed_frontend(named, FRONTEND)
    assert not missing, f"no architecture page names {missing}"


def test_every_path_on_the_pages_exists() -> None:
    named = inline_code(architecture_pages(DOCS))
    assert any(looks_like_file(span) for span in named)
    missing = missing_paths(named, BASES)
    assert not missing, f"the architecture pages name paths that do not exist: {missing}"


def test_every_page_is_in_the_nav() -> None:
    assert len(architecture_pages(DOCS)) > 1
    missing = pages_outside_nav(DOCS, NAV)
    assert not missing, f"zensical.toml's nav leaves out {missing}"


def write_pages(docs: Path, overview: str, topic: str) -> None:
    (docs / "architecture").mkdir(parents=True)
    (docs / "architecture.md").write_text(overview)
    (docs / "architecture" / "topic.md").write_text(topic)


def test_a_package_or_top_level_module_named_on_no_page_is_found(tmp_path: Path) -> None:
    package = tmp_path / "bwtidy"
    for directory in ("named", "unnamed", "__pycache__"):
        (package / directory).mkdir(parents=True)
    for module in ("__init__.py", "named.py", "unnamed.py", "named/inner.py"):
        (package / module).write_text("")
    write_pages(tmp_path / "docs", "`named/`\n", "`named.py`\n\n```text\n`unnamed.py`\n```\n")
    named = inline_code(architecture_pages(tmp_path / "docs"))
    assert unnamed_backend(named, package) == ["unnamed.py", "unnamed/"]


def test_a_frontend_directory_named_on_no_page_is_found(tmp_path: Path) -> None:
    frontend = tmp_path / "src"
    for directory in ("grid", "queue"):
        (frontend / directory).mkdir(parents=True)
    (frontend / "App.tsx").write_text("")
    write_pages(tmp_path / "docs", "", "`grid/`\n")
    named = inline_code(architecture_pages(tmp_path / "docs"))
    assert unnamed_frontend(named, frontend) == ["queue/"]


def test_a_named_path_that_does_not_exist_is_found(tmp_path: Path) -> None:
    (tmp_path / "there.py").write_text("")
    write_pages(tmp_path / "docs", "`there.py`\n", "`gone.py` and `a phrase`\n")
    named = inline_code(architecture_pages(tmp_path / "docs"))
    assert missing_paths(named, [tmp_path]) == ["gone.py"]


def test_a_page_missing_from_the_nav_is_found(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    write_pages(docs, "", "")
    (docs / "architecture" / "other.md").write_text("")
    config = tmp_path / "zensical.toml"
    config.write_text(
        "[project]\n"
        'nav = [{ "For contributors" = [{ "Architecture" = '
        '["architecture.md", "architecture/topic.md"] }] }]\n'
    )
    assert pages_outside_nav(docs, config) == ["architecture/other.md"]
