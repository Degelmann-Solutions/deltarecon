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
signal noted before the handler runs: the command ends whatever the handler does. A handler set up without
this function, as by compiled code, is not seen.

The pool of worker processes holds locks and starts processes, and an exception at any place in its code
would leave a lock held, for which the command would wait for ever, or a process nobody ends. So no such
handler runs there (:func:`held`); the command asks for the signal while it waits for the results, and
for a second one (:func:`repeated`) while it waits for workers that may not see the signal.

A worker process receives the signal as well. Raised while the worker takes an item or sends a result,
an exception would leave a part of a message behind, and the command would wait for the rest for ever.
So in a worker such a handler runs only while a call of the engine runs (:func:`start_worker`,
:func:`interruptible`). Ctrl+C alone ends the command there: another signal may be meant for that worker,
and what a handler of the engine raises for it is like every other exception of the call.

This module uses the standard library alone.
"""
from __future__ import annotations

import signal
import threading
from contextlib import contextmanager
from functools import partial
from typing import Callable

ENDING = tuple(getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT", "SIGBREAK")
               if hasattr(signal, name))  # Ctrl+C, ``kill``, the end of a terminal, and Ctrl+\ or Ctrl+Break
_ends: tuple = ()  # those that end the command: all of them, in a worker Ctrl+C alone, none while no command runs
_noted = 0  # how often one of them has arrived
_held = 0  # above 0 a handler waits: each pool that works adds 1, and so does a worker between two calls
_waiting: Callable | None = None  # the handler that runs as soon as it may
_plain = signal.signal  # the function of Python; while a command runs, ``_set_up`` stands in its place


class _Noting:
    """A handler, Python's or one of the engine, that runs when its signal has been noted."""

    def __init__(self, handler: Callable):
        self.handler = handler

    def __call__(self, number: int, frame) -> None:
        global _noted, _waiting
        _noted += number in _ends
        if _held:
            _waiting = partial(self.handler, number, frame)
        else:
            self.handler(number, frame)


def _set_up(signalnum, handler):
    """``signal.signal`` while a command runs: a signal of ``ENDING`` is noted before ``handler`` runs."""
    if _ends and signalnum in ENDING and callable(handler) and not isinstance(handler, _Noting):
        handler = _Noting(handler)
    former = _plain(signalnum, handler)
    return former.handler if isinstance(former, _Noting) else former


@contextmanager
def noted():
    """While the block runs, Ctrl+C is noted for :func:`check`; it raises ``KeyboardInterrupt`` as before. A handler
    the caller has for it stays, and so does a signal the process was started to ignore."""
    global _noted, _waiting, _ends
    if _ends or threading.current_thread() is not threading.main_thread():
        yield
        return
    found, former = {number: signal.getsignal(number) for number in ENDING}, signal.signal
    try:
        _noted, _waiting, _ends, signal.signal = 0, None, ENDING, _set_up
        if found[signal.SIGINT] is signal.default_int_handler:
            signal.signal(signal.SIGINT, signal.default_int_handler)
        yield
    except (Exception, SystemExit):  # a handler of the engine may raise it: ``sys.exit(0)`` would look like a result
        check()
        raise
    finally:
        _ends, signal.signal = (), former
        for number, handler in found.items():
            if handler is not None and signal.getsignal(number) is not handler:
                signal.signal(number, handler)
        _noted = 0


@contextmanager
def held():
    """While the block runs, Ctrl+C raises in :func:`check` alone, and at the latest when the block ends."""
    global _held
    with noted():
        _held += 1
        try:
            yield
        finally:
            _held -= 1
            check()


def check() -> None:
    """Raise ``KeyboardInterrupt`` when Ctrl+C has arrived, wherever it was lost. A handler that has waited runs first,
    whatever it raises, unless it has to wait still."""
    global _waiting
    try:
        if _waiting is not None and not _held:
            waiting, _waiting = _waiting, None
            waiting()
    finally:
        if _noted:
            raise KeyboardInterrupt from None  # one traceback, whatever has lost it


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
    global _ends, _held
    _ends, _held, signal.signal = (signal.SIGINT,), 1, _set_up
    _note_first()
    interruptible(start, *arguments)


def interruptible(call: Callable, *arguments):
    """``call(*arguments)`` in a worker process. Ctrl+C raises ``KeyboardInterrupt`` in it, before it when the signal
    arrived between two calls, or after it when the call has lost it."""
    global _held
    _held -= 1
    try:
        check()
        return call(*arguments)
    finally:
        _held += 1
        _note_first()
        check()
