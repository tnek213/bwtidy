"""The builder of the automaton and its freeze into a CompiledPattern."""

import unicodedata
from collections import deque
from dataclasses import dataclass, field

from bwtidy.patterns.errors import PatternError
from bwtidy.patterns.limits import LIMITS
from bwtidy.patterns.score import CompiledPattern, Mark, Step
from bwtidy.patterns.syntax import (
    Alternation,
    Chars,
    CharSet,
    Concat,
    Empty,
    Node,
    Parser,
    Repeat,
)


@dataclass(slots=True)
class _BuildState:
    eps: list[int] = field(default_factory=list)
    chars: CharSet | None = None
    target: int = -1
    marks: list[Mark] = field(default_factory=list)


class _Builder:
    """Builds back to front: each fragment gets the state to go on to and returns its entry.

    A state has any number of epsilon moves and at most one character edge. Working out what comes
    next this way needs no state per concatenation, and a copy of a character set in x{0,100} is
    one state: the distance computation does its work per state, so this decides how long a value
    can be.
    """

    def __init__(self) -> None:
        self.states: list[_BuildState] = []

    def new(self) -> tuple[int, _BuildState]:
        if len(self.states) >= LIMITS.max_states:
            raise PatternError(
                f"pattern too large (more than {LIMITS.max_states} states"
                " after expanding repetitions)"
            )
        state = _BuildState()
        self.states.append(state)
        return len(self.states) - 1, state

    def set_chars(self, state: _BuildState, chars: CharSet, target: int) -> None:
        ## a set nothing can match is no edge at all: no character could be inserted or put there
        if not chars.is_empty:
            state.chars = chars
            state.target = target

    def build(self, node: Node, then: int) -> int:
        match node:
            case Empty():
                return then
            case Chars(chars):
                entry, state = self.new()
                self.set_chars(state, chars, then)
                return entry
            case Concat(items):
                for item in reversed(items):
                    then = self.build(item, then)
                return then
            case Alternation(branches):
                entry, state = self.new()
                state.eps = [self.build(branch, then) for branch in branches]
                return entry
            case Repeat(_, _, _, None):
                return self.build_plain_repeat(node, then)
            case Repeat():
                return self.build_counted(node, then)

    def build_plain_repeat(self, node: Repeat, then: int) -> int:
        if node.high == 1:
            return self.build_copy(node.item, then, skip=then)
        loop, state = self.new()
        if node.low == 1:
            entry = self.build(node.item, loop)
            state.eps = [entry, then]
            return entry
        self.build_into(node.item, state, loop)
        state.eps.append(then)
        return loop

    def build_into(self, item: Node, state: _BuildState, then: int) -> None:
        """One copy of the item that starts in a state that exists already."""
        if isinstance(item, Chars):
            self.set_chars(state, item.chars, then)
        else:
            state.eps.append(self.build(item, then))

    def build_copy(self, item: Node, then: int, skip: int | None) -> int:
        """One copy of the item that goes on to then, and that can be skipped when skip is set."""
        if isinstance(item, Chars):
            entry, state = self.new()
            self.set_chars(state, item.chars, then)
            if skip is not None:
                state.eps.append(skip)
            return entry
        inner = self.build(item, then)
        if skip is None:
            return inner
        entry, state = self.new()
        state.eps = [inner, skip]
        return entry

    def build_counted(self, node: Repeat, then: int) -> int:
        """A {n}, {n,} or {n,m}.

        Every state that is only reached with a copy finished carries a mark, so walking an
        alignment tells how many copies it used.
        """
        counted = node.counted
        assert counted is not None
        top = node.low if node.high is None else node.high
        after, tail = self.new()
        tail.marks.append(Mark(counted, top))
        if node.high is None:
            tail.eps.append(self.build_open_end(node.item, counted, then))
        else:
            tail.eps.append(then)
        for copy in range(top, 0, -1):
            skip = then if copy > node.low else None
            after = self.build_copy(node.item, after, skip)
            if copy > 1:
                self.states[after].marks.append(Mark(counted, copy - 1))
        return after

    def build_open_end(self, item: Node, counted: int, then: int) -> int:
        """The loop of a {n,}: each time around passes a state that adds one copy."""
        again, again_state = self.new()
        again_state.marks.append(Mark(counted, None))
        loop, state = self.new()
        self.build_into(item, state, again)
        state.eps.append(then)
        again_state.eps.append(loop)
        return loop


