"""The model points of a run in worker processes.

The rows of order, bytes, crash and count run against a stub engine whose sessions project
through ``degelmann.deltarecon.workers``, so they need no calculation engine. The rows of
the reference model use one throw-away commit with a point of unknown sex and three points,
and one whose formula calls ``sys.exit``.
"""
from __future__ import annotations

import gc
import io
import json
import multiprocessing
import os
import signal
import subprocess
import sys
import threading
import types
from concurrent import futures
from concurrent.futures.process import BrokenProcessPool
from multiprocessing import connection

import pytest

from degelmann.deltarecon import interruption, workers
from degelmann.deltarecon.engines.reference_model import PATHS
from degelmann.deltarecon.replay import replay
from degelmann.deltarecon.run import ModelPointFailure, Rejection, UsageError
from degelmann.deltarecon.workers import SINGLE_THREAD, WORKERS_VARIABLE, ordered_map, worker_count

from conftest import (MODEL_CODE, POINTS, ROOT, Blamed, FromAnError, Logged, NoRate, NoRateIn, NoRow, Worded, as_bits,
                      POINT_TABLE, StubEngine, WorkerStub, _breaks_off, _breaks_off_with_an_open_log, _broken_solver,
                      _stub_project, _stub_start, at_a_terminal, cli, commit, edit_file, model_request, run_stub,
                      stored, text, throwaway, with_columns, without_volatile, _environment_of, _no_start, _reports)


# --- stub engine ----------------------------------------------------------------------


def test_every_worker_count_writes_the_bytes_of_the_loop_in_the_order_of_the_selection(world):
    run_stub(world, engine=StubEngine(), folder="loop")
    expected = {name: (world / "loop" / name).read_bytes() for name in ("response.json", "results.csv")}
    for count in (1, 2, 3):
        engine = WorkerStub(count)
        result, _ = run_stub(world, engine=engine, folder=f"workers-{count}")
        folder = world / f"workers-{count}"
        assert result.outcome == "succeeded"
        assert engine.asked == [["MP-A", "MP-B", "MP-C", "MP-D"]]  # writer order, early points finish last
        assert {name: (folder / name).read_bytes() for name in expected} == expected, count
        assert without_volatile(stored(folder / "run-record.json")) == \
            without_volatile(stored(world / "loop" / "run-record.json"))


def test_a_failed_stub_point_and_a_repeated_id_fail_as_in_the_loop(world):
    (world / "rel" / "points.csv").write_text(POINTS.replace("MP-C,0,0,1e-05", "MP-C,0,0,raise")
                                              + "MP-D,3,4,1e16\n", "utf-8")
    run_stub(world, engine=StubEngine(), folder="loop")
    engine = WorkerStub(3)
    result, _ = run_stub(world, engine=engine, folder="workers")
    assert result.outcome == "failed"
    assert engine.asked == [["MP-A", "MP-B", "MP-C"]]  # the repeated id is never sent to a worker
    assert (world / "workers" / "response.json").read_bytes() == (world / "loop" / "response.json").read_bytes()
    assert stored(world / "workers" / "response.json")["failed_model_points"] == [
        {"model_point_id": "MP-C", "message": "The stub cannot calculate this model point."},
        {"model_point_id": "MP-D", "message": "The release holds this model point id more than once."}]


def with_base(world, base: str) -> None:
    """Give MP-C the base ``base``, which names what its projection raises or does."""
    (world / "rel" / "points.csv").write_text(POINTS.replace("MP-C,0,0,1e-05", f"MP-C,0,0,{base}"), "utf-8")


