"""The error that keeps a procedure from starting, and the text of an exception.

This module uses the standard library alone, so that a module that needs these two alone,
such as :mod:`degelmann.deltarecon.workers`, loads nothing else. Both are defined in
:mod:`degelmann.deltarecon.protocol`, which an engine imports, and re-exported here.
"""
from __future__ import annotations

from .protocol import UsageError, error_text

__all__ = ["UsageError", "error_text"]
