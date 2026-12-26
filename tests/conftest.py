"""Shared fixtures and helpers: the clone of the reference model repository, throw-away
repositories, one full run of the start commit of the reference chain (release N on the fixed
model) through the run contract with its replay, the stub engines, and the helpers the test
modules share. A test module imports a shared helper from
here, never from another test module.

The reference model is read from the local clone ``repositories/delib-history``. A session
without that clone, or with a clone that lacks the pinned commit, fails at its start:
nothing is skipped.
"""
from __future__ import annotations

import csv
import difflib
import enum
import errno
import faulthandler
import hashlib
import io
import json
import math
import multiprocessing
import os
import pickle
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import types
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path, PurePath, PureWindowsPath

import pytest
from dulwich.errors import NotGitRepository
from dulwich.objectspec import parse_commit
from dulwich.repo import Repo

from degelmann.deltarecon import changes as changes_contract
from degelmann.deltarecon.__main__ import main
from degelmann.deltarecon.documents import (CONTRACT_VERSION, RECORD_SCHEMA, RUN_REQUEST, RUN_SCHEMA, Rejection,
                                            document_bytes, parse_document, schema_errors, sha256_bytes, sha256_file)
from degelmann.deltarecon.interruption import noted
from degelmann.deltarecon.protocol import LIABILITY_CASHFLOW, DomainReference, StageDeclaration, UsageError
from degelmann.deltarecon.regression import read_regression_input, regression
from degelmann.deltarecon.run import (History, ModelPointFailure, Revision, from_worker_outcome, run_request,
                                      run_request_document, worker_outcome)

ROOT = Path(__file__).resolve().parent.parent
REPOSITORIES = ROOT / "repositories"
CLONE_NAME = "delib-history"
# The variable of the reference model's repositories folder, named here and not imported, so that
# loading the stub engines loads no reference model (tests/test_engine_selection.py).
REPOSITORIES_VARIABLE = "DELTARECON_REPOSITORIES"
CLONE = REPOSITORIES / CLONE_NAME
REPOSITORY_URL = "https://github.com/Degelmann-Solutions/delib-history"
RELEASE_N = "b64334e09613c45a7a12468dfddc0d9ec47819bb"  # the first commit of delib-history
START = "fa368575a66d97c94e96dffc62b273ec95511b12"  # release N on the fixed model, the older end of the reference walk
NEWER = "887b7181d22550eda2fb52fa1a6bd77376d4eb2e"  # the newer revision of the reference walk
PRODUCT_FOLDER = "risikolebensversicherung"
EXAMPLES = ROOT / "contracts" / "v3" / "examples"

# A folder the user's environment names would move the clone of every test that reads it from the
# working directory, and of every command a test starts; the session runs without the variable.
os.environ.pop(REPOSITORIES_VARIABLE, None)