@pytest.mark.parametrize("base, outcome, diagnostic", [
    ("crash", "error", {"code": "state_not_calculated", "message": "RuntimeError: the projection breaks off"}),
    ("two-arguments", "error", {"code": "state_not_calculated",
                                "message": "TwoArguments: the table lapse has no column policy_year"}),
    ("worded", "error", {"code": "state_not_calculated", "message": "Worded: there is no rate for the age 37"}),
    ("with-a-function", "error", {"code": "state_not_calculated",
                                  "message": "ValueError: the cell lapse_rate is not defined"}),
    ("renamed", "error", {"code": "state_not_calculated",
                          "message": "Renamed: [Errno 2] no such table: 'lapse.csv'"}),
    ("exhausted", "error", {"code": "state_not_calculated", "message": "StopIteration: no further period"}),
    ("no-utf-8", "error", {"code": "state_not_calculated", "message": "OSError: cannot read caf\\udce9.csv"}),
    ("wordless", "error", {"code": "state_not_calculated", "message": "Wordless"}),
    ("several-lines", "error", {"code": "state_not_calculated", "message": "Worded: ValueError: invalid sex"}),
    ("missing-table", "error", {"code": "state_not_calculated",
                                "message": "MissingTable: [Errno 2] the table lapse_table.csv is missing"}),
    ("caused", "error", {"code": "state_not_calculated",
                         "message": "Caused: no rate for age 37: the table is empty"}),
    ("caused-by-a-bare-assert", "error", {"code": "state_not_calculated", "message": "Caused: no rate for age 37:"}),
    ("caused-by-a-kind", "error", {"code": "state_not_calculated",
                                   "message": "CausedByAKind: no rate for age 37 (RuntimeError)"}),
    ("without-a-cause", "error", {"code": "state_not_calculated", "message": "Caused: no rate for age 37"}),
    ("panic", "error", {"code": "state_not_calculated", "message": "PanicException: index out of bounds"}),
    ("exit", "error", {"code": "state_not_calculated", "message": "SystemExit: no licence"}),
    ("reject", "rejected", {"code": "invalid_manifest", "message": "The change does not apply.",
                            "model_point_ids": ["MP-C"], "change_ids": ["chg-a"]}),
    ("reject-by-enumeration", "rejected", {"code": "invalid_manifest", "message": "The change does not apply."}),
])
def test_an_error_in_a_worker_ends_the_run_as_in_the_loop(world, monkeypatch, base, outcome, diagnostic):
    """Also one that pickle refuses, cannot rebuild, or rebuilds with another text: a worker count changes no byte."""
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "8")
    with_base(world, base)
    for folder, engine in (("loop", StubEngine()), ("one", WorkerStub(1)), ("three", WorkerStub(3))):
        result, _ = run_stub(world, engine=engine, folder=folder)
        assert result.outcome == outcome and result.response["diagnostics"] == [diagnostic], folder
        assert not (world / folder / "results.csv").exists()
        assert (world / folder / "response.json").read_bytes() == (world / "loop" / "response.json").read_bytes()
        assert without_volatile(stored(world / folder / "run-record.json")) == \
            without_volatile(stored(world / "loop" / "run-record.json"))
    assert workers.os.environ["OPENBLAS_NUM_THREADS"] == "8"  # restored when the pool raised


@pytest.mark.parametrize("second, third", [("raise", "crash"), ("crash", "worded")],
                         ids=["after a failed point", "before another error"])
def test_the_first_error_in_the_order_of_the_points_decides_the_outcome(world, second, third):
    """Also over a point that failed before it, and whichever worker ends first."""
    (world / "rel" / "points.csv").write_text(POINTS.replace("MP-B,0,2,2", f"MP-B,0,2,{second}").replace(
        "MP-C,0,0,1e-05", f"MP-C,0,0,{third}"), "utf-8")
    for folder, engine in (("loop", StubEngine()), ("one", WorkerStub(1)), ("three", WorkerStub(3))):
        result, _ = run_stub(world, engine=engine, folder=folder)
        assert result.outcome == "error" and "failed_model_points" not in result.response, folder
        assert result.response["diagnostics"] == [
            {"code": "state_not_calculated", "message": "RuntimeError: the projection breaks off"}], folder


@pytest.mark.parametrize("base, message", [
    ("die", "BrokenProcessPool: a worker process ended before it returned its results"),
    ("foreign", "Foreign: the parent cannot import this class"),
    ("foreign-result", "ModuleNotFoundError: No module named 'held_by_the_worker_alone'")])
def test_a_worker_that_ends_or_raises_what_the_parent_does_not_know_ends_the_run(world, base, message):
    with_base(world, base)
    result, _ = run_stub(world, engine=WorkerStub(2))
    assert result.outcome == "error"
    assert result.response["diagnostics"] == [{"code": "state_not_calculated", "message": message}]
    assert replay(world / "run" / "run-record.json", WorkerStub(3), repositories=world).outcome == "reproduced_exactly"


