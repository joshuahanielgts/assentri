"""Application entrypoint for the sample repository."""

from src.utils import add_numbers, format_title


def run_summary(name: str, values: list[int]) -> str:
    """Compute the sum of values and return a formatted summary line."""
    total = add_numbers(values)
    header = format_title(name)
    return f"{header}: total={total}"