def folder_hashes(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def git_environment() -> dict[str, str]:
    """The environment of the Git commands of the tests.

    It names no repository, index, or working tree, so a command started under a Git hook
    acts on the folder it is given, and it ignores replace references.
    """
    environment = {name: value for name, value in os.environ.items()
                   if name not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY")}
    environment["GIT_NO_REPLACE_OBJECTS"] = "1"
    return environment


def git(folder: Path, *arguments: str) -> bytes:
    """The output of a Git command in ``folder``. The command must succeed."""
    done = subprocess.run(["git", "--no-optional-locks", "-C", str(folder), *arguments],
                          capture_output=True, env=git_environment())
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    return done.stdout


def clone_state(clone: Path = CLONE) -> tuple[bytes, bytes, bytes]:
    """What a run must leave as it is: the status, ``HEAD``, and the references of a clone."""
    return (git(clone, "status", "--porcelain", "--ignored"), git(clone, "rev-parse", "HEAD"),
            git(clone, "for-each-ref"))


def committed(path: str, revision: str = START, clone: Path = CLONE) -> bytes:
    """The bytes of a file of a commit, read from the object store."""
    return git(clone, "cat-file", "blob", f"{revision}:{path}")


def artifacts(node, found=None) -> list[dict]:
    """Every artifact reference in a document: an object with exactly path and sha256."""
    found = [] if found is None else found
    if isinstance(node, dict):
        if set(node) == {"path", "sha256"}:
            found.append(node)
        for value in node.values():
            artifacts(value, found)
    elif isinstance(node, list):
        for value in node:
            artifacts(value, found)
    return found


def _readable(kind: str, value: str) -> bool:
    """Whether reader rule 22 of ``contracts/v3/run.md`` admits ``value`` in a column of the kind ``kind``."""
    if not value or kind not in ("number", "date"):
        return True
    if kind == "number":
        return bool(re.fullmatch(r"-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?", value)) and math.isfinite(float(value))
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return False
    try:
        date(*map(int, value.split("-")))
    except ValueError:
        return False
    return True


def broken_table_rules(path: Path, ids) -> set[int]:
    """The reader rules 18 to 22 of ``contracts/v3/run.md`` that the stored document of model point tables ``path``
    breaks, read together with ``ids``, the model point ids of the run's response.

    It is a reader of its own and uses nothing of ``degelmann.deltarecon``: the tool's check of the tables an
    engine gives accepts a row outside the run's points that breaks rule 21 or 22, which a document must not hold.
    """
    document = json.loads(path.read_text("utf-8"))
    tables, broken = document["tables"], set()
    for reference in [table["data"] for table in tables] + ([document["response"]] if "response" in document else []):
        target = path.parent / reference["path"]
        if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != reference["sha256"]:
            broken.add(18)
    kinds = [{column["name"]: column["kind"] for column in table["columns"]} for table in tables]
    if len({table["name"] for table in tables}) != len(tables) \
            or any(len(own) != len(table["columns"]) for own, table in zip(kinds, tables)) \
            or tables[0]["links"] or tables[0]["columns"][0]["kind"] != "key" \
            or any(not table["links"] or any(own.get(link) != "key" or kinds[0].get(link) != "key"
                                             for link in table["links"])
                   for own, table in zip(kinds[1:], tables[1:])):
        broken.add(19)
    for number, table in enumerate(tables):
        content = (path.parent / table["data"]["path"]).read_bytes().decode("utf-8")
        header, *rows = csv.reader(io.StringIO(content, newline=""), strict=True)
        if header != [column["name"] for column in table["columns"]] or not content.endswith("\n") \
                or any(len(row) != len(header) for row in rows):
            broken.add(20)
            continue
        if number == 0:
            held = [row[0] for row in rows]
            if "" in held or len(set(held)) != len(held) or not set(ids) <= set(held):
                broken.add(21)
        if any(not _readable(column["kind"], value) for row in rows for column, value in zip(table["columns"], row)):
            broken.add(22)
    return broken


def require_clone(clone: Path = CLONE, revision: str = START) -> None:
    """End the test session unless ``clone`` is a clone that holds the pinned commit."""
    found = False
    if clone.is_dir():  # read as the package reads it: no Git, no repository above the folder
        try:
            repository = Repo(str(clone))
        except NotGitRepository:
            pass
        else:
            try:
                found = parse_commit(repository, revision.encode("ascii")) is not None
            except (KeyError, ValueError):
                pass
            finally:
                repository.close()
    if not found:
        pytest.exit(f"The tests read the reference model from a clone at {clone} that holds the commit "
                    f"{revision}. Create it with: git clone {REPOSITORY_URL} {clone}", returncode=1)


# The modules that stamp the contract version on the documents they write.
WRITER_MODULES = ("run", "compare", "signature", "derive", "walk", "search", "attributes")


@contextmanager
def written_under(version: str):
    """The tool writes ``version`` instead of its own contract version while the block runs.

    It gives genuine documents of an earlier version, with consistent hashes, without editing JSON by
    hand. Reading is not changed: every document is still read against the schemas of its version.
    """
    with pytest.MonkeyPatch.context() as patch:
        for name in WRITER_MODULES:
            patch.setattr(f"degelmann.deltarecon.{name}.CONTRACT_VERSION", version)
        yield


def set_back_deep(path: Path, version: str) -> bytes:
    """The bytes of the file ``path`` with its contract version set back to ``version`` and every SHA-256
    it references recomputed from the file it names, set back the same way; the member order is kept. A
    file that is no JSON document, an export or a deviation file, keeps its bytes."""
    if path.suffix != ".json":
        return path.read_bytes()
    document = parse_document(path.read_bytes())
    assert document["contract_version"] == CONTRACT_VERSION, path
    for reference in artifacts(document):  # a path relative to the folder of its document
        reference["sha256"] = sha256_bytes(set_back_deep(path.parent / reference["path"], version))
    return document_bytes({**document, "contract_version": version})


def pytest_sessionstart(session):
    for revision in (RELEASE_N, START, NEWER):
        require_clone(revision=revision)


def export_coordinates(path: Path) -> dict[tuple[str, int, str], float]:
    """The values of an export by coordinate, read without ``degelmann.deltarecon``."""
    rows = list(csv.reader(io.StringIO(path.read_text("utf-8"), newline="")))
    return {(row[0], int(row[1]), quantity): float(value)
            for row in rows[1:] for quantity, value in zip(rows[0][2:], row[2:])}


def projection_periods(values: dict[tuple, object]) -> dict[tuple, object]:
    """``values`` on projection periods: each key starts with a model point and a period, and the period
    becomes the period less the first period of its model point in ``values``, as on ``policy_month``,
    whose origin is the issue date. Further members of a key, such as a quantity, are kept."""
    first: dict[str, int] = {}
    for point, period, *_ in values:
        first[point] = min(period, first.get(point, period))
    return {(point, period - first[point], *rest): value for (point, period, *rest), value in values.items()}


def without_volatile(record: dict, *extra: str) -> dict:
    """A run record without the members that name its execution, ``record_id`` and ``recorded_at``,
    and without the members ``extra``."""
    return {key: value for key, value in record.items() if key not in ("record_id", "recorded_at", *extra)}


def expected_deviations(left: Path, right: Path, per_quantity: dict, issue_origin: bool = True) -> list[dict]:
    """The deviation list of two exports, recomputed without ``degelmann/deltarecon/compare.py``.

    The tolerance rule is that of :func:`deviates`. With ``issue_origin``, the time basis of the stub
    and of the model, both exports are aligned on projection periods first.
    """
    old, new = export_coordinates(left), export_coordinates(right)
    if issue_origin:
        old, new = projection_periods(old), projection_periods(new)
    order = next(csv.reader(io.StringIO(left.read_text("utf-8"), newline="")))[2:]
    keys = sorted(set(old) & set(new), key=lambda key: (key[0], key[1], order.index(key[2])))
    exact = {"upper": {"abs_tol": 0, "rel_tol": 0}, "lower": {"abs_tol": 0, "rel_tol": 0}}
    return [{"model_point_id": key[0], "period": key[1], "quantity": key[2], "left": old[key], "right": new[key]}
            for key in keys if deviates(old[key], new[key], per_quantity.get(key[2], exact))]


DEVIATION_HEADER = ["model_point_id", "period", "quantity", "left", "right"]


def deviation_rows(result_path: Path) -> list[dict]:
    """The rows of the deviation file a stored compare result references, read without ``degelmann.deltarecon``.

    The file must have the stated hash and the header of a deviation file.
    """
    result = json.loads(result_path.read_text("utf-8"))
    reference = result["deviations"]
    path = result_path.parent / reference["path"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == reference["sha256"], path
    rows = list(csv.reader(io.StringIO(path.read_text("utf-8"), newline="")))
    assert rows[0] == DEVIATION_HEADER, rows[0]
    return [{"model_point_id": row[0], "period": int(row[1]), "quantity": row[2], "left": float(row[3]),
             "right": float(row[4])} for row in rows[1:]]


def throwaway(tmp_path: Path) -> tuple[Path, Path]:
    """A repositories folder with a clone of the reference model that a test may commit to.

    Its branch ``work`` starts at the start commit of the reference chain, release N on the fixed model.
    """
    repositories = tmp_path / "repositories"
    repositories.mkdir()
    clone = repositories / CLONE_NAME
    git(ROOT, "clone", "--quiet", "--no-hardlinks", str(CLONE), str(clone))
    git(clone, "checkout", "--quiet", "-B", "work", START)
    return repositories, clone


def commit(clone: Path, message: str) -> str:
    """Commit every change of the working tree of a throw-away clone. Return the full hash."""
    git(clone, "add", "--all")
    git(clone, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
        "commit", "--quiet", "--no-verify", "-m", message)
    return git(clone, "rev-parse", "HEAD").decode("ascii").strip()


IDENTITY = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false")


def empty_repository(tmp_path: Path) -> tuple[Path, Path]:
    """A repositories folder with a new, empty repository in the place of the clone.

    Its branch is ``work``. It holds no model: it serves tests that read a history only.
    """
    repositories = tmp_path / "repositories"
    clone = repositories / CLONE_NAME
    clone.mkdir(parents=True)
    git(clone, "init", "--quiet", "--initial-branch", "work")
    return repositories, clone


def write_files(clone: Path, files: dict[str, str | None]) -> None:
    """Write files into the working tree of a throw-away clone; ``None`` removes a file."""
    for path, content in files.items():
        target = clone.joinpath(*path.split("/"))
        if content is None:
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content.encode("utf-8"))


def commit_message(clone: Path, message: bytes) -> str:
    """Commit every change of the working tree with exactly these message bytes. Return the full hash.

    The commit may change nothing, and its message may be empty or not UTF-8. The commit
    object is written as such, because ``git commit`` cleans a message up and
    ``git commit-tree`` re-encodes one that is not UTF-8.
    """
    git(clone, "add", "--all")
    tree = git(clone, "write-tree").decode("ascii").strip()
    parents = subprocess.run(["git", "-C", str(clone), "rev-parse", "--verify", "--quiet", "HEAD"],
                             capture_output=True, env=git_environment()).stdout.decode("ascii").split()
    person = b"Test <test@example.invalid> 1760000000 +0000"
    content = (f"tree {tree}\n".encode("ascii") + b"".join(f"parent {p}\n".encode("ascii") for p in parents)
               + b"author " + person + b"\ncommitter " + person + b"\n\n" + message)
    done = subprocess.run(["git", "-C", str(clone), "hash-object", "-t", "commit", "-w", "--stdin"],
                          input=content, capture_output=True, env=git_environment())
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    revision = done.stdout.decode("ascii").strip()
    git(clone, "update-ref", "HEAD", revision)
    return revision


def branch(clone: Path, name: str, start: str = "HEAD") -> None:
    """Create the branch ``name`` at ``start`` in a throw-away clone and check it out."""
    git(clone, "checkout", "--quiet", "-b", name, start)


def merge(clone: Path, into: str, name: str, message: str) -> str:
    """Merge the branch ``name`` into ``into`` with a merge commit. Return its full hash.

    ``into`` is the first parent of the merge, also when it could be fast-forwarded.
    """
    git(clone, "checkout", "--quiet", into)
    git(clone, *IDENTITY, "merge", "--quiet", "--no-ff", "--no-verify", "-m", message, name)
    return git(clone, "rev-parse", "HEAD").decode("ascii").strip()


# --- the tolerance rule of compare.md, recomputed without degelmann.deltarecon ---

def rounded(value: float, decimals: int) -> float:
    """Commercial rounding of the decimal number the writer form denotes."""
    step = Decimal(1).scaleb(-decimals)
    return float(Decimal(repr(value)).quantize(step, rounding=ROUND_HALF_UP))


def deviates(left, right, entry):
    """The tolerance rule of compare.md, for the worked values only."""
    if "decimals" in entry:
        left, right = rounded(left, entry["decimals"]), rounded(right, entry["decimals"])
    d, m = right - left, max(abs(left), abs(right))
    return (d > max(entry["upper"]["abs_tol"], entry["upper"]["rel_tol"] * m)
            or -d > max(entry["lower"]["abs_tol"], entry["lower"]["rel_tol"] * m))


# --- a stub engine behind the protocol and the helpers of a stub run ---

RECORD_ID = re.compile(r"record-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
EXACT = {"abs_tol": 0, "rel_tol": 0}
POINTS = "id,first,last,base\nMP-B,0,2,2\nMP-A,12,13,1.5\nMP-C,0,0,1e-05\nMP-D,3,4,1e16\n"
PARAMS = "name,value\nrate,0.01\nlabel,base\n"
POINTS_B = POINTS.replace("MP-B,0,2,2", "MP-B,0,2,4")
PARAMS_RATE = PARAMS.replace("rate,0.01", "rate,0.02")
NEW_BUSINESS = "RLV-000001"
POINT_TABLE = f"{PRODUCT_FOLDER}/model_point_table.csv"
LAPSE_TABLE = f"{PRODUCT_FOLDER}/lapse_table.csv"
MODEL_CODE = f"{PRODUCT_FOLDER}/RLV_DE_S/Projection/__init__.py"


class TwoArguments(Exception):
    """An error whose class takes more than its text, so pickle cannot rebuild it."""

    def __init__(self, table: str, column: str):
        super().__init__(f"the table {table} has no column {column}")


class Worded(Exception):
    """An error that words its text from its argument: pickle rebuilds it with the text worded twice."""

    def __init__(self, age):
        super().__init__(f"there is no rate for the age {age}")


class MissingTable(FileNotFoundError):
    """An error of the system whose class words its text from its argument: its text does not come from ``args``."""

    def __init__(self, table: str, code: int = errno.ENOENT):
        super().__init__(code, f"the table {table} is missing")


class Caused(Exception):
    """An error whose text names its cause, where it has one. The cause does not travel with it, and the pool gives an
    error that arrives a cause of its own."""

    def __str__(self):
        return self.args[0] + (f": {self.__cause__}" if self.__cause__ else "")


class CausedByAKind(Exception):
    """An error whose text names the kind of its cause."""

    def __str__(self):
        return f"{self.args[0]} ({type(self.__cause__).__name__})"


def _caused(error: Exception, cause: Exception) -> Exception:
    try:
        raise error from cause  # which a class that refuses every change allows
    except type(error):
        return error


class Code(str, enum.Enum):
    """The codes of an engine's rejections, as the members of an enumeration."""
    INVALID_MANIFEST = "invalid_manifest"


class NoChange(Rejection):
    """A rejection that has its code as a class and names its cause; the base class does not see its arguments."""
    code, model_point_ids, change_ids = "invalid_manifest", ("MP-A",), ("r7",)

    def __init__(self, message: str):
        Exception.__init__(self, message)
        self.message = message

    def __str__(self):
        return self.message + (f": {self.__cause__}" if self.__cause__ else "")


class Refused(Rejection):
    """A rejection that words its diagnostic itself and names its cause there, where it has one. Of what the base class
    sets it has a code alone, one of its own."""

    def __init__(self, change: str, **ids):
        Exception.__init__(self, change)
        self.code, self.ids = 37, ids

    def diagnostic(self) -> dict:
        message = f"no change {self.args[0]}" + (f": {self.__cause__}" if self.__cause__ else "")
        return {"code": "invalid_manifest", "message": message, **self.ids}


class SentByItsArguments(Refused):
    """A rejection whose class says itself how it travels, without the cause that its diagnostic names."""

    def __reduce__(self):
        return type(self), self.args


class ReadInTheCommand(Rejection):
    """A rejection whose diagnostic takes what the engine holds in the command alone."""

    def diagnostic(self) -> dict:
        if multiprocessing.parent_process() is not None:
            raise LookupError("a worker does not know the changes")
        return super().diagnostic() | {"change_ids": ["r7"]}


class InSlots(Rejection):
    """A rejection that has its members in slots, which its ``vars`` do not hold."""
    __slots__ = ("code", "message", "model_point_ids", "change_ids")


class Renamed(FileNotFoundError):
    """An error that pickle rebuilds, with its text, as one of another class, as some libraries have it: here as that of
    the system, whose ``args`` do not hold the name of the file."""

    def __reduce__(self):
        return FileNotFoundError, (self.errno, self.strerror, self.filename)


class NoRate(ModelPointFailure):
    """A failure of a model point whose class takes more than its text."""

    def __init__(self, table: str, age: int):
        super().__init__(f"{table} has no rate for the age {age}")
        self.age = age


class SentAsItsBase(ModelPointFailure):
    """A failure whose class lets it travel as one of the protocol, as an engine may do that its workers raise it."""

    def __reduce__(self):
        return ModelPointFailure, self.args


class NoRateIn(ModelPointFailure):
    """A failure whose class words its text from its arguments."""

    def __str__(self):
        return f"{self.args[0]} has no rate for the age {self.args[1]}"


class SentAsAnother(NoRateIn):
    """A failure whose class lets it travel as another one of its engine."""

    def __reduce__(self):
        return NoRateIn, self.args


class NoValue(ModelPointFailure):
    """A failure whose class words its text from the cell of a model it holds, and which takes no subclass."""

    def __init__(self, cell):
        super().__init__()
        self.cell = cell

    def __init_subclass__(cls):
        raise TypeError(f"{cls.__name__} is a subclass of a class that has none")

    def __str__(self):
        return f"the cell {self.cell.__name__} has no value"

    def diagnostic(self) -> dict:
        return {"cell": "lapse_rate"}  # a word of the engine's own: the core reads that of a rejection alone


class Blamed(ModelPointFailure):
    """A failure whose text goes on with that of its cause, where it has one."""

    def __str__(self):
        return self.args[0] + str(self.__cause__ or "")


class Logged(ModelPointFailure):
    """A failure whose text says whether it has a cause."""

    def __str__(self):
        return self.args[0] + (", see the log" if self.__cause__ else "")


class FromAnError(ModelPointFailure):
    """A failure of an engine that holds the error it comes from."""


@dataclass(frozen=True)
class NoRow(ModelPointFailure):
    """A failure that refuses every change, also of its cause."""
    age: int

    def __str__(self):
        return f"no row for the age {self.age}"


class NoRows(ModelPointFailure, ExceptionGroup):
    """A failure that is a group of errors: its class takes them when one is made, before ``__init__``."""


class NoHistory(UsageError):
    """A usage error whose class takes more than its text."""

    def __init__(self, clone: str, revision: str):
        super().__init__(f"the clone {clone} holds no history of {revision}")


class SentAsAnError(UsageError):
    """A usage error whose class lets it travel as an error that is none."""

    def __reduce__(self):
        return ValueError, self.args


def _panic() -> BaseException:
    """What an extension written in Rust raises when it panics: no ``Exception``, of a module no import finds."""
    return type("PanicException", (BaseException,), {"__module__": "pyo3_runtime"})("index out of bounds")


class Wordless(Exception):
    """An error that raises another one when it is asked for its text."""

    def __str__(self):
        raise AttributeError("the table has no name")


def _with_a_function(error: Exception) -> Exception:
    """``error``, which holds a function without a name, as one may hold a cell of a model: pickle refuses it."""
    error.cell = lambda: None
    return error


# A base of ``points.csv`` that names an error: the projection of the point raises it, in this process as in a worker.
ERRORS = {
    "crash": lambda: RuntimeError("the projection breaks off"),
    "two-arguments": lambda: TwoArguments("lapse", "policy_year"),
    "worded": lambda: Worded(37),
    "with-a-function": lambda: _with_a_function(ValueError("the cell lapse_rate is not defined")),
    "renamed": lambda: Renamed(errno.ENOENT, "no such table", "lapse.csv"),
    "exhausted": lambda: StopIteration("no further period"),
    "no-utf-8": lambda: OSError("cannot read caf\udce9.csv"),  # a file name that is not UTF-8, as Python reads it
    "wordless": Wordless,
    "several-lines": lambda: Worded("37\nValueError: invalid sex"),
    "missing-table": lambda: MissingTable("lapse_table.csv"),
    "caused": lambda: _caused(Caused("no rate for age 37"), ValueError("the table is empty")),
    "caused-by-a-bare-assert": lambda: _caused(Caused("no rate for age 37"), AssertionError()),
    "caused-by-a-kind": lambda: _caused(CausedByAKind("no rate for age 37"), RuntimeError()),
    "without-a-cause": lambda: Caused("no rate for age 37"),
    "panic": _panic,
    "exit": lambda: SystemExit("no licence"),  # what ``sys.exit`` raises
    "reject": lambda: _with_a_function(Rejection("invalid_manifest", "The change does not apply.",
                                                 model_point_ids=["MP-C"], change_ids=["chg-a"])),
    "reject-by-enumeration": lambda: Rejection(Code.INVALID_MANIFEST, "The change does not apply."),
    "reject-by-an-error": lambda: Rejection("invalid_manifest", KeyError("chg-a")),
    "usage": lambda: UsageError("the history of the clone is cut off"),
    "usage-two-arguments": lambda: NoHistory("models", "r7"),
    "usage-sent-as-an-error": lambda: SentAsAnError("the clone is no repository"),
    "interrupt": KeyboardInterrupt,
}


class StubSession:
    """A release state of two text files: ``points.csv`` and ``params.csv``.

    A base that ends with ``!`` names a point whose model check is false: a full run fails it, a
    target-only run, which evaluates no check, computes it. The base ``raise`` names a point that cannot be
    calculated, a base of ``ERRORS`` one whose projection raises that error. ``project_target`` restricts the
    periods of ``project`` to the target window: on ``policy_month`` counted from the first period
    of a point, its valuation month, on another time basis the periods as they are.
    """

    time_basis = "policy_month"
    quantities = [("Anzahl Verträge", "policies"), ("Netto-Cashflow", "EUR")]
    checks = True  # whether ``project`` evaluates the model check

    def __init__(self, folder: Path):
        self.folder = folder
        lines = (folder / "points.csv").read_text("utf-8").splitlines()[1:]
        self.points = [line.split(",") for line in lines]
        self.params = [line.split(",") for line in
                       (folder / "params.csv").read_text("utf-8").splitlines()[1:]]

    def model_point_ids(self):
        return [point[0] for point in self.points]

    def project(self, model_point_id):
        _, first, last, base = next(p for p in self.points if p[0] == model_point_id)
        if base == "raise":
            raise ModelPointFailure("The stub cannot calculate this model point.")
        if base in ERRORS:
            raise ERRORS[base]()
        if base.endswith("!") and self.checks:
            raise ModelPointFailure("check_stub is false")
        base = base.rstrip("!")
        return [(period, [float(base), float(base) * (period + 1)])
                for period in range(int(first), int(last) + 1)]

    def project_target(self, model_point_ids, quantities, periods):
        keep = [i for i, (name, _) in enumerate(self.quantities) if name in quantities]
        outcomes = []
        for model_point_id in model_point_ids:
            self.checks = False
            try:
                full = self.project(model_point_id)
            except ModelPointFailure as failure:
                outcomes.append(failure)
                continue
            finally:
                self.checks = True
            start, end = full[0][0], full[-1][0]
            offset = start if self.time_basis == "policy_month" else 0  # the period of projection period 0
            first, last = (start, end) if periods is None else (max(start, offset + periods[0]),
                                                                min(end, offset + periods[1]))
            outcomes.append([(period, [values[i] for i in keep]) for period, values in full
                             if first <= period <= last])
        return outcomes

    def parameters(self):
        def value(text):
            try:
                return float(text)
            except ValueError:
                return text
        return [{"name": name, "type": "scalar", "value": value(text)} for name, text in self.params]


class StubEngine:
    """A release is the folder ``rel`` below the repositories folder, named by a file hash.

    The release folder is the revision of the stub: ``line`` is its main line. A change of
    the type ``revision`` names another folder; the state after it is that folder, with
    ``points.csv`` of the release folder of the request when ``input_data`` is held. The input
    revision a recorded identity holds is its ``input_data`` value, the hash of ``points.csv``.
    """

    # The names of StubSession, under the domain reference of the pack.
    stages = {"liability_cashflow": StageDeclaration(LIABILITY_CASHFLOW, ("Anzahl Verträge", "Netto-Cashflow"))}
    realisations = frozenset({"text_patch", "revision"})
    determines = frozenset({"release_folder", "input_data"})
    holdable = {"input_data": frozenset({"data"})}
    line: tuple = ()  # the main line, oldest first: (release folder, log message, classes)

    def __init__(self):
        self.opened = 0
        self.received = []  # the enabled changes of the last call of ``open``
        self.stages_received = []  # ("resolve" or "open", stage) of every call, in order

    def repositories_folder(self, given):
        """The given folder, else ``repositories/`` relative to the working directory."""
        return Path(given) if given is not None else Path("repositories")

    def history(self, older, newer, repositories):
        """The part of ``line`` after the folder of ``older`` up to the folder of ``newer``."""
        names = [name for name, _, _ in self.line]
        ends = []
        for release in (older, newer):
            folders = [r["value"] for r in release["references"] if r["kind"] == "release_folder"]
            if len(folders) != 1 or folders[0] not in names:
                raise Rejection("unknown_reference", "The release folder is no revision of the stub history.")
            ends.append(names.index(folders[0]))
        if ends[0] > ends[1]:
            raise Rejection("unrelated_revisions", "The older folder does not stand before the newer one.")
        return History("git", names[ends[0]], names[ends[1]],
                       tuple(Revision(name, message, frozenset(classes))
                             for name, message, classes in self.line[ends[0] + 1:ends[1] + 1]))

    @staticmethod
    def references(folder: Path, value: str) -> list[dict]:
        points = folder / "points.csv"
        data = f"points.csv sha256:{sha256_file(points)}" if points.is_file() else "points.csv absent"
        return [{"kind": "release_folder", "value": value}, {"kind": "input_data", "value": data}]

    def state_release(self, base, revision, hold, repositories):
        """The identity of the state after the folder ``revision``; nothing is restored."""
        kept = [r for r in base["references"] if r["kind"] in self.determines]
        if revision is None:
            return {"label": base["label"], "references": kept}
        moved = self.references(Path(repositories) / revision, revision)
        return {"label": base["label"], "references": [moved[0]] + [
            r for r in (kept if "input_data" in hold else moved) if r["kind"] == "input_data"]}

    def _folder(self, release, repositories) -> Path:
        folders = [r["value"] for r in release["references"] if r["kind"] == "release_folder"]
        if len(folders) != 1 or not (Path(repositories) / folders[0] / "points.csv").is_file():
            raise Rejection("unknown_reference", "The release folder cannot be resolved.")
        folder = Path(repositories) / folders[0]
        if sorted(map(str, release["references"])) != sorted(map(str, self.references(folder, folders[0]))):
            raise Rejection("unknown_reference", "The references do not name the release state.")
        return folder

    def describe(self, stage, label, revision, options, repositories, input_revision=None):
        """The identity of the folder ``revision`` below ``repositories``, with the ``input_data``
        value ``input_revision`` when it is given, taken as given. The stub takes no option."""
        self.stages_received.append(("describe", stage))
        if options:
            raise UsageError(f"the stub engine takes no engine option {sorted(options)[0]!r}")
        folder = Path(repositories) / revision if revision else None
        if folder is None or not folder.is_dir():
            raise Rejection("unknown_reference", f"There is no release folder {revision!r}.")
        moved = self.references(folder, revision)
        if input_revision is not None:
            moved[1:] = [{"kind": "input_data", "value": input_revision}]
        return {"label": label, "references": moved}

    def input_revision(self, release):
        """The ``input_data`` value of a recorded identity; nothing is restored."""
        values = [r["value"] for r in release["references"] if r["kind"] == "input_data"]
        if len(values) != 1:
            raise Rejection("unknown_reference", "The release identity holds no single input_data reference.")
        return values[0]

    def resolve(self, stage, release, repositories):
        self.stages_received.append(("resolve", stage))
        self._folder(release, repositories)

    @contextmanager
    def open(self, stage, release, enabled, manifest_dir, repositories, hold=frozenset()):
        """Restore the state to a scratch folder and apply the text patches there."""
        self.stages_received.append(("open", stage))
        folder = self._folder(release, repositories)
        revisions = [c["realisation"]["revision"] for c in enabled if c["realisation"]["type"] == "revision"]
        with tempfile.TemporaryDirectory() as scratch:
            state = Path(scratch) / folder.name
            if revisions:  # the state after the last enabled revision
                source = Path(repositories) / revisions[-1]
                if not (source / "points.csv").is_file():
                    raise RuntimeError(f"the revision {revisions[-1]} holds no points.csv")
                shutil.copytree(source, state)
                if "input_data" in hold:
                    shutil.copyfile(folder / "points.csv", state / "points.csv")
            else:
                shutil.copytree(folder, state)
            patches = [c for c in enabled if c["realisation"]["type"] == "text_patch"]
            changes_contract.apply_changes(state, patches, manifest_dir)
            for realisation in (c["realisation"] for c in enabled):
                if realisation["type"] == "file_replace":
                    shutil.copyfile(manifest_dir / realisation["file"]["path"], state / realisation["target"])
            self.received, self.held = list(enabled), hold
            self.opened += 1
            yield StubSession(state)


def as_bits(periods) -> list[tuple[int, list[str]]]:
    """The periods of a projection with every value as ``float.hex``, so that equal means bit for bit."""
    return [(period, [value.hex() for value in values]) for period, values in periods]


# --- a stub engine whose sessions project in worker processes ---

_stub_session = None  # the session of a stub worker process


def _stub_start(folder: str) -> None:
    global _stub_session
    _stub_session = StubSession(Path(folder))


def _no_start() -> None:
    """A worker start that opens nothing."""


def _interrupt_the_sending(signalled=lambda: os.killpg(0, signal.SIGINT)) -> None:
    """The start of a worker: the user presses Ctrl+C when the worker has sent a part of a large result. The signal
    reaches the whole process group, as from a terminal."""
    from multiprocessing.connection import Connection
    plain = Connection._send

    def send(self, buffer, *arguments):
        if len(buffer) < 100_000:
            return plain(self, buffer, *arguments)
        plain(self, buffer[:50_000], *arguments)
        signalled()
        plain(self, buffer[50_000:], *arguments)
    Connection._send = send


_set_up = signal.signal  # as in an engine that writes ``from signal import signal``


def _interrupt_the_sending_despite_a_handler() -> None:
    """The same in a worker whose engine has set up a handler of its own for Ctrl+C."""
    _set_up(signal.SIGINT, stops)
    _interrupt_the_sending()


def _interrupt_the_start() -> None:
    """The user presses Ctrl+C while this start of a worker runs, which takes a minute."""
    os.killpg(0, signal.SIGINT)
    time.sleep(60)


def _lose_an_interruption() -> None:
    """The user presses Ctrl+C while this start of a worker runs, which catches every exception."""
    with suppress(BaseException):
        os.killpg(0, signal.SIGINT)
        time.sleep(60)


def _first_large(item: int) -> bytes:
    """A large result for the first item, a small one for the others."""
    print("item", item, flush=True)
    return bytes(10 if item else 1_000_000)


def _interrupt_and_wait(item: int) -> None:
    """The user presses Ctrl+C while this call runs, which takes a minute."""
    print("item", item, flush=True)
    os.killpg(0, signal.SIGINT)
    time.sleep(60)


def _stops_by_a_flag(item: int) -> None:
    """The user presses Ctrl+C while this call runs, in which the engine has a handler for it that sets a flag."""
    print("item", item, flush=True)
    former = signal.signal(signal.SIGINT, goes_on)
    os.killpg(0, signal.SIGINT)
    signal.signal(signal.SIGINT, former)


def _with_a_handler_for_kill() -> None:
    """The start of a worker whose engine has set up a handler of its own for what ``kill`` sends."""
    _set_up(signal.SIGTERM, stops)


def _asked_to_end(started: str) -> None:
    """``kill`` asks the worker of this call alone to end. The call leaves the file ``started``."""
    Path(started).touch()
    signal.raise_signal(signal.SIGTERM)


def _breaks_off(started: str) -> None:
    """The same with an error of the call."""
    Path(started).touch()
    raise ValueError("no rate for the age 37")


def _breaks_off_with_an_open_log(held: tuple[str, str]) -> None:
    """A start or a call that breaks off. Its log is written out when nobody holds it any more. The frame holds an error
    as well, as that of an engine that tries again does, and when it gives up its two errors name each other."""
    log, how = held
    if how == "it gives up":
        try:
            _breaks_off_with_an_open_log((log, "by an error"))
        except ValueError as error:
            last = error
        last.__cause__ = ArithmeticError("no convergence")
        raise last.__cause__ from last
    opened = open(log, "w")
    opened.write("no rate for the age 37")
    try:
        if how == "by Ctrl+C":
            pressed(signal.default_int_handler)
        raise ValueError("no rate for the age 37")
    except BaseException as error:
        last = error
    if how == "by another error":  # which does not name the one that the frame holds
        raise ArithmeticError("no convergence")
    raise last


def _has_a_limit(item: int) -> str:
    """A call that such a signal ends early when it takes too long, as the second one does."""
    try:
        if item == 1:
            signal.raise_signal(signal.SIGTERM)
        return "whole"
    except SystemExit:
        return "in part"


def _asks_the_command_to_end(command: int) -> None:
    """``kill`` asks the ``command`` alone to end, while this call runs and others wait."""
    if command:
        os.kill(command, signal.SIGTERM)
    time.sleep(0.2)


def ends_at_once(number, frame) -> None:
    """A handler that ends the process itself."""
    os._exit(3)


def _asked_to_end_while_sending() -> None:
    """The same when the worker has sent a part of a large result."""
    _with_a_handler_for_kill()
    _interrupt_the_sending(lambda: signal.raise_signal(signal.SIGTERM))


def _all_asked_to_end_while_sending() -> None:
    """The start of a worker that has sent a part of a large result when the whole process group is asked to end, as by
    ``timeout``. The worker and the fork server have no handler for it and die."""
    _interrupt_the_sending(lambda: os.killpg(0, signal.SIGTERM))


def _deaf(item: int) -> None:
    """A call that does not see Ctrl+C, as a long one of a native library; it takes a minute."""
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT})
    print("item", item, flush=True)
    time.sleep(60)


def _leaves_a_thread(item: int) -> None:
    """The first call leaves a thread behind for which its worker waits before it ends, a minute."""
    if item == 0:
        threading.Thread(target=time.sleep, args=(60,)).start()
        print("item", item, flush=True)


def _killed_while_sending(status: int | None = None) -> None:
    """The start of a worker that the system kills, or that ends itself with ``status``, when it has sent a part of a
    large result."""
    from multiprocessing.connection import Connection
    plain = Connection._send

    def send(self, buffer, *arguments):
        if len(buffer) < 100_000:
            return plain(self, buffer, *arguments)
        plain(self, buffer[:50_000], *arguments)
        print("killed", flush=True)
        os.kill(os.getpid(), signal.SIGKILL) if status is None else os._exit(status)
    Connection._send = send


def _ends_itself_while_sending() -> None:
    """The start of a worker in which a thread or a handler of the engine ends the process, as if all were done."""
    _killed_while_sending(0)


def _killed_while_it_ends() -> None:
    """The start of a worker that the system kills when it takes the word to end, after every result has arrived. The
    workers take their messages in turn, and the next one waits for its turn for ever."""
    from multiprocessing.connection import Connection
    plain = Connection._recv

    def receive(self, *arguments):
        message = plain(self, *arguments)
        if message.getvalue() == pickle.dumps(None):
            print("killed", flush=True)
            os.kill(os.getpid(), signal.SIGKILL)
        return message
    Connection._recv = receive


def _own_group() -> None:
    """The start of a worker that Ctrl+C at the terminal shall not reach."""
    os.setpgid(0, 0)


def _does_not_end() -> None:
    """The start of a worker that does not end when it is asked to, as the pool asks the others when one has died."""
    signal.signal(signal.SIGTERM, signal.SIG_IGN)


def _takes_a_minute(item: int) -> None:
    print(os.getpid(), flush=True)
    time.sleep(60)


def _first_dies(item: int) -> None:
    """The worker of the first call dies when the others have started; the other calls take a minute."""
    time.sleep(60 if item else 0.5)
    os.kill(os.getpid(), signal.SIGKILL)


def _has_a_helper() -> None:
    """The start of a worker that has a process of its own, as a pool of the engine. It holds the files of the worker
    open, so that the system takes what is sent to the worker for something that may still be read."""
    if os.fork() == 0:
        time.sleep(60)
        os._exit(0)


def _fork_server_dies(item: int) -> None:
    """The first call ends the process that started the workers, which alone tells whether one has ended; it may do so
    where the system lets it start no further one. Each call takes a minute."""
    if item == 0:
        time.sleep(0.5)
        os.kill(os.getppid(), signal.SIGKILL)
    time.sleep(60)


def _first_fails_second_dies(item: int) -> None:
    """The first call raises an error, and shortly after it the worker of the second one dies."""
    if item == 0:
        time.sleep(0.5)
        raise ValueError("no rate for the age 37")
    time.sleep(0.7 if item == 1 else 60)
    os.kill(os.getpid(), signal.SIGKILL)


def wait_in_the_pool(name: str) -> None:
    """In a command: once its workers have been started, it goes into the code of the pool for the call ``name`` only
    when the pool has noticed that one of them has died, and holds its lock."""
    from concurrent import futures

    def called(self, *arguments, **options):
        until = time.monotonic() + 10
        while len(self._processes) == self._max_workers and not self._broken and time.monotonic() < until:
            self._executor_manager_thread_wakeup.wakeup()  # it may not look at the last worker yet
            time.sleep(0.01)
        return getattr(super(Late, self), name)(*arguments, **options)

    Late = type("Late", (futures.ProcessPoolExecutor,), {name: called})
    futures.ProcessPoolExecutor = Late


def _interrupt_the_command(item: tuple[int, str]) -> None:
    """The first call sends Ctrl+C to the command alone, as ``kill`` does; each leaves a file at its end."""
    command, file = item
    if file.endswith("0"):
        os.kill(command, signal.SIGINT)
    time.sleep(0.3)
    Path(file).touch()


def _of_a_session(**members) -> ModelPointFailure:
    """The last failure of a session that keeps all of them, as each of them keeps the session."""
    session = types.SimpleNamespace(failures=[], **members)
    for age in range(18, 38):
        failure = NoRate("lapse.csv", age)
        failure.session, failure.table = session, "lapse.csv"  # in this order: one that is lost loses no other
        session.failures.append(failure)
    return failure


# What an engine reports and pickle alone does not bring to the parent as it is: failures that hold what pickle refuses,
# as a cell of a model; those whose class words them by their cause, which a pool sets, or refuses it; those an engine
# raises from an error or a group of them, which pickle cannot rebuild, rebuilds with another text, or knows in the
# worker alone; those that lead back to themselves; and reports of a class that travels as another one, is made in the
# call, is known in the worker alone or is another one in the command, or that has what the core reads in its class, in
# slots or in words of its own.
REPORTS = {"with a cell": lambda: _with_a_function(NoRate("lapse.csv", 37)),
           "that names its cell": lambda: NoValue(lambda: None),
           "that may name a cause": lambda: Blamed("no rate for the age 37"),
           "that names its cause": lambda: _caused(Blamed("no rate for the age 37"), KeyError("lapse")),
           "that says that it has a cause": lambda: _caused(Logged("no rate for the age 37"), AssertionError()),
           "that is frozen": lambda: NoRow(37),
           "that is frozen and has a cause": lambda: _caused(NoRow(37), KeyError("lapse")),
           "of two arguments": lambda: ModelPointFailure("no rate", 37),
           "from an error of two arguments": lambda: FromAnError(TwoArguments("lapse", "policy_year")),
           "from an error that words its text": lambda: FromAnError(Worded(37)),
           "from an error of the worker": lambda: FromAnError(_foreign("Foreign", Exception)("no row 37")),
           "from errors of the worker": lambda: NoRows("no rows", [_foreign("Foreign", Exception)("no row 37")]),
           "of a session": _of_a_session, "of a session with a cell": lambda: _of_a_session(cell=lambda: None),
           "sent as its base": lambda: SentAsItsBase("no rate for the age 37"),
           "sent as another one of its engine": lambda: SentAsAnother("lapse.csv", 37),
           "of a class made in the call": lambda: type("Made", (ModelPointFailure,), {})("no row 37"),
           "of the worker": lambda: _foreign("Foreign", NoRate)("lapse.csv", 37),
           "of a class that is another one in the command": lambda: _foreign("Worded", ModelPointFailure, __name__)(
               "no row 37"),
           "a rejection of the worker": lambda: _foreign("Foreign", Rejection)(
               *map(_foreign("Text", str), ("invalid_manifest", "no change r7")),
               model_point_ids=[_foreign("Text", str)("MP-A")], change_ids=[_foreign("Text", str)("r7")]),
           "a rejection of the worker with the code of its class": lambda: _foreign("Foreign", NoChange)("no change r7"),
           "a rejection that names a cause": lambda: _caused(NoChange("no change r7"), KeyError("r7")),
           "a rejection with a diagnostic of its own": lambda: Refused("r7", model_point_ids=["MP-A"],
                                                                       change_ids=["r7"]),
           "a rejection of the worker with a diagnostic of its own": lambda: _foreign("Foreign", Refused)("r7"),
           "a rejection that travels as its class says": lambda: _caused(SentByItsArguments("r7"), KeyError("r6")),
           "a rejection with a diagnostic of the command": lambda: ReadInTheCommand(
               "invalid_manifest", "no change r7", model_point_ids=["MP-A"]),
           "a rejection with members in slots": lambda: InSlots("invalid_manifest", "no change r7",
                                                                model_point_ids=["MP-A"], change_ids=["r7"]),
           "a usage error of the worker": lambda: _foreign("NoClone", UsageError)("the history is cut off")}


def _reports(item: tuple[str, str]) -> Exception:
    """Raises a report of ``REPORTS``, or returns it, as an engine may do with the failure of a model point."""
    kind, how = item
    faulthandler.dump_traceback_later(20, exit=True)  # should it never be sent: a worker that ends breaks the pool
    report = REPORTS[kind]()
    if how == "raised":
        raise report
    return report


def _broken_solver(item: int) -> int:
    """The first call ends with the error of a pool the engine has for itself; the worker stays as it is."""
    from concurrent.futures.process import BrokenProcessPool
    if item == 0:
        raise BrokenProcessPool("the solver broke off")
    return item


def _environment_of(name: str) -> str | None:
    """The value of the variable ``name`` in a worker process."""
    return os.environ.get(name)


def _foreign(name: str, base: type, module: str = "held_by_the_worker_alone") -> type:
    """A class of a module that only this process holds, as a worker holds the package of an exported model; of another
    ``module``, a class that only this process has there, as when a worker holds this package of another state."""
    module = sys.modules.setdefault(module, types.ModuleType(module))
    setattr(module, name, type(name, (base,), {"__module__": module.__name__}))
    return getattr(module, name)


def _foreign_error():
    raise _foreign("Foreign", Exception)("the parent cannot import this class")


# A base of ``points.csv`` for a worker alone: one that ends its process, and an error and a result whose class the
# parent cannot import.
IN_A_WORKER = {"die": lambda: os._exit(3), "foreign": _foreign_error,
               "foreign-result": lambda: ("ok", [_foreign("Row", tuple)((0, [1.0, 1.0]))])}


def _stub_project(model_point_id: str):
    """One point in a stub worker. An earlier point in writer order sleeps longer, so that the
    points finish in reverse; a base of ``IN_A_WORKER`` acts here alone."""
    ids = sorted(_stub_session.model_point_ids())
    time.sleep(0.05 * (len(ids) - ids.index(model_point_id)))
    base = next(p for p in _stub_session.points if p[0] == model_point_id)[3]
    if base in IN_A_WORKER:
        return IN_A_WORKER[base]()
    return worker_outcome(_stub_session.project, model_point_id)


class WorkerSession(StubSession):
    """The stub session whose ``project_many`` projects the points in worker processes."""

    def __init__(self, folder: Path, engine: "WorkerStub"):
        super().__init__(folder)
        self.engine = engine

    def project_many(self, model_point_ids):
        from degelmann.deltarecon.workers import ordered_map
        self.engine.asked.append(list(model_point_ids))
        results = ordered_map(_stub_start, (str(self.folder),), _stub_project, model_point_ids,
                              self.engine.workers)
        return [from_worker_outcome(result) for result in results]


class WorkerStub(StubEngine):
    """The stub engine with ``workers`` worker processes per session. ``asked`` holds the ids of
    every call of ``project_many``."""

    def __init__(self, workers: int):
        super().__init__()
        self.workers, self.asked = workers, []

    @contextmanager
    def open(self, stage, release, enabled, manifest_dir, repositories, hold=frozenset()):
        with super().open(stage, release, enabled, manifest_dir, repositories, hold) as session:
            yield WorkerSession(session.folder, self)


@pytest.fixture
def world(tmp_path):
    """A folder with a stub release ``rel`` and an empty run folder ``run``.

    It is the repositories folder of the stub engine.
    """
    release = tmp_path / "rel"
    release.mkdir()
    (release / "points.csv").write_text(POINTS, "utf-8")
    (release / "params.csv").write_text(PARAMS, "utf-8")
    (tmp_path / "run").mkdir()
    return tmp_path


def stub_request(world: Path, **members) -> dict:
    request = {
        "document": "run_request", "contract_version": CONTRACT_VERSION, "stage": "liability_cashflow",
        "run_id": "run-stub",
        "release": {"label": "N", "references": StubEngine.references(world / "rel", "rel")},
        "changes": {"enabled": []}, "selection": {"mode": "full"},
    }
    request.update(members)
    return request


def store(world: Path, request, folder: str = "run") -> Path:
    path = world / folder / "request.json"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(request if isinstance(request, bytes) else document_bytes(request))
    return path


def run_stub(world: Path, request=None, engine=None, folder: str = "run"):
    engine = engine or StubEngine()
    path = store(world, stub_request(world) if request is None else request, folder)
    return run_request(path, engine, repositories=world), engine


def stored(path: Path) -> dict:
    return json.loads(path.read_text("utf-8"))


def roles(entries: list[dict]) -> dict[str, str]:
    return {entry["role"]: entry["artifact"]["path"] for entry in entries}


def assert_documents_valid(folder: Path) -> None:
    """Every document a run wrote passes its schema, and every listed artifact hashes."""
    assert not schema_errors(stored(folder / "response.json"), RUN_SCHEMA)
    record_path = folder / "run-record.json"
    if record_path.exists():
        record = stored(record_path)
        assert not schema_errors(record, RECORD_SCHEMA)
        for entry in record["inputs"] + record["outputs"]:
            assert sha256_file(folder / entry["artifact"]["path"]) == entry["artifact"]["sha256"]


def patch_text(name: str, old: str, new: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                        fromfile=name, tofile=name))