@pytest.mark.parametrize("base, error, message", [
    ("usage", UsageError, "the history of the clone is cut off"),
    ("usage-two-arguments", UsageError, "the clone models holds no history of r7"),
    ("usage-sent-as-an-error", UsageError, "the clone is no repository"), ("interrupt", KeyboardInterrupt, ""),
    ("reject-by-an-error", AttributeError, "'KeyError' object has no attribute 'encode'")])
def test_a_usage_error_and_an_interruption_in_a_worker_end_the_command(world, base, error, message):
    """So does a rejection without a diagnostic that the core can read, a fault of the engine."""
    with_base(world, base)
    for folder, engine in (("loop", StubEngine()), ("workers", WorkerStub(2))):
        with pytest.raises(error, match=f"^{message}$"):
            run_stub(world, engine=engine, folder=folder)
        assert sorted(p.name for p in (world / folder).iterdir()) == ["request.json"]


@pytest.mark.parametrize("base, of_class, arguments, told", [
    ("worded", Worded, ("there is no rate for the age 37",), "Worded: there is no rate for the age 37"),
    ("renamed", FileNotFoundError, (2, "no such table"), "Renamed: [Errno 2] no such table: 'lapse.csv'"),
    ("with-a-function", RuntimeError, ("the cell lapse_rate is not defined",),
     "ValueError: the cell lapse_rate is not defined"),
    ("exit", SystemExit, ("no licence",), "SystemExit: no licence"),
    ("panic", BaseException, ("index out of bounds",), "PanicException: index out of bounds")])
def test_the_caller_of_the_pool_receives_the_error_of_a_call_as_it_was_raised(world, base, of_class, arguments, told):
    """An engine that catches its own error around ``ordered_map`` still catches it, as a rule also by the class it
    travels as, and one that catches every ``Exception`` lets pass what is none."""
    with_base(world, base)
    with pytest.raises(of_class) as raised:
        ordered_map(_stub_start, (str(world / "rel"),), _stub_project, ["MP-C"], 1)
    assert isinstance(raised.value, Exception) == issubclass(of_class, Exception)
    assert raised.value.args == arguments and f"{type(raised.value).__name__}: {raised.value}" == told
    traceback = str(raised.value.__cause__)  # that of the worker
    assert "in _stub_project" in traceback and f"_Carried: {told}\n" in traceback


@pytest.mark.parametrize("kind, of_class, text, holds, shown", [
    ("with a cell", NoRate, "lapse.csv has no rate for the age 37", ["age"],
     "NoRate('lapse.csv has no rate for the age 37')"),
    ("that names its cell", ModelPointFailure, "the cell <lambda> has no value", [],
     "NoValue('the cell <lambda> has no value')"),
    ("that may name a cause", ModelPointFailure, "no rate for the age 37", [], "Blamed('no rate for the age 37')"),
    ("that names its cause", ModelPointFailure, "no rate for the age 37'lapse'", [],
     "Blamed(\"no rate for the age 37'lapse'\")"),
    ("that says that it has a cause", Logged, "no rate for the age 37, see the log", [],
     "Logged('no rate for the age 37')"),
    ("that is frozen", ModelPointFailure, "no row for the age 37", ["age"], "NoRow('no row for the age 37')"),
    ("that is frozen and has a cause", ModelPointFailure, "no row for the age 37", ["age"],
     "NoRow('no row for the age 37')"),
    ("of two arguments", ModelPointFailure, "('no rate', 37)", [], "ModelPointFailure('no rate', 37)"),
    ("from an error of two arguments", FromAnError, "the table lapse has no column policy_year", [],
     "FromAnError('the table lapse has no column policy_year')"),
    ("from an error that words its text", FromAnError, "there is no rate for the age 37", [],
     "FromAnError('there is no rate for the age 37')"),
    ("from an error of the worker", FromAnError, "no row 37", [], "FromAnError('no row 37')"),
    ("from errors of the worker", ModelPointFailure, "no rows (1 sub-exception)", [],
     "NoRows('no rows (1 sub-exception)')"),
    ("of a session", NoRate, "lapse.csv has no rate for the age 37", ["age", "session", "table"],
     "NoRate('lapse.csv has no rate for the age 37')"),
    ("of a session with a cell", NoRate, "lapse.csv has no rate for the age 37", ["age", "table"],
     "NoRate('lapse.csv has no rate for the age 37')"),
    ("sent as its base", ModelPointFailure, "no rate for the age 37", [], "SentAsItsBase('no rate for the age 37')"),
    ("sent as another one of its engine", NoRateIn, "lapse.csv has no rate for the age 37", [],
     "SentAsAnother('lapse.csv', 37)"),
    ("of a class made in the call", ModelPointFailure, "no row 37", [], "Made('no row 37')"),
    ("of the worker", ModelPointFailure, "lapse.csv has no rate for the age 37", ["age"],
     "Foreign('lapse.csv has no rate for the age 37')"),
    ("of a class that is another one in the command", ModelPointFailure, "no row 37", [], "Worded('no row 37')")])
