"""Tests for Pass@K computation and analysis scripts."""

from __future__ import annotations

import json
import math
from pathlib import Path

from analysis.pass_at_k import compute_pass_at_k, find_run_results, pass_at_k


class TestPassAtK:
    """Test the core Pass@K estimator."""

    def test_all_correct(self):
        """All samples correct → Pass@k = 1.0 for any k."""
        assert pass_at_k(n=5, c=5, k=1) == 1.0
        assert pass_at_k(n=5, c=5, k=3) == 1.0
        assert pass_at_k(n=5, c=5, k=5) == 1.0

    def test_none_correct(self):
        """No correct samples → Pass@k = 0.0 for any k."""
        assert pass_at_k(n=5, c=0, k=1) == 0.0
        assert pass_at_k(n=5, c=0, k=3) == 0.0
        assert pass_at_k(n=5, c=0, k=5) == 0.0

    def test_insufficient_samples(self):
        """k > n → NaN (not enough samples)."""
        result = pass_at_k(n=2, c=1, k=5)
        assert math.isnan(result)

    def test_one_of_five_correct(self):
        """1 correct of 5 total, Pass@1 = 1 - C(4,1)/C(5,1) = 1 - 4/5 = 0.2."""
        result = pass_at_k(n=5, c=1, k=1)
        assert abs(result - 0.2) < 1e-10

    def test_two_of_four_pass_at_two(self):
        """2 correct of 4, Pass@2 = 1 - C(2,2)/C(4,2) = 1 - 1/6 = 5/6."""
        result = pass_at_k(n=4, c=2, k=2)
        assert abs(result - 5 / 6) < 1e-10

    def test_boundary_k_equals_n(self):
        """k = n, c < n: Pass@k = 0 only if c = 0."""
        # 3 of 5, k=5 → 1 - C(2,5)/C(5,5) = 1 - 0/1 = 1.0
        assert pass_at_k(n=5, c=3, k=5) == 1.0
        # 0 of 5, k=5 → 0
        assert pass_at_k(n=5, c=0, k=5) == 0.0


class TestComputePassAtK:
    """Test aggregate Pass@K computation."""

    def test_single_instance_all_correct(self):
        """One instance, all runs correct."""
        instance_results = {
            "inst_a": [
                {"instance_id": "inst_a", "resolved": True},
                {"instance_id": "inst_a", "resolved": True},
                {"instance_id": "inst_a", "resolved": True},
            ]
        }
        results = compute_pass_at_k(instance_results, [1, 3])
        assert results["aggregate"]["pass@1"] == 1.0
        assert results["aggregate"]["pass@3"] == 1.0
        assert results["stats"]["n_instances"] == 1
        assert results["stats"]["total_samples"] == 3

    def test_two_instances_mixed(self):
        """Two instances: one all-correct, one all-wrong."""
        instance_results = {
            "good": [
                {"instance_id": "good", "resolved": True},
                {"instance_id": "good", "resolved": True},
            ],
            "bad": [
                {"instance_id": "bad", "resolved": False},
                {"instance_id": "bad", "resolved": False},
            ],
        }
        results = compute_pass_at_k(instance_results, [1])
        # Pass@1: good=1.0, bad=0.0, avg=0.5
        assert abs(results["aggregate"]["pass@1"] - 0.5) < 1e-10

    def test_stats_fields(self):
        """Verify stats are populated correctly."""
        instance_results = {
            "a": [{"instance_id": "a", "resolved": True}],
            "b": [
                {"instance_id": "b", "resolved": False},
                {"instance_id": "b", "resolved": True},
            ],
        }
        results = compute_pass_at_k(instance_results, [1])
        stats = results["stats"]
        assert stats["n_instances"] == 2
        assert stats["min_samples_per_instance"] == 1
        assert stats["max_samples_per_instance"] == 2
        assert stats["total_samples"] == 3


class TestFindRunResults:
    """Test discovery of results from directory structures."""

    def test_report_json_discovery(self, tmp_path: Path):
        """Finds resolved/unresolved from a report.json."""
        report = {
            "resolved": ["inst_1", "inst_2"],
            "unresolved": ["inst_3"],
        }
        report_file = tmp_path / "report.json"
        report_file.write_text(json.dumps(report))

        results = find_run_results([tmp_path])

        assert "inst_1" in results
        assert "inst_2" in results
        assert "inst_3" in results
        assert results["inst_1"][0]["resolved"] is True
        assert results["inst_3"][0]["resolved"] is False

    def test_output_jsonl_discovery(self, tmp_path: Path):
        """Finds instances from output.jsonl when no report exists."""
        entries = [
            {"instance_id": "a", "test_result": {"git_patch": "diff --git ..."}},
            {"instance_id": "b", "test_result": {"git_patch": ""}},
        ]
        output_file = tmp_path / "output.jsonl"
        with open(output_file, "w") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")

        results = find_run_results([tmp_path])

        assert "a" in results
        assert "b" in results
        assert results["a"][0]["has_patch"] is True
        assert results["b"][0]["has_patch"] is False

    def test_empty_directory(self, tmp_path: Path):
        """No results files → empty dict."""
        results = find_run_results([tmp_path])
        assert results == {}
