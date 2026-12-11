"""The pattern engine: how close a value comes to a full match of a pattern.

A pattern is untrusted text, so it never reaches a backtracking regex engine. It compiles to a
small automaton, and the work for one value is bounded by the value's length times the automaton's
states, both capped by the limits below.

The score is an edit distance: d is the least number of inserted, deleted or substituted
characters that turn the value into a full match, and score = 1 - d / max(len(value), shortest
match length, 1). It says that a value matches a format, never that it is valid: a pattern checks
shape, not meaning.

A pattern compiled with whole_value False may match any part of the value: d is then the least
number of edits that turn some part of the value into a full match (the characters before and
after that part are free), and len(value) in the score is the length of that part. A ^ first takes
the free characters before away, a $ last those after.

Syntax, anything else is a PatternError with the column:
  literals, a backslash before any character that is not a letter or digit, \\n \\t \\r \\f \\v
  .                any character except a newline
  [abc] [a-z] [^...]   classes, a ] first in a class is a literal
  \\d \\w \\s          ASCII shorthands, also inside classes
  \\D \\W \\S          their negations, outside classes only
  ( ) (?: )        groups, none of them capture
  |                alternation
  * + ? {n} {n,} {n,m}   quantifiers, no lazy or possessive ones
  ^ first, $ last  anchors: the match starts at the start of the value or ends at its end,
                   which a whole value match does anyway. Anywhere else they are an error.

The limits are in LIMITS. A longer pattern, a larger repeat count, more states after expanding
the repetitions or groups nested deeper is a PatternError, and a longer value a ValueTooLong.

Nothing here logs or keeps a value. An error message may quote the pattern, never a value. The
package imports nothing but the standard library, so it can stand alone.
"""

from bwtidy.patterns.automaton import compile_pattern
from bwtidy.patterns.errors import PatternError, ValueTooLong
from bwtidy.patterns.limits import LIMITS
from bwtidy.patterns.score import CompiledPattern, FormatResult

__all__ = [
    "LIMITS",
    "CompiledPattern",
    "FormatResult",
    "PatternError",
    "ValueTooLong",
    "compile_pattern",
]