def test_a_failure_of_a_model_point_arrives_as_one_whatever_it_holds(kind, of_class, text, holds, shown):
    """An engine may raise it in the call or return it as the outcome of the point."""
    with pytest.raises(ModelPointFailure) as raised:
        ordered_map(_no_start, (), _reports, [(kind, "raised")], 1)
    [returned] = ordered_map(_no_start, (), _reports, [(kind, "returned")], 1)
    for failure in (raised.value, returned):
        assert isinstance(failure, of_class) and (str(failure), sorted(vars(failure))) == (text, holds)
    assert repr(raised.value) == shown


def test_a_failure_that_a_call_returns_keeps_its_class_and_the_text_of_its_cause():
    """The pool gives the traceback in the worker as a cause to one that a call raises, and none to one it returns."""
    for kind, of_class, cause in (("that may name a cause", Blamed, None), ("that names its cause", Blamed, "'lapse'"),
                                  ("that says that it has a cause", Logged, ""), ("that is frozen", NoRow, None)):
        [failure] = ordered_map(_no_start, (), _reports, [(kind, "returned")], 1)
        assert type(failure) is of_class, kind
        assert (None if failure.__cause__ is None else str(failure.__cause__)) == cause, kind


def test_a_rejection_and_a_usage_error_arrive_as_such_whatever_their_class_is():
    ids = {"model_point_ids": ["MP-A"], "change_ids": ["r7"]}
    for kind, further in (("a rejection of the worker", ids),
                          ("a rejection of the worker with the code of its class", ids),
                          ("a rejection that names a cause", ids), ("a rejection with a diagnostic of its own", ids),
                          ("a rejection of the worker with a diagnostic of its own", {}),
                          ("a rejection with a diagnostic of the command", ids),
                          ("a rejection with members in slots", ids)):
        with pytest.raises(Rejection) as raised:
            ordered_map(_no_start, (), _reports, [(kind, "raised")], 1)
        [returned] = ordered_map(_no_start, (), _reports, [(kind, "returned")], 1)
        for rejection in (raised.value, returned):
            assert json.loads(json.dumps(rejection.diagnostic())) == {
                "code": "invalid_manifest", "message": "no change r7", **further}, kind
    with pytest.raises(Rejection) as raised:
        ordered_map(_no_start, (), _reports, [("a rejection that travels as its class says", "raised")], 1)
    assert raised.value.diagnostic()["message"] == "no change r7: 'r6'"
    with pytest.raises(UsageError, match="^the history is cut off$"):
        ordered_map(_no_start, (), _reports, [("a usage error of the worker", "raised")], 1)
    [returned] = ordered_map(_no_start, (), _reports, [("a usage error of the worker", "returned")], 1)
    assert isinstance(returned, UsageError) and str(returned) == "the history is cut off"


def test_an_error_in_the_start_of_a_worker_arrives_as_it_was_raised(tmp_path):
    """Not as the end of a worker, which would hide why the state could not be opened there."""
    with pytest.raises(FileNotFoundError, match=r"gone.+points\.csv"):
        ordered_map(_stub_start, (str(tmp_path / "gone"),), _stub_project, ["MP-A", "MP-B", "MP-C"], 2)
    with pytest.raises(SystemExit, match="^no licence$"):
        ordered_map(sys.exit, ("no licence",), _stub_project, ["MP-A", "MP-B", "MP-C"], 2)


def test_a_worker_starts_no_further_call_after_an_error(tmp_path):
    """Nobody needs its result: the error of the call before it is raised."""
    with pytest.raises(ValueError, match="^no rate for the age 37$"):
        ordered_map(_no_start, (), _breaks_off, [str(tmp_path / str(n)) for n in range(4)], 1)
    assert [started.name for started in tmp_path.iterdir()] == ["0"]


