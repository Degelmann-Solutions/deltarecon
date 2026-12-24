"""Worker processes for the model points of one release state.

This module knows no engine and uses the standard library alone. An engine that projects
the points of a session in parallel hands :func:`ordered_map` a start function, which
opens the state in each worker once, and a call, which projects one point there. Both are
module-level functions of the engine, so a worker can import them by name.

The number of workers is ``--workers N``, else the environment variable
``DELTARECON_WORKERS``, else the number of processors the process may use. It is never
written to a document: every worker count gives the same bytes, as long as no worker dies.

Each worker computes with single-threaded BLAS: while a pool runs, ``OPENBLAS_NUM_THREADS``,
``OMP_NUM_THREADS`` and ``MKL_NUM_THREADS`` are ``1`` in this process's environment, so every
process the pool starts, the fork server included, inherits them before it loads numpy. A BLAS
with one thread per processor in each of one worker per processor sets aside more memory than a
small Windows machine can commit. The former values return when the pool is shut down. An engine
that projects in its own process, without this function, leaves them as they are.

``multiprocessing`` and ``concurrent.futures`` are imported when a pool starts, so that the
command line and the engine, which import this module, load no module that can start a
process before a pool starts.
"""
from __future__ import annotations

import os
import pickle
import re
import signal
import sys
import weakref
from contextlib import suppress
from functools import partial
from traceback import clear_frames, format_exception
from typing import Callable, Iterable, Sequence

from . import interruption
from .errors import UsageError, base_of, error_text, members_of

WORKERS_VARIABLE = "DELTARECON_WORKERS"
_WHOLE = re.compile(r"[0-9]+")
SINGLE_THREAD = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS")
WINDOWS_WORKERS = 61  # the most processes Python's pool takes on Windows


def whole_number(text: str) -> int | None:
    """``text`` as a whole number of at least 1, or ``None``."""
    if not _WHOLE.fullmatch(text) or int(text) < 1:
        return None
    return int(text)


def worker_count(given: int | None = None) -> int:
    """The number of worker processes: ``given``, else ``DELTARECON_WORKERS``, else the number of
    processors the process may use, or 1 when it is unknown.

    Raises :class:`UsageError` when ``given`` or the variable is not a whole number of at least 1.
    """
    if given is not None:
        if isinstance(given, bool) or not isinstance(given, int) or given < 1:
            raise UsageError(f"the number of workers must be a whole number of at least 1, not {given!r}")
        return given
    text = os.environ.get(WORKERS_VARIABLE)
    if text is not None:
        value = whole_number(text)
        if value is None:
            raise UsageError(f"{WORKERS_VARIABLE} must be a whole number of at least 1, not {text!r}")
        return value
    return os.process_cpu_count() or 1


def start_context(preload: Sequence[str] = ()):
    """The start method ``forkserver`` where the platform offers it, else ``spawn``.

    The fork server imports the modules ``preload`` names before it forks a worker; it does
    so only when this process starts it, the first time a pool asks for it.
    """
    import multiprocessing
    if "forkserver" in multiprocessing.get_all_start_methods():
        context = multiprocessing.get_context("forkserver")
        context.set_forkserver_preload(list(preload))
        return context
    return multiprocessing.get_context("spawn")


class _Carried(Exception):
    """An exception of a call on its way to the parent: its pickled form, its kind, its text, and what it is to the
    core, as :func:`base_of` and :func:`members_of` say."""

    def __str__(self) -> str:
        return ": ".join(self.args[1:3])

    def __reduce__(self):
        return _arrived, self.args