def compile_pattern(
    pattern: str, ignore_case: bool = False, whole_value: bool = True
) -> CompiledPattern:
    """Compile a pattern, or raise a PatternError. Costs little: limits apply before any work.

    whole_value False lets the match cover any part of the value (see the package docstring).
    """
    pattern = unicodedata.normalize("NFC", pattern)
    if len(pattern) > LIMITS.max_pattern_len:
        raise PatternError(f"pattern longer than {LIMITS.max_pattern_len} characters")
    parser = Parser(pattern)
    node = parser.parse()
    builder = _Builder()
    accept, _ = builder.new()
    start = builder.build(node, accept)
    return _freeze(pattern, ignore_case, whole_value, parser, builder.states, start, accept)


def _distances_to_accept(states: list[_BuildState], accept: int) -> list[int | None]:
    """The fewest characters from each state to accept, None when it cannot get there."""
    into: list[list[tuple[int, int]]] = [[] for _ in states]
    for index, state in enumerate(states):
        for target in state.eps:
            into[target].append((index, 0))
        if state.target >= 0:
            into[state.target].append((index, 1))
    left: list[int | None] = [None] * len(states)
    left[accept] = 0
    queue = deque([accept])
    while queue:
        target = queue.popleft()
        distance = left[target]
        assert distance is not None
        for source, weight in into[target]:
            known = left[source]
            if known is None or distance + weight < known:
                left[source] = distance + weight
                if weight == 0:
                    queue.appendleft(source)
                else:
                    queue.append(source)
    return left


def _reverse_postorder(states: list[_BuildState], start: int, live: list[bool]) -> list[int]:
    """The live states reached from start, ordered so that only loop closing moves go backwards."""
    order: list[int] = []
    seen = {start}
    stack = [(start, iter(_targets(states[start], live)))]
    while stack:
        state, targets = stack[-1]
        for target in targets:
            if target not in seen:
                seen.add(target)
                stack.append((target, iter(_targets(states[target], live))))
                break
        else:
            order.append(state)
            stack.pop()
    order.reverse()
    return order


def _live_eps(state: _BuildState, live: list[bool]) -> list[int]:
    return [target for target in state.eps if live[target]]


def _targets(state: _BuildState, live: list[bool]) -> list[int]:
    targets = _live_eps(state, live)
    if state.target >= 0 and live[state.target]:
        targets.append(state.target)
    return targets


def _freeze(
    pattern: str,
    ignore_case: bool,
    whole_value: bool,
    parser: Parser,
    states: list[_BuildState],
    start: int,
    accept: int,
) -> CompiledPattern:
    left = _distances_to_accept(states, accept)
    shortest = left[start]
    if shortest is None:
        raise PatternError("pattern can never match anything")
    live = [distance is not None for distance in left]
    order = _reverse_postorder(states, start, live)
    number = {state: index for index, state in enumerate(order)}
    sets: dict[CharSet, int] = {}
    program: list[Step] = []
    eps_into: list[list[int]] = [[] for _ in order]
    chars_into: list[list[tuple[int, int]]] = [[] for _ in order]
    for index, old in enumerate(order):
        state = states[old]
        distance = left[old]
        assert distance is not None
        eps = tuple(number[target] for target in _live_eps(state, live))
        for target in eps:
            eps_into[target].append(index)
        target = -1
        chars = -1
        if state.chars is not None and live[state.target]:
            target = number[state.target]
            chars = sets.setdefault(state.chars, len(sets))
            chars_into[target].append((index, chars))
        program.append((index, eps, target, chars, distance))
    return CompiledPattern(
        pattern=pattern,
        ignore_case=ignore_case,
        whole_value=whole_value,
        states=len(order),
        max_repeat=parser.max_repeat,
        shortest=shortest,
        _free_prefix=not whole_value and not parser.anchored_start,
        _free_suffix=not whole_value and not parser.anchored_end,
        _counted=parser.counted,
        _accept=number[accept],
        _sets=tuple(sets),
        _program=tuple(program),
        _eps_into=tuple(tuple(sources) for sources in eps_into),
        _chars_into=tuple(tuple(sources) for sources in chars_into),
        _marks=tuple(tuple(states[old].marks) for old in order),
    )
