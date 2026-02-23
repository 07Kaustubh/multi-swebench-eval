"""
Windows compatibility layer for OpenHands benchmarks.

The Agent SDK uses Linux-only modules (fcntl, termios, pty) in its
TerminalTool implementation.  On the host side we never *execute* terminal
commands locally — all execution happens inside Docker containers via the
RemoteWorkspace HTTP API.  We only need the modules to be importable so
that Pydantic model registration in ``benchmarks/__init__.py`` succeeds.

Usage (must be called before any ``import benchmarks`` or ``openhands``):

    import _win_compat
    _win_compat.patch()
"""

# pyright: reportAttributeAccessIssue=false

from __future__ import annotations

import sys
import types


_PATCHED = False

# Linux-only constants that may be referenced at import time
_FCNTL_ATTRS = {
    "F_GETFL": 3,
    "F_SETFL": 4,
    "F_GETFD": 1,
    "F_SETFD": 2,
    "FD_CLOEXEC": 1,
    "O_NONBLOCK": 2048,
    "LOCK_EX": 2,
    "LOCK_NB": 4,
    "LOCK_SH": 1,
    "LOCK_UN": 8,
}

_TERMIOS_ATTRS = {
    "ECHO": 8,
    "ICANON": 2,
    "ISIG": 1,
    "TCSADRAIN": 1,
    "TCSANOW": 0,
    "TCSAFLUSH": 2,
    "VMIN": 6,
    "VTIME": 5,
}


def _noop(*_args, **_kwargs):  # noqa: ANN002
    """No-op placeholder for stubbed functions."""
    return 0


def patch() -> None:
    """Install stub modules for fcntl, termios, pty, and tty on Windows."""
    global _PATCHED  # noqa: PLW0603
    if _PATCHED or sys.platform != "win32":
        return

    # ---- fcntl ----
    fcntl = types.ModuleType("fcntl")
    fcntl.__doc__ = "Windows stub — no-op"
    for name, val in _FCNTL_ATTRS.items():
        setattr(fcntl, name, val)
    for fn_name in ("fcntl", "flock", "ioctl", "lockf"):
        setattr(fcntl, fn_name, _noop)
    sys.modules["fcntl"] = fcntl

    # ---- termios ----
    termios = types.ModuleType("termios")
    termios.__doc__ = "Windows stub — no-op"
    for name, val in _TERMIOS_ATTRS.items():
        setattr(termios, name, val)
    setattr(termios, "tcgetattr", lambda *a, **k: [0, 0, 0, 0, 0, 0, [b"\x00"] * 32])
    setattr(termios, "tcsetattr", _noop)
    setattr(termios, "error", OSError)
    sys.modules["termios"] = termios

    # ---- tty (Python stdlib imports termios) ----
    tty = types.ModuleType("tty")
    tty.__doc__ = "Windows stub — no-op"
    setattr(tty, "setraw", _noop)
    setattr(tty, "setcbreak", _noop)
    sys.modules["tty"] = tty

    # ---- pty ----
    pty = types.ModuleType("pty")
    pty.__doc__ = "Windows stub — no-op"
    setattr(pty, "openpty", lambda: (-1, -1))
    setattr(pty, "fork", lambda: (0, -1))
    setattr(pty, "spawn", _noop)
    setattr(pty, "STDIN_FILENO", 0)
    setattr(pty, "STDOUT_FILENO", 1)
    setattr(pty, "STDERR_FILENO", 2)
    sys.modules["pty"] = pty

    _PATCHED = True


# Auto-patch on import if running on Windows
patch()