def _arrived(pickled: bytes, kind: str, text: str, base: type, members: dict) -> BaseException:
    """The exception of a call as its worker raised it, rebuilt in the parent; an error of the same kind and
    text where its class cannot be rebuilt here with this text. A report of an engine stays one, with what it
    holds, and one that is no ``Exception`` stays none, so that an engine that catches every ``Exception`` lets it
    pass as in one process."""
    from concurrent.futures.process import _RemoteTraceback
    held = {}
    try:
        error = pickle.loads(pickled)
        if isinstance(error, BaseException):
            held = vars(error)
            if type(error).__name__ != kind:  # it has travelled as one of another class, such as its base
                # An error of the system holds the name of its file beside its ``args``.
                arguments = OSError.__reduce__(error)[1] if isinstance(error, OSError) else error.args
                error = type(error).__new__(type(kind, (type(error),), {}), *arguments)
                vars(error).update(held)
            error.__cause__ = _RemoteTraceback("the traceback in the worker")  # as the pool puts it there
            if error_text(error) != text:  # its class words the text from its argument and has worded it anew
                error.args = (text,)
            if (error_text(error), base_of(error)) == (text, base) and members in ({}, members_of(error)):
                return error
    except Exception:  # noqa: BLE001  (whatever the class of the engine raises when it is rebuilt)
        pass
    # Its class cannot be rebuilt here, or words the text or the diagnostic from its cause or from what is lost.
    error = base.__new__(type(kind, (base,), {}), text)
    vars(error).update(held | members)
    return error


def _carried(error: BaseException) -> _Carried:
    """``error`` in a form that arrives in the parent whatever its class is. Of its traceback it has the text alone:
    the frames would keep alive what the call held, such as a file that is closed when nobody holds it any more."""
    from concurrent.futures.process import _RemoteTraceback
    try:
        pickled = pickle.dumps(error)
    except Exception:  # noqa: BLE001  (an attribute of the exception may hold anything)
        pickled = b""
    carried = _Carried(pickled, type(error).__name__, error_text(error), base_of(error), members_of(error))
    carried.__cause__ = _RemoteTraceback("".join(format_exception(error)))
    while error is not None and error.__traceback__ is not None:  # a frame may hold ``error``, or an earlier one
        clear_frames(error.__traceback__)
        BaseException.with_traceback(error, None)  # its class may have a method of this name
        error = error.__context__ if error.__cause__ is None else error.__cause__
    return carried


_next_error: Exception | None = None  # what the next call raises, once the start of this worker or a call has failed


def _started(start: Callable, *arguments) -> None:
    """``start(*arguments)`` in a new worker. What it raises waits for the first call, which carries it to the
    parent: raised here, it would end the worker, and the parent would not learn why."""
    global _next_error
    try:
        interruption.start_worker(start, *arguments)
    except BaseException as error:
        _next_error = _carried(error)


def _called(call: Callable, item) -> bytes:
    """``call(item)`` in a worker, pickled. After an exception, of it or of the start, this worker starts no further
    call: the parent raises the first one in the order of the items, and every further call of this worker comes
    after it."""
    global _next_error
    if _next_error is None:
        try:
            return pickle.dumps(interruption.interruptible(call, item))
        except BaseException as error:
            _next_error = _carried(error)
    error, _next_error = _next_error, RuntimeError("a call before this one has failed")  # which nobody reads
    raise error


def _part_called(call: Callable, items: Sequence) -> list[bytes]:
    return [_called(call, item) for item in items]


# Python's pool has no way to end it that always works: ``shutdown`` waits for every worker, and ``kill_workers`` for a
# lock that the pool holds while a worker does not end. So the functions below use parts of the pool itself: its
# processes, its queues, and the thread that reads the results and ends when the processes have ended. When a worker has
# died, this thread asks the others to end and holds the lock until they have, so that even a further call could not be
# handed in: ``ordered_map`` has it kill them.


def _ended(processes: dict) -> bool:
    """Whether a worker has ended. Before the pool is shut down, only one that dies does."""
    return any(process.exitcode is not None for process in processes.values())


def _end(process) -> None:
    """End a worker at once, if it still runs: the system may have given the number of one that has ended to another
    program. The fork server tells whether one has ended. Where it has ended itself, the status of every worker is 255,
    and one whose number is that of a process in the group of this one is taken to run still."""
    if process.exitcode is None:
        process.kill()
    elif process.exitcode == 255 and sys.platform != "win32":
        with suppress(OSError):  # it has ended
            if os.getpgid(process.pid) == os.getpgrp():
                os.kill(process.pid, signal.SIGKILL)


def _kill(processes: dict, results) -> None:
    """End the workers that still run, at once. For the rest of a result that one of them has begun to send, the pool
    would wait for ever; it learns that none comes when the last end of the queue to write to is closed."""
    for process in processes.values():
        _end(process)
    results._writer.close()


