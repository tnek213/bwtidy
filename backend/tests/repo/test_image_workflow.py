"""The triggers and tags of .github/workflows/image.yml: it publishes only a release, and a
release comes only from release.yml, which attaches the image's provenance to the GitHub release."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = yaml.safe_load((ROOT / ".github" / "workflows" / "image.yml").read_text())
RELEASE = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text())
## YAML 1.1 reads the key on as true
TRIGGERS = WORKFLOW[True]
IMAGE = "docker.io/tnek213/bwtidy"
STEPS = {step.get("name"): step for step in WORKFLOW["jobs"]["publish"]["steps"]}
META = STEPS["Work out the tags and labels"]["run"]
REVISION = "c3894f34c1d2c1b1629cd6b99aa0b23bfadb119b"
FAKE_GIT = f"""#!/bin/sh
case "$*" in
  "rev-parse HEAD") echo {REVISION} ;;
  "log -1 --format=%ct") echo 1798067615 ;;
  "log -1 "*) echo "261127 c3894f3" ;;
  *) echo "unexpected git $*" >&2; exit 1 ;;
esac
"""


def run_meta(tmp_path: Path, ref: str, version: str = "", check: bool = True) -> dict[str, str]:
    """Runs the step on ref and returns its outputs, with version as the input of a call from
    release.yml."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, text in (("git", FAKE_GIT), ("node", "#!/bin/sh\necho 1.0.0-beta.1\n")):
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    output = tmp_path / "output"
    output.unlink(missing_ok=True)
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(output),
        "REF": ref,
        "RELEASE_VERSION": version,
    }
    subprocess.run(["bash", "-c", META], cwd=tmp_path, env=env, check=check, capture_output=True)
    if not output.exists():
        return {}
    return dict(line.split("=", 1) for line in output.read_text().splitlines())


def test_a_release_comes_only_from_the_call_of_release_yml():
    assert set(TRIGGERS) == {"workflow_call"}
    assert TRIGGERS["workflow_call"]["inputs"]["version"]["required"] is True
    assert TRIGGERS["workflow_call"]["inputs"]["version"]["type"] == "string"
    env = STEPS["Work out the tags and labels"]["env"]
    assert env["RELEASE_VERSION"] == "${{ inputs.version }}"
    assert "release.tag_name" not in str(WORKFLOW)


def test_release_yml_calls_it_with_the_version_and_the_secrets():
    job = RELEASE["jobs"]["image"]
    assert job["uses"] == "./.github/workflows/image.yml"
    assert job["with"] == {"version": "${{ needs.check.outputs.version }}"}
    assert job["secrets"] == "inherit"
    assert job["needs"] == "check"
    assert job["permissions"] == WORKFLOW["jobs"]["publish"]["permissions"] | {"contents": "read"}


def test_release_yml_creates_the_github_release_only_after_the_image():
    jobs = RELEASE["jobs"]
    check_steps = [step.get("name") for step in jobs["check"]["steps"]]
    assert "Check the release notes" in check_steps
    assert "Check the date of the tag" in check_steps
    assert "permissions" not in jobs["check"]
    release = jobs["release"]
    assert release["needs"] == ["check", "image"]
    condition = release["if"]
    assert "needs.image.result == 'success'" in condition
    assert "needs.image.result == 'skipped'" in condition
    assert "needs.check.result == 'success'" in condition
    assert "Create the GitHub release" in [step.get("name") for step in release["steps"]]
    assert release["permissions"] == {"contents": "write"}


def test_a_call_with_the_version_tags_it_and_latest(tmp_path):
    outputs = run_meta(tmp_path, "refs/tags/v1.0.0-beta.1", "1.0.0-beta.1")
    assert outputs["tags"].split(",") == [f"{IMAGE}:1.0.0-beta.1", f"{IMAGE}:latest"]
    assert outputs["version"] == "1.0.0-beta.1"
    assert outputs["revision"] == REVISION
    assert outputs["epoch"] == "1798067615"


