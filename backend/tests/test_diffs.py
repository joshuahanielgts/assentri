from __future__ import annotations

import pytest

from app.diffs import DIFF_MAX_BYTES, DiffError, validate_unified_diff


def test_validate_unified_diff_valid_with_and_without_ab_prefix() -> None:
    diff_ab = (
        "--- a/src/app.py\n"
        "+++ b/src/app.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-old\n"
        "+new\n"
    )
    validate_unified_diff(diff_ab, "src/app.py")

    diff_plain = (
        "--- src/app.py\n"
        "+++ src/app.py\n"
        "@@ -1 +1 @@\n"
        "-old\n"
        "+new\n"
    )
    validate_unified_diff(diff_plain, "src/app.py")


def test_validate_unified_diff_missing_headers_or_hunk_fails() -> None:
    with pytest.raises(DiffError):
        validate_unified_diff("+++ b/src/app.py\n@@ -1 +1 @@\n-a\n+b\n", "src/app.py")

    with pytest.raises(DiffError):
        validate_unified_diff("--- a/src/app.py\n@@ -1 +1 @@\n-a\n+b\n", "src/app.py")

    with pytest.raises(DiffError):
        validate_unified_diff("--- a/src/app.py\n+++ b/src/app.py\n-a\n+b\n", "src/app.py")


def test_validate_unified_diff_wrong_file_path_fails() -> None:
    diff = (
        "--- a/src/other.py\n"
        "+++ b/src/other.py\n"
        "@@ -1 +1 @@\n"
        "-a\n"
        "+b\n"
    )
    with pytest.raises(DiffError, match="do not match expected file"):
        validate_unified_diff(diff, "src/app.py")


def test_validate_unified_diff_oversize_fails() -> None:
    big_body = "+" + ("x" * (DIFF_MAX_BYTES + 100)) + "\n"
    diff = f"--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n{big_body}"
    with pytest.raises(DiffError, match="maximum size"):
        validate_unified_diff(diff, "app.py")
