"""
Top-level sitecustomize to ensure our Modal logging patch is always applied.

Python will auto-import ``sitecustomize`` if it is importable on ``sys.path``.
During evaluation ``/workspace/benchmarks`` is on ``PYTHONPATH``, so placing
this file at the repo root guarantees the patch runs before swebench is used.
"""

import sys


# Apply Windows compatibility patches before anything else imports
# benchmarks or openhands (which need fcntl/termios/pty on Linux).
# This is critical for ProcessPoolExecutor child processes on Windows
# which use 'spawn' and re-import everything from scratch.
if sys.platform == "win32":
    try:
        # Ensure project root is on sys.path so _win_compat can be found
        import os

        _project_root = os.path.dirname(os.path.abspath(__file__))
        if _project_root not in sys.path:
            sys.path.insert(0, _project_root)
        import _win_compat  # noqa: F401  — auto-patches on import
    except ImportError as e:
        print(f"WARNING: _win_compat import failed: {e}", file=sys.stderr, flush=True)

print("benchmarks sitecustomize imported", file=sys.stderr, flush=True)

try:
    # Reuse the actual patch logic that lives alongside the benchmarks package.
    from benchmarks.utils.sitecustomize import _apply_modal_logging_patch

    _apply_modal_logging_patch()
except Exception:
    # Avoid breaking startup for non-swebench runs; logging is best-effort.
    pass