@pytest.mark.parametrize(
    ("ref", "version"),
    [("refs/tags/v1.0.0-beta.2", "1.0.0-beta.2"), ("refs/tags/v1.0.0-beta.2", "1.0.0-beta.1")],
)
def test_a_call_with_another_version_than_package_json_fails(tmp_path, ref, version):
    assert run_meta(tmp_path, ref, version, check=False).get("tags") is None


def test_a_push_to_main_publishes_nothing(tmp_path):
    assert "push" not in TRIGGERS
    assert "paths-ignore" not in str(WORKFLOW)
    assert run_meta(tmp_path, "refs/heads/main", check=False) == {}
    assert run_meta(tmp_path, "refs/heads/main", "1.0.0-beta.1", check=False) == {}


def test_no_tag_but_the_version_and_latest_is_pushed():
    assert ":main" not in META
    assert "short" not in META
    assert '"tags=$image:$version,$image:latest"' in META


def test_a_release_image_gets_its_provenance_and_sbom():
    steps = WORKFLOW["jobs"]["publish"]["steps"]
    build = next(step for step in steps if step.get("id") == "build")
    assert build["with"]["tags"] == "${{ steps.meta.outputs.tags }}"
    assert build["with"]["push"] is True
    assert build["with"]["sbom"] is True
    assert build["with"]["provenance"] == "mode=max"
    attest = next(step for step in steps if "attest-build-provenance" in step.get("uses", ""))
    assert attest["with"]["subject-digest"] == "${{ steps.build.outputs.digest }}"


def build_steps() -> tuple[dict, dict]:
    steps = WORKFLOW["jobs"]["publish"]["steps"]
    by_id = {step.get("id"): step for step in steps}
    return by_id["test-build"], by_id["build"]


def test_the_image_is_tested_before_the_build_that_pushes_it():
    steps = WORKFLOW["jobs"]["publish"]["steps"]
    order = [step.get("id") or step.get("name") for step in steps]
    smoke = order.index("Test the image")
    assert order.index("test-build") < smoke < order.index("build")
    assert STEPS["Test the image"]["run"] == (
        'scripts/image-smoke "docker.io/tnek213/bwtidy:$VERSION"'
    )
    assert STEPS["Test the image"]["env"] == {"VERSION": "${{ steps.meta.outputs.version }}"}
    tested, _ = build_steps()
    assert tested["with"]["load"] is True
    assert "push" not in tested["with"]
    assert tested["with"]["provenance"] is False
    assert tested["with"]["sbom"] is False


def test_the_pushing_build_has_the_inputs_of_the_tested_one():
    tested, pushed = build_steps()
    assert tested["uses"] == pushed["uses"]
    for step, exporter in ((tested, "docker"), (pushed, "image")):
        args = step["with"]["build-args"].splitlines()
        assert "SOURCE_DATE_EPOCH=${{ steps.meta.outputs.epoch }}" in args
        assert "BWTIDY_STARS=${{ steps.stars.outputs.count }}" in args
        assert step["with"]["outputs"] == f"type={exporter},rewrite-timestamp=true"
    differ = {"load", "push", "outputs", "provenance", "sbom"}
    assert {key: value for key, value in tested["with"].items() if key not in differ} == {
        key: value for key, value in pushed["with"].items() if key not in differ
    }


def test_repeat_builds_weekly_and_on_image_changes_with_pinned_actions():
    repeat = yaml.safe_load((ROOT / ".github" / "workflows" / "image-repeat.yml").read_text())
    assert repeat[True]["schedule"] == [{"cron": "13 3 * * 1"}]
    paths = repeat[True]["pull_request"]["paths"]
    assert {"Dockerfile", "docker/**", ".github/workflows/image-repeat.yml"} <= set(paths)
    job = repeat["jobs"]["image-repeat"]
    assert not job.get("continue-on-error")
    steps = job["steps"]
    actions = [step["uses"] for step in steps if "uses" in step]
    assert [action.split("@")[0] for action in actions] == [
        "actions/checkout",
        "docker/setup-buildx-action",
    ]
    assert all(re.fullmatch(r".+@[0-9a-f]{40}", action) for action in actions)
    assert steps[-1] == {"run": "scripts/image-repeat"}


