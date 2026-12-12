"""The fuzz target of the pattern engine: compile_pattern and CompiledPattern.score.

  python fuzz/fuzz_patterns.py [LIBFUZZER OPTIONS] [CORPUS]

Run it through scripts/fuzz (dev/testing.md, Fuzzing). An input is one byte of flags and then
UTF-8 text: bit 0 of the flags byte is ignore_case, bit 1 whole_value, and the text is the pattern,
a NUL and the value (no NUL leaves the value empty). A byte that is not UTF-8 becomes a lone
surrogate, so any input decodes. check holds the promises of the package docstring and raises on
one that breaks, which atheris reports as a finding.
"""

import sys
import unicodedata
from typing import NamedTuple

from bwtidy.patterns import LIMITS, PatternError, ValueTooLong, compile_pattern

SEPARATOR = "\x00"
IGNORE_CASE = 1
WHOLE_VALUE = 2


class Parts(NamedTuple):
    pattern: str
    ignore_case: bool
    whole_value: bool
    value: str


class BrokenPromise(Exception):
    """The pattern engine broke a promise of its docstring for one input."""


def decode(data: bytes) -> Parts:
    flags = data[0] if data else 0
    text = data[1:].decode("utf-8", "surrogateescape")
    pattern, _, value = text.partition(SEPARATOR)
    return Parts(pattern, bool(flags & IGNORE_CASE), bool(flags & WHOLE_VALUE), value)


def encode(parts: Parts) -> bytes:
    """The input that decode turns into parts, for the seed corpus."""
    flags = (IGNORE_CASE if parts.ignore_case else 0) | (WHOLE_VALUE if parts.whole_value else 0)
    text = f"{parts.pattern}{SEPARATOR}{parts.value}"
    return bytes([flags]) + text.encode("utf-8", "surrogateescape")


def check(parts: Parts) -> None:
    """Compile and score one input, raise BrokenPromise or the unexpected error on a finding."""
    try:
        compiled = compile_pattern(
            parts.pattern, ignore_case=parts.ignore_case, whole_value=parts.whole_value
        )
    except PatternError:
        return
    text = unicodedata.normalize("NFC", parts.value)
    too_long = len(text) > LIMITS.max_value_len
    try:
        result = compiled.score(parts.value)
    except ValueTooLong:
        if not too_long:
            raise BrokenPromise(f"ValueTooLong for a value of {len(text)} characters") from None
        return
    if too_long:
        raise BrokenPromise(f"no ValueTooLong for a value of {len(text)} characters")
    full = result.distance == 0
    if result.distance < 0:
        raise BrokenPromise(f"negative distance {result.distance}")
    if not 0 <= result.score <= 1:
        raise BrokenPromise(f"score {result.score} outside 0 to 1")
    if (result.score == 1) != full:
        raise BrokenPromise(f"score {result.score} with distance {result.distance}")
    if (result.first_edit is None) != full or (result.expected is None) != full:
        raise BrokenPromise(
            f"first_edit {result.first_edit} and expected {result.expected!r} "
            f"with distance {result.distance}"
        )
    if result.first_edit is not None and not 0 <= result.first_edit <= len(text):
        raise BrokenPromise(f"first_edit {result.first_edit} outside a value of {len(text)}")
    again = compiled.score(parts.value)
    if again != result:
        raise BrokenPromise(f"a second score gave {again}, the first {result}")


def test_one_input(data: bytes) -> None:
    check(decode(data))


def main() -> None:
    ## imported here so the unit test of check runs without atheris (the group fuzz)
    import atheris

    ## the pattern engine is imported above already, so instrument what is loaded
    atheris.instrument_all()
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
