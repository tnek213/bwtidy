"""The pattern engine in bwtidy/patterns stands alone, as docs/architecture/backend.md says.

Its modules import only the standard library and the package itself, and the package shows
exactly its small interface, so it can be extracted and used as a dependency.
"""

import ast
import sys
from pathlib import Path

import bwtidy.patterns

ENGINE = Path(__file__).resolve().parents[2] / "src" / "bwtidy" / "patterns"
INTERFACE = {
    "compile_pattern",
    "CompiledPattern",
    "FormatResult",
    "PatternError",
    "ValueTooLong",
    "LIMITS",
}


def imported_modules(tree: ast.Module) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        ## a relative import stays inside the package
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module)
    return found


def outside_imports(tree: ast.Module) -> list[str]:
    return sorted(
        module
        for module in imported_modules(tree)
        if module.split(".")[0] not in sys.stdlib_module_names
        and module != "bwtidy.patterns"
        and not module.startswith("bwtidy.patterns.")
    )


def test_the_engine_imports_only_the_standard_library_and_itself() -> None:
    paths = sorted(ENGINE.glob("*.py"))
    assert len(paths) > 1
    found = {
        path.name: imports
        for path in paths
        if (imports := outside_imports(ast.parse(path.read_text())))
    }
    assert not found


def test_an_import_from_outside_is_found() -> None:
    tree = ast.parse("import re\nimport pydantic\nfrom bwtidy.items import x\nfrom . import y\n")
    assert outside_imports(tree) == ["bwtidy.items", "pydantic"]


def test_the_package_shows_exactly_its_interface() -> None:
    assert set(bwtidy.patterns.__all__) == INTERFACE
    assert len(bwtidy.patterns.__all__) == len(INTERFACE)
