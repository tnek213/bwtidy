"""The syntax of a pattern: character sets, the syntax tree and the parser."""

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from typing import NoReturn

from bwtidy.patterns.errors import PatternError
from bwtidy.patterns.limits import LIMITS

LAST_CODE_POINT = 0x10FFFF
END_OF_VALUE = "the end of the value"
MAX_LISTED_RANGES = 8
SHORTEST_SHOWN_RANGE = 3


def _show(code: int) -> str:
    names = {9: "a tab", 10: "a newline", 13: "a carriage return", 32: "a space"}
    if code in names:
        return names[code]
    char = chr(code)
    return char if char.isprintable() else f"U+{code:04X}"


@dataclass(frozen=True, slots=True)
class CharSet:
    """A set of code points as sorted, merged, inclusive ranges, optionally negated."""

    ranges: tuple[tuple[int, int], ...]
    negated: bool = False

    @classmethod
    def of(cls, ranges: Iterable[tuple[int, int]], negated: bool = False) -> "CharSet":
        merged: list[tuple[int, int]] = []
        for low, high in sorted(ranges):
            if merged and low <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(merged[-1][1], high))
            else:
                merged.append((low, high))
        return cls(tuple(merged), negated)

    def _in_ranges(self, char: str) -> bool:
        code = ord(char)
        index = bisect_right(self.ranges, (code, LAST_CODE_POINT + 1))
        return index > 0 and self.ranges[index - 1][1] >= code

    def matches(self, variants: Iterable[str]) -> bool:
        """Whether a character matches, given it and its case variants.

        The negation comes after the variants: with ignore case [^a] takes neither a nor A.
        """
        return any(self._in_ranges(char) for char in variants) != self.negated

    @property
    def is_empty(self) -> bool:
        return self.negated and self.ranges == ((0, LAST_CODE_POINT),)

    def describe(self) -> str:
        """Short readable text for what the set takes, never with a raw control character."""
        if self.negated:
            if self.ranges == ((10, 10),):
                return "any character except a newline"
            return f"any character except {_describe_ranges(self.ranges)}"
        return _describe_ranges(self.ranges)


type Ranges = tuple[tuple[int, int], ...]

DIGITS: Ranges = ((48, 57),)
UPPER: Ranges = ((65, 90),)
LOWER: Ranges = ((97, 122),)
WORD: Ranges = ((48, 57), (65, 90), (95, 95), (97, 122))
SPACE: Ranges = ((9, 13), (32, 32))
SHORTHANDS = {"d": DIGITS, "w": WORD, "s": SPACE}
SIMPLE_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "f": "\f", "v": "\v"}
DOT = CharSet.of([(10, 10)], negated=True)
RANGE_NAMES: dict[Ranges, str] = {
    DIGITS: "a digit",
    UPPER: "a letter A-Z",
    LOWER: "a letter a-z",
    UPPER + LOWER: "a letter",
    WORD: "a letter, digit or underscore",
    SPACE: "a whitespace character",
}


def _describe_ranges(ranges: Ranges) -> str:
    if ranges in RANGE_NAMES:
        return RANGE_NAMES[ranges]
    parts: list[str] = []
    for low, high in ranges:
        if high - low < SHORTEST_SHOWN_RANGE:
            parts.extend(_show(code) for code in range(low, high + 1))
        else:
            parts.append(f"{_show(low)}-{_show(high)}")
    if len(parts) == 1:
        return parts[0]
    if len(parts) > MAX_LISTED_RANGES:
        parts = [*parts[:MAX_LISTED_RANGES], "..."]
    return f"one of {', '.join(parts)}"


@dataclass(frozen=True, slots=True)
class Empty:
    pass


@dataclass(frozen=True, slots=True)
class Chars:
    chars: CharSet


@dataclass(frozen=True, slots=True)
class Concat:
    items: "tuple[Node, ...]"


@dataclass(frozen=True, slots=True)
class Alternation:
    branches: "tuple[Node, ...]"


@dataclass(frozen=True, slots=True)
class Repeat:
    """A quantifier. counted is the index among the {n} quantifiers, None for * + and ?."""

    item: "Node"
    low: int
    high: int | None
    counted: int | None


type Node = Empty | Chars | Concat | Alternation | Repeat


