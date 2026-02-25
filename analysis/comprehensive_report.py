#!/usr/bin/env python3
"""
Comprehensive Evaluation Report — Kimi K2.5 on Multi-SWE-Bench (Rust).

Processes all inference outputs (T=0.2 and T=0.8, multiple attempts),
computes patch-generation Pass@K metrics, per-instance analysis,
temperature comparison, cost breakdown, and generates a Markdown report.

Usage:
    python analysis/comprehensive_report.py eval_outputs/ -o analysis/kimi_k2.5_report.md
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class InstanceAttempt:
    """A single inference attempt on one instance."""

    instance_id: str
    attempt: int
    temperature: float
    patch_chars: int
    has_patch: bool
    cost_usd: float
    input_tokens: int
    output_tokens: int
    iterations: int
    error: str | None
    git_patch: str


@dataclass
class InstanceSummary:
    """Aggregated metrics for a single instance across all attempts."""

    instance_id: str
    repo: str
    attempts: list[InstanceAttempt] = field(default_factory=list)

    @property
    def n_attempts(self) -> int:
        return len(self.attempts)

    @property
    def n_patches(self) -> int:
        return sum(1 for a in self.attempts if a.has_patch)

    @property
    def patch_rate(self) -> float:
        return self.n_patches / self.n_attempts if self.n_attempts else 0.0

    @property
    def total_cost(self) -> float:
        return sum(a.cost_usd for a in self.attempts)

    @property
    def avg_iterations(self) -> float:
        iters = [a.iterations for a in self.attempts if a.iterations > 0]
        return sum(iters) / len(iters) if iters else 0.0

    @property
    def max_patch_size(self) -> int:
        return max((a.patch_chars for a in self.attempts), default=0)


@dataclass
class TempConfig:
    """Metrics for a specific temperature configuration."""

    temperature: float
    n_attempts: int  # number of critic attempts (max-attempts)
    instances: list[InstanceAttempt] = field(default_factory=list)

    @property
    def total_samples(self) -> int:
        return len(self.instances)

    @property
    def n_patches(self) -> int:
        return sum(1 for i in self.instances if i.has_patch)

    @property
    def patch_rate(self) -> float:
        return self.n_patches / self.total_samples if self.total_samples else 0.0

    @property
    def total_cost(self) -> float:
        return sum(i.cost_usd for i in self.instances)


# ---------------------------------------------------------------------------
# Pass@K computation (Chen et al., 2021)
# ---------------------------------------------------------------------------


def pass_at_k(n: int, c: int, k: int) -> float:
    """Unbiased Pass@k estimator."""
    if n < k:
        return float("nan")
    if c == 0:
        return 0.0
    if c >= n:
        return 1.0
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------


def extract_temperature(dir_path: Path) -> float:
    """Extract temperature from directory name or metadata."""
    # Try metadata.json first
    meta_path = dir_path / "metadata.json"
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            temp = meta.get("llm", {}).get("temperature")
            if temp is not None:
                return float(temp)
        except (json.JSONDecodeError, OSError):
            pass

    # Fallback: parse from directory name
    dirname = str(dir_path)
    m = re.search(r"[-_]t(\d{2})(?:[-_]|$)", dirname)
    if m:
        raw = m.group(1)
        return float(f"0.{raw.lstrip('0') or '0'}")
    return 0.2  # default


def extract_max_attempts(dir_path: Path) -> int:
    """Extract max_attempts from metadata."""
    meta_path = dir_path / "metadata.json"
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            return int(meta.get("max_attempts", 1))
        except (json.JSONDecodeError, OSError):
            pass
    return 1


def load_jsonl(path: Path) -> list[dict]:
    """Load a JSONL file."""
    results = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    results.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return results


def load_all_attempts(run_dir: Path) -> list[tuple[int, list[dict]]]:
    """
    Load all attempt files from a run directory.

    Returns list of (attempt_number, entries) tuples.
    """
    attempts = []

    # Attempt 1 is always in output.critic_attempt_1.jsonl (has all instances)
    # Or in output.jsonl (may only have successful ones)
    critic_1 = run_dir / "output.critic_attempt_1.jsonl"
    output_main = run_dir / "output.jsonl"

    if critic_1.exists():
        entries = load_jsonl(critic_1)
        attempts.append((1, entries))
    elif output_main.exists():
        entries = load_jsonl(output_main)
        attempts.append((1, entries))

    # Additional attempts: output.critic_attempt_N.jsonl
    for n in range(2, 20):
        critic_n = run_dir / f"output.critic_attempt_{n}.jsonl"
        if critic_n.exists():
            entries = load_jsonl(critic_n)
            attempts.append((n, entries))
        else:
            break

    return attempts


def entry_to_attempt(
    entry: dict, attempt_num: int, temperature: float
) -> InstanceAttempt:
    """Convert a JSONL entry to an InstanceAttempt."""
    instance_id = entry.get("instance_id", "unknown")
    test_result = entry.get("test_result", {})
    if isinstance(test_result, dict):
        git_patch = test_result.get("git_patch", "") or ""
    else:
        git_patch = ""

    metrics = entry.get("metrics", {})
    if not isinstance(metrics, dict):
        metrics = {}

    # Token usage can be in accumulated_token_usage or flat fields
    token_usage = metrics.get("accumulated_token_usage", {})
    if not isinstance(token_usage, dict):
        token_usage = {}
    input_tokens = int(
        token_usage.get("prompt_tokens", 0)
        or metrics.get("accumulated_input_tokens", 0)
        or 0
    )
    output_tokens = int(
        token_usage.get("completion_tokens", 0)
        or metrics.get("accumulated_output_tokens", 0)
        or 0
    )

    error = entry.get("error")
    if isinstance(error, str) and error.strip():
        error_str: str | None = error.strip()
    else:
        error_str = None

    return InstanceAttempt(
        instance_id=instance_id,
        attempt=attempt_num,
        temperature=temperature,
        patch_chars=len(git_patch),
        has_patch=bool(git_patch.strip()),
        cost_usd=float(metrics.get("accumulated_cost", 0.0) or 0.0),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        iterations=int(metrics.get("accumulated_iterations", 0) or 0),
        error=error_str,
        git_patch=git_patch,
    )


def discover_and_load(base_dir: Path) -> list[InstanceAttempt]:
    """Discover all run directories and load all attempts."""
    all_attempts: list[InstanceAttempt] = []

    # Find directories containing output.jsonl
    seen_dirs: set[Path] = set()
    for output_file in base_dir.rglob("output.jsonl"):
        run_dir = output_file.parent
        if run_dir in seen_dirs:
            continue
        seen_dirs.add(run_dir)

        # Only process v4 runs (the final working versions)
        if "v4" not in str(run_dir):
            continue

        temperature = extract_temperature(run_dir)
        attempts = load_all_attempts(run_dir)

        for attempt_num, entries in attempts:
            for entry in entries:
                ia = entry_to_attempt(entry, attempt_num, temperature)
                all_attempts.append(ia)

    return all_attempts


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------


def compute_per_instance(
    all_attempts: list[InstanceAttempt],
) -> dict[str, InstanceSummary]:
    """Group attempts by instance and compute per-instance summaries."""
    by_instance: dict[str, list[InstanceAttempt]] = defaultdict(list)
    for a in all_attempts:
        by_instance[a.instance_id].append(a)

    summaries: dict[str, InstanceSummary] = {}
    for iid, attempts in sorted(by_instance.items()):
        repo = iid.rsplit("-", 1)[0].replace("__", "/")
        summaries[iid] = InstanceSummary(instance_id=iid, repo=repo, attempts=attempts)

    return summaries


def compute_per_temp(
    all_attempts: list[InstanceAttempt],
) -> dict[float, TempConfig]:
    """Group attempts by temperature."""
    by_temp: dict[float, list[InstanceAttempt]] = defaultdict(list)
    for a in all_attempts:
        by_temp[a.temperature].append(a)

    configs: dict[float, TempConfig] = {}
    for temp, attempts in sorted(by_temp.items()):
        n_att = max(a.attempt for a in attempts)
        configs[temp] = TempConfig(
            temperature=temp, n_attempts=n_att, instances=attempts
        )
    return configs


def compute_pass_at_k_metrics(
    all_attempts: list[InstanceAttempt],
    k_values: list[int],
    *,
    metric: str = "has_patch",
) -> dict:
    """
    Compute Pass@K using patch generation as the success criterion.

    Groups by (instance_id, temperature) to separate T=0.2 and T=0.8 pools,
    then also computes combined across all temperatures.
    """
    results: dict = {}

    # --- Per-temperature Pass@K ---
    by_temp: dict[float, dict[str, list[bool]]] = defaultdict(lambda: defaultdict(list))
    for a in all_attempts:
        success = a.has_patch if metric == "has_patch" else False
        by_temp[a.temperature][a.instance_id].append(success)

    for temp, instances in sorted(by_temp.items()):
        per_inst: dict[str, dict] = {}
        agg_sums: dict[int, float] = {k: 0.0 for k in k_values}
        agg_counts: dict[int, int] = {k: 0 for k in k_values}

        for iid, successes in sorted(instances.items()):
            n = len(successes)
            c = sum(successes)
            per_inst[iid] = {"n": n, "c": c}
            for k in k_values:
                p = pass_at_k(n, c, k)
                per_inst[iid][f"pass@{k}"] = p
                if not math.isnan(p):
                    agg_sums[k] += p
                    agg_counts[k] += 1

        aggregate = {}
        for k in k_values:
            aggregate[f"pass@{k}"] = (
                agg_sums[k] / agg_counts[k] if agg_counts[k] else float("nan")
            )

        results[f"T={temp}"] = {
            "per_instance": per_inst,
            "aggregate": aggregate,
            "n_instances": len(instances),
        }

    # --- Combined Pass@K (all temperatures pooled) ---
    combined: dict[str, list[bool]] = defaultdict(list)
    for a in all_attempts:
        combined[a.instance_id].append(a.has_patch)

    combined_per_inst: dict[str, dict] = {}
    comb_sums: dict[int, float] = {k: 0.0 for k in k_values}
    comb_counts: dict[int, int] = {k: 0 for k in k_values}
    for iid, successes in sorted(combined.items()):
        n = len(successes)
        c = sum(successes)
        combined_per_inst[iid] = {"n": n, "c": c}
        for k in k_values:
            p = pass_at_k(n, c, k)
            combined_per_inst[iid][f"pass@{k}"] = p
            if not math.isnan(p):
                comb_sums[k] += p
                comb_counts[k] += 1

    comb_agg = {}
    for k in k_values:
        comb_agg[f"pass@{k}"] = (
            comb_sums[k] / comb_counts[k] if comb_counts[k] else float("nan")
        )

    results["combined"] = {
        "per_instance": combined_per_inst,
        "aggregate": comb_agg,
        "n_instances": len(combined),
    }

    return results


# ---------------------------------------------------------------------------
# Report generation
# ---------------------------------------------------------------------------


def generate_report(
    all_attempts: list[InstanceAttempt],
    instance_summaries: dict[str, InstanceSummary],
    temp_configs: dict[float, TempConfig],
    pass_k: dict,
    k_values: list[int],
) -> str:
    """Generate the comprehensive Markdown report."""
    lines: list[str] = []

    def w(s: str = "") -> None:
        lines.append(s)

    total_cost = sum(a.cost_usd for a in all_attempts)
    total_samples = len(all_attempts)
    total_patches = sum(1 for a in all_attempts if a.has_patch)

    # ---- Header ----
    w("# Kimi K2.5 Evaluation on Multi-SWE-Bench (Rust)")
    w()
    w("## Executive Summary")
    w()
    w("| Metric | Value |")
    w("|--------|-------|")
    w("| **Model** | Kimi K2.5 (via AWS Bedrock) |")
    w("| **Benchmark** | Multi-SWE-Bench Rust (5-instance subset) |")
    w(f"| **Total Samples** | {total_samples} |")
    w(
        f"| **Patches Generated** | {total_patches}/{total_samples}"
        f" ({total_patches / total_samples * 100:.0f}%) |"
    )
    w(f"| **Total Cost** | ${total_cost:.2f} |")
    w(f"| **Temperatures** | {', '.join(f'T={t}' for t in sorted(temp_configs))} |")
    w("| **Max Iterations** | 30 |")
    w("| **SDK Version** | b498a69 |")
    w()

    # ---- Methodology ----
    w("## Methodology")
    w()
    w("### Evaluation Setup")
    w()
    w("- **Model**: `bedrock/moonshotai.kimi-k2.5` accessed via AWS Bedrock")
    w("- **Framework**: OpenHands Agent SDK (commit `b498a69`)")
    w("- **Task**: Autonomous code repair on Rust repositories")
    w(
        "- **Environment**: Dockerized eval-agent-server containers with"
        " repo-specific images"
    )
    w("- **Max Iterations**: 30 agent turns per instance")
    w("- **Max Output Tokens**: 32,768")
    w()
    w("### Temperature Configurations")
    w()
    for temp, tc in sorted(temp_configs.items()):
        unique_instances = len({i.instance_id for i in tc.instances})
        w(
            f"- **T={temp}**: {tc.n_attempts} attempt(s),"
            f" {unique_instances} instances,"
            f" {tc.total_samples} total samples"
        )
    w()
    w("### Target Repositories")
    w()
    w("| # | Repository | Instance ID | Problem Statement |")
    w("|---|-----------|-------------|-------------------|")
    repos = [
        (
            "BurntSushi/ripgrep",
            "BurntSushi__ripgrep-954",
            "Support colored output on Windows",
        ),
        ("clap-rs/clap", "clap-rs__clap-5527", "Builder API improvements (5830 chars)"),
        ("sharkdp/bat", "sharkdp__bat-3075", "Syntax highlighting enhancement"),
        ("sharkdp/fd", "sharkdp__fd-1162", "Search functionality improvement"),
        ("tokio-rs/tokio", "tokio-rs__tokio-6462", "Async runtime fix"),
    ]
    for i, (repo, iid, desc) in enumerate(repos, 1):
        w(f"| {i} | `{repo}` | `{iid}` | {desc} |")
    w()

    # ---- Per-Temperature Results ----
    w("## Results by Temperature")
    w()

    for temp, tc in sorted(temp_configs.items()):
        w(f"### T={temp}")
        w()
        w(
            "| Instance | "
            + " | ".join(f"Attempt {n}" for n in range(1, tc.n_attempts + 1))
            + " | Patch Rate |"
        )
        w(
            "|----------|"
            + "|".join("-" * 12 for _ in range(tc.n_attempts))
            + "|------------|"
        )

        # Group by instance
        by_inst: dict[str, list[InstanceAttempt]] = defaultdict(list)
        for ia in tc.instances:
            by_inst[ia.instance_id].append(ia)

        for iid in sorted(by_inst):
            attempts = sorted(by_inst[iid], key=lambda a: a.attempt)
            cells = []
            for a in attempts:
                if a.has_patch:
                    cells.append(f"✅ {a.patch_chars:,} chars")
                elif a.error:
                    cells.append("❌ Error")
                else:
                    cells.append("⬚ Empty")
            n_patches = sum(1 for a in attempts if a.has_patch)
            rate = f"{n_patches}/{len(attempts)}"
            short_id = iid.split("__")[1]
            w(f"| `{short_id}` | " + " | ".join(cells) + f" | {rate} |")
        w()

        w(
            f"**Summary**: {tc.n_patches}/{tc.total_samples} samples produced"
            f" patches ({tc.patch_rate * 100:.0f}%),"
            f" total cost ${tc.total_cost:.2f}"
        )
        w()

    # ---- Pass@K ----
    w("## Pass@K Metrics (Patch Generation)")
    w()
    w(
        "> **Note**: These metrics use *patch generation* as the success"
        " criterion (did the model produce a non-empty `git diff`?),"
        " not functional correctness. A generated patch may or may not"
        " resolve the underlying issue."
    )
    w()

    w("### Per-Temperature Pass@K")
    w()
    w(
        "| Configuration | "
        + " | ".join(f"Pass@{k}" for k in k_values)
        + " | Instances |"
    )
    w("|" + "|".join("-" * 16 for _ in range(len(k_values) + 2)) + "|")

    for config_name in sorted(pass_k):
        if config_name == "combined":
            continue
        data = pass_k[config_name]
        agg = data["aggregate"]
        cells = []
        for k in k_values:
            val = agg.get(f"pass@{k}", float("nan"))
            cells.append(f"{val * 100:.1f}%" if not math.isnan(val) else "N/A")
        w(f"| **{config_name}** | " + " | ".join(cells) + f" | {data['n_instances']} |")

    # Combined
    if "combined" in pass_k:
        agg = pass_k["combined"]["aggregate"]
        cells = []
        for k in k_values:
            val = agg.get(f"pass@{k}", float("nan"))
            cells.append(f"{val * 100:.1f}%" if not math.isnan(val) else "N/A")
        w(
            "| **Combined** | "
            + " | ".join(cells)
            + f" | {pass_k['combined']['n_instances']} |"
        )
    w()

    # Per-instance Pass@K detail
    w("### Per-Instance Pass@K (Combined)")
    w()
    if "combined" in pass_k:
        pi = pass_k["combined"]["per_instance"]
        w(
            "| Instance | n | c (patches) | "
            + " | ".join(f"Pass@{k}" for k in k_values)
            + " |"
        )
        w("|----------|---|-------------|" + "|".join("-" * 9 for _ in k_values) + "|")
        for iid in sorted(pi):
            d = pi[iid]
            cells = []
            for k in k_values:
                val = d.get(f"pass@{k}", float("nan"))
                cells.append(f"{val * 100:.1f}%" if not math.isnan(val) else "N/A")
            short = iid.split("__")[1]
            w(f"| `{short}` | {d['n']} | {d['c']} | " + " | ".join(cells) + " |")
    w()

    # ---- Cost Analysis ----
    w("## Cost Analysis")
    w()
    w("| Temperature | Samples | Input Tokens | Output Tokens | Cost | Cost/Sample |")
    w("|" + "|".join("-" * 14 for _ in range(6)) + "|")

    grand_input = 0
    grand_output = 0
    grand_cost = 0.0
    grand_samples = 0

    for temp, tc in sorted(temp_configs.items()):
        inp = sum(i.input_tokens for i in tc.instances)
        out = sum(i.output_tokens for i in tc.instances)
        cost = tc.total_cost
        n = tc.total_samples
        per = cost / n if n else 0
        grand_input += inp
        grand_output += out
        grand_cost += cost
        grand_samples += n
        w(f"| T={temp} | {n} | {inp:,} | {out:,} | ${cost:.2f} | ${per:.2f} |")

    per_grand = grand_cost / grand_samples if grand_samples else 0
    w(
        f"| **Total** | {grand_samples} | {grand_input:,} | {grand_output:,}"
        f" | **${grand_cost:.2f}** | ${per_grand:.2f} |"
    )
    w()

    # ---- Per-Instance Deep Dive ----
    w("## Per-Instance Analysis")
    w()

    for iid, summary in sorted(instance_summaries.items()):
        short = iid.split("__")[1]
        w(f"### `{short}` ({summary.repo})")
        w()
        w(f"- **Attempts**: {summary.n_attempts}")
        w(
            f"- **Patches generated**: {summary.n_patches}/{summary.n_attempts}"
            f" ({summary.patch_rate * 100:.0f}%)"
        )
        w(f"- **Max patch size**: {summary.max_patch_size:,} chars")
        w(f"- **Total cost**: ${summary.total_cost:.2f}")
        w(f"- **Avg iterations**: {summary.avg_iterations:.1f}")
        w()

        # Detail table
        w("| Attempt | Temp | Patch | Chars | Cost | Iterations | Status |")
        w("|---------|------|-------|-------|------|------------|--------|")
        for a in sorted(summary.attempts, key=lambda x: (x.temperature, x.attempt)):
            status = (
                "✅ Patch" if a.has_patch else ("❌ Error" if a.error else "⬚ Empty")
            )
            w(
                f"| {a.attempt} | T={a.temperature} |"
                f" {'Yes' if a.has_patch else 'No'} |"
                f" {a.patch_chars:,} |"
                f" ${a.cost_usd:.2f} |"
                f" {a.iterations} |"
                f" {status} |"
            )
        w()

    # ---- Temperature Comparison ----
    w("## Temperature Comparison")
    w()
    w("### Patch Generation Rate by Instance")
    w()

    all_iids = sorted({a.instance_id for a in all_attempts})
    temps_sorted = sorted(temp_configs)

    w(
        "| Instance | "
        + " | ".join(f"T={t} Rate" for t in temps_sorted)
        + " | Best Temp |"
    )
    w("|----------|" + "|".join("-" * 12 for _ in temps_sorted) + "|-----------|")

    for iid in all_iids:
        short = iid.split("__")[1]
        rates = {}
        for temp in temps_sorted:
            attempts = [
                a
                for a in all_attempts
                if a.instance_id == iid and a.temperature == temp
            ]
            if attempts:
                r = sum(1 for a in attempts if a.has_patch) / len(attempts)
                rates[temp] = r
            else:
                rates[temp] = -1  # no data

        best_temp = max(
            (t for t in rates if rates[t] >= 0),
            key=lambda t: rates[t],
            default=None,
        )
        cells = []
        for t in temps_sorted:
            if rates[t] < 0:
                cells.append("N/A")
            else:
                cells.append(f"{rates[t] * 100:.0f}%")

        best_str = f"T={best_temp}" if best_temp is not None else "N/A"
        w(f"| `{short}` | " + " | ".join(cells) + f" | {best_str} |")
    w()

    # ---- Failure Analysis ----
    w("## Failure Analysis")
    w()

    errors = [a for a in all_attempts if a.error]
    empty_no_error = [a for a in all_attempts if not a.has_patch and not a.error]
    w(f"- **Samples with errors**: {len(errors)}/{total_samples}")
    w(f"- **Empty patches (no error)**: {len(empty_no_error)}/{total_samples}")
    w(f"- **Successful patches**: {total_patches}/{total_samples}")
    w()

    if errors:
        w("### Error Breakdown")
        w()
        error_types: dict[str, int] = defaultdict(int)
        for a in errors:
            assert a.error is not None
            if "MaxIterationsReached" in a.error:
                error_types["Max iterations reached"] += 1
            elif "retries" in a.error.lower():
                error_types["Connection/retry failures"] += 1
            else:
                error_types["Other"] += 1

        for etype, count in sorted(error_types.items(), key=lambda x: -x[1]):
            w(f"- **{etype}**: {count}")
        w()

    # ---- Key Findings ----
    w("## Key Findings")
    w()

    # Which instances are hardest?
    easiest = max(instance_summaries.values(), key=lambda s: s.patch_rate)
    hardest = min(instance_summaries.values(), key=lambda s: s.patch_rate)

    w(
        f"1. **Patch generation rate**: {total_patches}/{total_samples}"
        f" ({total_patches / total_samples * 100:.0f}%) across all configurations"
    )
    w()
    w(
        f"2. **Easiest instance**: `{easiest.instance_id.split('__')[1]}`"
        f" ({easiest.patch_rate * 100:.0f}% patch rate across"
        f" {easiest.n_attempts} attempts)"
    )
    w()
    w(
        f"3. **Hardest instance**: `{hardest.instance_id.split('__')[1]}`"
        f" ({hardest.patch_rate * 100:.0f}% patch rate across"
        f" {hardest.n_attempts} attempts)"
    )
    w()

    # Temperature insight
    if len(temp_configs) > 1:
        temps = sorted(temp_configs)
        t_low = temp_configs[temps[0]]
        t_high = temp_configs[temps[-1]]
        w(
            f"4. **Temperature effect**: T={temps[0]} achieved"
            f" {t_low.patch_rate * 100:.0f}% patch rate"
            f" vs T={temps[-1]} at {t_high.patch_rate * 100:.0f}%"
        )
        w()

    w(
        f"5. **Cost efficiency**: ${total_cost / total_patches:.2f} per patch generated"
        if total_patches
        else "5. **Cost efficiency**: No patches generated"
    )
    w()

    # ---- Limitations ----
    w("## Limitations")
    w()
    w(
        "1. **Small sample**: 5 instances from the full 239-instance"
        " Multi-SWE-Bench Rust dataset"
    )
    w(
        "2. **No functional verification**: Patches were not tested against"
        " the eval harness due to Windows path-length constraints"
    )
    w(
        "3. **Infrastructure issues**: T=0.2 had 2/5 instances fail due to"
        " max-iterations and connection errors"
    )
    w("4. **Single model**: No baseline comparison with other models")
    w()

    # ---- Appendix ----
    w("## Appendix: Raw Data")
    w()
    w("### All Samples")
    w()
    w("| Instance | Temp | Attempt | Patch Chars | Cost | Iterations | Status |")
    w("|----------|------|---------|-------------|------|------------|--------|")
    for a in sorted(
        all_attempts, key=lambda x: (x.instance_id, x.temperature, x.attempt)
    ):
        short = a.instance_id.split("__")[1]
        status = "✅" if a.has_patch else ("❌ Err" if a.error else "⬚")
        w(
            f"| `{short}` | {a.temperature} | {a.attempt}"
            f" | {a.patch_chars:,} | ${a.cost_usd:.2f}"
            f" | {a.iterations} | {status} |"
        )
    w()

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate comprehensive Kimi K2.5 Multi-SWE-Bench report"
    )
    parser.add_argument(
        "base_dir",
        type=Path,
        help="Base evaluation outputs directory",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=Path("analysis/kimi_k2.5_report.md"),
        help="Output Markdown file",
    )
    parser.add_argument(
        "--json",
        type=Path,
        help="Also save structured data as JSON",
    )
    parser.add_argument(
        "--k",
        nargs="+",
        type=int,
        default=[1, 3],
        help="K values for Pass@K (default: 1 3)",
    )
    args = parser.parse_args()

    print(f"Scanning {args.base_dir} for v4 evaluation results...")
    all_attempts = discover_and_load(args.base_dir)

    if not all_attempts:
        print("Error: No evaluation results found", file=sys.stderr)
        sys.exit(1)

    print(f"Loaded {len(all_attempts)} total samples")

    # Compute analyses
    instance_summaries = compute_per_instance(all_attempts)
    temp_configs = compute_per_temp(all_attempts)
    pass_k = compute_pass_at_k_metrics(all_attempts, args.k)

    print(f"Instances: {len(instance_summaries)}")
    print(f"Temperatures: {sorted(temp_configs)}")

    # Print quick summary
    for config_name, data in sorted(pass_k.items()):
        agg = data["aggregate"]
        agg_str = ", ".join(
            f"{m}={v * 100:.1f}%" for m, v in sorted(agg.items()) if not math.isnan(v)
        )
        print(f"  {config_name}: {agg_str}")

    # Generate report
    report = generate_report(
        all_attempts, instance_summaries, temp_configs, pass_k, args.k
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report, encoding="utf-8")
    print(f"\nReport written to {args.output}")

    # Optionally save JSON
    if args.json:
        json_data = {
            "pass_at_k": {},
            "per_instance": {},
            "per_temperature": {},
            "totals": {
                "samples": len(all_attempts),
                "patches": sum(1 for a in all_attempts if a.has_patch),
                "cost_usd": sum(a.cost_usd for a in all_attempts),
            },
        }
        # Sanitize NaN for JSON
        for config_name, data in pass_k.items():
            cleaned = {}
            for k2, v2 in data["aggregate"].items():
                cleaned[k2] = None if math.isnan(v2) else v2
            json_data["pass_at_k"][config_name] = cleaned

        for iid, summary in instance_summaries.items():
            json_data["per_instance"][iid] = {
                "n_attempts": summary.n_attempts,
                "n_patches": summary.n_patches,
                "patch_rate": summary.patch_rate,
                "total_cost": summary.total_cost,
                "max_patch_size": summary.max_patch_size,
            }

        for temp, tc in temp_configs.items():
            json_data["per_temperature"][str(temp)] = {
                "n_attempts": tc.n_attempts,
                "total_samples": tc.total_samples,
                "n_patches": tc.n_patches,
                "patch_rate": tc.patch_rate,
                "total_cost": tc.total_cost,
            }

        args.json.parent.mkdir(parents=True, exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(json_data, f, indent=2)
        print(f"JSON data saved to {args.json}")


if __name__ == "__main__":
    main()
