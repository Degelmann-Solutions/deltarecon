"""Ctrl+C ends a command wherever the signal arrives: also in code that catches it, in an engine with a handler of its
own for it, and in a worker process that is sending a result. The tests of ``walk``, ``search`` and ``isolate``
interrupt each of them while the engine opens, projects and closes a state."""
from __future__ import annotations

import multiprocessing
import os
import signal
import subprocess
import sys
import threading
from concurrent import futures
from contextlib import contextmanager, nullcontext, suppress
from functools import partial

import pytest

from degelmann.deltarecon import interruption
from degelmann.deltarecon.__main__ import main
from degelmann.deltarecon.interruption import check, held, interruptible, noted
from degelmann.deltarecon.workers import SINGLE_THREAD, ordered_map

from conftest import (INTERRUPTED, ROOT, StubSession, WalkStub, _asked_to_end, _environment_of, _has_a_limit,
                      _interrupt_the_command, _no_start, _with_a_handler_for_kill, at_a_terminal, build, folder_hashes,
                      goes_on, interrupted, pressed, record, stops)


def lose_an_interruption() -> None:
    """Ctrl+C in code that drops it, as Python does in a callback of the garbage collector."""
    with suppress(KeyboardInterrupt):
        signal.raise_signal(signal.SIGINT)


def assert_the_walk_ends(world, monkeypatch, older, newer, engine) -> None:
    """Interrupted, a walk with what ``engine()`` returns has no result and no folder, and leaves the handlers of
    Ctrl+C as it has found them."""
    monkeypatch.setattr("degelmann.deltarecon.__main__.engine", engine)
    before = folder_hashes(world)
    former = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        with pytest.raises(KeyboardInterrupt):
            main(["walk", str(older), str(newer), "--output", str(world / "walk"), "--repositories", str(world)])
        assert signal.getsignal(signal.SIGINT) is signal.default_int_handler
    finally:
        signal.signal(signal.SIGINT, former)
    assert folder_hashes(world) == before and not (world / "walk").exists()


@pytest.mark.parametrize("lost", ["while the engine opens state 2", "while the engine projects a point of state 2",
                                  "while the core compares the last state"])
def test_a_command_ends_without_a_result_when_the_code_it_interrupts_loses_the_interruption(world, monkeypatch, lost):
    build(world)
    older, newer = record(world, "w0", label="N"), record(world, "w4", label="N+1")
    engine, projected = WalkStub(), []
    plain_project = StubSession.project
    monkeypatch.setattr(StubSession, "project", lambda session, point: (
        projected.append(point), plain_project(session, point))[1])
    if lost == "while the engine opens state 2":
        monkeypatch.setattr(StubSession, "project_many", lambda session, points: [
            session.project(point) for point in points], raising=False)
        interrupted(engine, INTERRUPTED[3], 2)
    elif lost == "while the engine projects a point of state 2":
        def project(session, point):
            projected.append(point)
            if len(projected) == 2 * 4 + 1:
                lose_an_interruption()
            return plain_project(session, point)
        monkeypatch.setattr(StubSession, "project", project)
    else:
        from degelmann.deltarecon import walk
        plain = walk.exact_sums

        def exact_sums(*arguments):
            if (world / "walk" / "state-04" / "response.json").exists():
                lose_an_interruption()
            return plain(*arguments)
        monkeypatch.setattr(walk, "exact_sums", exact_sums)
    assert_the_walk_ends(world, monkeypatch, older, newer, lambda: engine)
    # Four points of the states 0 to 2, five of the states 3 and 4. After the interruption was lost no further point
    # is projected.
    assert len(projected) == {"while the engine opens state 2": 2 * 4, "while the engine projects a point of state 2":
                              2 * 4 + 1}.get(lost, 3 * 4 + 2 * 5)


@pytest.mark.parametrize("while_it", INTERRUPTED)
def test_a_walk_ends_also_when_the_engine_has_a_handler_of_its_own_for_ctrl_c(world, monkeypatch, while_it):
    build(world)

    def engine():
        signal.signal(signal.SIGINT, stops)
        return interrupted(WalkStub(), while_it, 2, partial(signal.raise_signal, signal.SIGINT))
    assert_the_walk_ends(world, monkeypatch, record(world, "w0", label="N"), record(world, "w4", label="N+1"), engine)


