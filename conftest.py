"""Root conftest — shared fixtures & Windows compatibility bootstrap.

``pytest_configure`` is one of the earliest hooks pytest invokes — it fires
before any test module is *collected*, which ensures the Linux-only stubs
are in ``sys.modules`` by the time ``benchmarks/__init__.py`` (or anything
in openhands that imports ``fcntl`` / ``termios`` / ``pty``) gets imported.
"""

from __future__ import annotations

import sys


def pytest_configure(config):  # noqa: ANN001, ARG001
    """Patch Linux-only modules before test collection on Windows."""
    if sys.platform == "win32":
        import _win_compat  # noqa: F401  — auto-patches on import