class Parser:
    def __init__(self, pattern: str) -> None:
        self.pattern = pattern
        self.at = 0
        self.end = len(pattern)
        self.depth = 0
        self.counted = 0
        self.max_repeat = 0
        self.anchored_start = False
        self.anchored_end = False

    def fail(self, message: str, at: int | None = None) -> NoReturn:
        raise PatternError(message, (self.at if at is None else at) + 1)

    def peek(self) -> str | None:
        return self.pattern[self.at] if self.at < self.end else None

    def parse(self) -> Node:
        if self.pattern.startswith("^"):
            self.at = 1
            self.anchored_start = True
        if self.end > self.at and self.pattern.endswith("$"):
            ## a $ after an odd number of backslashes is a literal
            body = self.pattern[:-1]
            if (len(body) - len(body.rstrip("\\"))) % 2 == 0:
                self.end -= 1
                self.anchored_end = True
        node = self.parse_alternation()
        if self.at < self.end:
            self.fail(f"unexpected {self.pattern[self.at]!r}")
        return node

    def parse_alternation(self) -> Node:
        branches = [self.parse_concat()]
        while self.peek() == "|":
            self.at += 1
            branches.append(self.parse_concat())
        return branches[0] if len(branches) == 1 else Alternation(tuple(branches))

    def parse_concat(self) -> Node:
        items: list[Node] = []
        while (char := self.peek()) is not None and char not in "|)":
            item = self.parse_repeat()
            if not isinstance(item, Empty):
                items.append(item)
        if not items:
            return Empty()
        return items[0] if len(items) == 1 else Concat(tuple(items))

    def at_quantifier(self) -> bool:
        char = self.peek()
        return char is not None and char in "*+?{"

    def parse_repeat(self) -> Node:
        atom = self.parse_atom()
        if not self.at_quantifier():
            return atom
        start = self.at
        low, high, counted = self.parse_quantifier()
        if self.at_quantifier():
            self.fail("lazy, possessive or stacked quantifiers are not supported")
        if high is not None and low > high:
            self.fail("quantifier min is larger than max", start)
        ## no copy of nothing is ever built, so ((){100}){100} costs no time and no states
        if isinstance(atom, Empty) or high == 0:
            return Empty()
        return Repeat(atom, low, high, counted)

    def parse_quantifier(self) -> tuple[int, int | None, int | None]:
        char = self.pattern[self.at]
        self.at += 1
        if char == "*":
            return 0, None, None
        if char == "+":
            return 1, None, None
        if char == "?":
            return 0, 1, None
        low = self.parse_count()
        if low is None:
            self.fail("expected a number after '{' (use \\{ for a literal brace)")
        high: int | None = low
        if self.peek() == ",":
            self.at += 1
            high = self.parse_count()
        elif self.peek() != "}":
            self.fail("expected ',' or '}' in quantifier")
        if self.peek() != "}":
            self.fail("expected '}' to close quantifier")
        self.at += 1
        counted = self.counted
        self.counted += 1
        self.max_repeat = max(self.max_repeat, low, high or 0)
        return low, high, counted

    def parse_count(self) -> int | None:
        start = self.at
        ## isdigit takes superscripts and other scripts, which int() then refuses or misreads
        while self.at < self.end and self.pattern[self.at] in "0123456789":
            self.at += 1
        if start == self.at:
            return None
        count = int(self.pattern[start : self.at])
        if count > LIMITS.max_repeat:
            self.fail(f"repeat count larger than {LIMITS.max_repeat}", start)
        return count

    def parse_atom(self) -> Node:
        char = self.pattern[self.at]
        if char == "(":
            return self.parse_group()
        if char == "[":
            return Chars(self.parse_class())
        if char == ".":
            self.at += 1
            return Chars(DOT)
        if char == "\\":
            escaped = self.parse_escape(in_class=False)
            if isinstance(escaped, CharSet):
                return Chars(escaped)
            return Chars(CharSet.of([(ord(escaped), ord(escaped))]))
        if char in "*+?{":
            self.fail("nothing to repeat")
        if char in "^$":
            self.fail("anchors are only allowed at the very start or end")
        self.at += 1
        return Chars(CharSet.of([(ord(char), ord(char))]))

    def parse_group(self) -> Node:
        start = self.at
        self.depth += 1
        if self.depth > LIMITS.max_depth:
            self.fail("groups nested too deeply")
        self.at += 1
        if self.pattern.startswith("?:", self.at):
            self.at += 2
        elif self.peek() == "?":
            self.fail("unsupported group type (lookarounds and the like)")
        node = self.parse_alternation()
        if self.peek() != ")":
            self.fail("missing ')'", start)
        self.at += 1
        self.depth -= 1
        return node

    def parse_class(self) -> CharSet:
        start = self.at
        self.at += 1
        negated = self.peek() == "^"
        if negated:
            self.at += 1
        ranges: list[tuple[int, int]] = []
        first = True
        while True:
            if self.at >= self.end:
                self.fail("unterminated character class", start)
            if self.pattern[self.at] == "]" and not first:
                self.at += 1
                return CharSet.of(ranges, negated)
            first = False
            low = self.parse_class_char()
            if isinstance(low, CharSet):
                ranges.extend(low.ranges)
            elif self.peek() == "-" and self.at + 1 < self.end and self.pattern[self.at + 1] != "]":
                self.at += 1
                high = self.parse_class_char()
                if isinstance(high, CharSet):
                    self.fail("a shorthand cannot end a range")
                if ord(high) < ord(low):
                    self.fail("range out of order")
                ranges.append((ord(low), ord(high)))
            else:
                ranges.append((ord(low), ord(low)))

    def parse_class_char(self) -> CharSet | str:
        char = self.pattern[self.at]
        if char == "\\":
            return self.parse_escape(in_class=True)
        self.at += 1
        return char

    def parse_escape(self, in_class: bool) -> CharSet | str:
        start = self.at
        self.at += 1
        if self.at >= self.end:
            self.fail("trailing backslash", start)
        char = self.pattern[self.at]
        self.at += 1
        if char in SHORTHANDS:
            return CharSet.of(SHORTHANDS[char])
        if char.isupper() and char.lower() in SHORTHANDS:
            if in_class:
                self.fail(f"\\{char} is not supported inside [ ]", start)
            return CharSet.of(SHORTHANDS[char.lower()], negated=True)
        if char in SIMPLE_ESCAPES:
            return SIMPLE_ESCAPES[char]
        if not char.isalnum():
            return char
        self.fail(f"unsupported escape \\{char}", start)
