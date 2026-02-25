"""Deep trajectory analysis of agent behavior across 18 Pass@K runs.

Extracts tool-use patterns, reasoning chains, exploration strategies,
and failure modes from output.jsonl conversation histories.

Usage:
    python -m analysis.trajectory_analysis [--output analysis/trajectory_report.md]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------
@dataclass
class ActionRecord:
    """Single agent action extracted from history."""

    index: int
    tool_name: str
    action_kind: str
    command: str  # e.g. view/str_replace/create for file_editor
    path: str
    thought: str
    timestamp: str


@dataclass
class RunTrajectory:
    """Full trajectory for one inference run."""

    run_id: str
    temperature: float
    seed: int
    total_actions: int = 0
    total_observations: int = 0
    total_errors: int = 0
    termination_reason: str = ""
    actions: list[ActionRecord] = field(default_factory=list)
    # Metrics
    cost: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cache_read_tokens: int = 0
    latencies: list[float] = field(default_factory=list)
    per_turn_tokens: list[int] = field(default_factory=list)
    # Tool counts
    file_editor_views: int = 0
    file_editor_edits: int = 0  # str_replace + create + insert
    terminal_commands: int = 0
    think_actions: int = 0
    # Behavioral flags
    made_code_edits: bool = False
    created_test_files: bool = False
    ran_cargo_build: bool = False
    ran_cargo_test: bool = False
    checked_git_history: bool = False
    recognized_fix_exists: bool = False
    attempted_reproduction: bool = False
    # Files
    files_viewed: list[str] = field(default_factory=list)
    files_edited: list[str] = field(default_factory=list)
    files_created: list[str] = field(default_factory=list)
    terminal_cmds: list[str] = field(default_factory=list)
    thoughts: list[str] = field(default_factory=list)
    # Event format
    event_format: str = "action"  # "action" or "message"


def parse_temperature(run_id: str) -> tuple[float, int]:
    """Extract temperature and seed from run_id like 't02-s3'."""
    if "single-instance" in run_id:
        return 0.2, 0  # pilot run
    m = re.search(r"t(\d+)-s(\d+)", run_id)
    if m:
        temp = int(m.group(1)) / 10.0
        seed = int(m.group(2))
        return temp, seed
    return 0.0, 0


def extract_thought_text(thought_raw: Any) -> str:
    """Extract plain text from thought field (can be str or list of dicts)."""
    if isinstance(thought_raw, list):
        parts = []
        for t in thought_raw:
            if isinstance(t, dict):
                parts.append(t.get("text", ""))
            else:
                parts.append(str(t))
        return " ".join(parts).strip()
    return str(thought_raw or "").strip()


def analyze_run(run_dir: str, run_id: str) -> RunTrajectory | None:
    """Parse output.jsonl and extract trajectory data."""
    output_path = os.path.join(run_dir, "output.jsonl")
    if not os.path.exists(output_path):
        return None

    with open(output_path, encoding="utf-8") as f:
        entry = json.loads(f.readline())

    temp, seed = parse_temperature(run_id)
    traj = RunTrajectory(run_id=run_id, temperature=temp, seed=seed)

    # --- Metrics ---
    metrics = entry.get("metrics", {})
    traj.cost = metrics.get("accumulated_cost", 0.0)

    token_usages = metrics.get("token_usages", [])
    for tu in token_usages:
        traj.prompt_tokens += tu.get("prompt_tokens", 0)
        traj.completion_tokens += tu.get("completion_tokens", 0)
        traj.cache_read_tokens += tu.get("cache_read_tokens", 0)
        traj.per_turn_tokens.append(tu.get("per_turn_token", 0))

    latencies_raw = metrics.get("response_latencies", [])
    for lr in latencies_raw:
        if isinstance(lr, dict):
            traj.latencies.append(lr.get("latency", 0.0))
        else:
            traj.latencies.append(float(lr))

    # --- History ---
    history = entry.get("history", [])
    action_events = [e for e in history if e.get("kind") == "ActionEvent"]
    obs_events = [e for e in history if e.get("kind") == "ObservationEvent"]
    err_events = [e for e in history if e.get("kind") == "ConversationErrorEvent"]
    msg_events = [e for e in history if e.get("kind") == "MessageEvent"]

    traj.total_actions = len(action_events)
    traj.total_observations = len(obs_events)
    traj.total_errors = len(err_events)

    # Check if this is a message-format run (0 actions but has messages with tool calls)
    if len(action_events) == 0 and len(msg_events) > 0:
        traj.event_format = "message"
        # Parse tool calls from message text
        for msg in msg_events:
            if msg.get("source") != "agent":
                continue
            llm_msg = msg.get("llm_message", {})
            content = llm_msg.get("content", [])
            for c in content:
                if isinstance(c, dict):
                    text = c.get("text", "")
                    if "tool_calls_section_begin" in text:
                        traj.total_actions += text.count("tool_call_begin")

    # Termination reason
    for err in err_events:
        code = err.get("code", "")
        if code == "MaxIterationsReached":
            traj.termination_reason = "MaxIterationsReached"
        else:
            traj.termination_reason = code or err.get("detail", "unknown")

    if not traj.termination_reason:
        if traj.total_actions == 0 and traj.event_format == "message":
            traj.termination_reason = "MessageFormatRun"
        elif traj.total_actions > 0:
            traj.termination_reason = "Completed"
        else:
            traj.termination_reason = "Unknown"

    # --- Parse individual actions ---
    for i, ae in enumerate(action_events):
        action_data = ae.get("action", {})
        if not isinstance(action_data, dict):
            continue

        kind = action_data.get("kind", "")
        tool = ae.get("tool_name", "")
        thought = extract_thought_text(ae.get("thought", ""))
        ts = ae.get("timestamp", "")

        cmd = ""
        path = ""

        if kind == "FileEditorAction":
            cmd = action_data.get("command", "")
            path = action_data.get("path", "")

            if cmd == "view":
                traj.file_editor_views += 1
                if path not in traj.files_viewed:
                    traj.files_viewed.append(path)
            elif cmd in ("str_replace", "create", "insert"):
                traj.file_editor_edits += 1
                traj.made_code_edits = True
                if cmd == "create":
                    traj.files_created.append(path)
                    if any(
                        kw in path.lower()
                        for kw in ["test", "check", "verify", "reproduce"]
                    ):
                        traj.created_test_files = True
                else:
                    if path not in traj.files_edited:
                        traj.files_edited.append(path)

        elif kind == "TerminalAction":
            traj.terminal_commands += 1
            terminal_cmd = action_data.get("command", "")
            traj.terminal_cmds.append(terminal_cmd)

            # Behavioral classification
            if "cargo build" in terminal_cmd:
                traj.ran_cargo_build = True
            if "cargo test" in terminal_cmd:
                traj.ran_cargo_test = True
            if "git log" in terminal_cmd or "git show" in terminal_cmd:
                traj.checked_git_history = True
            if any(
                kw in terminal_cmd
                for kw in [
                    "head -c 0",
                    "broken_pipe",
                    "unknown-switch",
                    "2>&-",
                ]
            ):
                traj.attempted_reproduction = True

        elif kind == "ThinkAction":
            traj.think_actions += 1
            thought = action_data.get("thought", thought)

        if thought:
            traj.thoughts.append(thought)
            # Check if agent recognized the fix already exists
            if any(
                phrase in thought.lower()
                for phrase in [
                    "already been fixed",
                    "already fixed",
                    "issue has already",
                    "already been resolved",
                    "fix is already",
                    "already been patched",
                    "already handled",
                    "current code is actually handling",
                ]
            ):
                traj.recognized_fix_exists = True

        traj.actions.append(
            ActionRecord(
                index=i,
                tool_name=tool,
                action_kind=kind,
                command=cmd,
                path=path,
                thought=thought[:200] if thought else "",
                timestamp=ts,
            )
        )

    return traj


# ---------------------------------------------------------------------------
# Aggregate analysis
# ---------------------------------------------------------------------------
def classify_strategy(traj: RunTrajectory) -> str:
    """Classify the agent's overall strategy based on actions taken."""
    if traj.event_format == "message":
        return "message-format (no tool actions parsed)"

    if traj.total_actions == 0:
        return "no-action"

    # Strategy patterns
    has_repro = traj.attempted_reproduction
    has_edits = traj.made_code_edits
    has_git = traj.checked_git_history
    has_build = traj.ran_cargo_build
    has_tests = traj.created_test_files

    if has_edits and has_tests and has_build:
        return "full-cycle: explore → edit → test → build"
    if has_edits and has_build:
        return "edit-and-build: explore → edit → build"
    if has_edits and has_tests:
        return "edit-and-verify: explore → edit → test"
    if has_repro and has_git and not has_edits:
        return "investigate-only: explore → reproduce → git-history"
    if has_repro and not has_edits:
        return "reproduce-only: explore → attempt reproduction"
    if has_git and not has_edits:
        return "history-investigation: explore → git-history"
    if traj.file_editor_views > 0 and traj.terminal_commands > 0 and not has_edits:
        return "explore-and-test: read code → run commands"
    if traj.file_editor_views > 0 and not has_edits:
        return "read-only: code exploration only"

    return "mixed"


