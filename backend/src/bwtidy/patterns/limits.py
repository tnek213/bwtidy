"""The hard limits that keep the work for an untrusted pattern and a value small."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Limits:
    """The most a pattern and a value may hold. A pattern or value beyond them is refused."""

    max_pattern_len: int
    max_repeat: int
    max_states: int
    max_depth: int
    max_value_len: int


## one value takes at most about 50 ms with these: the work is sweeps * states * max_value_len, and
## tests/unit/patterns/test_score.py holds the slowest patterns a search found
LIMITS = Limits(
    max_pattern_len=500,
    max_repeat=100,
    max_states=120,
    max_depth=20,
    max_value_len=1000,
)
