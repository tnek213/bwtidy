"""The checks of the fuzz target backend/fuzz/fuzz_patterns.py, run without atheris."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from bwtidy.patterns import LIMITS

FUZZ = Path(__file__).resolve().parents[2] / "fuzz"
CORPUS = FUZZ / "corpus" / "patterns"
SEEDS = sorted(CORPUS.iterdir())


def load_target() -> ModuleType:
    spec = importlib.util.spec_from_file_location("fuzz_patterns", FUZZ / "fuzz_patterns.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


target = load_target()


def test_the_corpus_is_small():
    assert 0 < len(SEEDS) <= 40


@pytest.mark.parametrize("seed", SEEDS, ids=[seed.name for seed in SEEDS])
def test_every_seed_keeps_the_promises(seed: Path):
    target.check(target.decode(seed.read_bytes()))


def test_the_corpus_holds_valid_refused_and_slowest_patterns():
    kinds = {seed.name.split("-")[0] for seed in SEEDS}
    assert {"valid", "refused", "slowest"} <= kinds


@pytest.mark.parametrize(
    "parts",
    [
        ("a", False, True, "b"),
        ("", True, False, ""),
        ("x", True, True, "\udcff\x00z"),
    ],
)
def test_decode_reads_what_encode_writes(parts):
    assert target.decode(target.encode(target.Parts(*parts))) == target.Parts(*parts)


def test_decode_takes_any_bytes():
    assert target.decode(b"") == target.Parts("", False, False, "")
    assert target.decode(b"\x03a\xff\x00b") == target.Parts("a\udcff", True, True, "b")
    assert target.decode(b"\x04ab") == target.Parts("ab", False, False, "")


def test_a_value_just_too_long_is_refused_without_a_finding():
    target.check(target.Parts("a", False, True, "a" * (LIMITS.max_value_len + 1)))


def test_a_broken_promise_raises(monkeypatch):
    class Wrong:
        distance = 0
        score = 0.5
        first_edit = None
        expected = None

    class Compiled:
        def score(self, value):
            return Wrong()

    monkeypatch.setattr(target, "compile_pattern", lambda *args, **kwargs: Compiled())
    with pytest.raises(target.BrokenPromise, match="score 0.5 with distance 0"):
        target.check(target.Parts("a", False, True, "a"))


def test_an_unexpected_error_of_compile_pattern_is_a_finding(monkeypatch):
    def broken(*args, **kwargs):
        raise IndexError("boom")

    monkeypatch.setattr(target, "compile_pattern", broken)
    with pytest.raises(IndexError):
        target.check(target.Parts("a", False, True, "a"))