def change(change_id: str, patch: str | None, folder: Path, **members) -> dict:
    """A change entry; its patch file is written into ``folder/patches``."""
    entry = {"id": change_id, "class": "data", "description": f"Synthetic change {change_id}.",
             "prerequisites": [], "conflicts": []}
    entry.update(members)
    if "realisation" not in entry:
        path = folder / "patches" / f"{change_id}.patch"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(patch.encode("utf-8"))
        entry["realisation"] = {"type": "text_patch", "format": "unified_diff",
                                "artifact": {"path": f"patches/{change_id}.patch",
                                             "sha256": sha256_file(path)}}
    return entry


def with_manifest(world: Path, entries: list[dict], enabled: list[str], folder: str = "run",
                  **manifest_members) -> dict:
    """Store a manifest beside the request and return the ``changes`` member that enables it."""
    manifest = {"document": "change_manifest", "contract_version": CONTRACT_VERSION,
                "stage": "liability_cashflow", "manifest_id": "changes-stub", "base_release": "N",
                "changes": entries}
    manifest.update(manifest_members)
    path = world / folder / "changes.json"
    path.write_bytes(document_bytes(manifest))
    return {"enabled": enabled, "manifest": {"path": "changes.json", "sha256": sha256_file(path)}}


def revision_manifest(world: Path, ids, folder: str = "run") -> dict:
    """Store a manifest of revisions beside the request, as ``derive`` writes it."""
    entries = [{"id": i, "class": [], "description": i, "prerequisites": ids[k - 1:k] if k else [],
                "conflicts": [], "realisation": {"type": "revision", "source": "git", "revision": i}}
               for k, i in enumerate(ids)]
    history = {"source": "git", "from": "rel", "to": ids[-1], "determines": ["input_data", "release_folder"],
               "remainder": []}
    return with_manifest(world, entries, [], folder, history=history)


