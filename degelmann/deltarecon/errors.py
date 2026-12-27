"""The error that keeps a procedure from starting, and what the core reads of an exception.

This module uses the standard library alone, so that a module that needs no more than this,
such as :mod:`degelmann.deltarecon.workers`, loads nothing else. All of it is defined in
:mod:`degelmann.deltarecon.protocol`, which an engine imports, and re-exported here.
"""
from __future__ import annotations

from .protocol import UsageError, base_of, error_text, members_of

__all__ = ["UsageError", "base_of", "error_text", "members_of"]