@pytest.mark.parametrize("name", [name for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT", "SIGBREAK")
                                  if hasattr(signal, name)])
@pytest.mark.parametrize("handler", [stops, partial(stops), goes_on], ids=["a function", "an object", "that goes on"])
def test_a_signal_that_asks_the_process_to_end_is_noted_before_a_handler_of_the_engine_runs(name, handler):
    number = getattr(signal, name)
    found = signal.getsignal(number)
    with at_a_terminal():
        kept = signal.signal  # as an engine that writes ``from signal import signal``
        kept(number, handler)
        for repeated in (False, True):
            with suppress(SystemExit):
                signal.raise_signal(number)
            assert is_noted() and interruption.repeated() is repeated
    assert signal.getsignal(number) is found and signal.signal is interruption._plain
    kept(number, handler)
    assert signal.getsignal(number) is handler
    signal.signal(number, found)


def test_what_a_handler_of_the_engine_raises_in_the_code_of_the_core_ends_the_command_as_ctrl_c_does():
    """A ``sys.exit(0)`` in it, as many scripts have one, would look like a result."""
    for raised in (SystemExit(0), RuntimeError("the calculation has been cancelled")):
        def handler(number, frame):
            raise raised
        with pytest.raises(KeyboardInterrupt), at_a_terminal():
            signal.signal(signal.SIGINT, handler)
            signal.raise_signal(signal.SIGINT)
    with pytest.raises(SystemExit), at_a_terminal():  # nobody has pressed it
        sys.exit(0)


def test_a_handler_of_the_engine_that_calls_the_former_one_notes_an_interruption_once():
    with at_a_terminal():
        former = signal.signal(signal.SIGINT, lambda *arguments: former(*arguments))
        assert former is signal.default_int_handler
        lose_an_interruption()
        assert is_noted() and not interruption.repeated()


def test_a_command_finds_nothing_that_the_one_before_it_has_left(monkeypatch):
    with at_a_terminal():
        replaced = signal.signal
    monkeypatch.setattr(signal, "signal", replaced)  # by a library that has replaced it, and puts it back late
    monkeypatch.setattr(interruption, "_noted", 1)
    monkeypatch.setattr(interruption, "_waiting", lambda: pytest.fail("a handler of the former command runs"))
    with at_a_terminal():
        assert not is_noted()


def is_noted() -> bool:
    """Whether :func:`check` raises. The exception ends here: out of a test it would end the whole suite."""
    try:
        check()
    except KeyboardInterrupt:
        return True
    return False


def test_an_interruption_stays_noted_until_the_command_ends():
    with at_a_terminal():
        assert not is_noted()
        lose_an_interruption()
        assert is_noted() and is_noted()
        kept = signal.getsignal(signal.SIGINT)
    assert not is_noted()
    former = signal.signal(signal.SIGINT, kept)  # by a library that puts it back late
    lose_an_interruption()
    signal.signal(signal.SIGINT, former)
    assert not is_noted()


def test_a_handler_of_the_caller_an_ignored_signal_and_another_thread_are_left_alone(monkeypatch):
    former = signal.getsignal(signal.SIGINT)
    try:
        for handler in (lambda *arguments: None, signal.SIG_IGN):
            signal.signal(signal.SIGINT, handler)
            with noted():
                assert signal.getsignal(signal.SIGINT) is handler
            assert signal.getsignal(signal.SIGINT) is handler
        with at_a_terminal():
            handler = signal.getsignal(signal.SIGINT)
            signal.signal(signal.SIGINT, handler)  # an engine puts back what it has found
            with noted():  # a command that runs others, as the guided quick start
                lose_an_interruption()
            assert signal.getsignal(signal.SIGINT) is handler and is_noted()
            signal.signal(signal.SIGINT, signal.SIG_IGN)  # by the engine, as while it starts processes of its own
            assert signal.getsignal(signal.SIGINT) is signal.SIG_IGN
        signal.signal(signal.SIGINT, signal.default_int_handler)
        failures = []

        def elsewhere():
            try:
                with noted():
                    pass
            except ValueError as error:  # a signal handler can be set in the main thread alone
                failures.append(error)
        thread = threading.Thread(target=elsewhere)
        thread.start(), thread.join()
        assert not failures and signal.getsignal(signal.SIGINT) is signal.default_int_handler
        # What Python tells of a handler that another program has set up without it, which nobody can put back.
        told = iter([None] * len(interruption.ENDING))
        monkeypatch.setattr(signal, "getsignal", lambda number: next(told, signal.SIG_IGN))
        with noted():
            pass
    finally:
        signal.signal(signal.SIGINT, former)