def _shut_down(executor, processes: dict, results) -> None:
    """End the pool and its processes. A worker may not see Ctrl+C, as in a long call of a native library, so a second
    one kills the workers that are left. So does a worker that dies now: the others may wait for ever for the word to
    end, which the workers take in turn. When every worker has ended, the pool may still wait for the rest of a result,
    which nobody sends; when the fork server has, nobody tells whether they have."""
    reader = executor._executor_manager_thread  # ``None`` before the first call is handed in
    executor.shutdown(wait=False, cancel_futures=True)
    while reader is not None and reader.is_alive():
        reader.join(0.1)
        states = {process.exitcode for process in processes.values()}
        # The fork server tells the status of a worker once: where the thread of the pool reads it as well, it is 255.
        if reader.is_alive() and (interruption.repeated() or None not in states or states - {None, 0, 255}):
            _kill(processes, results)
            reader.join(5)  # not for ever: a process that waits for a network drive outlives even this
            break
    for process in processes.values():  # one the pool takes for ended, since the fork server has
        _end(process)


def ordered_map(start: Callable, start_arguments: Sequence, call: Callable, items: Iterable, workers: int,
                preload: Sequence[str] = ()) -> list:
    """``call(item)`` for every item, in the order of ``items`` whatever order the workers finish in.

    The pool has ``min(workers, len(items))`` processes, on Windows at most ``WINDOWS_WORKERS``;
    each runs ``start(*start_arguments)`` once before its first call, with the variables of
    ``SINGLE_THREAD`` at ``1``. The pool is shut down, its processes ended, and the former values of
    those variables restored before this function returns or raises.

    An exception of a call or of ``start`` is raised here with its kind and its text, as it would be in
    this process: the first in the order of ``items``. Where the parent cannot rebuild its class with
    this text, it is a ``RuntimeError`` of that name, or a ``BaseException`` of that name for one that is no
    ``Exception``; a :class:`UsageError` and the other reports of an engine stay of their kind. A
    ``sys.exit`` in a call does not end the worker: it arrives here like every other exception. A worker that
    ends before it returns its results, also while it sends one, breaks the pool: the other workers are
    killed, and ``BrokenProcessPool`` is raised with one text, whichever Python has for it.

    Ctrl+C interrupts the calls that run in the workers, no further one starts, and the function
    raises ``KeyboardInterrupt`` when the workers have ended. Pressed again, it kills the workers that
    still run, for example in a long call of a native library.
    """
    from concurrent.futures import ProcessPoolExecutor, wait
    from concurrent.futures.process import BrokenProcessPool
    items = list(items)
    if not items:
        return []
    processes = max(1, min(workers, len(items)))
    if sys.platform == "win32":
        processes = min(processes, WINDOWS_WORKERS)
    size = max(1, len(items) // (4 * processes))
    former = {name: os.environ.get(name) for name in SINGLE_THREAD}
    with interruption.held():
        try:
            os.environ.update(dict.fromkeys(SINGLE_THREAD, "1"))
            executor = ProcessPoolExecutor(max_workers=processes, mp_context=start_context(preload),
                                           initializer=_started, initargs=(start, *start_arguments))
            started, results_queue = executor._processes, executor._result_queue
            executor._call_queue.cancel_join_thread()  # a broken pool would wait until each call has been read
            try:
                parts, results = [], []
                for i in range(0, len(items), size):
                    parts.append(executor.submit(_part_called, call, items[i:i + size]))
                    for process in started.values():  # by a proxy: held by itself, it would keep its files open
                        process.terminate = partial(type(process).kill, weakref.proxy(process))
                while parts:
                    while not wait(parts[:1], timeout=0.1).done:
                        interruption.check()
                        if _ended(started):
                            raise BrokenProcessPool
                    # Rebuilt here: a result the pool cannot rebuild would break it, as a dead worker does.
                    results += [pickle.loads(result) for result in parts.pop(0).result()]
                return results
            except BrokenProcessPool as broken:
                if not (executor._broken or _ended(started)):  # a call has raised it, for a pool of the engine's own
                    raise
                _kill(started, results_queue)  # the pool may wait for the rest of a result a dead one began to send
                # One text: Python words it by the moment it notices the dead worker.
                raise BrokenProcessPool("a worker process ended before it returned its results") from broken
            finally:
                _shut_down(executor, started, results_queue)
        finally:
            for name, value in former.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
