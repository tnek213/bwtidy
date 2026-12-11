"""The automaton of the pattern engine (bwtidy/patterns/automaton.py): its limits and facts."""

import pytest

from bwtidy.patterns import LIMITS, PatternError, compile_pattern
from tests.support.pattern_helpers import ISO_DATE, NOTHING


@pytest.mark.parametrize(
    "pattern",
    [
        "x" * (LIMITS.max_pattern_len + 1),
        f"(a{{{LIMITS.max_repeat}}}){{{LIMITS.max_repeat}}}",
        "a" * (LIMITS.max_states + 1),
        NOTHING,
        f"a{NOTHING}",
        f"({NOTHING})+",
    ],
)
def test_a_pattern_too_large_or_impossible_has_no_column(pattern: str) -> None:
    with pytest.raises(PatternError) as caught:
        compile_pattern(pattern)
    assert caught.value.column is None


@pytest.mark.parametrize(
    "pattern,states_at_most,max_repeat,shortest",
    [
        (r"\d{4,8}", 10, 8, 4),
        (ISO_DATE, 14, 4, 10),
        ("(a{2}){3}", 12, 3, 6),
        ("a|bc", 5, 0, 1),
        ("a*", 2, 0, 0),
        ("a+", 3, 0, 1),
        (f"a|{NOTHING}", 3, 0, 1),
        ("a{0}", 1, 0, 0),
        (".{0,100}", 102, 100, 0),
    ],
)
def test_facts(pattern: str, states_at_most: int, max_repeat: int, shortest: int) -> None:
    compiled = compile_pattern(pattern)
    assert 0 < compiled.states <= states_at_most
    assert compiled.max_repeat == max_repeat
    assert compiled.shortest == shortest