def test_an_interruption_raises_in_a_worker_while_a_call_runs_and_not_after_one_that_raised(monkeypatch):
    def breaks_off():
        raise ValueError("no rate for age 37")

    monkeypatch.setattr(interruption, "_held", 1)  # restored: this process is no worker
    with at_a_terminal():
        with pytest.raises(ValueError):
            interruptible(breaks_off)
        signal.raise_signal(signal.SIGINT)  # as while the worker sends the error
        with pytest.raises(KeyboardInterrupt):
            interruptible(lambda: pytest.fail("a further call runs"))


def test_a_handler_of_the_engine_runs_in_a_worker_while_a_call_runs_and_not_after_it(monkeypatch):
    monkeypatch.setattr(interruption, "_held", 1)  # restored: this process is no worker
    with at_a_terminal():
        interruptible(signal.signal, signal.SIGINT, stops)
        signal.raise_signal(signal.SIGINT)  # as while the worker sends the result
        assert not interruption.repeated()
        with pytest.raises(KeyboardInterrupt):
            interruptible(lambda: pytest.fail("a further call runs"))
    for handler in (stops, goes_on):  # neither the ``SystemExit``, an error of the state, nor a result
        with at_a_terminal(), pytest.raises(KeyboardInterrupt):
            interruptible(pressed, handler)


def test_a_signal_that_asks_one_worker_to_end_does_not_end_the_command(tmp_path):
    """What the handler of the engine raises arrives as every other exception of the call, and the worker starts no
    further one."""
    with at_a_terminal(), pytest.raises(SystemExit, match="^130$"):
        ordered_map(_with_a_handler_for_kill, (), _asked_to_end, [str(tmp_path / str(n)) for n in range(4)], 1)
    assert [started.name for started in tmp_path.iterdir()] == ["0"]


def test_a_call_that_deals_with_what_a_handler_of_its_engine_raises_is_no_error():
    with at_a_terminal():
        assert ordered_map(_with_a_handler_for_kill, (), _has_a_limit, range(4), 1) == [
            "whole", "in part", "whole", "whole"]


def test_a_handler_of_the_engine_that_goes_on_runs_once_in_a_worker(monkeypatch):
    monkeypatch.setattr(interruption, "_held", 1)  # restored: this process is no worker
    ran = []
    with at_a_terminal(), monkeypatch.context() as worker:
        worker.setattr(interruption, "_ends", (signal.SIGINT,))
        signal.signal(signal.SIGTERM, lambda *arguments: ran.append("while a call runs"))
        interruptible(signal.raise_signal, signal.SIGTERM)
        signal.signal(signal.SIGTERM, lambda *arguments: ran.append("before the next one"))
        signal.raise_signal(signal.SIGTERM)  # as while the worker sends the result
        for _ in range(2):
            assert interruptible(lambda: list(ran)) == ["while a call runs", "before the next one"]
        assert not is_noted()


def test_a_handler_waits_while_one_of_two_pools_of_an_engine_works():
    first, second, reached = held(), held(), []  # each in a thread
    with pytest.raises(KeyboardInterrupt), at_a_terminal():
        first.__enter__(), second.__enter__()
        first.__exit__(None, None, None)
        signal.raise_signal(signal.SIGINT)  # in the code of the second one, where it may leave a lock held
        reached.append("the end of the second one")
        second.__exit__(None, None, None)
    assert reached
    with at_a_terminal(), pytest.raises(KeyboardInterrupt):  # after both it raises where it arrives
        signal.raise_signal(signal.SIGINT)


def test_a_handler_waits_between_two_calls_of_a_worker_also_when_a_pool_has_outlived_its_call(monkeypatch):
    monkeypatch.setattr(interruption, "_held", 1)  # restored: this process is no worker
    pool, reached = held(), []  # in a thread of the engine
    with pytest.raises(KeyboardInterrupt), at_a_terminal():
        interruptible(pool.__enter__)
        pool.__exit__(None, None, None)
        signal.raise_signal(signal.SIGINT)  # as while the worker sends a result
        reached.append("the next call")
        interruptible(lambda: pytest.fail("a further call runs"))
    assert reached


