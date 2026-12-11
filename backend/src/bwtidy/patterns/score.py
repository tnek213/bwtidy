"""CompiledPattern and its score: the edit distance of a value to a full match."""

import unicodedata
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

from bwtidy.patterns.errors import ValueTooLong
from bwtidy.patterns.limits import LIMITS
from bwtidy.patterns.syntax import END_OF_VALUE, CharSet


@dataclass(frozen=True, slots=True)
class Mark:
    """What passing a state says about a counted repetition.

    copies is how many copies are done at that point, None for one more than before.
    """

    counted: int
    copies: int | None


@dataclass(frozen=True, slots=True)
class FormatResult:
    """How close a value comes to a full match. It holds no character of the value.

    first_edit is the position (in code points of the NFC normalized value) of the first edit on
    one optimal alignment, expected is what that alignment needed there, both None for a full
    match. repeats_used has one number per counted repetition in the order of the pattern: the
    copies the alignment used, for a repetition inside another one the most in any single run.
    steps counts the state updates of the computation.
    """

    distance: int
    score: float
    first_edit: int | None
    expected: str | None
    repeats_used: tuple[int, ...]
    steps: int


## one state of the automaton as the distance loop reads it: (state, its epsilon targets, its
## character target or -1, the index of its character set, the fewest characters left to the end)
type Step = tuple[int, tuple[int, ...], int, int, int]

type _Cell = tuple[int, int]

## SKIP passes over a character before the matched part, free when the pattern takes part of a value
DELETE, SUBSTITUTE, INSERT, MATCH, EPSILON, SKIP = range(6)


class _Move(NamedTuple):
    kind: int
    source: _Cell
    target: _Cell
    chars: CharSet | None


def _advance(
    program: Sequence[Step],
    costs: list[int],
    next_costs: list[int],
    hits: Sequence[bool],
    bound: int,
    remaining: int,
) -> int:
    """Settle the costs of one position and push them on to the next. The state updates done.

    States are numbered so that only the moves that close a loop go backwards, so one sweep
    settles a pattern without loops. A sweep sets a flag when it improves a state behind it, and
    then sweeps again, which is needed at most a few times.

    A state is skipped when it cannot stay within the bound: the characters it still needs beyond
    the remaining ones of the value can only come from insertions.
    """
    reach = bound + remaining
    steps = 0
    while True:
        sweep_again = False
        steps += len(program)
        for state, eps, target, chars, left in program:
            cost = costs[state]
            if cost > bound or cost + left > reach:
                steps -= 1
                continue
            edited = cost + 1
            if next_costs[state] > edited:
                next_costs[state] = edited
            for reached in eps:
                if costs[reached] > cost:
                    costs[reached] = cost
                    if reached < state:
                        sweep_again = True
            if target >= 0:
                if costs[target] > edited:
                    costs[target] = edited
                    if target < state:
                        sweep_again = True
                moved = cost if hits[chars] else edited
                if next_costs[target] > moved:
                    next_costs[target] = moved
        if not sweep_again:
            return steps


def _case_variants(char: str) -> tuple[str, ...]:
    return tuple({v for v in (char, char.lower(), char.upper()) if len(v) == 1})


