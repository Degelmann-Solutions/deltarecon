"""Worker processes for the model points of one release state.

This module knows no engine and uses the standard library alone. An engine that projects
the points of a session in parallel hands :func:`ordered_map` a start function, which
opens the state in each worker once, and a call, which projects one point there. Both are
module-level functions of the engine, so a worker can import them by name.

The number of workers is ``--workers N``, else the environment variable
``DELTARECON_WORKERS``, else the number of processors the process may use. It is never
written to a document: every worker count gives the same bytes, as long as no worker dies and
no call leaves its process through ``sys.exit``.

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
import sys
from typing import Callable, Iterable, Sequence

from . import interruption
from .errors import UsageError, error_text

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
    """An exception of a call on its way to the parent: its pickled form, its kind, and its text."""

    def __str__(self) -> str:
        return ": ".join(self.args[1:])

    def __reduce__(self):
        return _arrived, self.args


def _arrived(pickled: bytes, kind: str, text: str) -> Exception:
    """The exception of a call as its worker raised it, rebuilt in the parent; an error of the same kind and
    text where its class cannot be rebuilt here, and for one that is no ``Exception``, such as a ``SystemExit``,
    which would end the parent."""
    try:
        error = pickle.loads(pickled)
        if isinstance(error, Exception) and type(error).__name__ == kind:
            error.__cause__ = RuntimeError()  # the pool puts the traceback of the worker there: the text may name it
            if error_text(error) != text:  # its class words the text from its argument and has worded it anew
                error.args = (text,)
            if error_text(error) == text:
                return error
    except Exception:  # noqa: BLE001  (whatever the class of the engine raises when it is rebuilt)
        pass
    return type(kind, (RuntimeError,), {})(text)


_start_error: BaseException | None = None  # what the start of this worker process raised


def _started(start: Callable, *arguments) -> None:
    """``start(*arguments)`` in a new worker. What it raises waits for the first call, which carries it to the
    parent: raised here, it would end the worker, and the parent would not learn why."""
    global _start_error
    try:
        interruption.start_worker(start, *arguments)
    except BaseException as error:
        _start_error = error


def _called(call: Callable, item) -> bytes:
    """``call(item)`` in a worker, pickled, with an exception of it or of the start in a form that arrives whatever
    its class is. An interruption passes as it is."""
    try:
        if _start_error is not None:
            raise _start_error
        return pickle.dumps(interruption.interruptible(call, item))
    except KeyboardInterrupt:
        raise
    except BaseException as error:
        try:
            pickled = pickle.dumps(error)
        except Exception:  # noqa: BLE001  (an attribute of the exception may hold anything)
            pickled = b""
        raise _Carried(pickled, type(error).__name__, error_text(error)) from error


def _part_called(call: Callable, items: Sequence) -> list[bytes]:
    return [_called(call, item) for item in items]


# Python's pool has no way to end it that always works: ``shutdown`` waits for every worker, and ``kill_workers`` for a
# lock that the pool holds while a worker does not end. So the functions below use parts of the pool itself: its
# processes, the queue of the results, and the thread that reads this queue and ends when the processes have ended.


def _kill(processes: dict, results) -> None:
    """End the workers at once. For the rest of a result that one of them has begun to send, the pool would wait for
    ever; it learns that none comes when the last end of the queue to write to is closed."""
    for process in processes.values():
        process.kill()
    results._writer.close()


def _shut_down(executor, processes: dict, results) -> None:
    """End the pool and its processes. A worker may not see Ctrl+C, as in a long call of a native library, so a second
    one kills the workers that are left."""
    reader = executor._executor_manager_thread  # ``None`` before the first call is handed in
    executor.shutdown(wait=False, cancel_futures=True)
    while reader is not None and reader.is_alive():
        reader.join(0.1)
        if interruption.repeated():
            _kill(processes, results)
            reader.join(5)  # not for ever: a process that waits for a network drive outlives even this
            break


def ordered_map(start: Callable, start_arguments: Sequence, call: Callable, items: Iterable, workers: int,
                preload: Sequence[str] = ()) -> list:
    """``call(item)`` for every item, in the order of ``items`` whatever order the workers finish in.

    The pool has ``min(workers, len(items))`` processes, on Windows at most ``WINDOWS_WORKERS``;
    each runs ``start(*start_arguments)`` once before its first call, with the variables of
    ``SINGLE_THREAD`` at ``1``. The pool is shut down, its processes ended, and the former values of
    those variables restored before this function returns or raises.

    An exception of a call or of ``start`` is raised here with its kind and its text, as it would be in
    this process: the first in the order of ``items``. Where the parent cannot rebuild its class,
    it is a ``RuntimeError`` of that name. A ``sys.exit`` in a call leaves the worker, not the
    command, and arrives as such an error. A worker that ends before it returns its results, also while
    it sends one, breaks the pool, which raises ``BrokenProcessPool`` with one text, whichever Python
    has for it.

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
    os.environ.update(dict.fromkeys(SINGLE_THREAD, "1"))
    try:
        with interruption.held():
            executor = ProcessPoolExecutor(max_workers=processes, mp_context=start_context(preload),
                                           initializer=_started, initargs=(start, *start_arguments))
            started, results_queue = executor._processes, executor._result_queue
            try:
                parts = [executor.submit(_part_called, call, items[i:i + size]) for i in range(0, len(items), size)]
                results = []
                while parts:
                    while not wait(parts[:1], timeout=0.1).done:
                        interruption.check()
                        if any(process.exitcode is not None for process in started.values()):
                            _kill(started, results_queue)
                    # Rebuilt here: a result the pool cannot rebuild would break it, as a dead worker does.
                    results += [pickle.loads(result) for result in parts.pop(0).result()]
                return results
            except BrokenProcessPool as broken:  # Python words it by the moment it notices the dead worker
                raise BrokenProcessPool("a worker process ended before it returned its results") from broken
            finally:
                _shut_down(executor, started, results_queue)
                interruption.check()
    finally:
        for name, value in former.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
