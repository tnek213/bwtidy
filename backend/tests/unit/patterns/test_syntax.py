"""The syntax of the pattern engine (bwtidy/patterns/syntax.py): what it takes and refuses."""

import pytest

from bwtidy.patterns import LIMITS, PatternError, compile_pattern


@pytest.mark.parametrize(
    "pattern,column",
    [
        (r"(?=a)", 2),
        (r"(a)\1", 4),
        (r"\b", 1),
        ("a**", 3),
        ("a*?", 3),
        ("a{", 3),
        ("a{1,2", 6),
        ("a{2,1}", 2),
        ("[abc", 1),
        ("[z-a]", 5),
        ("(ab", 1),
        ("a)", 2),
        ("*a", 1),
        ("a^b", 2),
        ("a$b", 2),
        (f"a{{{LIMITS.max_repeat + 1}}}", 3),
        ("(" * (LIMITS.max_depth + 1) + "a" + ")" * (LIMITS.max_depth + 1), LIMITS.max_depth + 1),
        (r"[\D]", 2),
        ("\\", 1),
        ("a{٣}", 3),
        ("a{²}", 3),
    ],
)
def test_a_rejected_pattern_names_its_column(pattern: str, column: int) -> None:
    with pytest.raises(PatternError) as caught:
        compile_pattern(pattern)
    assert caught.value.column == column
    assert f"(column {column})" in str(caught.value)


@pytest.mark.parametrize(
    "pattern",
    [
        f"((){{{LIMITS.max_repeat}}}){{{LIMITS.max_repeat}}}",
        f"((a{{0}}){{{LIMITS.max_repeat}}}){{{LIMITS.max_repeat}}}",
        "(" * LIMITS.max_depth + "a" + ")" * LIMITS.max_depth,
        f"a{{{LIMITS.max_repeat}}}",
        "^a$",
        r"a\$",
        "",
        "()",
        "a|",
    ],
)
def test_taken_patterns(pattern: str) -> None:
    assert compile_pattern(pattern).states <= LIMITS.max_states
