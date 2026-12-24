"""Ctrl+C ends a command wherever the signal arrives.

Python raises ``KeyboardInterrupt`` in the code that runs when the signal arrives, and that code may
lose it: Python prints and drops an exception of a callback of the garbage collector, and an engine may
catch every exception, or turn it into an error of its own, which would end the run of one state and
not the command. So the command line also notes the signal (:func:`noted`), and the core asks for it
(:func:`check`) before it has a state or a further point projected and before it writes a document or
an export.

The pool of worker processes holds locks and starts processes, and an exception at any place in its code
would leave a lock held, for which the command would wait for ever, or a process nobody ends. So the
signal raises nothing there (:func:`held`); the command asks for it while it waits for the results, and
for a second one (:func:`repeated`) while it waits for workers that may not see the signal.

A worker process receives the signal as well. Raised while the worker takes an item or sends a result,
the exception would leave a part of a message behind, and the command would wait for the rest for ever.
So a worker raises it only while a call of the engine runs (:func:`start_worker`, :func:`interruptible`).

This module uses the standard library alone.
"""
from __future__ import annotations

import signal
import threading
from contextlib import contextmanager
from typing import Callable

_noted = 0  # how often the signal has arrived
_raises = True  # it raises where it arrives: in the command but while its pool works, in a worker while a call runs


def _note(signal_number, frame) -> None:
    global _noted
    _noted += 1
    if _raises:
        raise KeyboardInterrupt


def _at_hand() -> bool:
    """Whether the signal raises ``KeyboardInterrupt`` as Python sets it up, and this thread may change that. A
    handler of the caller stays, and so does a signal the process was started to ignore."""
    return (threading.current_thread() is threading.main_thread()
            and signal.getsignal(signal.SIGINT) is signal.default_int_handler)


@contextmanager
def noted():
    """While the block runs, Ctrl+C is noted for :func:`check`; it raises ``KeyboardInterrupt`` as before."""
    global _noted
    if not _at_hand():
        yield
        return
    _noted = 0
    signal.signal(signal.SIGINT, _note)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, signal.default_int_handler)
        _noted = 0


@contextmanager
def held():
    """While the block runs, Ctrl+C raises in :func:`check` alone, and at the latest when the block ends."""
    global _raises
    with noted():
        former, _raises = _raises, False
        try:
            yield
        finally:
            _raises = former
            check()


def check() -> None:
    """Raise ``KeyboardInterrupt`` when Ctrl+C has arrived, wherever it was lost."""
    if _noted:
        raise KeyboardInterrupt


def repeated() -> bool:
    """Whether Ctrl+C has arrived more than once: the user does not wait for an orderly end."""
    return _noted > 1


def start_worker(start: Callable, *arguments) -> None:
    """``start(*arguments)`` in a new worker process, in which Ctrl+C raises only while a call runs."""
    if _at_hand():
        signal.signal(signal.SIGINT, _note)
    interruptible(start, *arguments)


def interruptible(call: Callable, *arguments):
    """``call(*arguments)`` in a worker process. Ctrl+C raises ``KeyboardInterrupt`` in it, or before it when the
    signal arrived between two calls."""
    global _raises
    try:
        _raises = True
        check()
        return call(*arguments)
    finally:
        _raises = False