@contextmanager
def with_a_handler_of_its_own():
    ran = []

    def handler(number, frame):
        ran.append((number, type(frame).__name__))
        stops(number, frame)
    try:
        with at_a_terminal():
            signal.signal(signal.SIGINT, handler)
            yield
    finally:
        assert ran == [(signal.SIGINT, "frame")]


@pytest.mark.parametrize("caller", [at_a_terminal, nullcontext, with_a_handler_of_its_own], ids=[
    "the command", "a program that uses the package", "the command and an engine with a handler of its own"])
@pytest.mark.parametrize("interrupted_in", ["putenv", "submit", "shutdown"])
def test_an_interruption_waits_for_the_code_of_the_pool(monkeypatch, caller, interrupted_in):
    """Raised in it, it may leave a lock held, for which the end of the pool waits for ever, a worker nobody ends, or
    a variable of the environment as the workers need it."""
    submitted, variables, plain = [], {name: os.environ.get(name) for name in SINGLE_THREAD}, os.putenv

    def putenv(name, value):
        plain(name, value)
        if interrupted_in == "putenv" and os.fsdecode(name) in SINGLE_THREAD and not submitted:
            signal.raise_signal(signal.SIGINT)

    class Interrupted(futures.ProcessPoolExecutor):
        def submit(self, *arguments):
            submitted.append(super().submit(*arguments))
            if interrupted_in == "submit" and len(submitted) == 1:
                signal.raise_signal(signal.SIGINT)
            return submitted[-1]

        def shutdown(self, *arguments, **options):
            if interrupted_in == "shutdown":
                signal.raise_signal(signal.SIGINT)
            super().shutdown(*arguments, **options)

    monkeypatch.setattr(os, "putenv", putenv)
    monkeypatch.setattr(futures, "ProcessPoolExecutor", Interrupted)
    former = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        with caller(), pytest.raises(KeyboardInterrupt):
            ordered_map(_no_start, (), _environment_of, ["PATH"] * 8, 2)
        assert signal.getsignal(signal.SIGINT) is signal.default_int_handler and not is_noted()
        with at_a_terminal(), pytest.raises(KeyboardInterrupt):
            signal.raise_signal(signal.SIGINT)  # it raises where it arrives again
    finally:
        signal.signal(signal.SIGINT, former)
    assert len(submitted) == 8 and not multiprocessing.active_children()
    assert {name: os.environ.get(name) for name in SINGLE_THREAD} == variables


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="os.kill ends the process on Windows")
def test_an_interruption_of_the_command_alone_starts_no_further_part_of_the_points(tmp_path):
    items = [(os.getpid(), str(tmp_path / str(item))) for item in range(8)]
    with at_a_terminal(), pytest.raises(KeyboardInterrupt):
        ordered_map(_no_start, (), _interrupt_the_command, items, 2)
    # The calls that run and those the pool has handed to its workers end, the others do not start.
    assert 0 < len(list(tmp_path.iterdir())) < 8 and not multiprocessing.active_children()


@contextmanager
def a_command(start: str, call: str, handler=signal.default_int_handler, workers: int = 1, late: str | None = None,
              items: str = "range(4)", own: str | None = None):
    """A process with ``handler`` for Ctrl+C, and in a group of its own, that has its workers do a call for each of the
    ``items`` and prints how many of them are left after that. It is ``late`` in a call of the pool, see
    ``wait_in_the_pool``. The engine has its ``own`` handler for what ``kill`` sends, in the command alone."""
    code = ("import multiprocessing, os, signal, sys; sys.path[:0] = sys.argv[1:]\n"
            f"from conftest import {start}, {call}, {own or 'stops'}, wait_in_the_pool\n"
            f"if {late!r} and __name__ == '__main__': wait_in_the_pool({late!r})\n"
            "from degelmann.deltarecon.interruption import noted\n"
            "from degelmann.deltarecon.workers import ordered_map\n"
            "try:\n"
            "    with noted():\n"
            f"        {own} and signal.signal(signal.SIGTERM, {own})\n"
            f"        ordered_map({start}, (), {call}, {items}, {workers})\n"
            "    print('a result')\n"
            "finally:\n"
            "    print(len(multiprocessing.active_children()), 'workers left')\n")
    process = subprocess.Popen([sys.executable, "-c", code, str(ROOT / "tests"), str(ROOT)], cwd=ROOT, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                               preexec_fn=lambda: signal.signal(signal.SIGINT, handler))
    try:
        yield process
    finally:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)  # the command and its workers, if they still wait