def rehash(folder: Path) -> None:
    """Make the stored response and record name the current bytes of the export."""
    digest = sha256_file(folder / "results.csv")
    response = stored(folder / "response.json")
    response["export"]["artifact"]["sha256"] = digest
    (folder / "response.json").write_bytes(document_bytes(response))
    record = stored(folder / "run-record.json")
    for entry in record["outputs"]:
        entry["artifact"]["sha256"] = sha256_file(folder / entry["artifact"]["path"])
    (folder / "run-record.json").write_bytes(document_bytes(record))


def stub_release(world: Path, name: str, points: str = POINTS, params: str = PARAMS, label: str = "regression"):
    """Another stub release below ``world``. Return its release identity."""
    folder = world / name
    folder.mkdir()
    (folder / "points.csv").write_text(points, "utf-8")
    (folder / "params.csv").write_text(params, "utf-8")
    return {"label": label, "references": StubEngine.references(folder, name)}


def stub_regression(world: Path, release: dict, engine=None, tolerance=None):
    engine = engine or StubEngine()
    recorded = read_regression_input(world / "run" / "run-record.json", engine.stages)
    return regression(recorded, release, world / "out", engine, repositories=world, tolerance=tolerance)


def cli(monkeypatch, *arguments) -> int:
    monkeypatch.chdir(ROOT)
    return main([str(argument) for argument in arguments])