@pytest.mark.parametrize("how, error", [
    ("by an error", ValueError), ("it gives up", ArithmeticError), ("by another error", ArithmeticError),
    ("by Ctrl+C", KeyboardInterrupt)])
def test_a_worker_lets_go_of_what_a_call_held_that_broke_off(tmp_path, how, error):
    """Held to the end of the worker, a log that the engine has left open would lose its last lines, a temporary file
    would stay, and a thread that ends with its owner would keep the worker."""
    log = tmp_path / "log"
    with pytest.raises(error), at_a_terminal():
        ordered_map(_no_start, (), _breaks_off_with_an_open_log, [(str(log), how)], 1)
    assert log.read_text() == "no rate for the age 37"


def test_a_worker_that_has_failed_keeps_nothing_and_sends_its_error_once(monkeypatch, tmp_path):
    """Neither does one that never gets a call keep what its start held. And an error may hold much: while the others
    calculate, the worker that has failed takes every call that is left."""
    log = tmp_path / "log"
    monkeypatch.setattr(interruption, "start_worker", lambda start, *arguments: start(*arguments))
    monkeypatch.setattr(workers, "_next_error", None)
    workers._started(_breaks_off_with_an_open_log, (str(log), "by an error"))
    assert log.read_text() == "no rate for the age 37"
    with pytest.raises(workers._Carried, match="^ValueError: no rate for the age 37$"):
        workers._called(_environment_of, "PATH")
    with pytest.raises(RuntimeError, match="^a call before this one has failed$"):
        workers._called(_environment_of, "PATH")


@pytest.mark.parametrize("told, status, noticed", [
    ("A process in the process pool was terminated abruptly while the future was running or pending.", -9, False),
    ("A child process terminated abruptly, the process pool is not usable anymore", 0, False),
    ("A process in the process pool was terminated abruptly while the future was running or pending.", None, True)])
def test_a_broken_pool_has_one_text_whatever_the_moment_python_notices_it(monkeypatch, told, status, noticed):
    """A worker that leaves its process within a call may also do so with the status 0, and the pool breaks as well
    while every worker still runs, when the command has no memory for a result."""
    class Broken(futures.ProcessPoolExecutor):
        def submit(self, *arguments):
            self._processes[0] = types.SimpleNamespace(exitcode=status, kill=lambda: None)
            self._broken = noticed
            raise BrokenProcessPool(told)

    monkeypatch.setattr(futures, "ProcessPoolExecutor", Broken)
    with pytest.raises(BrokenProcessPool, match="^a worker process ended before it returned its results$"):
        ordered_map(_no_start, (), _environment_of, ["PATH"], 1)


def test_a_broken_pool_of_the_engine_leaves_the_pool_of_the_state_as_it_is(monkeypatch):
    """Its error arrives as every other one, and the workers of the state end in their own time."""
    killed = []
    monkeypatch.setattr(workers, "_kill", lambda processes, results: killed.extend(
        process for process in processes.values() if process.exitcode is None))
    with pytest.raises(BrokenProcessPool, match="^the solver broke off$"):
        ordered_map(_no_start, (), _broken_solver, range(4), 2)
    assert not killed


@pytest.mark.parametrize("status, kills", [(None, 0), (0, 0), (255, 0), (-9, 1), (1, 1)])
def test_a_pool_that_ends_kills_its_workers_only_when_one_has_died(monkeypatch, status, kills):
    """Python reads 255 for a worker that has ended in order, when the main thread and the thread of the pool ask for its
    status at the same moment. The others may still be at work, such as removing their files."""
    killed, ended_at_last = [], threading.Event()

    def kill(*arguments):
        killed.append(arguments)
        ended_at_last.set()

    monkeypatch.setattr(workers, "_kill", kill)
    monkeypatch.setattr(workers, "_end", lambda process: None)  # each has ended when the thread of the pool has
    monkeypatch.setattr(workers.interruption, "repeated", lambda: False)
    reader = threading.Thread(target=ended_at_last.wait, args=(30 if kills else 0.25,))
    reader.start()
    executor = types.SimpleNamespace(_executor_manager_thread=reader, shutdown=lambda **options: None)
    ended, at_work = types.SimpleNamespace(exitcode=status), types.SimpleNamespace(exitcode=None)
    workers._shut_down(executor, {1: ended, 2: at_work}, None)
    assert len(killed) == kills and not reader.is_alive()


