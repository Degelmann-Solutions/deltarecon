"""The paths the commands print for the files they wrote, and those the guided quick start hands to its commands:
relative where a relative path leads to the file, else absolute.

On Windows ``os.path.relpath`` raises from one drive or share to another. That is so as well for files below the
working directory when its drive stands for a folder, as after ``subst X: C:\\work\\checkout``, because the commands
resolve every path. The tests let it raise here, or put the path rules of Windows in the place of the system's.
"""
from __future__ import annotations

import ast
import io
import ntpath
import os
import re
import sys
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace

import pytest

from degelmann.deltarecon import __main__ as command_line
from degelmann.deltarecon import quickstart
from degelmann.deltarecon.elements import REVISION_ELEMENT
from degelmann.deltarecon.protocol import ChangedFile, ModelPointTable, RevisionFiles, TableColumn

from conftest import PARAMS, POINTS, WalkStub, build, compare_request


class EveryCommand(WalkStub):
    """The stub engine of the walk with what the other commands ask an engine for: the files of a revision, here of
    ``w1``, which changes one line, and one model point table. No run of these tests enables an element."""

    realisations = WalkStub.realisations | {REVISION_ELEMENT}

    def revision_files(self, stage, revision, repositories):
        before, after = ((Path(repositories) / name / "params.csv").read_bytes() for name in ("w0", revision))
        return RevisionFiles("git", "w0", revision, (ChangedFile("params.csv", "parameter", before, after),), ())

    def model_point_tables(self, stage, release, enabled, manifest_dir, repositories, hold=frozenset()):
        with self.open(stage, release, enabled, manifest_dir, repositories, hold) as session:
            rows = tuple((point, base) for point, _, _, base in session.points)
        return (ModelPointTable("points", (TableColumn("id", "key"), TableColumn("base", "category")), rows, ()),)


COMPARED = {"compare result": "compare.result.json", "deviation file": "compare.deviations.csv",
            "signature table": "signature-table.json", "compare record": "compare.run-record.json"}
# Every command that prints a path, in an order in which each finds what it reads: its arguments, its exit status, and
# the files it names, by the label of the line. The calculation of the state ``breaks`` ends with an error.
COMMANDS = [
    ("request --revision w0 --label N --run-id older --output older/request.json", 0,
     {"request": "older/request.json"}),
    ("run older/request.json", 0,
     {"response": "older/response.json", "export": "older/results.csv", "run record": "older/run-record.json"}),
    ("request --revision w4 --label N+1 --run-id newer --output newer/request.json", 0,
     {"request": "newer/request.json"}),
    ("run newer/request.json", 0,
     {"response": "newer/response.json", "export": "newer/results.csv", "run record": "newer/run-record.json"}),
    ("request --revision breaks --label N --run-id broken --output broken/request.json", 0,
     {"request": "broken/request.json"}),
    ("run broken/request.json", 1, {"response": "broken/response.json", "run record": "broken/run-record.json"}),
    ("replay older/run-record.json", 0,
     {"compare request": "older/replay-compare.request.json", "compare result": "older/replay-compare.result.json",
      "deviation file": "older/replay-compare.deviations.csv", "replay record": "older/replay-record.json"}),
    ("replay broken/run-record.json", 0,
     {"response": "broken/replay/response.json", "replay record": "broken/replay-record.json"}),
    ("compare compare.request.json", 1, COMPARED),
    ("regression older/run-record.json --revision w1 --output regression", 1,
     {label: f"regression/{name}" for label, name in COMPARED.items()}),
    ("regression older/run-record.json --revision breaks --output regression-broken", 1,
     {"response": "regression-broken/run/response.json"}),
    ("derive older/run-record.json newer/run-record.json --output changes.json", 0, {"manifest": "changes.json"}),
    ("elements --revision w1 --label N --output elements.json", 0, {"manifest": "elements.json"}),
    ("model-points older/run-record.json --output points", 0, {"model point tables": "points/model-points.json"}),
    ("breakdown compare.run-record.json --output breakdown.json", 0, {"breakdown": "breakdown.json"}),
    ("walk older/run-record.json newer/run-record.json --output walk", 0, {"walk result": "walk/walk.result.json"}),
    ("search older/run-record.json newer/run-record.json --output search", 0,
     {"search result": "search/search.result.json"}),
    ("isolate walk --revision w1 --output isolate", 0, {"isolation result": "isolate/isolate.result.json"}),
]


def refuse(path, start=os.curdir):
    """``os.path.relpath`` from one drive to another."""
    raise ValueError("path is on mount 'D:', start on mount 'C:'")


def named_files(out: str) -> dict[str, str]:
    """The lines of an output that end with the path of an existing file: that path by its label."""
    lines = [line.partition(": ") for line in out.splitlines()]
    return {label: path for label, _, path in lines if path and Path(path).is_file()}


@pytest.mark.parametrize("exists", [True, False], ids=["a relative path leads there", "no relative path exists"])
def test_every_command_names_the_files_it_wrote_and_keeps_its_exit_status(world, monkeypatch, capsys, exists):
    build(world)
    (world / "breaks").mkdir()
    (world / "breaks" / "points.csv").write_text(POINTS.replace("MP-B,0,2,2", "MP-B,0,2,crash"), "utf-8")
    (world / "breaks" / "params.csv").write_text(PARAMS, "utf-8")
    monkeypatch.chdir(world)
    monkeypatch.setattr(command_line, "engine", lambda *workers: EveryCommand())
    if not exists:
        monkeypatch.setattr(os.path, "relpath", refuse)
    seen, expected = [], []
    for command, status, files in COMMANDS:
        name = command.split()[0]
        if name == "compare":
            compare_request(world, left="older", right="newer")
        try:
            ended = command_line.main(command.split() + ([] if name == "compare" else ["--repositories", str(world)]))
        except ValueError as error:
            ended = repr(error)
        out, err = capsys.readouterr()
        seen.append((command, ended, named_files(out), err))
        expected.append((command, status, {label: str(Path(file) if exists else world / file)
                                           for label, file in files.items()}, ""))
    assert seen == expected