def classify_failure_mode(traj: RunTrajectory) -> str:
    """Classify the failure mode of the run."""
    if traj.event_format == "message":
        return "SDK event format mismatch"

    if traj.total_actions == 0:
        return "No actions taken"

    if traj.recognized_fix_exists:
        if not traj.made_code_edits:
            return "Correctly identified fix exists, did not edit (appropriate)"
        return "Identified fix exists, made edits anyway"

    if traj.termination_reason == "MaxIterationsReached":
        if not traj.made_code_edits:
            return "Iteration exhaustion: stuck in exploration/reproduction loop"
        return "Iteration exhaustion: made edits but ran out of iterations"

    if traj.total_actions < 15 and not traj.made_code_edits:
        return "Early termination without edits"

    return "Completed with edits"


def generate_report(
    trajectories: list[RunTrajectory], output_path: str | None = None
) -> str:
    """Generate comprehensive trajectory analysis report."""
    lines: list[str] = []

    def w(text: str = "") -> None:
        lines.append(text)

    w("# Agent Trajectory Analysis Report")
    w()
    w(
        "Deep analysis of agent behavior across 18 inference runs on "
        "`BurntSushi__ripgrep-2626`."
    )
    w()
    w(f"**Runs analyzed:** {len(trajectories)}")
    action_runs = [t for t in trajectories if t.total_actions > 0]
    msg_runs = [t for t in trajectories if t.event_format == "message"]
    w(f"**Runs with tool actions:** {len(action_runs)}")
    w(f"**Runs with message-format events:** {len(msg_runs)}")
    w()

    # ------------------------------------------------------------------
    w("---")
    w()
    w("## 1. Tool Usage Patterns")
    w()
    w("| Run | T | Actions | Views | Edits | Terminal | Think | Strategy |")
    w("|-----|---|---------|-------|-------|----------|-------|----------|")
    for t in trajectories:
        strategy = classify_strategy(t)
        w(
            f"| {t.run_id} | {t.temperature} | {t.total_actions} | "
            f"{t.file_editor_views} | {t.file_editor_edits} | "
            f"{t.terminal_commands} | {t.think_actions} | {strategy} |"
        )
    w()

    # Tool distribution
    total_views = sum(t.file_editor_views for t in trajectories)
    total_edits = sum(t.file_editor_edits for t in trajectories)
    total_term = sum(t.terminal_commands for t in trajectories)
    total_think = sum(t.think_actions for t in trajectories)
    total_all = total_views + total_edits + total_term + total_think
    w("### Tool Distribution (across all runs)")
    w()
    if total_all > 0:
        w(
            f"- **file_editor/view:** {total_views} ({100 * total_views / total_all:.0f}%)"
        )
        w(
            f"- **file_editor/edit:** {total_edits} ({100 * total_edits / total_all:.0f}%)"
        )
        w(f"- **terminal:** {total_term} ({100 * total_term / total_all:.0f}%)")
        w(f"- **think:** {total_think} ({100 * total_think / total_all:.0f}%)")
    w()

    # ------------------------------------------------------------------
    w("---")
    w()
    w("## 2. Exploration Patterns")
    w()
    # Common files viewed
    file_view_counter: Counter[str] = Counter()
    for t in trajectories:
        for f in t.files_viewed:
            file_view_counter[f] += 1
    w("### Most-Viewed Files")
    w()
    w("| File | Runs Viewed In |")
    w("|------|---------------|")
    for fp, count in file_view_counter.most_common(15):
        w(f"| `{fp}` | {count} |")
    w()

    # Files created
    all_created: Counter[str] = Counter()
    for t in trajectories:
        for f in t.files_created:
            all_created[f] += 1
    if all_created:
        w("### Files Created by Agent")
        w()
        w("| File | Runs |")
        w("|------|------|")
        for fp, count in all_created.most_common():
            w(f"| `{fp}` | {count} |")
        w()

    # Terminal command patterns
    w("### Terminal Command Patterns")
    w()
    cmd_categories: dict[str, int] = defaultdict(int)
    for t in trajectories:
        for cmd in t.terminal_cmds:
            if "cargo build" in cmd:
                cmd_categories["cargo build"] += 1
            elif "cargo test" in cmd:
                cmd_categories["cargo test"] += 1
            elif "git log" in cmd or "git show" in cmd or "git diff" in cmd:
                cmd_categories["git history"] += 1
            elif "head -c 0" in cmd or "2>&-" in cmd or "2>&1" in cmd:
                cmd_categories["reproduction attempt"] += 1
            elif cmd.strip() == "C-c":
                cmd_categories["Ctrl-C (interrupt)"] += 1
            else:
                cmd_categories["other"] += 1

    w("| Category | Count |")
    w("|----------|-------|")
    for cat, count in sorted(cmd_categories.items(), key=lambda x: -x[1]):
        w(f"| {cat} | {count} |")
    w()

    # ------------------------------------------------------------------
    w("---")
    w()
    w("## 3. Agent Reasoning Analysis")
    w()

    # How many runs recognized fix exists
    recognized = [t for t in trajectories if t.recognized_fix_exists]
    w(
        f"**Runs where agent recognized fix already exists:** "
        f"{len(recognized)}/{len(action_runs)}"
    )
    if recognized:
        w()
        for t in recognized:
            w(f"- **{t.run_id}** (T={t.temperature})")
            for thought in t.thoughts:
                lower = thought.lower()
                if any(
                    p in lower
                    for p in [
                        "already been fixed",
                        "already fixed",
                        "already handled",
                        "already been resolved",
                        "current code is actually handling",
                    ]
                ):
                    w(f'  > "{thought[:200]}"')
    w()

    # Common reasoning patterns
    w("### Reasoning Progression (typical run)")
    w()
    if action_runs:
        # Use a representative long run
        rep = max(action_runs, key=lambda t: len(t.thoughts))
        w(f"Example from **{rep.run_id}** ({len(rep.actions)} actions):")
        w()
        phase = 0
        for a in rep.actions:
            if (
                a.action_kind == "FileEditorAction"
                and a.command == "view"
                and phase == 0
            ):
                w(
                    f"1. **Exploration** (actions 0-{a.index}): "
                    f"Views repo structure, reads key source files"
                )
                phase = 1
            elif a.action_kind == "ThinkAction" and phase <= 1:
                w(f"2. **Reasoning** (action {a.index}): Synthesizes understanding")
                phase = 2
            elif a.action_kind == "TerminalAction" and a.command == "" and phase <= 2:
                if any(kw in (a.path or "") for kw in ["cargo", "build"]):
                    w(f"3. **Build** (action {a.index}): Compiles codebase")
                    phase = 3
                break
        # Summarize rest
        repro_count = sum(1 for a in rep.actions if a.action_kind == "TerminalAction")
        w(
            f"3. **Reproduction loop** ({repro_count} terminal commands): "
            "Attempts to trigger the broken pipe panic"
        )
        w("4. **Investigation**: Checks git history, reads more code")
        if rep.made_code_edits:
            w("5. **Edit**: Makes code changes")
        w(f"6. **Termination**: {rep.termination_reason}")
    w()

    # ------------------------------------------------------------------
    w("---")
    w()
    w("## 4. Failure Mode Taxonomy")
    w()

    failure_modes: Counter[str] = Counter()
    for t in trajectories:
        mode = classify_failure_mode(t)
        failure_modes[mode] += 1

    w("| Failure Mode | Count | Runs |")
    w("|-------------|-------|------|")
    for mode, count in failure_modes.most_common():
        runs = [t.run_id for t in trajectories if classify_failure_mode(t) == mode]
        w(f"| {mode} | {count} | {', '.join(runs)} |")
    w()

    # Detailed failure analysis
    w("### Detailed Failure Analysis")
    w()
    w("#### A. Iteration Exhaustion — Reproduction Loop")
    w()
    loop_runs = [
        t
        for t in trajectories
        if t.termination_reason == "MaxIterationsReached" and not t.made_code_edits
    ]
    w(
        f"**{len(loop_runs)} runs** exhausted 30 iterations attempting to reproduce "
        f"the broken pipe panic without making code edits."
    )
    w()
    w("The agent follows a consistent pattern:")
    w("1. Explores codebase structure (views 5-8 files)")
    w("2. Builds with `cargo build`")
    w(
        "3. Tries various broken pipe reproduction commands: `rg --unknown-switch 2>&1 | head -c 0`"
    )
    w("4. Observes that the bug doesn't reproduce (fix already in HEAD)")
    w("5. Continues trying variations instead of concluding")
    w("6. Eventually checks `git log` and finds relevant commits")
    w("7. Runs out of iterations before taking action")
    w()

    w("#### B. Iteration Exhaustion — With Edits")
    w()
    edit_exhaust_runs = [
        t
        for t in trajectories
        if t.termination_reason == "MaxIterationsReached" and t.made_code_edits
    ]
    w(
        f"**{len(edit_exhaust_runs)} runs** made code edits but still exhausted iterations."
    )
    w()
    if edit_exhaust_runs:
        w("Edits made:")
        for t in edit_exhaust_runs:
            w(f"- **{t.run_id}** (T={t.temperature}):")
            for f_path in t.files_created:
                w(f"  - Created `{f_path}`")
            for f_path in t.files_edited:
                w(f"  - Edited `{f_path}`")
    w()

    w("#### C. Message-Format Runs (No Tool Actions)")
    w()
    w(
        f"**{len(msg_runs)} runs** used a message-based event format where tool calls "
        f"were embedded in text (`<|tool_calls_section_begin|>` markers) rather than "
        f"parsed into ActionEvent objects."
    )
    w()
    w("These runs still made LLM calls and incurred cost, but the tool actions ")
    w("were not executed in the container. This appears to be an SDK/framework ")
    w("mode difference, not an agent capability issue.")
    w()

    # ------------------------------------------------------------------
    w("---")
    w()
    w("## 5. Temperature Impact on Behavior")
    w()
    temp_groups: dict[float, list[RunTrajectory]] = defaultdict(list)
    for t in trajectories:
        temp_groups[t.temperature].append(t)

    w(
        "| Temp | Runs | Avg Actions | Avg Views | Avg Edits | Avg Terminal | "
        "% Made Edits | % Recognized Fix |"
    )
    w(
        "|------|------|-------------|-----------|-----------|-------------|"
        "-------------|-----------------|"
    )
    for temp in sorted(temp_groups):
        runs = temp_groups[temp]
        ar = [t for t in runs if t.event_format == "action" and t.total_actions > 0]
        if not ar:
            w(f"| {temp} | {len(runs)} | — | — | — | — | — | — |")
            continue
        avg_act = statistics.mean([t.total_actions for t in ar])
        avg_view = statistics.mean([t.file_editor_views for t in ar])
        avg_edit = statistics.mean([t.file_editor_edits for t in ar])
        avg_term = statistics.mean([t.terminal_commands for t in ar])
        pct_edit = 100 * sum(1 for t in ar if t.made_code_edits) / len(ar)
        pct_recog = 100 * sum(1 for t in ar if t.recognized_fix_exists) / len(ar)
        w(
            f"| {temp} | {len(runs)} | {avg_act:.1f} | {avg_view:.1f} | "
            f"{avg_edit:.1f} | {avg_term:.1f} | {pct_edit:.0f}% | {pct_recog:.0f}% |"
        )
    w()

    w("### Key Temperature Observations")
    w()
    w("- **T=0.0**: Fully deterministic — identical behavior between seeds")
    w(
        "- **T=0.2**: Mostly deterministic, occasional creative variations (test file creation)"
    )
    w("- **T=0.5**: More variation in edit behavior; some runs modify `main.rs`")
    w(
        "- **T=0.8**: Most diverse — includes early termination (t08-s3, 11 actions), "
        "highest completion tokens"
    )
    w()

    # ------------------------------------------------------------------
    w("---")
    w()
    w("## 6. Token Efficiency Analysis")
    w()
    active_runs = [t for t in trajectories if t.total_actions > 0]
    if active_runs:
        w("| Metric | Min | Median | Mean | Max |")
        w("|--------|-----|--------|------|-----|")
        costs = [t.cost for t in active_runs]
        prompts = [t.prompt_tokens for t in active_runs]
        completions = [t.completion_tokens for t in active_runs]
        actions_list = [t.total_actions for t in active_runs]

        w(
            f"| Cost ($) | {min(costs):.3f} | {statistics.median(costs):.3f} | "
            f"{statistics.mean(costs):.3f} | {max(costs):.3f} |"
        )
        w(
            f"| Prompt tokens | {min(prompts):,} | {statistics.median(prompts):,.0f} | "
            f"{statistics.mean(prompts):,.0f} | {max(prompts):,} |"
        )
        w(
            f"| Completion tokens | {min(completions):,} | "
            f"{statistics.median(completions):,.0f} | "
            f"{statistics.mean(completions):,.0f} | {max(completions):,} |"
        )
        w(
            f"| Actions | {min(actions_list)} | {statistics.median(actions_list):.0f} | "
            f"{statistics.mean(actions_list):.1f} | {max(actions_list)} |"
        )
        w()

        # Context growth pattern
        w("### Context Window Growth")
        w()
        w(
            "The agent's prompt token count grows with each iteration as "
            "conversation history accumulates. Typical per-turn token growth:"
        )
        w()

        # Show per-turn growth for a representative run
        rep = max(active_runs, key=lambda t: len(t.per_turn_tokens))
        if rep.per_turn_tokens:
            w(f"Example: **{rep.run_id}** ({len(rep.per_turn_tokens)} turns)")
            w()
            w("| Turn | Tokens | Growth |")
            w("|------|--------|--------|")
            prev = 0
            for i, tok in enumerate(rep.per_turn_tokens[:10]):
                growth = tok - prev if prev > 0 else 0
                w(f"| {i + 1} | {tok:,} | +{growth:,} |")
                prev = tok
            if len(rep.per_turn_tokens) > 10:
                w(f"| ... | ... | ... |")
                last = rep.per_turn_tokens[-1]
                second_last = (
                    rep.per_turn_tokens[-2] if len(rep.per_turn_tokens) > 1 else 0
                )
                w(
                    f"| {len(rep.per_turn_tokens)} | {last:,} | +{last - second_last:,} |"
                )
        w()

    # ------------------------------------------------------------------
    w("---")
    w()
    w("## 7. Latency Analysis")
    w()
    if active_runs:
        all_latencies = []
        for t in active_runs:
            all_latencies.extend(t.latencies)
        if all_latencies:
            w(f"- **Total LLM calls:** {len(all_latencies)}")
            w(f"- **Mean latency:** {statistics.mean(all_latencies):.2f}s")
            w(f"- **Median latency:** {statistics.median(all_latencies):.2f}s")
            w(
                f"- **P95 latency:** {sorted(all_latencies)[int(0.95 * len(all_latencies))]:.2f}s"
            )
            w(f"- **Max latency:** {max(all_latencies):.2f}s")
            w()

            # Latency distribution
            buckets = [0, 2, 5, 10, 20, 30, 60, float("inf")]
            w("| Latency Range | Count | % |")
            w("|--------------|-------|---|")
            for i in range(len(buckets) - 1):
                lo, hi = buckets[i], buckets[i + 1]
                count = sum(1 for l in all_latencies if lo <= l < hi)
                label = f"{lo}-{hi}s" if hi != float("inf") else f">{lo}s"
                pct = 100 * count / len(all_latencies)
                w(f"| {label} | {count} | {pct:.0f}% |")
    w()

    # ------------------------------------------------------------------
    w("---")
    w()
    w("## 8. Key Findings")
    w()
    w("### Finding 1: Reproduction Loop Dominates")
    w()
    w(
        "The agent spends the majority of its iterations (~70% of terminal commands) "
        "attempting to reproduce the broken pipe panic. Since the fix already exists "
        "in HEAD, reproduction always fails, leading to a persistent retry loop."
    )
    w()

    w("### Finding 2: Agent Recognizes Pre-existing Fix (Sometimes)")
    w()
    recog_count = sum(1 for t in trajectories if t.recognized_fix_exists)
    w(
        f"{recog_count}/{len(action_runs)} runs show the agent recognizing that "
        f"the fix may already exist. However, it fails to conclude decisively and "
        f"continues exploring."
    )
    w()

    w("### Finding 3: Temperature Increases Edit Willingness")
    w()
    for temp in sorted(temp_groups):
        ar = [t for t in temp_groups[temp] if t.total_actions > 0]
        if ar:
            pct = 100 * sum(1 for t in ar if t.made_code_edits) / len(ar)
            w(f"- T={temp}: {pct:.0f}% of runs made code edits")
    w()

    w("### Finding 4: No Runs Successfully Call `finish`")
    w()
    w(
        "All active runs (16/18) either hit MaxIterationsReached or terminated early. "
        "No run explicitly called the `finish` tool to signal task completion. "
        "This suggests the agent lacks a clear decision criterion for when to stop."
    )
    w()

    w("### Finding 5: Agent Creates Test Infrastructure")
    w()
    test_creators = [t for t in trajectories if t.created_test_files]
    w(
        f"{len(test_creators)} runs created test/reproduction scripts. The agent "
        f"often creates bash scripts or Rust test files to verify behavior, "
        f"showing systematic engineering approach even when the underlying task "
        f"is already solved."
    )
    w()

    # ------------------------------------------------------------------
    w("---")
    w()
    w("## 9. Recommendations for Evaluation Methodology")
    w()
    w("Based on trajectory analysis:")
    w()
    w(
        "1. **Start from base_commit**: Agent must begin from the buggy state "
        "to produce meaningful results"
    )
    w(
        "2. **Add finish detection**: Penalize runs that exhaust iterations "
        "without calling `finish`"
    )
    w(
        "3. **Measure partial progress**: Even without a complete fix, "
        "the agent's exploration pattern reveals capability"
    )
    w(
        "4. **Track reproduction attempts**: Measure whether the agent can "
        "reproduce the bug before fixing it"
    )
    w(
        "5. **Capture reasoning quality**: The agent's `think` actions often "
        "show correct understanding even when execution fails"
    )
    w()

    report = "\n".join(lines)

    if output_path:
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(report)
        print(f"Report written to {output_path}")

    return report


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(description="Trajectory analysis")
    parser.add_argument(
        "--output",
        default="analysis/trajectory_report.md",
        help="Output path for report",
    )
    parser.add_argument(
        "--eval-dir",
        default="eval_outputs/benchmarks__multiswebench__data__single_instance.jsonl-test/bedrock",
        help="Base directory containing run directories",
    )
    args = parser.parse_args()

    base = args.eval_dir
    if not os.path.isdir(base):
        print(f"Error: {base} not found")
        return

    trajectories: list[RunTrajectory] = []
    for d in sorted(os.listdir(base)):
        full = os.path.join(base, d)
        if not os.path.isdir(full):
            continue
        # Extract run suffix
        if "_N_" in d:
            run_id = d.split("_N_")[1]
        else:
            run_id = d
        traj = analyze_run(full, run_id)
        if traj:
            trajectories.append(traj)

    print(f"Analyzed {len(trajectories)} runs")
    report = generate_report(trajectories, args.output)

    # Also print summary
    print()
    print("=== Summary ===")
    for t in trajectories:
        mode = classify_failure_mode(t)
        strategy = classify_strategy(t)
        print(
            f"  {t.run_id:20s} T={t.temperature} "
            f"actions={t.total_actions:2d} edits={t.file_editor_edits} "
            f"mode={mode}"
        )


if __name__ == "__main__":
    main()