def test_a_worker_that_has_ended_is_not_killed_by_its_number(monkeypatch):
    """The system may have given the number to another program while the pool waited for a worker that still ran."""
    process, killed = workers.start_context().Process(target=_no_start), []
    process.start()
    connection.wait([process.sentinel])  # it has ended, and nobody has asked for its status yet
    monkeypatch.setattr(os, "kill", lambda *arguments: killed.append(arguments))
    workers._kill({process.pid: process}, types.SimpleNamespace(_writer=io.BytesIO()))
    assert not killed and process.exitcode == 0


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="needs a process group")
@pytest.mark.parametrize("other, status", [(False, -signal.SIGKILL), (True, 0)], ids=["a worker", "another program"])
def test_a_worker_that_seems_to_have_ended_with_the_fork_server_is_killed(other, status):
    """The status of every worker is 255 then. The system may have given the number of one that has ended to another
    program, which is of another group."""
    program = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1)"], start_new_session=other)
    executor = types.SimpleNamespace(_executor_manager_thread=None, shutdown=lambda **options: None)
    in_order, unknown = types.SimpleNamespace(exitcode=0), types.SimpleNamespace(exitcode=255, pid=program.pid)
    workers._shut_down(executor, {1: in_order, program.pid: unknown}, None)
    assert program.wait(20) == status
    workers._shut_down(executor, {program.pid: unknown}, None)  # the number is that of no program now


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="Linux lists the open files of a process there")
def test_a_pool_that_has_ended_holds_no_file_open():
    """A walk has a pool for each state: what waited for the garbage collector would pile up."""
    ordered_map(_no_start, (), str, range(2), 2)  # the fork server runs now
    gc.collect()
    gc.disable()
    try:
        before = len(os.listdir("/proc/self/fd"))
        ordered_map(_no_start, (), str, range(2), 2)
        assert len(os.listdir("/proc/self/fd")) == before
    finally:
        gc.enable()


def test_the_pool_has_no_more_processes_than_points(world, monkeypatch):
    sizes = []

    class Recorded(futures.ProcessPoolExecutor):
        def __init__(self, max_workers, **options):
            sizes.append(max_workers)
            super().__init__(max_workers, **options)

    monkeypatch.setattr(futures, "ProcessPoolExecutor", Recorded)
    folder = str(world / "rel")
    assert ordered_map(_stub_start, (folder,), _stub_project, ["MP-B", "MP-A"], 8) == [
        ("ok", [(0, [2.0, 2.0]), (1, [2.0, 4.0]), (2, [2.0, 6.0])]), ("ok", [(12, [1.5, 19.5]), (13, [1.5, 21.0])])]
    assert sizes == [2] and not multiprocessing.active_children()  # they have ended when the results are there
    assert ordered_map(_stub_start, (folder,), _stub_project, [], 8) == [] and sizes == [2]


def test_a_worker_takes_several_points_at_once_and_none_is_lost():
    assert ordered_map(_no_start, (), str, range(25), 2) == [str(item) for item in range(25)]


def test_the_pool_has_no_more_processes_than_python_starts_on_windows(monkeypatch):
    """A machine with more processors, or a larger --workers, is no error of the state."""
    class Refused(Exception):
        """What stands for the pool: the test starts none."""

    def pool(max_workers, **options):
        raise Refused(max_workers)

    monkeypatch.setattr(futures, "ProcessPoolExecutor", pool)
    for platform, processes in (("win32", 61), ("linux", 70)):
        monkeypatch.setattr(sys, "platform", platform)
        with pytest.raises(Refused, match=f"^{processes}$"):
            ordered_map(_no_start, (), _environment_of, ["PATH"] * 100, 70)


def test_a_worker_starts_with_single_threaded_blas_and_the_parent_keeps_its_values(monkeypatch):
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "8")
    monkeypatch.delenv("OMP_NUM_THREADS", raising=False)
    monkeypatch.setenv("MKL_NUM_THREADS", "")
    assert SINGLE_THREAD == ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS")
    assert ordered_map(_no_start, (), _environment_of, list(SINGLE_THREAD), 3) == ["1", "1", "1"]
    assert [workers.os.environ.get(name) for name in SINGLE_THREAD] == ["8", None, ""]


# --- the worker count -----------------------------------------------------------------