def unshown(source: str) -> set[int]:
    """The lines of a module where a path may reach the output past ``shown_path``: where ``relpath`` stands outside
    of that function, and where ``print`` or ``say`` is given a value named ``path``, ``output``, or ``<name>_path``
    that is not an argument of it."""
    found = set()

    def visit(node, printed: bool) -> None:
        if isinstance(node, ast.FunctionDef) and node.name == "shown_path":
            return
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "shown_path":
                return
            printed = printed or node.func.id in ("print", "say")
        names = [getattr(node, member, None) for member in ("id", "attr", "name")]
        if "relpath" in names or printed and any(re.fullmatch(r"path|output|\w+_path", name or "") for name in names):
            found.add(node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child, printed)

    visit(ast.parse(source), False)
    return found


def test_no_command_prints_a_path_another_way():
    assert unshown(Path(command_line.__file__).read_text("utf-8")) == set()


@pytest.mark.parametrize("place, found", [
    ("print(f'manifest: {os.path.relpath(result.manifest_path)}')", True),
    ("say(f'manifest: {relpath(file)}')", True),
    ("from os.path import relpath", True),
    ("print(f'manifest: {result.manifest_path}')", True),
    ("say('request: ' + str(output))", True),
    ("print('response:', path)", True),
    ("print(f'manifest: {shown_path(result.manifest_path)}')", False),
    ("raise UsageError(f'{output} exists already')", False),
])
def test_the_checker_finds_a_path_that_is_printed_another_way(place, found):
    assert unshown(f"import os\n{place}\n") == ({2} if found else set())


def on_windows(monkeypatch, here: str, folder: str) -> type[PureWindowsPath]:
    """The path rules of Windows for the command line and the quick start, with the working directory ``here``, a drive
    or a junction that stands for ``folder``: the system names it ``here``, ``..`` is taken from that name and ends at
    the root of its drive, and a path below it resolves to one below ``folder``. Returns the class of such a path."""
    name = here.rstrip("\\")

    class Named(PureWindowsPath):
        def resolve(self):
            path = ntpath.normpath(ntpath.join(here, self))
            return type(self)(folder + path[len(name):] if f"{path}\\".startswith(f"{name}\\") else path)

    rules = SimpleNamespace(relpath=lambda path, start=here: ntpath.relpath(path, start))
    for module in (command_line, quickstart):
        monkeypatch.setattr(module, "os", SimpleNamespace(curdir=".", path=rules))
    monkeypatch.setattr(quickstart, "Path", Named)
    return Named


OUTSIDE = ["C:\\work\\runs\\x.json", "C:\\x.json", "E:\\runs\\x.json", "\\\\server\\share\\runs\\x.json"]


@pytest.mark.parametrize("path, shown", [("C:\\work\\checkout\\runs\\x.json", "runs\\x.json"),
                                         ("C:\\work\\checkout\\x.json", "x.json"),
                                         *((path, path) for path in OUTSIDE)])
def test_on_a_drive_that_stands_for_a_folder_a_command_prints_a_path_that_leads_there(monkeypatch, path, shown):
    """``..`` leads from the root of the drive to that root and not to the folder above the one it stands for."""
    named = on_windows(monkeypatch, "X:\\", "C:\\work\\checkout")
    assert command_line.shown_path(named(path)) == shown


@pytest.mark.parametrize("path, given", [("runs\\x.json", "..\\x.json"),
                                         ("C:\\work\\checkout\\runs\\x.json", "..\\x.json"),
                                         ("C:\\work\\checkout\\x.json", "..\\..\\x.json"),
                                         *((path, path) for path in OUTSIDE)])
def test_on_a_drive_that_stands_for_a_folder_the_quick_start_gives_a_path_that_leads_there(monkeypatch, path, given):
    on_windows(monkeypatch, "X:\\", "C:\\work\\checkout")
    assert quickstart.relative_to(path, "runs\\demo") == given


def test_on_one_drive_a_command_prints_the_path_from_the_working_directory_as_it_is_named(monkeypatch):
    """A junction or a short name on the way leaves the path as ``os.path.relpath`` gives it: it leads there."""
    named = on_windows(monkeypatch, "C:\\link", "C:\\store\\a\\b")
    assert command_line.shown_path(named("C:\\store\\a\\b\\x.json")) == "..\\store\\a\\b\\x.json"
    assert named("..\\store\\a\\b\\x.json").resolve() == named("C:\\store\\a\\b\\x.json")


def test_a_folder_name_that_stdout_cannot_encode_does_not_end_a_command(world, monkeypatch):
    """The relative path does not hold the name of the folder; the absolute one does."""
    build(world)
    (world / "Łódź").mkdir()
    monkeypatch.chdir(world / "Łódź")
    monkeypatch.setattr(command_line, "engine", lambda *workers: EveryCommand())
    monkeypatch.setattr(os.path, "relpath", refuse)
    out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", out)
    assert command_line.main(["request", "--revision", "w0", "--label", "N", "--run-id", "x", "--output",
                              "request.json", "--repositories", str(world)]) == 0
    out.flush()
    assert out.buffer.getvalue().decode("cp1252").splitlines() == [f"request: {world / '?ód?' / 'request.json'}"]
