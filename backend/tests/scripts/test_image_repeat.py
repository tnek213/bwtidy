"""Two builds of the same Git archive, including a change to only the last layer."""

import json
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("config", "layers", "difference"),
    [
        ("config", ["base", "app"], ""),
        ("other", ["base", "app"], "config differs"),
        ("config", ["app", "base"], "layer 2 differs"),
        ("config", ["base"], "layer 2 differs"),
        ("config", ["base", "app", "extra"], "layer 3 differs"),
    ],
)
def test_comparison(load_script, monkeypatch, capsys, config, layers, difference):
    repeat = load_script("image-repeat")
    calls = []
    monkeypatch.setenv("BWTIDY_STARS", "42")

    def git(*args, name):
        return {
            "show": '{"version": "1.2.3"}',
            "log": "abcdef123 123456 261201 abcdef1",
        }[args[0]]

    def run(command, *, check, stdin=None, cwd=None):
        assert check
        if command[0] == "git":
            assert command[1:3] == ["archive", "-o"]
            assert command[-1] == "abcdef123"
            command[3].write_bytes(b"commit")
            return
        assert command[:3] == ["docker", "buildx", "build"]
        assert stdin is not None
        assert command[-1] == "-" and stdin.read() == b"commit"
        options = next(arg for arg in command if arg.startswith("--output="))
        assert options.startswith("--output=type=oci,tar=false,rewrite-timestamp=true,dest=")
        layout = Path(options.split("dest=")[1])
        calls.append([arg for arg in command if arg != options])
        (layout / "blobs/sha256").mkdir(parents=True)
        index = {"manifests": [{"digest": "sha256:image"}]}
        (layout / "index.json").write_text(json.dumps(index))
        first = len(calls) == 1
        manifest = {
            "config": {"digest": "config" if first else config},
            "layers": [{"digest": layer} for layer in (["base", "app"] if first else layers)],
        }
        (layout / "blobs/sha256/image").write_text(json.dumps(manifest))

    monkeypatch.setattr(repeat, "output", git)
    monkeypatch.setattr(repeat.subprocess, "run", run)
    assert repeat.main() == int(bool(difference))
    first, second = calls
    assert first == second
    assert {
        "--no-cache",
        "--platform=linux/amd64",
        "--target=app",
        "--provenance=false",
        "--sbom=false",
        "--build-arg=SOURCE_DATE_EPOCH=123456",
        "--build-arg=BWTIDY_STARS=42",
        "--build-arg=BWTIDY_COMMIT=261201 abcdef1",
        "--build-arg=BWTIDY_KROKI_URL",
    } <= set(first)
    result = capsys.readouterr()
    if difference:
        assert difference in result.err
    else:
        assert "all 2 layers match" in result.out