def test_the_worker_count_is_the_option_else_the_variable_else_the_processors(monkeypatch):
    monkeypatch.setenv(WORKERS_VARIABLE, "5")
    assert worker_count(3) == 3
    assert worker_count() == 5
    monkeypatch.delenv(WORKERS_VARIABLE)
    monkeypatch.setattr(workers.os, "process_cpu_count", lambda: 7)
    assert worker_count() == 7
    monkeypatch.setattr(workers.os, "process_cpu_count", lambda: None)
    assert worker_count() == 1
    for value in ("0", "abc", "", "-2", "1.5", " 4"):
        monkeypatch.setenv(WORKERS_VARIABLE, value)
        with pytest.raises(UsageError, match=f"^{WORKERS_VARIABLE} must be a whole number of at least 1"):
            worker_count()
    with pytest.raises(UsageError, match="^the number of workers must be a whole number"):
        worker_count(0)


def test_the_worker_module_loads_the_standard_library_alone():
    code = ("import sys, degelmann.deltarecon.workers\n"
            "loaded = [m for m in ('jsonschema', 'degelmann.deltarecon.run', 'degelmann.deltarecon.documents')"
            " if m in sys.modules]\n"
            "assert not loaded, loaded\n")
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_the_usage_error_is_one_class_wherever_it_is_imported():
    from degelmann.deltarecon import errors, run
    assert run.UsageError is errors.UsageError is workers.UsageError is UsageError