@contextmanager
def unreadable(file: Path, folder: bool = False):
    """``file`` exists and has no read permission, here also for an administrator and on Windows. With ``folder``
    its folder has no permission either: then nobody can tell whether the file is there, and ``Path.is_file`` says
    no."""
    def refusing(real):
        def call(path, *arguments, **options):
            if path == file:
                raise PermissionError(errno.EACCES, "Permission denied", str(path))
            return real(path, *arguments, **options)
        return call

    is_file = Path.is_file
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Path, "open", refusing(Path.open))
        if folder:
            patch.setattr(Path, "stat", refusing(Path.stat))
            patch.setattr(Path, "is_file", lambda path, **options: path != file and is_file(path, **options))
        yield


def assert_each_unreadable_file_is_named(world: Path, capsys, files, *arguments) -> None:
    """Whichever of ``files`` has no read permission, itself or its folder: the command ``arguments`` ends with exit
    status 2 and a message that names the file and the reason, and writes nothing into ``world``."""
    before = sorted(world.rglob("*")), folder_hashes(world)
    capsys.readouterr()
    for file in files:
        for folder in (False, True):
            with unreadable(file, folder):
                status = main([str(argument) for argument in arguments])
            assert (status, *capsys.readouterr()) == (
                2, "", f"error: the file {file} cannot be read: Permission denied\n"), (file, folder)
            assert (sorted(world.rglob("*")), folder_hashes(world)) == before, (file, folder)


def assert_a_path_with_a_drive_counts_as_missing(world: Path, capsys, code: str, documents, *arguments) -> None:
    """Whichever file one of ``documents`` names by a path with a drive, as ``D:results.csv``: by the path rules of
    Windows the command ``arguments`` refuses it with ``code``, as it refuses the path of a file that does not exist,
    and writes no more than it does then. It asks for no file of that name, although the folder holds one. Each case
    runs on a copy of ``world``, in which ``documents`` and those they name state the hashes that follow."""
    if PurePath("D:results.csv").drive:
        pytest.skip("the system takes the name for a path with a drive, so no folder holds a file of that name")

    def rename(path: Path, document: Path, name: str) -> None:
        content = stored(path)
        for reference in artifacts(content):
            if path == document and reference["path"] == name:
                reference["path"] = f"D:{name}"
            file = path.parent / reference["path"]
            if file.is_file():  # the files of a release identity do not lie in the folder of the document
                if file.suffix == ".json":
                    rename(file, document, name)
                reference["sha256"] = sha256_file(file)
        if content != stored(path):
            path.write_bytes(document_bytes(content))

    def unasked(real):
        def call(path, *given, **options):
            assert not any(PureWindowsPath(part).drive for part in path.parts), f"the file {path} is asked for"
            return real(path, *given, **options)
        return call

    def end(document: Path, name: str, windows: bool) -> tuple[int, list[str], set[Path]]:
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "world"
            shutil.copytree(world, copy)
            document = copy / document.relative_to(world)
            file = document.parent / f"D:{name}"
            file.parent.mkdir(exist_ok=True)
            shutil.copyfile(document.parent / name, file)
            for start in documents:
                rename(copy / start.relative_to(world), document, name)
            if not windows:
                file.unlink()
            before = set(copy.rglob("*"))
            with pytest.MonkeyPatch.context() as patch:
                if windows:
                    patch.setattr("degelmann.deltarecon.documents.PurePath", PureWindowsPath)
                    for method in ("stat", "open"):
                        patch.setattr(Path, method, unasked(getattr(Path, method)))
                status = main([str(copy / argument.relative_to(world) if isinstance(argument, Path) else argument)
                               for argument in arguments])
            written = {path.relative_to(copy) for path in set(copy.rglob("*")) - before}
        return status, re.findall(r"^diagnostic: (\w+): ", capsys.readouterr().out, re.M), written

    capsys.readouterr()
    for document in documents:
        names = {reference["path"] for reference in artifacts(stored(document))
                 if (document.parent / reference["path"]).is_file()}
        assert names, document
        for name in sorted(names):
            refused = end(document, name, windows=True)
            assert refused[:2] == (1, [code]) and refused == end(document, name, windows=False), (document, name)


def text(path: str) -> str:
    """A file of the start commit of the reference chain, as committed. Its data files are those of release N."""
    return committed(path).decode("utf-8")


def model_request(monkeypatch, folder: Path, *ids: str, revision: str = START,
                  repositories: Path = REPOSITORIES, run_id: str = "run-n-subset", path: str | None = None) -> Path:
    arguments = ["request", "--revision", revision, "--repositories", repositories, "--label", "N",
                 "--run-id", run_id, "--output", folder / "request.json"]
    if path is not None:
        arguments += ["--engine-option", f"path={path}"]
    if ids:
        arguments += ["--subset", *ids]
    assert cli(monkeypatch, *arguments) == 0
    assert not schema_errors(stored(folder / "request.json"), RUN_REQUEST)
    return folder / "request.json"


def with_columns(columns: list[str], line: str, **changes: str) -> str:
    values = line.split(",")
    for column, value in changes.items():
        assert values[columns.index(column)] != value
        values[columns.index(column)] = value
    return ",".join(values)


def edit_file(clone: Path, path: str, old: str, new: str) -> None:
    """Replace one place of a file in the working tree of a throw-away clone, as bytes."""
    file = clone / path
    data = file.read_bytes()
    assert data.count(old.encode("utf-8")) == 1
    file.write_bytes(data.replace(old.encode("utf-8"), new.encode("utf-8")))


# --- a stub engine with a main line, for derive, walk, and search ---

POINTS_E = POINTS_B + "MP-E,0,1,7\n"
# MP-B up by 0.5 and MP-A down by 0.5: the counts of the step partly cancel.
POINTS_CANCEL = POINTS_E.replace("MP-B,0,2,4", "MP-B,0,2,4.5").replace("MP-A,12,13,1.5", "MP-A,12,13,1")
# name, log message, classes, points, parameters
LINE = (
    ("w0", "The base.\n", (), POINTS, PARAMS),
    ("w1", "Raise the rate\n", ("parameter",), POINTS, PARAMS_RATE),
    ("w2", "Touch nothing that has a class\n", (), POINTS, PARAMS_RATE),
    ("w3", "Raise MP-B and add MP-E\n", ("data",), POINTS_E, PARAMS_RATE),
    ("w4", "Move MP-B up and MP-A down\n", ("data", "code"), POINTS_CANCEL, PARAMS_RATE),
)


class WalkSession(StubSession):
    """The stub session whose Netto-Cashflow depends on the parameter ``rate``."""

    def project(self, model_point_id):
        rate = float(dict(self.params)["rate"])
        return [(period, [values[0], values[1] * (1 + rate)])
                for period, values in super().project(model_point_id)]


class WalkStub(StubEngine):
    """The stub engine with a main line of folders. It reads identities that hold further kinds.

    ``drift`` adds a number to every value of the states of the named folders, ``broken``
    names folders whose state cannot be opened, and ``breaking`` folders whose state opens and
    raises when it projects its last point, as a recorded result may differ from a state or a
    state may not run. A state of a folder ``leaving`` names calls ``sys.exit(0)`` there instead.
    """

    def __init__(self, line=LINE, drift: dict | None = None, broken=(), breaking=(), leaving=()):
        super().__init__()
        self.line = tuple((name, message, classes) for name, message, classes, *_ in line)
        self.drift, self.broken = drift or {}, set(broken)
        self.breaking = {name: RuntimeError(f"the projection of {name} breaks off") for name in breaking}
        self.breaking |= {name: SystemExit(0) for name in leaving}

    def _folder(self, release, repositories):
        kept = [r for r in release["references"] if r["kind"] in self.determines]
        return super()._folder({**release, "references": kept}, repositories)

    @contextmanager
    def open(self, stage, release, enabled, manifest_dir, repositories, hold=frozenset()):
        revisions = [c["realisation"]["revision"] for c in enabled if c["realisation"]["type"] == "revision"]
        name = revisions[-1] if revisions else self._folder(release, repositories).name
        if name in self.broken:
            raise RuntimeError(f"the state {name} cannot be read")
        with super().open(stage, release, enabled, manifest_dir, repositories, hold) as session:
            session.__class__ = WalkSession
            delta = self.drift.get(name)
            if delta is not None:
                plain = session.project
                session.project = lambda point: [(p, [v + delta for v in values]) for p, values in plain(point)]
            if name in self.breaking:
                session.project = breaking_off(session, self.breaking[name])
            yield session


