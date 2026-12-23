"""Ctrl+C ends a command wherever the signal arrives: also in code that catches it, and in a worker process that is
sending a result. The tests of ``walk``, ``search`` and ``isolate`` interrupt each of them while the engine opens,
projects and closes a state."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
from contextlib import suppress

import pytest

from degelmann.deltarecon.__main__ import main
from degelmann.deltarecon.interruption import check, noted

from conftest import (INTERRUPTED, ROOT, StubSession, WalkStub, at_a_terminal, build, folder_hashes, interrupted,
                      record)


def lose_an_interruption() -> None:
    """Ctrl+C in code that drops it, as Python does in a callback of the garbage collector."""
    with suppress(KeyboardInterrupt):
        signal.raise_signal(signal.SIGINT)


@pytest.mark.parametrize("lost", ["while the engine opens state 2", "while the core compares the last state"])
def test_a_command_ends_without_a_result_when_the_code_it_interrupts_loses_the_interruption(world, monkeypatch, lost):
    build(world)
    older, newer = record(world, "w0", label="N"), record(world, "w4", label="N+1")
    engine, projected = WalkStub(), []
    plain_project = StubSession.project
    monkeypatch.setattr(StubSession, "project", lambda session, point: (
        projected.append(point), plain_project(session, point))[1])
    if lost == "while the engine opens state 2":
        interrupted(engine, INTERRUPTED[3], 2)
    else:
        from degelmann.deltarecon import walk
        plain = walk.exact_sums

        def exact_sums(*arguments):
            if (world / "walk" / "state-04" / "response.json").exists():
                lose_an_interruption()
            return plain(*arguments)
        monkeypatch.setattr(walk, "exact_sums", exact_sums)
    monkeypatch.setattr("degelmann.deltarecon.__main__.engine", lambda: engine)
    before = folder_hashes(world)
    former = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        with pytest.raises(KeyboardInterrupt):
            main(["walk", str(older), str(newer), "--output", str(world / "walk"), "--repositories", str(world)])
        assert signal.getsignal(signal.SIGINT) is signal.default_int_handler
    finally:
        signal.signal(signal.SIGINT, former)
    assert folder_hashes(world) == before and not (world / "walk").exists()
    # Four points of the states 0 to 2, five of the states 3 and 4. The state the engine opened when it lost the
    # interruption is not projected any more.
    assert len(projected) == (2 * 4 if lost.startswith("while the engine") else 3 * 4 + 2 * 5)


def is_noted() -> bool:
    """Whether :func:`check` raises. The exception ends here: out of a test it would end the whole suite."""
    try:
        check()
    except KeyboardInterrupt:
        return True
    return False


def test_an_interruption_stays_noted_until_the_command_ends_and_not_for_the_next_one():
    with at_a_terminal():
        assert not is_noted()
        lose_an_interruption()
        assert is_noted() and is_noted()
    with at_a_terminal():
        assert not is_noted()


def test_a_handler_of_the_caller_an_ignored_signal_and_another_thread_are_left_alone():
    former = signal.getsignal(signal.SIGINT)
    try:
        for handler in (lambda *arguments: None, signal.SIG_IGN):
            signal.signal(signal.SIGINT, handler)
            with noted():
                assert signal.getsignal(signal.SIGINT) is handler
            assert signal.getsignal(signal.SIGINT) is handler
        with at_a_terminal():
            handler = signal.getsignal(signal.SIGINT)
            with noted():  # a command that runs others, as the guided quick start
                lose_an_interruption()
            assert signal.getsignal(signal.SIGINT) is handler and is_noted()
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
    finally:
        signal.signal(signal.SIGINT, former)


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="needs a process group")
@pytest.mark.parametrize("start, call", [("_interrupt_the_sending", "_first_large"), ("_no_start", "_interrupt_and_wait")],
                         ids=["while it sends a result", "while it calculates"])
def test_an_interrupted_worker_ends_its_call_and_its_message_and_starts_no_further_call(start, call):
    """A worker ends the call that runs, sends a message it has begun to the end, and calculates nothing after it.
    Interrupted between two parts of a message, it left the command waiting for the second one."""
    code = ("import sys; sys.path[:0] = sys.argv[1:]\n"
            f"from conftest import {start}, {call}\n"
            "from degelmann.deltarecon.workers import ordered_map\n"
            f"ordered_map({start}, (), {call}, range(4), 1)\n"
            "print('a result')\n")
    process = subprocess.Popen([sys.executable, "-c", code, str(ROOT / "tests"), str(ROOT)], cwd=ROOT, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                               preexec_fn=lambda: signal.signal(signal.SIGINT, signal.default_int_handler))
    try:
        out, err = process.communicate(timeout=15)
    finally:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)  # the command and its workers, if they still wait
    assert process.returncode == -signal.SIGINT and err.rstrip().endswith("KeyboardInterrupt"), err
    assert out == "item 0\n"
