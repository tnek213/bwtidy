"""The Dockerfile's app stage gives the commands the docs run in the container."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DOCKERFILE = (ROOT / "Dockerfile").read_text()
VENV_BIN = "/app/backend/.venv/bin"


def stage(name: str) -> str:
    """The lines of one stage, from its FROM line to the next."""
    match = re.search(rf"^FROM \S+ AS {name}\n(.*?)(?=^FROM |\Z)", DOCKERFILE, re.M | re.S)
    assert match, name
    return match[1]


def test_the_app_stage_puts_bwtidy_on_path():
    ## `docker compose exec bwtidy bwtidy stats` (docs/reference/configuration.md, Usage stats)
    app = stage("app")
    assert f"ln -s {VENV_BIN}/bwtidy /usr/local/bin/bwtidy" in app
    ## the script the link points at
    assert '\nbwtidy = "bwtidy.main:run"\n' in (ROOT / "backend" / "pyproject.toml").read_text()


def test_the_venv_stays_off_path_so_python3_is_the_images_own():
    ## the health check of compose.yaml runs python3
    assert not re.search(r"\bPATH=", stage("app"))
    assert "- python3\n" in (ROOT / "compose.yaml").read_text()


def copies_from_the_build_context(lines: str) -> list[str]:
    """The COPY lines that take their files from the build context, not from another stage."""
    copies = [line for line in lines.splitlines() if line.startswith("COPY ")]
    return [line for line in copies if "--from=" not in line]


def test_the_docs_build_reuses_its_cache_and_stamps_the_commit_after_it():
    docs = stage("docs")
    build = docs.index("scripts/docs-site build /site")
    commit = docs.index('ARG BWTIDY_COMMIT=""')
    stamp = docs.index("scripts/docs-site stamp /site")
    assert build < commit < stamp
    assert "--mount=type=cache,target=/src/.cache,sharing=locked" in docs[:commit]


def test_every_copy_from_the_build_context_into_the_images_sets_its_mode():
    ## a checkout made with umask 077 leaves its files 0600, owned by root in the image, which
    ## the workers (the account's uid) and the demo's controller (its own uid) cannot read
    demo = (ROOT / "demo" / "Dockerfile").read_text()
    copies = copies_from_the_build_context(stage("app")) + copies_from_the_build_context(demo)
    assert copies
    for line in copies:
        assert re.match(r"COPY --chmod=0(644|755) ", line), line
    assert "COPY --chmod=0644 docs/restore.md /app/docs/restore.md" in copies
    assert "COPY --chmod=0644 dev/fixture-personal.json /app/demo/fixture-personal.json" in copies
