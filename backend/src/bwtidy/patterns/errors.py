"""The errors of the pattern engine."""


class PatternError(ValueError):
    """A pattern the engine does not take. The column is 1-based, None when no column fits."""

    def __init__(self, message: str, column: int | None = None) -> None:
        self.message = message
        self.column = column
        super().__init__(message if column is None else f"{message} (column {column})")


class ValueTooLong(ValueError):
    """A value longer than LIMITS.max_value_len. The caller scores it 0."""
