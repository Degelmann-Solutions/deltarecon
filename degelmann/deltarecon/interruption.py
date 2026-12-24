"""Ctrl+C ends a command wherever the signal arrives.

Python raises ``KeyboardInterrupt`` in the code that runs when the signal arrives, and that code may
lose it: Python prints and drops an exception of a callback of the garbage collector, and an engine may
catch every exception, or turn it into an error of its own, which would end the run of one state and
not the command. So the command line also notes the signal (:func:`noted`), and the core asks for it
(:func:`check`) before it has a state or a further point projected and before it writes a document or
an export.

An engine, or a model it loads, may set up a handler of its own for Ctrl+C or for another signal that asks
a process to end (``ENDING``), often one that calls ``sys.exit``, which in the code of a state is an error of
that state. So while a command runs, :func:`_set_up` stands in the place of ``signal.signal`` and has such a
signal noted before the handler runs: the command ends whatever the handler does. A handler that compiled
code sets up without Python is not seen.

The pool of worker processes holds locks and starts processes, and an exception at any place in its code
would leave a lock held, for which the command would wait for ever, or a process nobody ends. So no
handler runs there (:func:`held`); the command asks for the signal while it waits for the results, and
for a second one (:func:`repeated`) while it waits for workers that may not see the signal.

A worker process receives the signal as well. Raised while the worker takes an item or sends a result,
an exception would leave a part of a message behind, and the command would wait for the rest for ever.
So in a worker a handler runs only while a call of the engine runs (:func:`start_worker`,
:func:`interruptible`).

This module uses the standard library alone.
"""
from __future__ import annotations

import signal
import threading
from contextlib import contextmanager
from functools import partial
from typing import Callable

ENDING = tuple(getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT", "SIGBREAK")
               if hasattr(signal, name))  # Ctrl+C, what ``kill`` sends, and what the end of a terminal does
_noted = 0  # how often such a signal has arrived
_raises = True  # a handler runs at once: in the command but while its pool works, in a worker while a call runs
_waiting: Callable | None = None  # the handler that runs as soon as it may
_runs = False  # a command runs, or this process is a worker of one
_plain = signal.signal  # the function of Python, while ``_set_up`` stands in its place


class _Noting:
    """A handler, Python's or one of the engine, that runs when its signal has been noted."""

    def __init__(self, handler: Callable):
        self.handler = handler

    def __call__(self, number: int, frame) -> None:
        global _noted, _waiting
        _noted += 1
        if _raises:
            self.handler(number, frame)
        else:
            _waiting = partial(self.handler, number, frame)


def _set_up(signalnum, handler):
    """``signal.signal`` while a command runs: a signal of ``ENDING`` is noted before ``handler`` runs."""
    if _runs and signalnum in ENDING and callable(handler) and not isinstance(handler, _Noting):
        handler = _Noting(handler)
    return _plain(signalnum, handler)


@contextmanager
def noted():
    """While the block runs, Ctrl+C is noted for :func:`check`; it raises ``KeyboardInterrupt`` as before. A handler
    the caller has for it stays, and so does a signal the process was started to ignore."""
    global _noted, _runs, _plain
    if _runs or threading.current_thread() is not threading.main_thread():
        yield
        return
    found = {number: signal.getsignal(number) for number in ENDING}
    try:
        _noted, _runs = 0, True
        _plain, signal.signal = signal.signal, _set_up
        if found[signal.SIGINT] is signal.default_int_handler:
            signal.signal(signal.SIGINT, signal.default_int_handler)
        yield
    finally:
        _runs, signal.signal = False, _plain
        for number, handler in found.items():
            if handler is not None and signal.getsignal(number) is not handler:
                signal.signal(number, handler)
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
    """Raise ``KeyboardInterrupt`` when Ctrl+C has arrived, wherever it was lost. A handler that has waited runs
    first."""
    global _waiting
    if _raises and _waiting is not None:
        waiting, _waiting = _waiting, None
        waiting()
    if _noted:
        raise KeyboardInterrupt


def repeated() -> bool:
    """Whether Ctrl+C has arrived more than once: the user does not wait for an orderly end."""
    return _noted > 1


def _note_first() -> None:
    """In a worker, have a signal noted also before a handler runs that was not set up through :func:`_set_up`:
    Python's, or one the engine has set up while the worker loaded it, or by a name it has given ``signal.signal``
    then."""
    for number in ENDING:
        handler = signal.getsignal(number)
        if callable(handler):
            _set_up(number, handler)


def start_worker(start: Callable, *arguments) -> None:
    """``start(*arguments)`` in a new worker process, in which Ctrl+C raises only while a call runs."""
    global _runs, _plain
    _runs = True
    _plain, signal.signal = signal.signal, _set_up
    _note_first()
    interruptible(start, *arguments)


def interruptible(call: Callable, *arguments):
    """``call(*arguments)`` in a worker process. Ctrl+C raises ``KeyboardInterrupt`` in it, before it when the signal
    arrived between two calls, or after it when the call has lost it."""
    global _raises
    try:
        _raises = True
        check()
        return call(*arguments)
    finally:
        _raises = False
        _note_first()
        check()