def test_the_job_fails_when_the_pushed_image_is_not_the_tested_one():
    steps = WORKFLOW["jobs"]["publish"]["steps"]
    order = [step.get("id") or step.get("name") for step in steps]
    check = order.index("Check that the pushed image is the tested one")
    attest = next(i for i, step in enumerate(steps) if "attest" in step.get("uses", ""))
    assert order.index("build") < check < attest
    step = STEPS["Check that the pushed image is the tested one"]
    assert step["env"] == {
        "DIGEST": "${{ steps.build.outputs.digest }}",
        "TESTED_METADATA": "${{ steps.test-build.outputs.metadata }}",
    }
    assert '"containerimage.digest"' in step["run"]
    assert '"containerimage.config.digest"' in step["run"]
    assert ".config.digest" in step["run"]
    assert "exit 1" in step["run"]


TESTED = "sha256:c6801ab5645a290b1c48244c349d2659eed47610fabd2f48bc54b311a2fb7013"
CONFIG = "sha256:18d96f3b9630f8f812cb3ee35d4e536ce9d051d35729ac152504521fc77aa391"
OTHER = "sha256:0000000000000000000000000000000000000000000000000000000000000000"


def metadata_of(manifest: str | None, config: str | None = None) -> dict:
    """The metadata of the test build as the runner gave it for 1.0.0-beta.5 (a docker with the
    containerd image store, so without containerimage.config.digest), with the digests given and
    the config digest a classic image store adds."""
    metadata: dict = {
        "buildx.build.provenance": {"buildType": "https://mobyproject.org/buildkit@v1"},
        "buildx.build.ref": "builder/builder0/myriivjr2yo1v05aer54if9ms",
        "image.name": f"{IMAGE}:1.0.0-beta.5,{IMAGE}:latest",
    }
    if manifest is not None:
        metadata["containerimage.descriptor"] = {
            "mediaType": "application/vnd.oci.image.manifest.v1+json",
            "digest": manifest,
            "size": 3715,
            "platform": {"architecture": "amd64", "os": "linux"},
        }
        metadata["containerimage.digest"] = manifest
    if config is not None:
        metadata["containerimage.config.digest"] = config
    return metadata


def run_digest_check(
    tmp_path: Path, metadata: dict, pushed_manifest: str = TESTED, pushed_config: str = CONFIG
) -> subprocess.CompletedProcess:
    """Runs the check against a fake docker whose registry holds an index of the amd64 image
    pushed_manifest with config pushed_config and its attestation manifest."""
    index = {
        "manifests": [
            {"digest": pushed_manifest, "platform": {"os": "linux", "architecture": "amd64"}},
            {"digest": "sha256:att", "platform": {"os": "unknown", "architecture": "unknown"}},
        ]
    }
    manifests = {"sha256:index": index, pushed_manifest: {"config": {"digest": pushed_config}}}
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for digest, body in manifests.items():
        (tmp_path / digest.replace(":", "-")).write_text(json.dumps(body))
    fake = f"""#!/bin/sh
[ "$1 $2 $3 $4" = "buildx imagetools inspect --raw" ] || exit 9
cat "{tmp_path}/$(echo "${{5#*@}}" | tr : -)"
"""
    (bin_dir / "docker").write_text(fake)
    (bin_dir / "docker").chmod(0o755)
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "DIGEST": "sha256:index",
        "TESTED_METADATA": json.dumps(metadata),
    }
    run = STEPS["Check that the pushed image is the tested one"]["run"]
    return subprocess.run(["bash", "-c", run], env=env, capture_output=True, text=True)


