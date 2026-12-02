from __future__ import annotations

from pathlib import Path

import pytest

from app.diffs import DiffError, parse_hunks, validate_hunks_against_base


def test_parse_hunks_and_validate_correct_hunk_passes() -> None:
    base_text = "line1\nline2\nline3\nline4\n"
    diff = (
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -2,2 +2,2 @@\n"
        " line2\n"
        "-line3\n"
        "+line3_updated\n"
    )
    hunks = parse_hunks(diff)
    assert len(hunks) == 1
    assert hunks[0].old_start == 2
    assert hunks[0].old_count == 2
    assert hunks[0].new_start == 2
    assert hunks[0].new_count == 2

    validate_hunks_against_base(diff, base_text)


def test_validate_hunks_wrong_old_count_fails() -> None:
    base_text = "line1\nline2\nline3\n"
    diff = (
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,5 +1,2 @@\n"
        " line1\n"
        "-line2\n"
        "+line2_new\n"
    )
    with pytest.raises(DiffError, match="hunk line count mismatch"):
        validate_hunks_against_base(diff, base_text)


def test_validate_hunks_context_mismatch_fails() -> None:
    base_text = "line1\nline2\nline3\n"
    diff = (
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,2 +1,2 @@\n"
        " line1\n"
        "-wrong_line\n"
        "+line2_new\n"
    )
    with pytest.raises(DiffError, match="context mismatch at line 2"):
        validate_hunks_against_base(diff, base_text)


def test_parse_hunks_malformed_header_fails() -> None:
    diff = "--- a/app.py\n+++ b/app.py\n@@ bad header @@\n-a\n+b\n"
    with pytest.raises(DiffError):
        parse_hunks(diff)


def test_phase2_utils_diff_hunk_against_11_line_utils_fails() -> None:
    utils_path = Path(__file__).resolve().parent / "fixtures" / "sample_repo" / "src" / "utils.py"
    base_text = utils_path.read_text(encoding="utf-8")
    assert len(base_text.splitlines()) == 11

    # Simulated 3B diff claiming @@ -4,6 +4,7 @@ against the 11-line utils.py
    bad_diff = (
        "--- a/src/utils.py\n"
        "+++ b/src/utils.py\n"
        "@@ -4,6 +4,7 @@\n"
        " def add_numbers(values: list[int]) -> int:\n"
        "-    return sum(values)\n"
        "+    \"\"\"Return the integer sum of values.\"\"\"\n"
        "+    return sum(values)\n"
    )
    with pytest.raises(DiffError):
        validate_hunks_against_base(bad_diff, base_text)