def breaking_off(session, error: BaseException):
    """``session.project``, raising ``error`` in the place of the outcome of the last model point."""
    plain, last = session.project, max(session.model_point_ids())

    def project(model_point_id):
        if model_point_id == last:
            raise error
        return plain(model_point_id)
    return project


# What an engine does with a state when the user presses Ctrl+C. In the last two cases the engine loses the
# interruption, as code that catches every exception does.
INTERRUPTED = ["opens it", "projects it", "closes it after it broke off", "opens it and drops the interruption",
               "projects it and takes the interruption for an error of a formula"]


@contextmanager
def at_a_terminal():
    """What the command line does for Ctrl+C, also where the tests run in the background of a shell, which has
    every process ignore it."""
    former = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        with noted():
            yield
    finally:
        signal.signal(signal.SIGINT, former)


def stops(number, frame):
    """A handler of Ctrl+C as many scripts have one."""
    sys.exit(130)


def goes_on(number, frame) -> None:
    """A handler of Ctrl+C that sets a flag, for which the calculation asks at a place of its choice."""


def pressed(handler, number: int = signal.SIGINT) -> Exception:
    """Ctrl+C, or another signal, in an engine that has ``handler`` for it as long as it calculates. Returns what the
    calculation raises for the flag when the handler goes on."""
    former = signal.signal(number, handler)
    try:
        signal.raise_signal(number)
    finally:
        signal.signal(number, former)
    return RuntimeError("the user has stopped the calculation")


def interrupted(engine, while_it: str, state: int, ctrl_c=KeyboardInterrupt):
    """``engine``, interrupted by Ctrl+C at the ``state``-th state it opens, counted from 0, while it does
    ``while_it``, one of ``INTERRUPTED``, with that state. ``ctrl_c`` returns or raises what Ctrl+C raises there."""
    plain, opened = engine.open, []

    @contextmanager
    def open_state(*arguments):
        opened.append(arguments)
        if len(opened) != state + 1:
            with plain(*arguments) as session:
                yield session
            return
        if while_it == INTERRUPTED[0]:
            raise ctrl_c()
        if while_it == INTERRUPTED[3]:
            with suppress(KeyboardInterrupt):
                signal.raise_signal(signal.SIGINT)
        with plain(*arguments) as session:
            project = session.project

            def ended(model_point_id):
                raise ctrl_c()

            def lost(model_point_id):
                try:
                    signal.raise_signal(signal.SIGINT)
                except BaseException as error:
                    raise RuntimeError(f"{type(error).__name__} in lapse_rate(t=3)") from None
            session.project = {INTERRUPTED[1]: ended, INTERRUPTED[3]: project,
                               INTERRUPTED[4]: lost}.get(while_it) or breaking_off(session, RuntimeError("breaks off"))
            try:
                yield session
            except Exception:  # the state broke off, and the engine is closing it
                if while_it == INTERRUPTED[2]:
                    raise ctrl_c() from None
                raise
    engine.open = open_state
    return engine


def build(world: Path, line=LINE) -> None:
    for name, _, _, points, params, *_ in line:
        folder = world / name
        folder.mkdir(exist_ok=True)
        if points is not None:
            (folder / "points.csv").write_text(points, "utf-8")
        (folder / "params.csv").write_text(params, "utf-8")


def record(world: Path, name: str, engine=None, folder: str | None = None, further=(), label: str | None = None,
           **members) -> Path:
    """Run the stub folder ``name`` without changes and return the path of its run record."""
    identity = {"label": label or name, "references": StubEngine.references(world / name, name) + list(further)}
    folder = folder or f"run-{name}"
    request = stub_request(world, run_id=folder, release=identity, **members)
    path = world / folder / "request.json"
    path.parent.mkdir()
    path.write_bytes(document_bytes(request))
    result = run_request(path, engine or WalkStub(), repositories=world)
    assert result.outcome == "succeeded", result.response
    return result.record_path


# A change set that enables nothing and names a manifest, as ``request --manifest`` writes it without ``--enable``.
NEEDS_NO_MANIFEST = {"enabled": [], "manifest": {"path": "named.json", "sha256": "0" * 64}}
# The same with a manifest that there is, an authored one that references patch files.
AUTHORED_MANIFEST = EXAMPLES / "reference" / "changes.json"
NEEDS_NO_AUTHORED_MANIFEST = {"enabled": [], "manifest": {"path": "named.json",
                                                          "sha256": sha256_file(AUTHORED_MANIFEST)}}
# What may be wrong with it where it stands in a folder, and with a file that it references.
MANIFEST_DAMAGES = ("another-hash", "a-file-missing", "a-file-altered")


def put_authored_manifest(folder: Path, damage: str | None = None) -> None:
    """Put the manifest that ``NEEDS_NO_AUTHORED_MANIFEST`` names, with every file it references, into ``folder``."""
    manifest, patches = folder / "named.json", folder / "patches"
    shutil.copyfile(AUTHORED_MANIFEST, manifest)
    shutil.copytree(AUTHORED_MANIFEST.parent / "patches", patches)
    if damage == "another-hash":
        manifest.write_bytes(manifest.read_bytes() + b"\n")
    elif damage is not None:
        patch = sorted(patches.iterdir())[-1]
        patch.unlink() if damage == "a-file-missing" else patch.write_bytes(b"")


def authored_manifests(folder: Path) -> dict[str, bytes]:
    """Every such manifest and every such patch file below ``folder``, by relative path."""
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*")
            if path.name == "named.json" or path.parent.name == "patches"}


@contextmanager
def state_0_names_a_manifest(named: dict = NEEDS_NO_MANIFEST):
    """A walk and a search write the change set ``named`` into the request of state 0 while the block runs, as another
    writer may, and do not store its manifest."""
    def document(stage, run_id, release, changes, *further):
        return run_request_document(stage, run_id, release, changes if changes["enabled"] else named, *further)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("degelmann.deltarecon.walk.run_request_document", document)
        yield


# --- selections of elements of several revisions, worked out by hand ---

NO_FILE = "-"
# Two blocks change places in steps that leave no doubt, the lower one becomes like the upper one, and a line of it
# changes; written like the histories below.
CHANGE_PLACES = (
    "p a b c q x p d e f q | p a b c q x y z | p a b c q | y z x p a b c q | p d e f q x p a b c q | "
    "p d e f q x p d e f q | p d e f q x p d e F q")
# Per case one file as each revision of a history leaves it, the oldest first and set apart by ``|``, then the
# elements of it that a run enables, and the file of the state or the element that does not fit. A word is a line, the
# same word the same line. An element is the number of its revision, counted from 1, and after a colon its number in
# the file where that is not 1.
SELECTIONS = {
    # The place of a change, and the lines beside it.
    "a line two above it is changed": ("a b c d e f | a B c d e f | a B c D e f", "2", "a b c D e f"),
    "a line two below it is changed": ("a b c d e f | a b c d E f | a b C d E f", "2", "a b C d e f"),
    "lines above are added": ("a b c d e f g h | a x y b c d e f g h | a x y b c d e F g h", "2", "a b c d e F g h"),
    "a line above is deleted": ("a b c d e f g h | a c d e f g h | a c d e f G h", "2", "a b c d e f G h"),
    "a line is moved to the end": ("a b c d e f g h | a c d e f g h b | a c D e f g h b", "2", "a b c D e f g h"),
    "a later revision changes the line below": ("a b c d | a B c d | a B C d", "1", "a B c d"),
    "the line above is changed": ("a b c d | a B c d | a B C d", "2", "refused 2"),
    "the line below is changed": ("a b c d | a b C d | a B C d", "2", "refused 2"),
    "the line itself is changed": ("a b c | a x c | a y c", "2", "refused 2"),
    "the line itself is changed, and that is enabled": ("a b c | a x c | a y c", "1 2", "a y c"),
    "a line is deleted where one is added": ("a b c d | a b d | a b x d", "2", "refused 2"),
    "a line is deleted beside the changed one": ("a b c d | a b d | a B d", "2", "refused 2"),
    "a line is added beside the changed one": ("a b c d | a b x c d | a b x C d", "2", "refused 2"),
    "a line is added two above the changed one": ("a b c d e | a x b c d e | a x b c D e", "2", "a b c D e"),
    "a line between two changes of a hunk is changed": (
        "a b c d e f g | a b c D e f g | a B c D e F g", "2", "refused 2"),
    "the middle one of three, on the line below": ("a b c d | a x c d | a x y d | a z y d", "1 3", "refused 3"),
    "the middle one of three, two lines below": ("a b c d e | a x c d e | a x c y e | a z c y e", "1 3", "a z c d e"),
    # Two hunks of one revision.
    "the other hunk of the earlier revision": (
        "a b c d e f g h i j k l m n o p q r s t | a b C d e f g h i j k l m n o p Q r s t | "
        "a b C d e f g h i j k l m n o P Q r s t", "1:2 2", "a b c d e f g h i j k l m n o P Q r s t"),
    "the hunk of the earlier revision beside the change": (
        "a b c d e f g h i j k l m n o p q r s t | a b C d e f g h i j k l m n o p Q r s t | "
        "a b C d e f g h i j k l m n o P Q r s t", "1 2", "refused 2"),
    "two hunks below added lines": (
        "a b c d e f g h i j k l m n o p | a x y b c d e f g h i j k l m n o p | "
        "a x y b c d E g h i j k l m n O n p", "2 2:2", "a b c d E g h i j k l m n O n p"),
    "the first of two hunks moves the second": (
        "a b c d e f g h i j k l m n o p | a b x y c d e f g h i j k l m n O p", "1:2",
        "a b c d e f g h i j k l m n O p"),
    "the first of two hunks deletes the line above equal ones, the second adds one more of them": (
        "c a a a a a a a a | a a a a a a a a a", "1 1:2", "a a a a a a a a a"),
    # Lines given back.
    "a line is changed and changed back": ("a b c d e | a b x d e | a b c d e | a b C d e", "3", "a b C d e"),
    "a line beside is changed and changed back": ("a b c d e | a b x d e | a b c d e | a B c d e", "3", "a B c d e"),
    "one of two changed lines is changed back": (
        "a b c d e | a b x y e | a b c y e | a b C y e", "3", "refused 3"),
    "one of two changed lines beside is changed back": (
        "a b c d e | a b x d e | a b x y e | a b c y e | a B c y e", "4", "refused 4"),
    "a line is changed back after a change beside it": (
        "a b c d e | a b x d e | a b x D e | a b c D e", "2", "refused 2"),
    "the first and the last line are changed, and the first one is changed back": (
        "a b c d e | x b c d y | a b c d y | a n b c d y", "3", "a n b c d e"),
    "the first and the last line are changed, and the last one is changed back": (
        "a b c d e | x b c d y | x b c d e | x b c d n e", "3", "a b c d n e"),
    "lines are deleted and put back": ("a b c d | a d | a b c d | a B c d", "3", "a B c d"),
    "lines are put back in another order": ("a b c d | a d | a c b d | a c B d", "3", "refused 3"),
    "a file is deleted and put back": ("a b c | - | a b c | a B c", "3", "a B c"),
    "a file is deleted and put back with other lines": ("a b c | - | d e f | d E f", "3", "refused 3"),
    # The start and the end of a file.
    "the first line is deleted where one is added": ("a b c | b c | x b c", "2", "refused 2"),
    "the last line is deleted where one is added": ("a b c | a b | a b x", "2", "refused 2"),
    "a line is added at the start": ("a b c | a b C | x a b C", "2", "x a b c"),
    "a line is added at the end": ("a b c | A b c | A b c x", "2", "a b c x"),
    "a line is added at the start before an added one": ("a b | x a b | y x a b", "2", "refused 2"),
    "a file is emptied and filled": ("a |  | b", "2", "refused 2"),
    "an empty file is filled": (" | a | a b", "1", "a"),
    "an empty file is filled further": (" | a | a b", "2", "refused 2"),
    # Equal lines.
    "one of two equal blocks is deleted, the other changed": ("t p q p q z | t p q z | t P q z", "2", "refused 2"),
    "a block that ends like the one above it is deleted, and that one gets a line": (
        "f a r g b r z | f a r z | f a r n z", "2", "refused 2"),
    "a block is copied below, and the original changed": ("t p q z | t p q p q z | t P q p q z", "2", "refused 2"),
    "the compared lines stand elsewhere": (
        "a b c m A b c z | A b c m A b c z | A B c m A b c z", "2", "refused 2"),
    "a line further down than a doubled one is changed": ("a b c d | a b b c d | a b b c D", "2", "a b c D"),
    "two lines are exchanged, and one is changed": ("a b c d | a c b d | a c B d", "2", "refused 2"),
    "one of three equal lines is deleted beside a change": ("a x x x b | A x x x b | A x x b", "2", "refused 2"),
    "one of three equal lines is deleted two below a change": (
        "a m x x x b | A m x x x b | A m x x b", "2", "a m x x b"),
    "a sixth equal line is added below a change": (
        "h x x x x x t | g x x x x x t | g x x x x x x t", "2", "refused 2"),
    # Two equal blocks. The history tells which of them is left, and a search for the text would find the other one.
    # When they change places, one step after the other, until the file is what it was, a change applies where it was
    # made; when another line has changed as well, the history and the file as a whole name different blocks, also where
    # the file as a whole leaves open which of two others it is. The files are compared as they stand before a revision:
    # in the last case but one every comparison would name the other block without the line that the revision deletes.
    # In the last case ``p q p q s`` is compared with ``q p s p q``, and the change stands above the first ``q`` of the
    # one, which is the last ``q`` of the other. Each comparison pairs one of these two with another ``q``. But the one
    # that pairs ``p p q`` leaves out the first, and the one that pairs ``q p s`` the last, so the place is not open.
    "the first of two equal blocks is deleted, then the line between, and the other one is changed": (
        "p q r y p q r z | y p q r z | p q r z | p Q r z", "3", "p q r y p Q r z"),
    "two equal blocks change places until the file is the same again": (
        "p q r y p q r | y p q r | p q r y | p q r y p q r | p Q r y p q r", "4", "p Q r y p q r"),
    "two equal blocks change places while another line changes": (
        "p q r y p q r a b | y p q r a b | p q r y a b | p q r y p q r a B | p Q r y p q r a B", "4", "refused 4"),
    "the last of three equal blocks changes places and stands where the file has one of the two others": (
        "p q p q y z w p q | y p q | p q y | p q y z w p q p q | p x q y z w p q p q", "4", "refused 4"),
    "the last of two equal blocks is changed together with a line far above it": (
        "p q r a b c d e f g h k l m n o s t u p q r z | k l m n o s t u p q r z | "
        "k l m n o s t u p q r a b c d e f g h z | k m n o s t u p Q r a b c d e f g h z",
        "3 3:2", "p q r a b c d e f g h k m n o s t u p Q r z"),
    "every comparison pairs a line with another one, but not always as the line of the same file": (
        "p q p q s | s p q p | q p s p q | q p s p Z q", "3", "p Z q p q s"),
    # It is enough that every comparison pairs one of the two lines with another one, also when it leaves out the other
    # line. In the first case ``s p r r`` is compared with ``p r r s p``. The only shortest comparison pairs ``p r r``,
    # so the ``p`` of the state with the first ``p`` of the history, and leaves out the last one, above which the change
    # stands. In the second case ``s q p r s`` is compared with ``r s q p``, and ``s q p`` is paired: the ``s`` of the
    # history with the first ``s`` of the state. The last one, above which the change stands, is left out.
    "every comparison pairs the line of the state with another one and leaves out that of the history": (
        "s p r r | s p | p r r s p | p r r s X p", "3", "refused 3"),
    "every comparison pairs the line of the history with another one and leaves out that of the state": (
        "s q p r s | r s | r s q p | r X s q p", "3", "refused 3"),
    # The older file holds ``a b c`` in the upper block, a later one in the lower block, which then becomes like the
    # other one. That change applies where the state holds ``a b c``. The file is then again the one of the history,
    # so that the next change applies where it was made; when another line has changed as well, it does not fit.
    "two blocks change places, and one becomes like the other": (CHANGE_PLACES, "5", "p d e f q x p d e f q"),
    "two blocks change places, one becomes like the other, and a line of it is changed": (
        CHANGE_PLACES, "5 6", "p d e f q x p d e F q"),
    "two blocks change places, and a line of the one that became like the other is changed": (
        CHANGE_PLACES, "6", "refused 6"),
    "two blocks change places, one becomes like the other, and lines of it and beside it are changed": (
        "p a b c q x p d e f q t | p a b c q x y z T | p a b c q T | y z x p a b c q T | p d e f q x p a b c q T | "
        "p d e f q x p d e f q T | p d e f q x p d e F q T", "5 6", "refused 6"),
    # Whole files, and lines of a file that the state does not hold.
    "the file is added": ("- | a b c | a B c", "2", "refused 2"),
    "the file is added, and that is enabled": ("- | a b c | a B c", "1 2", "a B c"),
    "a changed file is deleted": ("a b c | a B c | -", "2", "refused 2"),
    "a changed file is deleted, and the change is enabled": ("a b c | a B c | -", "1 2", "-"),
    "a file changed and changed back is deleted": ("a b c | a B c | a b c | -", "3", "-"),
    "a file is added in the place of a deleted one": ("a b | - | c d", "2", "refused 2"),
    "a file is deleted and another one added": ("a b | - | c d", "1 2", "c d"),
    "an added file is deleted": ("- | a b | -", "2", "refused 2"),
    "a file is added and deleted": ("- | a b | -", "1 2", "-"),
    # A block is copied, and a line of the copy is changed: below or above the original, with or without a line of
    # its own above the copy. Without the copy, no line of the original may be changed.
    **{f"line {number} of a copy of {len(block)} lines {place} the original{', with a head' if head else ''}": (
        " | ".join(" ".join(lines) for lines in (
            ["t", *block, "z"], ["t", *copy, "z"], ["t", *copy[:at], "X", *copy[at + 1:], "z"])),
        "2", "refused 2")
       for block in (["p", "q"], ["p", "q", "r", "s", "u"]) for place in ("below", "above") for head in ([], ["h"])
       for number in range(1, len(block) + 1)
       for copy in [[*block, *head, *block] if place == "below" else [*head, *block, *block]]
       for at in [len(head) + number - 1 + (len(block) if place == "below" else 0)]},
}