@dataclass(frozen=True, slots=True)
class CompiledPattern:
    """A compiled pattern with its facts, safe to share: score keeps nothing between calls."""

    pattern: str
    ignore_case: bool
    whole_value: bool
    states: int
    max_repeat: int
    shortest: int
    _free_prefix: bool = field(repr=False)
    _free_suffix: bool = field(repr=False)
    _counted: int = field(repr=False)
    _accept: int = field(repr=False)
    _sets: tuple[CharSet, ...] = field(repr=False)
    _program: tuple[Step, ...] = field(repr=False)
    _eps_into: tuple[tuple[int, ...], ...] = field(repr=False)
    _chars_into: tuple[tuple[tuple[int, int], ...], ...] = field(repr=False)
    _marks: tuple[tuple[Mark, ...], ...] = field(repr=False)

    def _hits_of(self, char: str) -> tuple[bool, ...]:
        variants = _case_variants(char) if self.ignore_case else (char,)
        return tuple(chars.matches(variants) for chars in self._sets)

    def score(self, value: str) -> FormatResult:
        text = unicodedata.normalize("NFC", value)
        length = len(text)
        if length > LIMITS.max_value_len:
            raise ValueTooLong(f"value longer than {LIMITS.max_value_len} characters")
        ## any value becomes the shortest match with this many edits, so no alignment costs more,
        ## and with a free start and end so does the empty part of the value
        partial = self._free_prefix and self._free_suffix
        bound = self.shortest if partial else max(length, self.shortest)
        hits = {char: self._hits_of(char) for char in set(text)}
        no_hits = (False,) * len(self._sets)
        unreached = bound + 1
        costs = [unreached] * self.states
        costs[0] = 0
        tables: list[list[int]] = []
        steps = 0
        for position in range(length + 1):
            next_costs = [unreached] * self.states
            ## a free character before the match is a self loop on the start state
            if self._free_prefix:
                next_costs[0] = 0
            row = hits[text[position]] if position < length else no_hits
            remaining = length - position
            steps += _advance(self._program, costs, next_costs, row, bound, remaining)
            tables.append(costs)
            costs = next_costs
        end = self._match_end(tables, length)
        distance = tables[end][self._accept]
        moves = self._alignment(tables, text, hits, end)
        first_edit, expected = _first_edit(moves)
        matched = end - sum(1 for move in moves if move.kind == SKIP)
        return FormatResult(
            distance=distance,
            score=1.0 if distance == 0 else 1 - distance / max(matched, self.shortest, 1),
            first_edit=first_edit,
            expected=expected,
            repeats_used=self._repeats_used(moves),
            steps=steps,
        )

    def _match_end(self, tables: list[list[int]], length: int) -> int:
        """Where the matched part ends: the end of the value, or with a free end the last position
        where the accept state costs least (the characters after it are free)."""
        if not self._free_suffix:
            return length
        accept = self._accept
        return min(range(length, -1, -1), key=lambda position: tables[position][accept])

    def _before(
        self, cell: _Cell, tables: list[list[int]], text: str, hits: dict[str, tuple[bool, ...]]
    ) -> Iterator[_Move]:
        """The moves that can end in a cell at its cost, the edits first, found one at a time.

        An alignment is found from its end, so taking the edits first leaves them as late in the
        value as possible: 12345 against \\d{4} gets its edit at the 5, not at the 1. Lazily, as the
        end of x{0,100} has a hundred moves into it and is passed once per deleted character.
        """
        position, state = cell
        here = tables[position]
        cost = here[state]
        consumes = position > 0
        before = tables[position - 1] if consumes else here
        row = hits[text[position - 1]] if consumes else ()
        if consumes and before[state] == cost - 1:
            yield _Move(DELETE, (position - 1, state), cell, None)
        for source, chars in self._chars_into[state]:
            if consumes and not row[chars] and before[source] == cost - 1:
                yield _Move(SUBSTITUTE, (position - 1, source), cell, self._sets[chars])
            if here[source] == cost - 1:
                yield _Move(INSERT, (position, source), cell, self._sets[chars])
        if consumes:
            for source, chars in self._chars_into[state]:
                if row[chars] and before[source] == cost:
                    yield _Move(MATCH, (position - 1, source), cell, self._sets[chars])
        for source in self._eps_into[state]:
            if here[source] == cost:
                yield _Move(EPSILON, (position, source), cell, None)
        if consumes and state == 0 and self._free_prefix:
            yield _Move(SKIP, (position - 1, 0), cell, None)

    def _alignment(
        self, tables: list[list[int]], text: str, hits: dict[str, tuple[bool, ...]], end: int
    ) -> list[_Move]:
        """One optimal alignment that ends at end, first move first.

        A depth first search, not a plain walk back: epsilon moves of (a*)* form a cycle of equal
        costs, where the first move that fits can lead back to a cell already seen.
        """
        last = (end, self._accept)
        origin = (0, 0)
        onward: dict[_Cell, _Move | None] = {last: None}
        stack = [(last, self._before(last, tables, text, hits))]
        while stack[-1][0] != origin:
            for move in stack[-1][1]:
                if move.source not in onward:
                    onward[move.source] = move
                    stack.append((move.source, self._before(move.source, tables, text, hits)))
                    break
            else:
                stack.pop()
        moves: list[_Move] = []
        step = onward[origin]
        while step is not None:
            moves.append(step)
            step = onward[step.target]
        return moves

    def _repeats_used(self, moves: list[_Move]) -> tuple[int, ...]:
        run = [0] * self._counted
        used = [0] * self._counted

        def arrive(state: int) -> None:
            for mark in self._marks[state]:
                index = mark.counted
                run[index] = run[index] + 1 if mark.copies is None else mark.copies
                used[index] = max(used[index], run[index])

        arrive(0)
        for move in moves:
            if move.kind not in (DELETE, SKIP):
                arrive(move.target[1])
        return tuple(used)


def _first_edit(moves: list[_Move]) -> tuple[int | None, str | None]:
    for index, move in enumerate(moves):
        if move.kind in (MATCH, EPSILON, SKIP):
            continue
        position = move.source[0]
        if move.chars is not None:
            return position, move.chars.describe()
        ## a deleted character needed nothing itself: what comes next on the alignment is what the
        ## value should have had there
        for later in moves[index + 1 :]:
            if later.chars is not None:
                return position, later.chars.describe()
        return position, END_OF_VALUE
    return None, None
