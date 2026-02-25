"""
Multi-Instance Evaluation Analyzer.

Processes output from the 5-repo cross-project evaluation,
computing per-repo metrics, Pass@K, failure modes, and
generating a comprehensive evaluation report.

Usage:
    python analysis/multi_instance_report.py [output_dir]
"""

from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path


def pass_at_k(n: int, c: int, k: int) -> float:
    """Unbiased Pass@k estimator (Chen et al., 2021)."""
    if n < k:
        return float("nan")
    if c == 0:
        return 0.0
    if c >= n:
        return 1.0
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)


def load_results(output_dir: Path) -> list[dict]:
    """Load all result entries from output.jsonl and attempt-specific files."""
    entries: list[dict] = []
    for jsonl_file in sorted(output_dir.glob("output*.jsonl")):
        with open(jsonl_file) as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
    return entries


def extract_metrics(entry: dict) -> dict:
    """Extract key metrics from a single result entry."""
    metrics = entry.get("metrics", {})
    history = entry.get("history", [])

    # Count actions
    actions = [e for e in history if e.get("kind") == "ActionEvent"]
    action_kinds: dict[str, int] = defaultdict(int)
    for a in actions:
        act = a.get("action", {})
        kind = act.get("kind", "unknown")
        action_kinds[kind] += 1

    # Token usage
    token_usages = metrics.get("token_usages", [])
    total_prompt = sum(t.get("prompt_tokens", 0) for t in token_usages)
    total_completion = sum(t.get("completion_tokens", 0) for t in token_usages)
    total_cache = sum(t.get("cache_read_tokens", 0) for t in token_usages)

    # Latency
    latencies = metrics.get("response_latencies", [])
    lat_values = [l.get("latency", 0) for l in latencies if l.get("latency")]

    # Cost
    cost = metrics.get("accumulated_cost", 0.0)

    # Git patch
    git_patch = entry.get("git_patch", "")
    has_patch = bool(git_patch and git_patch.strip())
    patch_lines = len(git_patch.split("\n")) if has_patch else 0

    # Error
    error = entry.get("error")
    error_code = None
    if isinstance(error, str) and "MaxIterationsReached" in error:
        error_code = "MaxIterationsReached"
    elif error:
        error_code = "other_error"

    return {
        "n_actions": len(actions),
        "action_kinds": dict(action_kinds),
        "n_llm_calls": len(token_usages),
        "total_prompt_tokens": total_prompt,
        "total_completion_tokens": total_completion,
        "total_cache_tokens": total_cache,
        "cost": cost,
        "mean_latency": sum(lat_values) / len(lat_values) if lat_values else 0,
        "has_patch": has_patch,
        "patch_lines": patch_lines,
        "error_code": error_code,
    }