def test_a_faulty_worker_count_cannot_start_a_command(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv(WORKERS_VARIABLE, raising=False)
    for command in (["run", tmp_path / "request.json"], ["walk", tmp_path / "a", tmp_path / "b", "--output", tmp_path / "w"]):
        with pytest.raises(SystemExit) as stopped:
            cli(monkeypatch, *command, "--workers", "0")
        assert stopped.value.code == 2 and "argument --workers: must be a whole number" in capsys.readouterr().err
    monkeypatch.setenv(WORKERS_VARIABLE, "abc")
    for command in (["run", tmp_path / "request.json"], ["replay", tmp_path / "run-record.json"],
                    ["search", tmp_path / "a", tmp_path / "b", "--output", tmp_path / "s"]):
        assert cli(monkeypatch, *command) == 2
        assert capsys.readouterr().err == (f"error: {WORKERS_VARIABLE} must be a whole number of at least 1, "
                                           "not 'abc'\n")
    assert not any(tmp_path.iterdir())


# --- reference model ------------------------------------------------------------------


@pytest.fixture(scope="module")
def unknown_sex(tmp_path_factory):
    """A throw-away clone whose commit gives one point an unknown sex, and three points of it."""
    tmp_path = tmp_path_factory.mktemp("unknown-sex")
    repositories, clone = throwaway(tmp_path)
    lines = text(POINT_TABLE).splitlines()
    columns = lines[0].split(",")
    edit_file(clone, POINT_TABLE, lines[15] + "\n", with_columns(columns, lines[15], sex="X") + "\n")
    revision = commit(clone, "Give one model point an unknown sex")
    ids = [lines[row].split(",")[columns.index("policy_id")] for row in (1, 2, 15)]
    index = lines[15].split(",")[columns.index("point_id")]
    return repositories, revision, ids, index


def test_a_failed_point_among_others_gives_the_same_response_on_every_worker_count(monkeypatch, tmp_path, capsys,
                                                                                   unknown_sex):
    repositories, revision, ids, index = unknown_sex
    responses = {}
    for count in ("1", "3"):
        folder = tmp_path / count
        request_path = model_request(monkeypatch, folder, *ids, revision=revision, repositories=repositories)
        assert cli(monkeypatch, "run", request_path, "--repositories", repositories, "--workers", count) == 1
        assert "outcome: failed" in capsys.readouterr().out
        responses[count] = (folder / "response.json").read_bytes()
        assert not (folder / "results.csv").exists()
    assert responses["3"] == responses["1"]
    assert stored(tmp_path / "3" / "response.json")["failed_model_points"] == [
        {"model_point_id": ids[2], "message": f"result_cf raised ValueError: invalid sex in RLV_DE_S.Projection[{index}].sex()"}]
    assert without_volatile(stored(tmp_path / "3" / "run-record.json")) == \
        without_volatile(stored(tmp_path / "1" / "run-record.json"))


@pytest.mark.parametrize("path", PATHS)
def test_the_workers_give_the_bits_and_the_messages_of_the_parent(path, unknown_sex):
    """One state, projected in three workers and then point by point in the parent."""
    from degelmann.deltarecon.engines.reference_model import ReferenceModel, release_references
    repositories, revision, ids, index = unknown_sex
    release = {"label": "N", "references": release_references(revision, path=path)}
    with ReferenceModel(workers=3).open("liability_cashflow", release, [], None, repositories) as session:
        pooled = session.project_many(ids)
        alone = []
        for point in ids:
            try:
                alone.append(session.project(point))
            except ModelPointFailure as failure:
                alone.append(failure)

    def plain(outcome):  # a value as its bits
        if isinstance(outcome, ModelPointFailure):
            return "failed", str(outcome)
        return "ok", as_bits(outcome)

    assert [plain(outcome) for outcome in pooled] == [plain(outcome) for outcome in alone]
    assert [kind for kind, _ in map(plain, pooled)] == ["ok", "ok", "failed"]
    assert str(pooled[2]) == f"result_cf raised ValueError: invalid sex in RLV_DE_S.Projection[{index}].sex()"


def test_a_formula_that_calls_sys_exit_does_not_end_the_command(monkeypatch, tmp_path, capsys):
    """Under the export it ends the run of the state, with one worker as with several; modelx takes it for an error
    of the formula. Raised in the command, it would end it with the status 0 and without a response."""
    repositories, clone = throwaway(tmp_path)
    edit_file(clone, MODEL_CODE, "    return lapse_rate_base(t) * shock_lapse_factor(t)\n",
              "    import sys\n    sys.exit(0)\n")
    revision = commit(clone, "Leave the program in a formula")
    line = text(POINT_TABLE).splitlines()
    ids = [line[row].split(",")[line[0].split(",").index("policy_id")] for row in (1, 2)]
    responses = {}
    for path, count, outcome in (("export", "1", "error"), ("export", "2", "error"), ("modelx", "1", "failed")):
        folder = tmp_path / f"{path}-{count}"
        request_path = model_request(monkeypatch, folder, *ids, revision=revision, repositories=repositories, path=path)
        assert cli(monkeypatch, "run", request_path, "--repositories", repositories, "--workers", count) == 1
        assert f"outcome: {outcome}" in capsys.readouterr().out
        responses[path, count] = (folder / "response.json").read_bytes()
    assert responses["export", "1"] == responses["export", "2"]
    assert json.loads(responses["export", "1"])["diagnostics"] == [
        {"code": "state_not_calculated", "message": "SystemExit: 0"}]


def test_one_worker_projects_in_the_parent_without_a_pool(monkeypatch, unknown_sex):
    from degelmann.deltarecon.engines import reference_model
    repositories, revision, ids, index = unknown_sex

    def no_pool(*arguments, **options):
        raise AssertionError("one worker starts no pool")

    monkeypatch.setattr(reference_model, "ordered_map", no_pool)
    release = {"label": "N", "references": reference_model.release_references(revision)}
    with reference_model.ReferenceModel(workers=1).open("liability_cashflow", release, [], None, repositories) as session:
        outcomes = session.project_many(ids)
    assert [isinstance(outcome, ModelPointFailure) for outcome in outcomes] == [False, False, True]
    assert all(outcomes[:2])
    assert str(outcomes[2]) == f"result_cf raised ValueError: invalid sex in RLV_DE_S.Projection[{index}].sex()"


def test_one_worker_projects_no_further_point_once_modelx_took_ctrl_c_for_an_error(monkeypatch, unknown_sex):
    """modelx catches every exception of a formula, so the interrupted point fails as one it cannot calculate."""
    from degelmann.deltarecon.engines.reference_model import ReferenceModel, release_references
    repositories, revision, ids, _ = unknown_sex
    projected = []

    def project(index):
        projected.append(index)
        try:
            signal.raise_signal(signal.SIGINT)
        except KeyboardInterrupt:
            raise ModelPointFailure("result_cf raised KeyboardInterrupt") from None

    release = {"label": "N", "references": release_references(revision)}
    with ReferenceModel(workers=1).open("liability_cashflow", release, [], None, repositories) as session:
        monkeypatch.setattr(session, "_project_index", project)
        with at_a_terminal(), pytest.raises(KeyboardInterrupt):
            session.project_many(ids)
    assert len(projected) == 1