needs_jq = pytest.mark.skipif(shutil.which("jq") is None, reason="needs jq, as the runner has")
REFUSED = "is not the image scripts/image-smoke tested"


@needs_jq
@pytest.mark.parametrize("config", [None, CONFIG], ids=["containerd store", "classic store"])
def test_the_digest_check_passes_on_the_tested_image(tmp_path, config):
    run = run_digest_check(tmp_path, metadata_of(TESTED, config))
    assert run.returncode == 0, run.stderr


@needs_jq
@pytest.mark.parametrize("config", [None, CONFIG], ids=["containerd store", "classic store"])
def test_the_digest_check_fails_on_another_image(tmp_path, config):
    other = run_digest_check(tmp_path, metadata_of(TESTED, config), OTHER, OTHER)
    assert other.returncode == 1
    assert REFUSED in other.stderr


@needs_jq
def test_the_digest_check_fails_when_one_tested_digest_differs(tmp_path):
    config_differs = run_digest_check(tmp_path, metadata_of(TESTED, OTHER))
    assert config_differs.returncode == 1
    assert REFUSED in config_differs.stderr
    manifest_differs = run_digest_check(tmp_path, metadata_of(OTHER, CONFIG))
    assert manifest_differs.returncode == 1
    assert REFUSED in manifest_differs.stderr


@needs_jq
def test_the_digest_check_passes_on_the_tested_config_alone(tmp_path):
    assert run_digest_check(tmp_path, metadata_of(None, CONFIG)).returncode == 0
    other = run_digest_check(tmp_path, metadata_of(None, CONFIG), pushed_config=OTHER)
    assert other.returncode == 1
    assert REFUSED in other.stderr


@needs_jq
@pytest.mark.parametrize("empty", [None, ""], ids=["missing", "empty"])
def test_the_digest_check_fails_without_a_tested_digest(tmp_path, empty):
    run = run_digest_check(tmp_path, metadata_of(empty, empty))
    assert run.returncode == 1
    assert REFUSED in run.stderr


RELEASE_STEPS = RELEASE["jobs"]["release"]["steps"]
SUCCESS = "${{ needs.image.result == 'success' }}"


def test_the_attestation_bundle_is_uploaded_as_the_artifact_provenance():
    steps = WORKFLOW["jobs"]["publish"]["steps"]
    attest = next(i for i, step in enumerate(steps) if step.get("id") == "attest")
    assert "attest-build-provenance" in steps[attest]["uses"]
    upload = steps[attest + 1]
    assert upload["uses"].startswith("actions/upload-artifact@")
    assert upload["with"]["name"] == "provenance"
    assert upload["with"]["path"] == "${{ steps.attest.outputs.bundle-path }}"
    assert upload["with"]["if-no-files-found"] == "error"
    assert upload["with"]["retention-days"] <= 7


def test_the_release_job_downloads_and_checks_the_provenance_only_after_the_image():
    names = [step.get("name") or step.get("uses", "") for step in RELEASE_STEPS]
    download = next(
        i for i, name in enumerate(names) if name.startswith("actions/download-artifact@")
    )
    check = names.index("Check the provenance attestation")
    assert download < check < names.index("Create the GitHub release")
    assert RELEASE_STEPS[download]["with"]["name"] == "provenance"
    assert RELEASE_STEPS[download]["if"] == SUCCESS
    assert RELEASE_STEPS[check]["if"] == SUCCESS
    assert RELEASE_STEPS[check]["id"] == "provenance"
    create = RELEASE_STEPS[names.index("Create the GitHub release")]
    assert create["env"]["PROVENANCE"] == "${{ steps.provenance.outputs.file }}"
    assert RELEASE["jobs"]["release"]["permissions"] == {"contents": "write"}