def generate_report(entries: list[dict]) -> str:
    """Generate markdown evaluation report."""
    lines: list[str] = []
    lines.append("# Multi-Instance Cross-Repo Evaluation Report")
    lines.append("")
    lines.append("## Overview")
    lines.append("")
    lines.append(f"- **Total results**: {len(entries)}")

    # Group by instance_id and attempt
    by_instance: dict[str, list[dict]] = defaultdict(list)
    for e in entries:
        iid = e.get("instance_id", "unknown")
        by_instance[iid].append(e)

    lines.append(f"- **Unique instances**: {len(by_instance)}")
    lines.append(f"- **Model**: bedrock/moonshotai.kimi-k2.5")
    lines.append(f"- **Max iterations**: 30")
    lines.append("")

    # Per-instance summary
    lines.append("## Per-Instance Results")
    lines.append("")
    lines.append("| Instance | Repo | Attempts | Patches | Actions (mean) | Cost (mean) | Status |")
    lines.append("|----------|------|----------|---------|----------------|-------------|--------|")

    instance_metrics: dict[str, list[dict]] = {}
    for iid, results in sorted(by_instance.items()):
        repo = iid.rsplit("-", 1)[0].replace("__", "/")
        metrics_list = [extract_metrics(r) for r in results]
        instance_metrics[iid] = metrics_list

        n_attempts = len(results)
        n_patches = sum(1 for m in metrics_list if m["has_patch"])
        mean_actions = sum(m["n_actions"] for m in metrics_list) / n_attempts if n_attempts else 0
        mean_cost = sum(m["cost"] for m in metrics_list) / n_attempts if n_attempts else 0
        statuses = set(m["error_code"] for m in metrics_list)
        status = ", ".join(s for s in statuses if s) or "completed"

        lines.append(
            f"| {iid} | {repo} | {n_attempts} | {n_patches}/{n_attempts} | "
            f"{mean_actions:.0f} | ${mean_cost:.4f} | {status} |"
        )

    lines.append("")

    # Pass@K
    lines.append("## Pass@K Metrics")
    lines.append("")
    lines.append("Using unbiased estimator from Chen et al., 2021.")
    lines.append("")

    # For Pass@K we need resolved status — use has_patch as proxy,
    # or if test_result is available, use that
    k_values = [1, 3]
    lines.append("### Based on Patch Generation")
    lines.append("")
    lines.append("| Instance | n | c (patches) | Pass@1 | Pass@3 |")
    lines.append("|----------|---|-------------|--------|--------|")

    agg_sums = {k: 0.0 for k in k_values}
    agg_counts = {k: 0 for k in k_values}

    for iid in sorted(instance_metrics):
        ml = instance_metrics[iid]
        n = len(ml)
        c = sum(1 for m in ml if m["has_patch"])
        row = f"| {iid} | {n} | {c} |"
        for k in k_values:
            p = pass_at_k(n, c, k)
            if not math.isnan(p):
                row += f" {p:.3f} |"
                agg_sums[k] += p
                agg_counts[k] += 1
            else:
                row += " N/A |"
        lines.append(row)

    lines.append("")
    lines.append("**Aggregate:**")
    lines.append("")
    for k in k_values:
        if agg_counts[k] > 0:
            lines.append(f"- **Pass@{k}**: {agg_sums[k] / agg_counts[k]:.3f}")
        else:
            lines.append(f"- **Pass@{k}**: N/A")
    lines.append("")

    # Token efficiency
    lines.append("## Token Efficiency")
    lines.append("")
    lines.append("| Instance | LLM Calls | Prompt Tokens | Completion Tokens | Cache Tokens | Cost |")
    lines.append("|----------|-----------|---------------|-------------------|--------------|------|")

    total_cost = 0.0
    total_prompt = 0
    total_completion = 0
    total_llm_calls = 0

    for iid in sorted(instance_metrics):
        for m in instance_metrics[iid]:
            total_cost += m["cost"]
            total_prompt += m["total_prompt_tokens"]
            total_completion += m["total_completion_tokens"]
            total_llm_calls += m["n_llm_calls"]

        ml = instance_metrics[iid]
        mean_calls = sum(m["n_llm_calls"] for m in ml) / len(ml)
        mean_prompt = sum(m["total_prompt_tokens"] for m in ml) / len(ml)
        mean_comp = sum(m["total_completion_tokens"] for m in ml) / len(ml)
        mean_cache = sum(m["total_cache_tokens"] for m in ml) / len(ml)
        mean_cost = sum(m["cost"] for m in ml) / len(ml)
        lines.append(
            f"| {iid} | {mean_calls:.0f} | {mean_prompt:,.0f} | "
            f"{mean_comp:,.0f} | {mean_cache:,.0f} | ${mean_cost:.4f} |"
        )

    lines.append("")
    lines.append(f"**Total cost**: ${total_cost:.4f}")
    lines.append(f"**Total LLM calls**: {total_llm_calls}")
    lines.append(f"**Total prompt tokens**: {total_prompt:,}")
    lines.append(f"**Total completion tokens**: {total_completion:,}")
    lines.append("")

    # Action patterns per repo
    lines.append("## Agent Behavior Patterns")
    lines.append("")
    lines.append("| Instance | FileEditor (view) | FileEditor (edit) | Terminal | Think |")
    lines.append("|----------|-------------------|-------------------|----------|-------|")

    for iid in sorted(instance_metrics):
        ml = instance_metrics[iid]
        # Aggregate action kinds across attempts
        agg_kinds: dict[str, int] = defaultdict(int)
        for m in ml:
            for kind, count in m["action_kinds"].items():
                agg_kinds[kind] += count
        n = len(ml)
        # The action kinds are FileEditorAction, TerminalAction, ThinkAction
        views = agg_kinds.get("FileEditorAction", 0)  # approximation
        edits = 0  # would need deeper parsing
        terminal = agg_kinds.get("TerminalAction", 0)
        think = agg_kinds.get("ThinkAction", 0)
        lines.append(f"| {iid} | {views/n:.0f} | - | {terminal/n:.0f} | {think/n:.0f} |")

    lines.append("")

    # Key findings
    lines.append("## Key Findings")
    lines.append("")

    total_attempts = sum(len(ml) for ml in instance_metrics.values())
    total_patches = sum(
        sum(1 for m in ml if m["has_patch"])
        for ml in instance_metrics.values()
    )
    total_exhausted = sum(
        sum(1 for m in ml if m["error_code"] == "MaxIterationsReached")
        for ml in instance_metrics.values()
    )

    lines.append(f"1. **Patch generation rate**: {total_patches}/{total_attempts} "
                 f"({100*total_patches/total_attempts:.0f}%)" if total_attempts else "")
    lines.append(f"2. **Iteration exhaustion rate**: {total_exhausted}/{total_attempts} "
                 f"({100*total_exhausted/total_attempts:.0f}%)" if total_attempts else "")
    lines.append(f"3. **Mean cost per attempt**: ${total_cost/total_attempts:.4f}" if total_attempts else "")
    lines.append(f"4. **Cross-repo evaluation**: {len(by_instance)} instances from "
                 f"{len(set(iid.rsplit('-', 1)[0] for iid in by_instance))} repositories")
    lines.append("")

    return "\n".join(lines)


def main() -> None:
    if len(sys.argv) > 1:
        output_dir = Path(sys.argv[1])
    else:
        # Auto-discover the most recent multi-instance output
        eval_dir = Path("eval_outputs")
        candidates = list(eval_dir.rglob("multi-5repo*"))
        if not candidates:
            print("No multi-instance results found. Provide output_dir as argument.", file=sys.stderr)
            sys.exit(1)
        output_dir = max(candidates, key=lambda p: p.stat().st_mtime)

    print(f"Loading results from: {output_dir}")
    entries = load_results(output_dir)

    if not entries:
        print("No results found in output directory.", file=sys.stderr)
        sys.exit(1)

    print(f"Found {len(entries)} result entries")
    report = generate_report(entries)

    report_path = Path("analysis") / "multi_instance_report.md"
    report_path.write_text(report, encoding="utf-8")
    print(f"Report written to: {report_path}")
    print()
    print(report)


if __name__ == "__main__":
    main()
