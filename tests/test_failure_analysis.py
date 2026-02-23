"""Tests for failure analysis classification logic."""

from __future__ import annotations

from analysis.failure_analysis import (
    classify_failure,
    extract_patch_stats,
)


class TestClassifyFailure:
    """Test failure classification logic."""

    def test_resolved_via_report(self):
        """Instance in resolved list → 'resolved'."""
        entry = {"instance_id": "inst_1", "test_result": {"git_patch": "diff..."}}
        report = {"resolved": ["inst_1"], "unresolved": []}
        assert classify_failure(entry, report) == "resolved"

    def test_agent_error(self):
        """Entry with error field → 'agent_error'."""
        entry = {"instance_id": "inst_1", "error": "Connection refused"}
        assert classify_failure(entry, None) == "agent_error"

    def test_timeout_error(self):
        """Error mentioning timeout → 'timeout'."""
        entry = {"instance_id": "inst_1", "error": "Exceeded max_iteration limit"}
        assert classify_failure(entry, None) == "timeout"

    def test_api_error(self):
        """Error mentioning API → 'api_error'."""
        entry = {"instance_id": "inst_1", "error": "API rate_limit exceeded"}
        assert classify_failure(entry, None) == "api_error"

    def test_no_patch(self):
        """No git_patch → 'no_patch'."""
        entry = {"instance_id": "inst_1", "test_result": {"git_patch": ""}}
        assert classify_failure(entry, None) == "no_patch"

    def test_no_patch_none(self):
        """git_patch is None → 'no_patch'."""
        entry = {"instance_id": "inst_1", "test_result": {"git_patch": None}}
        assert classify_failure(entry, None) == "no_patch"

    def test_empty_patch_whitespace_only(self):
        """Patch with only whitespace changes → 'empty_patch'."""
        patch = """diff --git a/file.rs b/file.rs
--- a/file.rs
+++ b/file.rs
@@ -1,3 +1,3 @@
-
+
"""
        entry = {"instance_id": "inst_1", "test_result": {"git_patch": patch}}
        assert classify_failure(entry, None) == "empty_patch"

    def test_test_failure_via_report(self):
        """Has patch but unresolved in report → 'test_failure'."""
        entry = {
            "instance_id": "inst_1",
            "test_result": {"git_patch": "diff --git a/f.rs b/f.rs\n-old\n+new"},
        }
        report = {"resolved": [], "unresolved": ["inst_1"]}
        assert classify_failure(entry, report) == "test_failure"

    def test_pending_eval(self):
        """Has patch, no report → 'pending_eval'."""
        entry = {
            "instance_id": "inst_1",
            "test_result": {"git_patch": "diff --git a/f.rs b/f.rs\n-old\n+new"},
        }
        assert classify_failure(entry, None) == "pending_eval"


class TestExtractPatchStats:
    """Test patch statistics extraction."""

    def test_empty_patch(self):
        stats = extract_patch_stats("")
        assert stats["files_changed"] == 0
        assert stats["insertions"] == 0
        assert stats["deletions"] == 0

    def test_single_file_patch(self):
        patch = """diff --git a/src/main.rs b/src/main.rs
--- a/src/main.rs
+++ b/src/main.rs
@@ -1,3 +1,4 @@
 fn main() {
-    println!("old");
+    println!("new");
+    println!("extra");
 }
"""
        stats = extract_patch_stats(patch)
        assert stats["files_changed"] == 1
        assert stats["insertions"] == 2
        assert stats["deletions"] == 1
        assert "src/main.rs" in stats["files"]

    def test_multi_file_patch(self):
        patch = """diff --git a/src/lib.rs b/src/lib.rs
--- a/src/lib.rs
+++ b/src/lib.rs
-old_line
+new_line
diff --git a/src/main.rs b/src/main.rs
--- a/src/main.rs
+++ b/src/main.rs
-another_old
+another_new
"""
        stats = extract_patch_stats(patch)
        assert stats["files_changed"] == 2
        assert stats["insertions"] == 2
        assert stats["deletions"] == 2