def last_line(err: str) -> str:
    """The last line of the traceback a command has printed. After it, the process in which Python counts its semaphores
    may name one that a worker has left which was killed."""
    warning = "resource_tracker", "warnings.warn("
    return [line for line in err.splitlines() if not any(part in line for part in warning)][-1]


def run_interrupted_worker(start: str, call: str, handler) -> tuple[int, str, str]:
    """The status, the output and the errors of the process of :func:`a_command`, which its worker interrupts."""
    with a_command(start, call, handler) as process:
        out, err = process.communicate(timeout=15)
    return process.returncode, out, err


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="needs a process group")
@pytest.mark.parametrize("start, call, printed", [
    ("_interrupt_the_start", "_first_large", ""), ("_lose_an_interruption", "_first_large", ""),
    ("_interrupt_the_sending", "_first_large", "item 0\n"),
    ("_interrupt_the_sending_despite_a_handler", "_first_large", "item 0\n"),
    ("_no_start", "_interrupt_and_wait", "item 0\n"), ("_no_start", "_stops_by_a_flag", "item 0\n")],
    ids=["while it starts", "while it starts and loses it", "while it sends a result",
         "while it sends a result and the engine has a handler", "while it calculates",
         "while it calculates and a handler of the engine goes on"])
def test_an_interrupted_worker_ends_its_call_and_its_message_and_starts_no_further_call(start, call, printed):
    """A worker ends the call that runs, sends a message it has begun to the end, and calculates nothing after it.
    Interrupted between two parts of a message, it left the command waiting for the second one."""
    status, out, err = run_interrupted_worker(start, call, signal.default_int_handler)
    assert status == -signal.SIGINT and last_line(err) == "KeyboardInterrupt", err
    assert out == printed + "0 workers left\n" and err.count("Traceback") == 1
    assert "Exception in initializer" not in err  # what the pool prints of a worker it lost


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="needs a process group")
def test_a_worker_of_a_command_that_ignores_ctrl_c_ignores_it_as_well():
    """A script starts a command in the background so; Ctrl+C is then meant for the command in front."""
    status, out, err = run_interrupted_worker("_interrupt_the_sending", "_first_large", signal.SIG_IGN)
    assert status == 0 and out.endswith("item 3\na result\n0 workers left\n"), err


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="needs a process group")
@pytest.mark.parametrize("start, status", [
    ("_asked_to_end_while_sending", 130), ("_all_asked_to_end_while_sending", -signal.SIGINT)],
    ids=["that reaches one worker", "that reaches the whole group"])
def test_a_signal_that_asks_to_end_leaves_no_command_that_waits_for_the_rest_of_a_result(start, status):
    """The handler of the one worker runs before its next call, and what it raises arrives. In the group the command
    alone has a handler; the worker dies, and so does the fork server, which would tell it."""
    with a_command(start, "_first_large", own="stops") as process:
        out, err = process.communicate(timeout=15)
    assert process.returncode == status and out.endswith("\n0 workers left\n"), err
    assert out.startswith("item 0\n") and "item 1" not in out


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="os.kill ends the process on Windows")
def test_a_handler_that_ends_the_command_itself_leaves_no_worker():
    """It runs when the pool has ended."""
    with a_command("_no_start", "_asks_the_command_to_end", workers=2, items="[os.getpid(), 0, 0, 0]",
                   own="ends_at_once") as process:
        out, err = process.communicate(timeout=15)  # a worker that is left would hold the output open
    assert process.returncode == 3 and not out, err


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="needs a process group")
@pytest.mark.parametrize("call", ["_deaf", "_leaves_a_thread"],
                         ids=["that does not see the signal", "that does not end after its calls"])
