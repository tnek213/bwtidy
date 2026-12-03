from devlib.paths import ROOT
from devlib.suite_scope import covered_files


def test_every_dev_suite_file_is_in_the_coverage_table():
    actual = {
        file.relative_to(ROOT / "backend").as_posix()
        for suite in ("integration", "e2e")
        for file in (ROOT / "backend" / "tests" / suite).rglob("test_*.py")
    }
    mapped = covered_files()
    assert actual == mapped
