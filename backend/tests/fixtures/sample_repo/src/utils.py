"""Utility helpers for the sample repository."""


def add_numbers(values: list[int]) -> int:
    """Return the integer sum of values."""
    return sum(values)


def format_title(title: str) -> str:
    """Normalize whitespace and convert title to title case."""
    return " ".join(title.split()).title()
