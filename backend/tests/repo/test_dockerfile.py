"""The Dockerfile's app stage gives the commands the docs run in the container."""

import json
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
    ## where backups/collect.py reads the script every backup holds (RESTORE_SCRIPT)
    assert "COPY --chmod=0644 docs/restore.py /app/docs/restore.py" in copies
    assert "COPY --chmod=0644 dev/fixture-personal.json /app/demo/fixture-personal.json" in copies


def copies_with_a_mode_and_the_directories_made_before(text: str) -> list[tuple[str, set[str]]]:
    """Each COPY --chmod with the directories that a `mkdir -m 0755` above it makes."""
    made: set[str] = set()
    copies = []
    for instruction in re.split(r"(?<!\\)\n", text):
        words = instruction.replace("\\\n", " ").split()
        if words[:1] == ["RUN"] and "mkdir" in words and "0755" in words:
            made |= {word for word in words if word.startswith("/")}
        elif words[:1] == ["COPY"] and any(word.startswith("--chmod=") for word in words):
            copies.append((words[-1], set(made)))
    return copies


def test_every_copy_with_a_mode_goes_into_a_directory_made_0755_before_it():
    ## a COPY --chmod=0644 that creates its directory gives the directory 0644 under a recent
    ## BuildKit, so only root can enter it and bw failed for every worker of 1.0.0-beta.4
    demo = (ROOT / "demo" / "Dockerfile").read_text()
    copies = copies_with_a_mode_and_the_directories_made_before(stage("app"))
    copies += copies_with_a_mode_and_the_directories_made_before(demo)
    assert len(copies) == 6
    for destination, made in copies:
        directory = Path(destination) if destination.endswith("/") else Path(destination).parent
        assert str(directory) in made, destination


def test_the_image_build_runs_bw_as_a_user_that_is_not_root():
    ## the workers run bw as the account's uid, so a build whose bw only root can run fails
    app = stage("app")
    wrapper = app[app.index("> /usr/local/bin/bw") :]
    wrapper = wrapper[: wrapper.index("\n\n")]
    assert 'chown 65534:65534 "$home"' in wrapper
    setpriv = "setpriv --reuid=65534 --regid=65534 --clear-groups"
    assert f'{setpriv} env HOME="$home" bw --version' in wrapper


def test_the_demo_image_holds_the_fixture_extras_and_the_files_they_attach():
    ## the controller attaches these files after the import (dev/demo.md, Controller)
    demo = (ROOT / "demo" / "Dockerfile").read_text()
    extras = json.loads((ROOT / "dev" / "fixture-personal-extras.json").read_text())
    files = " ".join(f"dev/attachments/{name}" for name in extras["attachments"])
    copies = copies_from_the_build_context(demo)
    assert f"COPY --chmod=0644 {files} /app/demo/attachments/" in copies
    extras_copy = "dev/fixture-personal-extras.json /app/demo/fixture-personal-extras.json"
    assert f"COPY --chmod=0644 {extras_copy}" in copies
    assert "DEMO_FIXTURE_EXTRAS=/app/demo/fixture-personal-extras.json" in demo
    assert "DEMO_ATTACHMENTS=/app/demo/attachments\n" in demo


def test_the_backend_uses_the_commit_time_for_bytecode_and_uv_metadata():
    backend = stage("backend")
    assert backend.index("ARG SOURCE_DATE_EPOCH") < backend.index("uv sync")
    assert backend.index('cache-keys = [{ env = "SOURCE_DATE_EPOCH" }]') < backend.index(
        "uv sync --locked --no-dev --no-editable"
    )


def test_the_app_keeps_install_logs_and_ldconfig_cache_off_the_image_layer():
    app = stage("app")
    install = app[app.index("RUN --mount=") : app.index("apt-get install")]
    assert "--mount=type=tmpfs,target=/var/log" in install
    assert "--mount=type=tmpfs,target=/var/cache/ldconfig" in install