def file_of_words(words: str) -> bytes | None:
    """A file of :data:`SELECTIONS`: one line per word, ``None`` for no file. Each line holds the text ``marked``, by
    which a test finds a line that a message quotes, and is a rule as the stub engine of the isolation reads them."""
    if words.strip() == NO_FILE:
        return None
    return "".join(f"{word} = 1  # marked\n" for word in words.split()).encode("utf-8")


def selection_history(name: str) -> list[bytes | None]:
    """The file of a case of :data:`SELECTIONS` after each revision, the oldest first."""
    return [file_of_words(words) for words in SELECTIONS[name][0].split("|")]


def selected(entries: list[dict], revisions: list[str], path: str, words: str) -> list[dict]:
    """The change entries of the elements that ``words`` names in :data:`SELECTIONS`, for the file ``path``;
    ``revisions`` are the ids of the revisions, the older state first."""
    named = [f"{revisions[int(number)]}:{path}:{place or 1}"
             for number, _, place in (word.partition(":") for word in words.split())]
    chosen = [entry for entry in entries if entry["id"] in named]
    assert [entry["id"] for entry in chosen] == named, (words, [entry["id"] for entry in entries])
    return chosen


# The domain reference ``TwoStages`` names for its second stage, qualified by a prefix of its own.
OTHER_REFERENCE = DomainReference("deltarecon-tests/other_stage", "1")


class TwoStages(WalkStub):
    """The walk stub with a second stage, ``other_stage``, of quantity names of its own.

    A session reports the names of the stage it was opened for, with the values and units of
    :class:`StubSession`.
    """

    stages = {"liability_cashflow": StageDeclaration(LIABILITY_CASHFLOW, ("Anzahl Verträge", "Netto-Cashflow")),
              "other_stage": StageDeclaration(OTHER_REFERENCE, ("Bestand", "Zahlungsstrom"))}

    @contextmanager
    def open(self, stage, release, enabled, manifest_dir, repositories, hold=frozenset()):
        with super().open(stage, release, enabled, manifest_dir, repositories, hold) as session:
            session.quantities = [(name, unit) for name, (_, unit)
                                  in zip(self.stages[stage].quantities, StubSession.quantities)]
            yield session


# --- a stub of two stages that use different data, for the revisions a held kind hides per stage ---

# name, log message, classes, points, parameters, and per stage the classes of the changed paths the stage uses.
# r1 changes the data of the first stage, r2 that of the second, r3 that of both, and r4 code alone. The stub reads
# one data file, so what a stage uses is declared here, as the classes of ``history`` are. The folders r0, r3, and r4
# hold the same points, and so do r1 and r2: the records of two such folders name one input, which a walk holds.
STAGED = (
    ("r0", "The base.\n", (), POINTS, PARAMS, {}),
    ("r1", "Raise MP-B in the model points of the first stage\n", ("data",), POINTS_B, PARAMS,
     {"liability_cashflow": ("data",)}),
    ("r2", "Change a table that the second stage alone reads\n", ("data",), POINTS_B, PARAMS,
     {"other_stage": ("data",)}),
    ("r3", "Lower MP-B again and change the table of the second stage\n", ("data",), POINTS, PARAMS,
     {"liability_cashflow": ("data",), "other_stage": ("data",)}),
    ("r4", "Raise the rate in the calculation rule\n", ("code",), POINTS, PARAMS_RATE,
     {"liability_cashflow": ("code",), "other_stage": ("code",)}),
)
# Per stage the revisions of STAGED that change a path of the class ``data`` the stage uses, in the order of the
# main line: of r1, r2, and r3, which touch a path of that class, those whose last column names it for the stage.
FOR_EACH_STAGE = {stage: [name for name, _, classes, _, _, uses in STAGED
                          if "data" in classes and "data" in uses.get(stage, ())]
                  for stage in ("liability_cashflow", "other_stage")}


class Staged(TwoStages):
    """The stub of two stages on the main line :data:`STAGED`. It is called with the worker count alone, so
    ``--engine conftest:Staged`` loads it. It offers no ``stage_classes``."""

    def __init__(self, workers=None, line=STAGED, **options):
        super().__init__(line, **options)
        self.uses = {name: uses for name, _, _, _, _, uses in line}


class StageClasses(Staged):
    """:class:`Staged` with the optional operation ``stage_classes``: per revision the classes :data:`STAGED`
    declares for the stage, and no entry for a revision that changes nothing the stage uses. ``asked`` holds the
    stage of every call."""

    def __init__(self, workers=None, line=STAGED, **options):
        super().__init__(workers, line, **options)
        self.asked = []

    def stage_classes(self, stage, older, newer, repositories):
        self.asked.append(stage)
        return {revision.id: frozenset(self.uses[revision.id][stage])
                for revision in self.history(older, newer, repositories).revisions if stage in self.uses[revision.id]}


class Faulty(StageClasses):
    """:class:`StageClasses` whose answer ``fault`` replaces; ``fault`` may raise in its place."""

    def __init__(self, fault):
        super().__init__()
        self.fault = fault

    def stage_classes(self, stage, older, newer, repositories):
        return self.fault(super().stage_classes(stage, older, newer, repositories))


class Unresolved(Faulty):
    """:class:`Faulty` whose ``resolve`` refuses the release of the states: the last check of ``prepare``, after
    which a walk and a search ask the engine, fails."""

    def resolve(self, stage, release, repositories):
        raise Rejection("unknown_reference", "The engine cannot resolve the release of the states.")


def raising(error: Exception):
    """A fault of :class:`Faulty` that raises ``error`` in the place of an answer."""
    def fault(answer):
        raise error
    return fault


def newest_first(given: list):
    """A valid answer of ``stage_classes`` in the reverse of the order the engine of the tests gives it in: the
    newest revision first. ``given`` receives the revisions of each answer in that order."""
    def reorder(answer):
        answer = dict(reversed(list(answer.items())))
        given.append(list(answer))
        return answer
    return reorder


class Unreadable(dict):
    """An answer of ``stage_classes`` that is a mapping and fails when its entries are read."""

    def items(self):
        raise RuntimeError("The answer cannot be read.\nThe history is gone.")