def fake_gh(tmp_path: Path, script: str) -> dict[str, str]:
    """A gh on PATH that logs its arguments to gh.log and then runs script."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "gh").write_text(
        f'#!/bin/bash\nprintf "%s\\n" "$*" >>"{tmp_path}/gh.log"\n{script}\n'
    )
    (bin_dir / "gh").chmod(0o755)
    return {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "RUNNER_TEMP": str(tmp_path)}


def run_provenance_check(tmp_path: Path, verify_exit: int, bundles: int = 1):
    env = fake_gh(tmp_path, f'[ "$1 $2" = "attestation verify" ] && exit {verify_exit}')
    (tmp_path / "provenance").mkdir()
    for n in range(bundles):
        (tmp_path / "provenance" / f"bundle{n}.json").write_text('{"bundle": 1}\n')
    output = tmp_path / "output"
    env |= {"VERSION": "1.0.0-beta.13", "GITHUB_OUTPUT": str(output)}
    step = next(s for s in RELEASE_STEPS if s.get("name") == "Check the provenance attestation")
    run = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True, text=True)
    return run, output


def test_the_provenance_check_verifies_the_image_with_the_bundle(tmp_path):
    run, output = run_provenance_check(tmp_path, 0)
    assert run.returncode == 0, run.stderr
    file = tmp_path / "bwtidy-1.0.0-beta.13.intoto.jsonl"
    assert file.read_text() == '{"bundle": 1}\n'
    assert output.read_text() == f"file={file}\n"
    assert (tmp_path / "gh.log").read_text() == (
        f"attestation verify oci://docker.io/tnek213/bwtidy:1.0.0-beta.13 --owner tnek213"
        f" --bundle {file}\n"
    )


@pytest.mark.parametrize(("verify_exit", "bundles"), [(1, 1), (0, 0), (0, 2)])
def test_the_provenance_check_fails_the_job_without_a_bundle_that_verifies(
    tmp_path, verify_exit, bundles
):
    run, output = run_provenance_check(tmp_path, verify_exit, bundles)
    assert run.returncode != 0
    assert not output.exists()


def run_create(tmp_path: Path, exists: bool, provenance: str):
    """Runs the step that creates the GitHub release, with a fake gh that finds the release when
    exists, and returns the calls of gh."""
    view = "exit 0" if exists else "exit 1"
    env = fake_gh(tmp_path, f'[ "$1 $2" = "release view" ] && {view}\nexit 0')
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "release").write_text("#!/bin/sh\necho notes\n")
    (scripts / "release").chmod(0o755)
    env |= {"TAG": "v1.0.0-beta.13", "VERSION": "1.0.0-beta.13", "PROVENANCE": provenance}
    step = next(s for s in RELEASE_STEPS if s.get("name") == "Create the GitHub release")
    run = subprocess.run(
        ["bash", "-c", step["run"]], cwd=tmp_path, env=env, capture_output=True, text=True
    )
    assert run.returncode == 0, run.stderr
    return (tmp_path / "gh.log").read_text().splitlines()


def test_a_new_release_gets_the_provenance_file(tmp_path):
    file = str(tmp_path / "bwtidy-1.0.0-beta.13.intoto.jsonl")
    create = run_create(tmp_path, False, file)[-1]
    assert create.startswith(f"release create v1.0.0-beta.13 {file} --title bwtidy 1.0.0-beta.13")
    assert create.endswith("--verify-tag --prerelease")


def test_a_rerun_that_finds_the_release_uploads_the_provenance_file(tmp_path):
    file = str(tmp_path / "bwtidy-1.0.0-beta.13.intoto.jsonl")
    calls = run_create(tmp_path, True, file)
    assert calls[1].startswith("release edit v1.0.0-beta.13 --notes-file")
    assert calls[2] == f"release upload v1.0.0-beta.13 {file} --clobber"
    assert len(calls) == 3


@pytest.mark.parametrize("exists", [False, True], ids=["create", "rerun"])
def test_without_the_image_the_release_has_no_file(tmp_path, exists):
    calls = run_create(tmp_path, exists, "")
    assert not any("intoto" in call or "upload" in call for call in calls)
    if not exists:
        assert calls[-1].startswith("release create v1.0.0-beta.13 --title")