def test_a_second_interruption_ends_a_command_that_waits_for_a_worker(call):
    with a_command("_no_start", call) as process:
        assert process.stdout.readline() == "item 0\n"
        os.killpg(process.pid, signal.SIGINT)
        with pytest.raises(subprocess.TimeoutExpired):  # it waits for the orderly end of the worker
            process.wait(timeout=0.5)
        os.killpg(process.pid, signal.SIGINT)
        out, err = process.communicate(timeout=10)
    assert process.returncode == -signal.SIGINT and out == "0 workers left\n", err


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="needs a process group")
@pytest.mark.parametrize("start, workers", [
    ("_killed_while_sending", 1), ("_killed_while_sending", 2), ("_ends_itself_while_sending", 2)])
def test_a_worker_that_is_killed_while_it_sends_a_result_breaks_the_pool_as_every_other(start, workers):
    """The pool of Python waits for the rest of the result for ever, and its other workers for their turn to send."""
    with a_command(start, "_first_large", workers=workers) as process:
        out, err = process.communicate(timeout=15)
    assert process.returncode == 1 and "killed\n" in out and out.endswith("\n0 workers left\n"), out
    assert last_line(err).endswith("BrokenProcessPool: a worker process ended before it returned its results"), err


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="needs a process group")
def test_a_worker_that_is_killed_beside_one_that_does_not_end_breaks_the_pool():
    with a_command("_does_not_end", "_takes_a_minute", workers=2) as process:
        first, _ = process.stdout.readline(), process.stdout.readline()  # both have started
        os.kill(int(first), signal.SIGKILL)
        out, err = process.communicate(timeout=15)
    assert process.returncode == 1 and out == "0 workers left\n", out
    assert last_line(err).endswith("BrokenProcessPool: a worker process ended before it returned its results"), err


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="needs a process group")
@pytest.mark.parametrize("call, late, error", [
    ("_first_dies", "submit", "BrokenProcessPool: a worker process ended before it returned its results"),
    ("_first_fails_second_dies", "shutdown", "ValueError: no rate for the age 37")],
    ids=["while the command hands in the calls", "after the error of another"])
def test_a_worker_that_is_killed_leaves_no_lock_for_which_the_command_waits(call, late, error):
    """Python's pool asks the other workers to end and holds its lock until they have; here they never do."""
    with a_command("_does_not_end", call, workers=3, late=late) as process:
        out, err = process.communicate(timeout=20)
    assert process.returncode == 1 and out == "0 workers left\n" and last_line(err).endswith(error), err


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="needs a process group")
def test_a_worker_that_is_killed_breaks_the_pool_also_while_a_process_of_its_own_holds_its_files():
    """The pool of Python waits, with its lock held, until each call that is larger than a pipe takes has been read."""
    with a_command("_has_a_helper", "_first_dies", workers=2, items="[b'', *[bytes(200_000)] * 3]") as process:
        assert process.wait(timeout=15) == 1
        os.killpg(process.pid, signal.SIGKILL)  # the process of the worker holds the output open as well
        out, err = process.communicate()
    assert out == "0 workers left\n", out
    assert last_line(err).endswith("BrokenProcessPool: a worker process ended before it returned its results"), err


@pytest.mark.skipif("forkserver" not in multiprocessing.get_all_start_methods(), reason="needs the fork server")
@pytest.mark.parametrize("start, late", [("_no_start", None), ("_own_group", "submit")])
def test_no_worker_is_left_when_the_fork_server_has_ended(start, late):
    """Nor one in a process group of its own, when the pool notices it before the command does, as it nearly always
    does."""
    with a_command(start, "_fork_server_dies", workers=3, late=late) as process:
        out, err = process.communicate(timeout=20)  # a worker that is left would hold the output open for a minute
    assert process.returncode == 1 and out == "0 workers left\n", out
    assert last_line(err).endswith("BrokenProcessPool: a worker process ended before it returned its results"), err


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="needs a process group")
def test_a_worker_that_is_killed_after_the_last_result_leaves_the_results_as_they_are():
    with a_command("_killed_while_it_ends", "_first_large", workers=2) as process:
        out, err = process.communicate(timeout=15)
    assert process.returncode == 0 and "killed\n" in out and out.endswith("\na result\n0 workers left\n"), (out, err)