# Faults of an answer of ``stage_classes`` on the pair r0 and r4 of STAGED: what :class:`Faulty` gives in the place
# of the answer, the exit status of the command, and a part of what it prints: on the error stream for the status
# 2, and as the diagnostic of a refusal for the status 1. A :class:`Rejection` and a :class:`UsageError` of the
# engine pass as those of ``history`` do; every other fault is a usage error, also an exception the answer raises
# while it is read.
STAGE_FAULTS = {
    "revision-outside-the-history": (lambda answer: {**answer, "r9": frozenset({"data"})}, 2,
                                     "it names the revision r9, which the history between the two records does not "
                                     "hold"),
    "class-the-history-omits": (lambda answer: {**answer, "r4": frozenset({"code", "data"})}, 2,
                                "for the revision r4 it names data, which is no class of the paths the revision "
                                "touches"),
    "no-mapping": (lambda answer: sorted(answer), 2, "it is no mapping from revisions to sets of classes"),
    "no-set-of-classes": (lambda answer: {**answer, "r1": ["data"]}, 2,
                          "it is no mapping from revisions to sets of classes"),
    "no-identifier": (lambda answer: {**answer, 3: frozenset({"data"})}, 2,
                      "it is no mapping from revisions to sets of classes"),
    "no-answer": (lambda answer: None, 2, "it is no mapping from revisions to sets of classes"),
    "raises": (raising(RuntimeError("The first line.\nThe table is gone.")), 2,
               "the engine cannot name the classes of the changed paths it uses for the stage liability_cashflow: "
               "RuntimeError: The table is gone."),
    "raises-when-read": (Unreadable, 2,
                         "the engine cannot name the classes of the changed paths it uses for the stage "
                         "liability_cashflow: RuntimeError: The history is gone."),
    "usage-error": (raising(UsageError("The history at hand is cut off.")), 2, "error: The history at hand is cut off."),
    "rejection": (raising(Rejection("unknown_reference", "The engine reads no such revision.")), 1,
                  "diagnostic: unknown_reference: The engine reads no such revision."),
}


# The two pairs of folders of STAGED the tests run: the records of r0 and r4 name the same points, so a walk holds
# the input data, whose revisions are r1, r2, and r3; those of r0 and r2 do not, so nothing is held.
STAGED_PAIRS = {"held": ("r0", "r4"), "moving": ("r0", "r2")}

# What the code before the operation ``stage_classes`` (1436400b5238a229af599ca85739d2b22658d4d3) wrote and
# printed for STAGED, on Staged and on StageClasses alike: per command, stage, and pair of STAGED_PAIRS the SHA-256
# of the result and that of the printed lines without the last one (:func:`text_digest`). Recorded on that revision
# in a detached worktree, with the labels N and N+1 and the output folders ``walk`` and ``search``.
STAGED_BASELINE = {
    ("walk", "liability_cashflow", "held"): ("3e461153a1e33fa3e60db38761d718e16e24241699ea196ea4865283a14fe686",
                                             "f4cbd16e4ee0f1105df7c8d92f125addefc93b73583066b520dfab54c771f415"),
    ("walk", "other_stage", "held"): ("43af7c6ecc6346867979a49ff7d63c221aa9506e54eb94bbe0bcd58d3573b360",
                                      "29a90b8d1badeedf91b6385126e8d32242a2727c16df3ee9e1438b03cb19cb9c"),
    ("walk", "liability_cashflow", "moving"): ("df82d7abf5f9b601085267a4d652a10f60ac294154dacb3ce4c272f7c3d36462",
                                               "9b5192a6e53a5a3b4c5206602487553d7922dce5ae0b0a9a35d80b222ee12a09"),
    ("walk", "other_stage", "moving"): ("f65238c6fda0c96f97d6852df8a79c4fb063a77d7a2be5a5ae5bc51f4f7a426b",
                                        "cf39de061545f334efc8408496a01b2d884468ba42f8478c7dd96c6680d93a9a"),
    ("search", "liability_cashflow", "held"): ("e3605d02c6fceb58977437cfaecc9aed798981ce669c0abb69d98049c93dde5e",
                                               "292881384472bb4d35ab49cbb7a5672770a81bc8723ce99569eb9e59ed37deb2"),
    ("search", "other_stage", "held"): ("452ce6fed43468228422e37a577b7eab66fbe6f5eb48ca8c62cc1847a0503258",
                                        "ba134195d742e6e76dadd5014574a8d2353539b1d3884f49a3f02bb6c8cd6e8a"),
    ("search", "liability_cashflow", "moving"): ("74c6a10aa5516b306cd23fedd2571256ef3d37857dca6f571ed1399deafaddfc",
                                                 "d3303274e64c64763f83211f0a4208e00df84bd0573c6786eae9c7b5e42ab265"),
    ("search", "other_stage", "moving"): ("0564cb50a2fcecd2565e1d98f21831ae71d2d54252151872c8be9d374bcd9ac9",
                                          "85010ced504f7c5a2b56de9cdfc914e786ddc97792a42f827cb0d9eed786c294"),
}
# The line of the held kind in these printouts, and what follows it where the engine names the revisions of a stage.
HELD_LINE = "held: input_data; the effect on it of {} revisions is not shown"
HELD_LINE_ONE = "held: input_data; the effect on it of 1 revision is not shown"
FOR_STAGE = re.compile(r"; [0-9]+ of them changes? a path the stage uses$")


def staged_records(world: Path, older: str, newer: str, stage: str = "liability_cashflow") -> tuple[Path, Path]:
    """The records of two folders of :data:`STAGED`, which :func:`build` wrote, run on ``stage`` with the labels N
    and N+1."""
    return (record(world, older, Staged(), label="N", stage=stage),
            record(world, newer, Staged(), label="N+1", stage=stage))


def walk_held(world: Path) -> dict[str, bytes]:
    """The files of the example ``walk-held`` of the pack, as the tool writes them, by their path in the folder of
    the example: the walk on ``liability_cashflow`` between the records of r0 and r4 of :data:`STAGED`, in the
    folders ``run-n`` and ``run-n1``, on the engine that names the revisions of a stage; of its folder the walk
    result and every file it references, directly or through a referenced document, as ``examples/walk/`` holds
    them. A test writes them again and compares them with the folder."""
    from degelmann.deltarecon.walk import closure, walk
    build(world, STAGED)
    older = record(world, "r0", Staged(), folder="run-n", label="N")
    newer = record(world, "r4", Staged(), folder="run-n1", label="N+1")
    assert walk(older, newer, world / "walk", StageClasses(), repositories=world).attributed
    return {name: (world / "walk" / name).read_bytes() for name in closure(world / "walk", ["walk.result.json"])}


def set_back(path: Path) -> str:
    """The SHA-256 of a walk or a search result without ``not_shown_for_stage`` in its held entries: what the
    result hashed to before the member."""
    result = stored(path)
    for entry in result["held"]:
        entry.pop("not_shown_for_stage", None)
    return hashlib.sha256(document_bytes(result)).hexdigest()


def through_main(monkeypatch, capsys, engine, *arguments) -> tuple[int, list[str]]:
    """A command through ``main`` on the engine ``engine``: its exit status and the lines it prints, without the
    last one, which names the result by its path."""
    monkeypatch.setattr("degelmann.deltarecon.__main__.engine", lambda *workers: engine)
    capsys.readouterr()
    status = main([str(argument) for argument in arguments])
    return status, capsys.readouterr().out.splitlines()[:-1]


def text_digest(lines: list[str]) -> str:
    """The SHA-256 of printed lines, joined by line feeds."""
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


# --- the stub histories of the search ---

CASH = "Netto-Cashflow"
# Placed against the split points of n = 8: the offsetting pair r1, r2 and the revert pair r3, r4
# fall into the interval (0, 4), whose ends agree on the target; the sub-tolerance steps r5 and r6
# into the two halves of (4, 6); r7 adds a model point; r8 moves the cash flow alone.
POINTS_UP = POINTS.replace("MP-B,0,2,2", "MP-B,0,2,3")
POINTS_C = POINTS.replace("MP-C,0,0,1e-05", "MP-C,0,0,1")
POINTS_T1 = POINTS.replace("MP-B,0,2,2", "MP-B,0,2,2.006")
POINTS_T2 = POINTS.replace("MP-B,0,2,2", "MP-B,0,2,2.012")
POINTS_T2E = POINTS_T2 + "MP-E,0,1,7\n"
HISTORY = (
    ("h0", "The base.\n", (), POINTS, PARAMS),
    ("h1", "Raise MP-B\n", ("data",), POINTS_UP, PARAMS),
    ("h2", "Offset the raise of MP-B\n", ("data",), POINTS.replace("MP-B,0,2,2", "MP-B,0,2,2.0"), PARAMS),
    ("h3", "Raise MP-C\n", ("data",), POINTS_C, PARAMS),
    ("h4", "Revert the raise of MP-C\n", ("data",), POINTS, PARAMS),
    ("h5", "Raise MP-B a little\n", ("data",), POINTS_T1, PARAMS),
    ("h6", "Raise MP-B a little more\n", ("data",), POINTS_T2, PARAMS),
    ("h7", "Add MP-E\n", ("data",), POINTS_T2E, PARAMS),
    ("h8", "Raise the rate\n", ("parameter",), POINTS_T2E, PARAMS_RATE),
)
# A, its revert B, C that contributes, and D without effect.
CANCEL = (
    ("c0", "The base.\n", (), POINTS, PARAMS),
    ("c1", "A: raise the rate\n", ("parameter",), POINTS, PARAMS_RATE),
    ("c2", "B: revert A\n", ("parameter",), POINTS, PARAMS),
    ("c3", "C: raise MP-B\n", ("data",), POINTS_B, PARAMS),
    ("c4", "D: touch nothing\n", (), POINTS_B, PARAMS),
)


# --- two stub runs and a compare request between them ---


def release(world: Path, name: str, points: str, params: str | None = None) -> dict:
    """A second stub release below ``world``. Return its release identity."""
    folder = world / name
    folder.mkdir()
    (folder / "points.csv").write_text(points, "utf-8")
    (folder / "params.csv").write_text(params or (world / "rel" / "params.csv").read_text("utf-8"), "utf-8")
    return {"label": name, "references": StubEngine.references(folder, name)}


def run_side(world: Path, side: str, points: str | None = None, params: str | None = None, engine=None,
             **members):
    """One stub run in the folder ``side``, of the base release or of a release with other files."""
    if points is not None or params is not None:
        members["release"] = release(world, f"rel-{side}", points or POINTS, params)
    result, _ = run_stub(world, stub_request(world, run_id=f"run-{side}", **members), engine, folder=side)
    return result


def reference(world: Path, relative: str) -> dict:
    return {"path": relative, "sha256": sha256_file(world / relative)}


def compare_request(world: Path, per_quantity: dict | None = None, records: bool = True,
                    left: str = "left", right: str = "right", **members) -> Path:
    """Store a compare request in ``world`` that names the runs in the folders ``left`` and ``right``."""
    request = {"document": "compare_request", "contract_version": CONTRACT_VERSION, "stage": "liability_cashflow",
               "compare_id": "compare-stub"}
    for name, folder in (("left", left), ("right", right)):
        request[name] = {"response": reference(world, f"{folder}/response.json")}
        if records:
            request[name]["run_record"] = reference(world, f"{folder}/run-record.json")
    request["tolerance"] = {"per_quantity": per_quantity or {}}
    request.update(members)
    path = world / "compare.request.json"
    path.write_bytes(document_bytes(request))
    return path


@pytest.fixture(scope="session")
def full_chain_process(tmp_path_factory):
    """Start request, full run, and replay as three commands in a row, without waiting.

    The release is named by the pinned commit, and the clone is found at the default place,
    ``repositories/`` in the working directory. The chain takes about twice the time of a
    full run. It is started in a thread so that it runs beside the other tests.
    """
    folder = tmp_path_factory.mktemp("full-chain") / "run"
    commands = [
        ["request", "--revision", START, "--label", "N", "--run-id", "run-n-full",
         "--output", str(folder / "request.json")],
        ["run", str(folder / "request.json")],
        ["replay", str(folder / "run-record.json")],
    ]
    state = {"folder": folder, "steps": [], "before": clone_state(), "process": None}
    stop, lock = threading.Event(), threading.Lock()

    def work():
        for command in commands:
            with lock:
                if stop.is_set():
                    return
                process = state["process"] = subprocess.Popen(
                    [sys.executable, "-m", "degelmann.deltarecon", *command], cwd=ROOT,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            stdout, stderr = process.communicate()
            state["steps"].append((process.returncode, stdout, stderr))

    state["thread"] = threading.Thread(target=work, daemon=True)
    state["thread"].start()
    yield state
    # A session that never waited for the chain stops it: no further command starts and a
    # running one is terminated. A finished chain is unaffected.
    with lock:
        stop.set()
        process = state["process"]
        if process is not None and process.poll() is None:
            process.terminate()
    state["thread"].join(timeout=30)


@pytest.fixture(scope="session")
def full_chain(full_chain_process):
    """The finished chain: its folder, the three command results, and the state of the clone."""
    full_chain_process["thread"].join()
    full_chain_process.setdefault("after", clone_state())
    return full_chain_process
