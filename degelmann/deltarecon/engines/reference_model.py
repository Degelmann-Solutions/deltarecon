"""The reference model ``RLV_DE_S`` behind the run contract.

This is the only module that imports modelx and the only one that reads the clone, with
dulwich; no module of the package starts a process, so no installed Git is needed. It checks
the release identity, restores the state of the named revisions to a scratch folder,
applies the enabled text patches or elements of revisions there, lists the model points,
projects a selection, maps the model's variables to the quantity names of the domain
reference, reports failures, and builds the parameter inventory. It also reads the history
between two revisions (the main line, the log messages, and the classes of the touched
paths), the classes of the paths each of these revisions changes, the files one revision
changes, and the model point table of a state. The
clone it reads is never written: no checkout, no worktree, no fetch, and no modelx writer. On the
computation path ``export`` the one modelx writer it calls, ``mx.export_model``, writes into the
scratch folder of the run.

Release identity
----------------
A release is a commit of the reference model repository ``delib-history``. The caller names
it by four opaque references without an artifact:

- one reference for each kind a revision determines, ``code_state``, ``parameter_set``,
  and ``input_data``, each with a value ``git:<repository URL>@<full commit hash>``;
- one ``engine_version`` that names modelx, pandas, numpy, and Python, and the computation
  path, see "Computation paths".

``code_state`` and ``parameter_set`` name one commit, the state commit. ``input_data``
names the same commit or another one, the input-data commit: a regression run names a
newer state commit and the input-data commit of the recorded run. The engine restores the
tree of the state commit and lays ``model_point_table.csv`` of the input-data commit over
it. The model and the parameter tables must be in the state commit, the model point table
in the input-data commit.

The set must be complete. A missing or a surplus reference is rejected with
``unknown_reference``, and so are two state commits, a repository the engine does not
know, a hash that is not a commit of the local clone, and a commit that lacks the model
or one of the input files it is read for.

The repository URL says where the state comes from; the commit hash proves it. The engine
reads the clone ``<repositories folder>/delib-history`` and never uses the network. It does
not look at the remote of the clone. The engine looks up the repositories folder itself
(:func:`repositories_folder`): the given folder, else the one ``DELTARECON_REPOSITORIES`` names, else
the nearest ``repositories/`` that holds the clone, in the working directory or one of its parents,
else ``repositories/`` in the working directory.

Computation paths
-----------------
The engine computes a release on one of two paths, and the ``engine_version`` value names
it. The engine accepts exactly two values:

- ``modelx <v> export, pandas <v>, numpy <v>, Python <v>``, the path ``export``, the
  default: the model is read with modelx, exported with ``mx.export_model`` into the
  restored state, and every model point and its checks are projected through the exported
  package;
- ``modelx <v>, pandas <v>, numpy <v>, Python <v>``, the path ``modelx``: every model point
  is projected through modelx itself.

On both paths the model point ids and the parameter inventory are read through modelx, so
they do not depend on the path. A run never falls back to the other path: an export or an
import of the exported package that fails ends the run with the outcome ``error``.

Within one engine object the package exported for a state is kept, keyed by the files of the
product folder (the model point table as laid over it), and copied into a later state with the
same files instead of being exported again; a state with text patches or elements of revisions
is always exported. The copies lie in a temporary folder that lives no longer than the engine
object.

A recorded ``engine_version`` of another value, of another engine or of a run made before
the paths existed, names the path ``export`` when its first comma-separated part ends with
`` export``, and ``modelx`` otherwise. A walk or a search runs its states on the path of the
older record, see ``state_release``.

Failed model points
-------------------
A model point fails when ``result_cf`` or one of its checks raises, or when a check is false.
The message of an output that raised is one line, the same on both paths:
``<output> raised <Kind>: <first line of the cause> in <formula>``, for example
``result_cf raised ValueError: invalid sex in RLV_DE_S.Projection[16].sex()``. The formula is
the innermost formula that raised, named as in a modelx formula traceback, with its
arguments: ``RLV_DE_S.Projection[16].lapse_rate(t=3)``. On the path ``modelx`` it is read from
the ``FormulaError``, on the path ``export`` from the innermost frame of an exported formula;
a frame of a library the formula calls does not count. Without a formula the message is
``<output> raised <Kind>: <last line of the message>``, or ``<output> raised <Kind>`` for an
empty message. The problems of one point are joined with ``; ``. A ``sys.exit`` in a formula fails
the point on the path ``modelx`` alone, where modelx takes it for an error of the formula; on the
path ``export`` it ends the run with the outcome ``error``.

Target-only runs
----------------
A request with ``target`` computes only the target quantities in the target window of each
model point, on both paths and in the worker processes, and evaluates no check. A quantity is
read from the cell its ``result_cf`` column is built from, for example ``prem_gross(t)`` or
``claims(t, "DEATH")``, so its values are those of a full run bit for bit. The valuation month
s of a point is ``valuation_month()``, or ``proj_start()`` in a state that has no
``valuation_month``; its last month e is ``proj_len() - 1``. With target periods ``first`` to
``last`` the window holds the policy months s + first to the lesser of s + last and e, without
them s to e. A point whose window is empty is not computed. A point fails only when a cell of
its window raises, with the message ``<cell> raised ...`` as in "Failed model points", when a cell
returns no number, with ``<cell> has not the expected form: <Kind>``, or when a value is not finite.

Worker processes
----------------
A session projects the selected model points in worker processes, ``--workers`` of them,
else ``DELTARECON_WORKERS``, else one per processor the process may use, never more than
points. The parent restores the state, reads the model, exports it on the path ``export``,
and maps each id to its row of the model point table. Each worker opens the same scratch
folder once: on ``export`` it imports the package the parent exported, on ``modelx`` it
reads the model with ``mx.read_model``. It computes with single-threaded BLAS (see
``workers.ordered_map``). It projects a point by its row and returns the
periods or the message of its failure; the parent keeps the order of the selection. The
pool ends with the session call, before the scratch folder is removed. With one worker the
points are projected in the parent, one after the other. The worker count is not recorded, and
changes no byte of any document as long as no worker dies. A worker that ends before it returns its
results, as one the system stops for want of memory, ends the run with the outcome ``error``.

Changes
-------
The path of a text patch is relative to the root of the repository, for example
``risikolebensversicherung/lapse_table.csv``.

A change of the type ``revision`` names a commit. With an enabled prefix of revisions the
engine restores the last enabled revision instead of the state commit of the request: its
tree is the state, and its model point table is the input data. With ``changes.hold``
naming ``input_data``, the only kind the engine can hold, the model point table stays that
of the input-data commit of the request. A revision state that lacks the model or an input
file cannot be restored and ends the run with the outcome ``error``.

``state_release`` names such a state as a release identity without restoring it: the
revision as state commit, the revision or the held input-data commit as input-data commit,
the label of the base identity, and the present engine version of the computation path the
base identity names.

A change of the type ``revision_element`` names a part of one commit, see
:mod:`degelmann.deltarecon.elements`. The enabled elements, of one commit or of the span of commits
their manifest names, are applied to the files of the release of the request before they are written,
the model point table being that of the input-data commit. Each file an element of one commit touches
must be, in that release, the file before the commit; no other file is compared. With a span every file
that an element of the span touches, enabled or not, must be that of the older commit, but for the model
point table when no element of it is enabled. ``revision_files`` gives the files of a commit that differ
from its first parent and have a class, see "History". A path without a class, and one whose mode alone
changed, is left out.

Model point tables
------------------
``model_point_tables`` gives the model point table of the state ``open`` restores for the same
arguments, without reading the model: ``model_point_table.csv`` of the input-data commit, of the last
enabled revision, or of the held input-data commit, with the content the enabled elements or text
patches give it. It reads the release identity of any engine version, as ``state_release`` does.
The table is named ``model_point_table``. Its columns stand as in the file, with the model point id
``policy_id`` first; their kinds were confirmed by the owner on 2026-12-17: ``policy_id`` and
``point_id`` are keys; ``sex``, ``smoker``, ``smoker2``, ``premium_form``, ``prem_freq``,
``benefit_schedule_id``, ``nvg_schedule_id``, ``surplus_form``, ``mort_table_id``, and ``lives`` are
categories; ``issue_age``, ``issue_age2``, ``sum_assured``, ``policy_term``, ``prem_term``,
``rating_factor``, and ``duration_y`` are numbers; ``issue_date`` is a date. A value is the text of
the file. The placeholders of an absent second life, ``smoker2`` ``-`` and ``issue_age2`` ``0``, are
missing values and are given as empty text.

History
-------
The revision of a release identity is the state commit. The history between two
identities is the first-parent chain from the newer state commit back to the older one; a
merge is one revision. The class of a touched path:

- ``risikolebensversicherung/model_point_table.csv`` is ``data``;
- every other ``*.csv`` directly in ``risikolebensversicherung/`` is ``parameter``;
- everything under ``risikolebensversicherung/RLV_DE_S/`` is ``code``;
- every other path has no class.

The paths a revision touches are those that differ from its first parent, without rename
detection: a moved file counts with its old and its new path. References, commits, trees,
and blobs are read from the object store of the clone with dulwich, without replace
references, and the log message is read from the commit object, so that no configuration
of the user or the system changes the result.

``stage_classes`` names, for the revisions of that history, the classes of the paths whose
bytes differ from the first parent. The engine has one stage, and that stage uses every path
that has a class, so the stage selects nothing. A path whose mode alone changed is touched
and counts for ``history``; its bytes stay the same, so it does not count here, as
``revision_files`` leaves it out. A revision that changes the bytes of no path with a class
is not named. The operation reads the difference of the two trees alone and restores
nothing, so it does not refuse a commit that holds another entry than a regular file, which
``revision_files`` refuses.
"""
from __future__ import annotations

import csv
import importlib.util
import io
import os
import platform
import re
import shutil
import stat
import sys
import tempfile
import traceback
import uuid
from contextlib import contextmanager, suppress
from pathlib import Path

import modelx as mx
from modelx.core import errors as mx_errors
import numpy as np
import pandas as pd
from dulwich.diff_tree import tree_changes
from dulwich.object_store import iter_tree_contents
from dulwich.objects import Commit, object_class
from dulwich.objectspec import AmbiguousShortId, parse_commit
from dulwich.repo import Repo

from .. import changes as changes_contract
from .. import interruption
from ..compare import target_window
from ..elements import REVISION_ELEMENT, subset_contents
from ..protocol import (LIABILITY_CASHFLOW, SCRATCH_PREFIX, ChangedFile, History, ModelPointFailure, ModelPointTable,
                        Rejection, Revision, RevisionFiles, StageDeclaration, TableColumn, UsageError)
from ..run import from_worker_outcome, worker_outcome
from ..workers import ordered_map, worker_count

STAGE = "liability_cashflow"
# The quantities of each stage, in the order of its domain reference.
STAGE_QUANTITIES = {
    "liability_cashflow": [
        "Anzahl Verträge", "Bruttobeitrag", "Zahlbeitrag", "Beitragsverrechnung",
        "garantierte Todesfallleistung", "garantierter Rückkaufswert",
        "garantierte Erlebensfallleistung", "kalkulatorische Kosten",
        "Kosten 2. Ordnung ohne Provisionen", "Provisionen", "Netto-Cashflow",
    ],
}
# The folder that holds the clone, below the working directory.
REPOSITORIES_FOLDER = "repositories"
# The environment variable that names that folder when no option does.
REPOSITORIES_VARIABLE = "DELTARECON_REPOSITORIES"
# The folder of the clone of the reference model repository below the repositories folder.
CLONE_NAME = "delib-history"
SOURCE = "git"
REPOSITORY_URL = "https://github.com/Degelmann-Solutions/delib-history"
PRODUCT_FOLDER = "risikolebensversicherung"
MODEL_NAME = "RLV_DE_S"
# The kinds of release reference a revision fixes. ``engine_version`` stays its own reference.
DETERMINED_KINDS = frozenset({"code_state", "parameter_set", "input_data"})
STATE_KINDS = ("code_state", "parameter_set")  # the kinds that name the state commit
REVISION_VALUE = re.compile(r"(?P<source>git):(?P<repository>[^@\s]+)@(?P<revision>[0-9a-f]{40})")
MODEL_POINT_FILE = "model_point_table.csv"
MODEL_POINT_ID_COLUMN = "policy_id"
PARAMETER_TABLES = ("benefit_schedule", "freq_loading_table", "lapse_table", "mort_table",
                    "nvg_schedule")
NOT_A_PARAMETER = {"point_id"}       # the argument of the projection space
NOT_A_VALUE_COLUMN = {"provenance"}  # documentation of a row, not an assumption
TIME_BASIS = "policy_month"
# Quantity name, unit, the column of ``result_cf`` it is read from, and the cell call that column
# is built from: the cell and the arguments after the period ``t``, in domain order.
# ``kalkulatorische Kosten`` is not exported yet; ``liability_cf`` is the negative of
# ``net_cf`` and is not exported.
QUANTITIES = (
    ("Anzahl Verträge", "policies", "pols_if", ("pols_if",)),
    ("Bruttobeitrag", "EUR", "prem_gross", ("prem_gross",)),
    ("Zahlbeitrag", "EUR", "premiums", ("premiums",)),
    ("Beitragsverrechnung", "EUR", "prem_rebate", ("prem_rebate",)),
    ("garantierte Todesfallleistung", "EUR", "claims_death", ("claims", "DEATH")),
    ("garantierter Rückkaufswert", "EUR", "claims_lapse", ("claims", "LAPSE")),
    ("garantierte Erlebensfallleistung", "EUR", "claims_maturity", ("claims", "MATURITY")),
    ("Kosten 2. Ordnung ohne Provisionen", "EUR", "expenses", ("expenses",)),
    ("Provisionen", "EUR", "commissions", ("commissions",)),
    ("Netto-Cashflow", "EUR", "net_cf", ("net_cf",)),
)
# The cell of the policy month of the valuation date, and its name in the states before its rename.
VALUATION_MONTH, BEFORE_RENAME = "valuation_month", "proj_start"
CHECKS = ("check_net_cf", "check_pols_roll_fwd", "check_prem_split", "check_res_roll_fwd",
          "check_no_cash_value")


PATHS = ("export", "modelx")  # the computation paths, see "Computation paths"
DEFAULT_PATH = "export"
EXPORT_SUFFIX = " export"      # the end of the first part of an engine version on the path export
EXPORT_FOLDER = "_deltarecon_export"  # the exported package, directly in the product folder


def engine_version(path: str = DEFAULT_PATH) -> str:
    """The ``engine_version`` value of this engine on the computation path ``path``."""
    if path not in PATHS:
        raise ValueError(f"no computation path {path!r}; the paths are {', '.join(PATHS)}")
    suffix = EXPORT_SUFFIX if path == "export" else ""
    return (f"modelx {mx.__version__}{suffix}, pandas {pd.__version__}, numpy {np.__version__}, "
            f"Python {platform.python_version()}")


PATH_OPTION = "path"  # the one engine option: the computation path, one of PATHS


def path_option(options) -> str:
    """The computation path the engine options name: the value of ``path``, ``export`` without it.

    Raises :class:`UsageError` for another key or a value that is not one of :data:`PATHS`.
    """
    unknown = sorted(key for key in options if key != PATH_OPTION)
    if unknown:
        raise UsageError(f"the reference model takes no engine option {unknown[0]!r}; its one option is "
                         f"{PATH_OPTION}={'|'.join(PATHS)}")
    path = options.get(PATH_OPTION, DEFAULT_PATH)
    if path not in PATHS:
        raise UsageError(f"the reference model has no computation path {path!r}; "
                         f"{PATH_OPTION} is one of {', '.join(PATHS)}")
    return path


def path_of(version: str) -> str:
    """The computation path an ``engine_version`` value names, of this or of any other engine.

    ``export`` when the first comma-separated part of the value ends with `` export``,
    ``modelx`` otherwise; so every value recorded before the paths existed names ``modelx``.
    """
    return "export" if version.split(",", 1)[0].endswith(EXPORT_SUFFIX) else "modelx"


def release_path(release: dict) -> str:
    """The computation path the one ``engine_version`` reference of an identity names."""
    versions = [r["value"] for r in release["references"] if r["kind"] == "engine_version"]
    if len(versions) != 1:
        raise Rejection("unknown_reference", "The release identity holds exactly one reference of the "
                        f"kind engine_version; it holds {len(versions)}.")
    return path_of(versions[0])


def reference_value(revision: str) -> str:
    """The value that names the commit ``revision`` of the reference model repository."""
    return f"{SOURCE}:{REPOSITORY_URL}@{revision}"


def parse_identity(release: dict) -> tuple[str, str]:
    """The state revision and the input-data revision a release identity names.

    Raises ``unknown_reference`` unless the identity holds exactly one reference per
    determined kind, each with a value of the form ``git:<repository URL>@<full commit
    hash>``, ``code_state`` and ``parameter_set`` with the same value, and one
    ``engine_version`` that names this engine on one of its computation paths.
    """
    return _identity(release, strict=True)


def recorded_identity(release: dict) -> tuple[str, str]:
    """The state revision and the input-data revision of a recorded identity, of any engine version.

    As :func:`parse_identity`, but the ``engine_version`` reference may name another engine
    than this one. A regression run reads the identity of a recorded run in this way; a
    run and a replay resolve it with :func:`parse_identity`.
    """
    return _identity(release, strict=False)


def _identity(release: dict, strict: bool) -> tuple[str, str]:
    references = release["references"]
    if any("artifact" in reference for reference in references):
        raise Rejection("unknown_reference", "A reference of the release identity names an artifact; "
                        "the engine resolves references without an artifact only.")
    kinds = sorted(reference["kind"] for reference in references)
    if kinds != sorted(DETERMINED_KINDS | {"engine_version"}):
        raise Rejection("unknown_reference", "The release identity holds exactly one reference of each "
                        f"kind {', '.join(sorted(DETERMINED_KINDS))}, and engine_version; it holds "
                        f"{', '.join(kinds)}.")
    values = {reference["kind"]: reference["value"] for reference in references}
    present = [engine_version(path) for path in PATHS]
    if strict and values["engine_version"] not in present:
        raise Rejection("unknown_reference", f"The release identity names the engine version "
                        f"{values['engine_version']!r}; this engine is "
                        + " or ".join(repr(version) for version in present) + ".")
    if values["code_state"] != values["parameter_set"]:
        raise Rejection("unknown_reference", "The references of the kinds code_state and parameter_set "
                        "name more than one revision.")
    return _named_revision(values["code_state"]), _named_revision(values["input_data"])


def _named_revision(value: str) -> str:
    """The commit hash a reference value names."""
    match = REVISION_VALUE.fullmatch(value)
    if not match:
        raise Rejection("unknown_reference", "A release is named by a value of the form "
                        "git:<repository URL>@<full commit hash>, the hash as 40 lowercase hexadecimal digits.")
    if match["repository"] != REPOSITORY_URL:
        raise Rejection("unknown_reference", f"The engine knows no repository {match['repository']}; "
                        f"it knows {REPOSITORY_URL}.")
    return match["revision"]


def state_revision(release: dict) -> str:
    """The state revision of a release identity: the one ``code_state`` and ``parameter_set`` name.

    No other reference is read: neither the input data nor the engine version, so the
    identity of a run of another engine version is read as well. Raises
    ``unknown_reference`` unless the identity holds exactly one reference of each of the
    two kinds, without an artifact, and both name one commit.
    """
    named = [reference for reference in release["references"] if reference["kind"] in STATE_KINDS]
    if sorted(reference["kind"] for reference in named) != sorted(STATE_KINDS):
        raise Rejection("unknown_reference", "The release identity holds exactly one reference of each "
                        f"kind {' and '.join(sorted(STATE_KINDS))}; it holds "
                        f"{', '.join(sorted(r['kind'] for r in named)) or 'none'}.")
    if any("artifact" in reference for reference in named):
        raise Rejection("unknown_reference", "A reference of the release identity names an artifact; "
                        "the engine resolves references without an artifact only.")
    if named[0]["value"] != named[1]["value"]:
        raise Rejection("unknown_reference", "The references of the kinds code_state and parameter_set "
                        "name more than one revision.")
    return _named_revision(named[0]["value"])


# --- the clone ------------------------------------------------------------------------


def _unreadable(clone: Path, error: Exception) -> str:
    return f"The clone at {clone} cannot be read: {type(error).__name__}: {error}"


@contextmanager
def _reading(clone: Path, refusal: str, misses: tuple[type[Exception], ...] = (KeyError,)):
    """The repository at ``clone``, opened for reading and closed after use.

    Nothing is written to the clone: no lock, no fetch. The references are read without
    ``refs/replace``, so a hash names the object with that hash and no other. A folder that
    is no repository is not looked up above. A lookup miss while the clone is read (an
    exception of ``misses``) becomes the rejection ``unknown_reference`` with the message
    ``refusal``; any other error while the clone is opened or read becomes
    ``unknown_reference`` with a message that the clone cannot be read and names the error.
    """
    try:
        repository = Repo(str(clone))
    except Exception as error:
        raise Rejection("unknown_reference", _unreadable(clone, error)) from None
    try:
        yield repository
    except (Rejection, UsageError):
        raise
    except misses:
        raise Rejection("unknown_reference", refusal) from None
    except Exception as error:
        raise Rejection("unknown_reference", _unreadable(clone, error)) from None
    finally:
        repository.close()  # Windows keeps an open pack file locked


def _object(store, object_id: str) -> tuple[str, bytes] | None:
    """The type name and the raw content of an object, or ``None`` when the store lacks it."""
    try:
        type_number, content = store.get_raw(object_id.encode("ascii"))
    except KeyError:
        return None
    return object_class(type_number).type_name.decode("ascii"), content


def repositories_folder(repositories: Path | str | None) -> Path:
    """The repositories folder: the given one, else the one ``DELTARECON_REPOSITORIES`` names, else
    the nearest folder ``repositories/`` that holds the clone folder ``delib-history``, in the working
    directory or one of its parents, else ``repositories/`` in the working directory (so a missing
    clone is reported there). An empty variable counts as unset; a relative folder is taken from the
    working directory."""
    if repositories is not None:
        return Path(repositories)
    named = os.environ.get(REPOSITORIES_VARIABLE)
    if named:
        return Path(named)
    here = Path.cwd()
    return _repositories_upward(here) or here / REPOSITORIES_FOLDER


def nearest_from(folder: Path) -> Path | None:
    """The folder ``repositories/`` holding the clone that a command started in ``folder`` finds upward
    (from the resolved folder, as ``Path.cwd()`` gives it there), resolved; ``None`` when there is none."""
    found = _repositories_upward(Path(folder).resolve())
    return found.resolve() if found is not None else None


def _repositories_upward(start: Path) -> Path | None:
    """The folder ``repositories/`` that holds the clone folder, in ``start`` or the nearest of its
    parents, as ``start`` gives it (not resolved); ``None`` when there is none."""
    for folder in (start, *start.parents):
        if (folder / REPOSITORIES_FOLDER / CLONE_NAME).is_dir():
            return folder / REPOSITORIES_FOLDER
    return None


def find_clone(repositories: Path) -> Path:
    """The local clone of the reference model repository below ``repositories``.

    Without the folder of the clone the rejection says where to clone it; a folder that cannot
    be opened as a repository (no repository, an unsupported extension) is rejected as a clone
    that cannot be read, with the error.
    """
    clone = Path(repositories).resolve() / CLONE_NAME
    if not clone.is_dir():
        raise Rejection("unknown_reference", f"There is no clone of {REPOSITORY_URL} at {clone}. "
                        f"Create it with: git clone {REPOSITORY_URL} {clone}")
    with _reading(clone, f"The clone at {clone} cannot be read."):
        pass
    return clone


def resolve_revision(name: str, repositories: Path) -> str:
    """The full hash of the commit that ``name`` names in the clone.

    A name is a full or a short hash, a branch, a tag, or ``HEAD``; a tag names the commit
    it points to. Ancestry suffixes such as ``HEAD~1`` name no commit here. A name that names
    nothing, more than one object, or an object that is no commit is refused as such; any other
    error while the clone is read is refused as a clone that cannot be read.
    """
    clone = find_clone(repositories)
    refusal = f"The clone at {clone} holds no commit named {name!r}."
    if not name:  # an empty name is no reference; dulwich would look it up as ``refs/remotes//HEAD``
        raise Rejection("unknown_reference", refusal)
    # parse_commit raises KeyError for no match, ValueError for an object that is no commit, and
    # AmbiguousShortId for a short hash that more than one commit starts with.
    with _reading(clone, refusal, (KeyError, ValueError, AmbiguousShortId)) as repository:
        revision = parse_commit(repository, name.encode("utf-8")).id.decode("ascii")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise Rejection("unknown_reference", refusal)
    return revision


def release_references(revision: str, input_revision: str | None = None,
                       path: str = DEFAULT_PATH) -> list[dict]:
    """The complete release identity of the commit ``revision``, a full hash.

    ``input_revision`` names another commit that the input data is taken from; without it
    the input data is that of ``revision``. ``path`` is the computation path the engine
    version names.
    """
    value = reference_value(revision)
    return [{"kind": "code_state", "value": value}, {"kind": "parameter_set", "value": value},
            {"kind": "input_data", "value": reference_value(input_revision or revision)},
            {"kind": "engine_version", "value": engine_version(path)}]


def _commit_object(store, clone: Path, revision: str) -> bytes:
    """The raw commit object ``revision``; ``unknown_reference`` when it is absent or no commit."""
    found = _object(store, revision)
    if found is None:
        raise Rejection("unknown_reference", f"The clone at {clone} holds no object {revision}.")
    kind, content = found
    if kind != "commit":
        raise Rejection("unknown_reference", f"The object {revision} is a {kind}, not a commit.")
    return content


def read_tree(clone: Path, revision: str) -> dict[str, str]:
    """Path and blob id of every file of the commit ``revision``.

    Raises ``unknown_reference`` when the clone holds no commit with this hash, or when
    the commit holds an entry that is not a regular file.
    """
    refusal = f"The tree of the commit {revision} cannot be read from {clone}."
    with _reading(clone, refusal) as repository:
        store = repository.object_store
        commit = Commit.from_raw_string(Commit.type_num, _commit_object(store, clone, revision))
        entries = list(iter_tree_contents(store, commit.tree))
    files = {}
    for entry in entries:
        try:
            path = entry.path.decode("utf-8")
        except UnicodeDecodeError:
            raise Rejection("unknown_reference", f"The commit {revision} holds a path that is not "
                            "UTF-8.") from None
        parts = path.split("/")
        if (not stat.S_ISREG(entry.mode) or "\\" in path
                or any(part in ("", ".", "..", ".git") for part in parts)):
            raise Rejection("unknown_reference", f"The commit {revision} holds {path}, which is not a "
                            "regular file; the engine restores regular files only.")
        files[path] = entry.sha.decode("ascii")
    return files


MODEL_POINT_PATH = f"{PRODUCT_FOLDER}/{MODEL_POINT_FILE}"


# --- the model point table ------------------------------------------------------------

# The name of the one model point table of a state, as ``model_point_tables`` gives it.
MODEL_POINT_TABLE = "model_point_table"
# The kind of each column of the model point table, as the owner confirmed them on 2026-12-17 for the
# 20 columns the table has in every commit that touches it. ``policy_id``, the model point id, stands first.
COLUMN_KINDS = {
    "policy_id": "key", "point_id": "key",
    "sex": "category", "smoker": "category", "smoker2": "category", "premium_form": "category",
    "prem_freq": "category", "benefit_schedule_id": "category", "nvg_schedule_id": "category",
    "surplus_form": "category", "mort_table_id": "category", "lives": "category",
    "issue_age": "number", "issue_age2": "number", "sum_assured": "number", "policy_term": "number",
    "prem_term": "number", "rating_factor": "number", "duration_y": "number",
    "issue_date": "date",
}
# The placeholders of an absent second life, by column: given as missing values, as empty text.
PLACEHOLDERS = {"smoker2": "-", "issue_age2": "0"}


def model_point_table(content: bytes) -> ModelPointTable:
    """The model point table of a state from the bytes of ``model_point_table.csv``.

    The columns stand as in the file, with ``policy_id`` moved to the front, each with its kind of
    :data:`COLUMN_KINDS`; every value is the text of the file, and a placeholder of :data:`PLACEHOLDERS`
    is given as the missing value, the empty text. A blank line is skipped.
    Raises a ``RuntimeError`` for a column without a kind, for a table without ``policy_id``, and for a
    row with another number of fields than the header.
    """
    rows = [row for row in csv.reader(io.StringIO(content.decode("utf-8"), newline="")) if row]
    if not rows:
        raise RuntimeError(f"{MODEL_POINT_PATH} holds no header")
    header, body = rows[0], rows[1:]
    if MODEL_POINT_ID_COLUMN not in header:
        raise RuntimeError(f"{MODEL_POINT_PATH} holds no column {MODEL_POINT_ID_COLUMN}")
    undeclared = [name for name in header if name not in COLUMN_KINDS]
    if undeclared:
        raise RuntimeError(f"{MODEL_POINT_PATH} holds the column {undeclared[0]!r}, for which the reference model "
                           "declares no kind")
    order = [header.index(MODEL_POINT_ID_COLUMN)] + [i for i, name in enumerate(header)
                                                    if name != MODEL_POINT_ID_COLUMN]
    for number, row in enumerate(body, start=2):
        if len(row) != len(header):
            raise RuntimeError(f"the row {number} of {MODEL_POINT_PATH} holds {len(row)} fields, its header "
                               f"{len(header)}")
    columns = tuple(TableColumn(header[i], COLUMN_KINDS[header[i]]) for i in order)
    values = tuple(tuple("" if PLACEHOLDERS.get(header[i]) == row[i] else row[i] for i in order) for row in body)
    return ModelPointTable(MODEL_POINT_TABLE, columns, values)


# --- the history ----------------------------------------------------------------------


def path_class(path: str) -> str | None:
    """The class of a path of the repository: ``data``, ``parameter``, ``code``, or none."""
    if path == MODEL_POINT_PATH:
        return "data"
    if path.startswith(f"{PRODUCT_FOLDER}/{MODEL_NAME}/"):
        return "code"
    folder, _, name = path.rpartition("/")
    if folder == PRODUCT_FOLDER and name.endswith(".csv"):
        return "parameter"
    return None


def _require_commit(clone: Path, revision: str) -> None:
    with _reading(clone, f"The clone at {clone} holds no object {revision}.") as repository:
        _commit_object(repository.object_store, clone, revision)


def _refuse_cut_off_history(clone: Path) -> None:
    """A shallow clone lacks parents, so its main line would end early and look unrelated."""
    with _reading(clone, f"The clone at {clone} cannot be read.") as repository:
        shallow = (Path(repository.commondir()) / "shallow").exists()
    if shallow:
        raise UsageError(f"the history of the clone at {clone} is cut off (a shallow clone); the history "
                         "between two revisions is read from a complete clone. Complete it with: "
                         f"git -C {clone} fetch --unshallow")


def main_line(clone: Path, revision: str) -> list[str]:
    """The first-parent chain of a commit, the commit itself first."""
    hashes = []
    with _reading(clone, f"The history of the commit {revision} cannot be read from {clone}.") as repository:
        store, current = repository.object_store, revision.encode("ascii")
        while current is not None:
            hashes.append(current.decode("ascii"))
            parents = store[current].parents
            current = parents[0] if parents else None
    return hashes


def touched_paths(clone: Path, parent: str, revision: str) -> list[str]:
    """The paths that differ between a commit and its first parent, sorted.

    Renames are not detected: a moved file is listed with its old and its new path. A
    submodule entry counts like a file.
    """
    refusal = f"The difference of the commit {revision} to its first parent cannot be read from {clone}."
    with _reading(clone, refusal) as repository:
        store = repository.object_store
        trees = [store[name.encode("ascii")].tree for name in (parent, revision)]
        # A path whose type changes may come as a deletion and an addition: it is listed once.
        paths = {entry.path for change in tree_changes(store, *trees)
                 for entry in (change.old, change.new) if entry is not None and entry.path is not None}
    return sorted(raw.decode("utf-8", "replace") for raw in paths)


def changed_classes(clone: Path, parent: str, revision: str) -> frozenset[str]:
    """The classes of the paths whose bytes differ between a commit and its first parent.

    The difference is read as :func:`touched_paths` reads it, without rename detection. A path both
    commits hold with the same blob, as after a change of its mode alone, is touched and not counted.
    No tree is read as a run restores it, so an entry that is no regular file is not refused.
    """
    refusal = f"The difference of the commit {revision} to its first parent cannot be read from {clone}."
    with _reading(clone, refusal) as repository:
        store = repository.object_store
        trees = [store[name.encode("ascii")].tree for name in (parent, revision)]
        # A path whose type changes may come as a deletion and an addition: each side is kept by its path.
        before, after = {}, {}
        for change in tree_changes(store, *trees):
            for blobs, entry in ((before, change.old), (after, change.new)):
                if entry is not None and entry.path is not None:
                    blobs[entry.path] = entry.sha
    changed = (raw.decode("utf-8", "replace") for raw in before.keys() | after.keys()
               if before.get(raw) != after.get(raw))
    return frozenset(path_class(path) for path in changed) - {None}


def log_messages(clone: Path, revisions: list[str]) -> list[str]:
    """The log message of each commit, read from the commit object.

    The message is everything after the first empty line of the object. Bytes that are not
    UTF-8 become U+FFFD; no setting of the user re-encodes or reformats the text.
    """
    if not revisions:
        return []
    messages = []
    with _reading(clone, f"The commits of the history cannot be read from {clone}.") as repository:
        for revision in revisions:
            found = _object(repository.object_store, revision)
            if found is None or found[0] != "commit":
                raise Rejection("unknown_reference", f"The clone at {clone} does not hold the commit {revision}.")
            _, separator, message = found[1].partition(b"\n\n")
            messages.append(message.decode("utf-8", "replace") if separator else "")
    return messages


def missing_release_files(files, input_files=None) -> list[str]:
    """The input files a release must hold and lacks.

    The parameter tables are looked for in ``files``, the tree of the state commit, and the
    model point table in ``input_files``, the tree of the input-data commit, or in
    ``files`` when both are one commit.
    """
    points = [] if MODEL_POINT_PATH in (files if input_files is None else input_files) else [MODEL_POINT_PATH]
    return points + [name for name in (f"{PRODUCT_FOLDER}/{table}.csv" for table in sorted(PARAMETER_TABLES))
                     if name not in files]


def file_contents(clone: Path, files: dict[str, str], paths) -> dict[str, bytes]:
    """The bytes of the files ``paths`` of a tree, by path, read from the object store.

    Neither the working tree nor an archive is used, so no line-ending setting and no export
    attribute of the clone alters a byte.
    """
    contents = {}
    with _reading(clone, f"The files of the revision cannot be read from {clone}.") as repository:
        for path in paths:
            found = _object(repository.object_store, files[path])
            if found is None or found[0] != "blob":
                raise Rejection("unknown_reference", f"The clone at {clone} does not hold the file {path} "
                                "of the revision.")
            contents[path] = found[1]
    return contents


def export_tree(clone: Path, files: dict[str, str], target: Path,
                changed: dict[str, bytes | None] | None = None) -> None:
    """Write the files of a tree into the new folder ``target``, byte for byte.

    ``changed`` holds the content of the files that differ from the tree, by path, ``None`` for a
    file that is not written; a folder without a file is not created.
    """
    changed = changed or {}
    kept = [path for path in files if path not in changed]
    paths = sorted(kept + [path for path, content in changed.items() if content is not None])
    target = target.resolve()
    for path in paths:  # on Windows a path such as ``D:/x`` leaves the folder it is joined to
        if target not in target.joinpath(*path.split("/")).resolve().parents:
            raise Rejection("unknown_reference", f"The revision holds {path}, which is not a path "
                            "inside the restored state.")
    contents = {**file_contents(clone, files, sorted(kept)), **changed}
    for path in paths:
        file = target.joinpath(*path.split("/"))
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(contents[path])


def _plain(value):
    """A numpy or pandas scalar as a plain JSON value."""
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        return float(value)
    if isinstance(value, str):
        return str(value)
    raise TypeError(f"not a scalar parameter value: {value!r}")


class FormulaError(Exception):
    """A formula of the model raised while the state is read: the cause and the formula, on one line.

    It stands for a modelx ``FormulaError``, whose message spans many lines and ends with
    the source code of the formula; the run writes the last line of a message.
    """


def formula_error(error: Exception) -> FormulaError | None:
    """The one-line form of a modelx ``FormulaError``: ``<cause line> in <formula>``.

    The cause is the line after the first one; the formula is that of the last entry of
    the formula traceback, the innermost one, which raised. ``None`` when the message has
    not this form.
    """
    lines = str(error).splitlines()
    try:
        cause = lines[1].strip()
        start = lines.index("Formula traceback:") + 1
    except (IndexError, ValueError):
        return None
    entries = []
    for line in lines[start:]:
        if not line.strip():
            break
        entries.append(line.strip())
    match = re.fullmatch(r"\d+: (?P<formula>.+), line \d+", entries[-1]) if entries else None
    if not cause or match is None:
        return None
    return FormulaError(f"{cause} in {match['formula']}")


@contextmanager
def _readable_formula_errors():
    """Re-raise a modelx ``FormulaError`` as a :class:`FormulaError` with a one-line message."""
    try:
        yield
    except mx_errors.FormulaError as error:
        readable = formula_error(error)
        if readable is None:
            raise
        raise readable from error


def _exported_formula(exc: Exception, package: str, projection, index: int) -> str | None:
    """The formula of the exported model that raised ``exc``, as modelx names it in a formula
    traceback: ``RLV_DE_S.Projection[16].sex()`` or ``RLV_DE_S.Projection[16].lapse_rate(t=3)``.

    It is the innermost frame of the traceback that runs an exported formula, a method
    ``_f_<name>`` of a space of ``package``; a frame of a library it calls does not count.
    ``[index]`` follows the space when it is ``projection``, the item space of the point.
    ``None`` when no frame runs an exported formula.
    """
    found = None
    traceback_entry = exc.__traceback__
    while traceback_entry is not None:
        frame = traceback_entry.tb_frame
        owner = frame.f_locals.get("self")
        if (frame.f_code.co_name.startswith("_f_") and owner is not None
                and type(owner).__module__.partition(".")[0] == package):
            found = frame
        traceback_entry = traceback_entry.tb_next
    if found is None:
        return None
    code, owner = found.f_code, found.f_locals["self"]
    arguments = ", ".join(f"{name}={found.f_locals.get(name)}" for name in code.co_varnames[1:code.co_argcount])
    space = f"{MODEL_NAME}.{owner._name}" + (f"[{index}]" if owner is projection else "")
    return f"{space}.{code.co_name[len('_f_'):]}({arguments})"


def _form_failure(output: str, exc: Exception) -> ModelPointFailure:
    """The failure of ``output`` whose value does not have the expected form."""
    return ModelPointFailure(f"{output} has not the expected form: {type(exc).__name__}")


def _is_scalar(value) -> bool:
    return isinstance(value, (bool, int, float, str, np.bool_, np.integer, np.floating))


def _export_module_name() -> str:
    """A module name of its own for one import of an exported package."""
    return f"_deltarecon_export_{uuid.uuid4().hex}"


def _read_model(product: Path):
    """The modelx model of the product folder ``product``, its formula errors made readable."""
    with _readable_formula_errors():
        return mx.read_model(product / MODEL_NAME)


def _load_package(package: Path, name: str):
    """The model of the exported package ``package``, imported as the module ``name``."""
    spec = importlib.util.spec_from_file_location(name, package / "__init__.py",
                                                  submodule_search_locations=[str(package)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module.mx_model


@contextmanager
def _import_exported(package: Path):
    """The model of the exported package ``package``, imported under a name of its own. Its
    modules leave ``sys.modules`` when the block ends."""
    name = _export_module_name()
    try:
        yield _load_package(package, name)
    finally:
        for loaded in [key for key in sys.modules if key == name or key.startswith(f"{name}.")]:
            del sys.modules[loaded]


@contextmanager
def _exported(model, product: Path, cached: Path | None = None, keep: Path | None = None):
    """The model exported into ``product`` and imported under a name of its own.

    The package lies directly in the product folder, because the exported model reads its
    tables from the folder above its own. Its modules leave ``sys.modules`` when the block
    ends. ``cached`` is a package exported before for the same product folder: it is copied
    instead of exporting the model. ``keep`` is a new folder the fresh export is copied to
    before it is imported, so that the copy holds no ``__pycache__``.
    """
    package = product / EXPORT_FOLDER
    if cached is not None:
        shutil.copytree(cached, package)
    else:
        mx.export_model(model, package)
        if keep is not None:
            shutil.copytree(package, keep)
    with _import_exported(package) as exported:
        yield exported


# The session of a worker process, set once by ``_start_worker``.
_worker_session = None


def _start_worker(state: str, path: str) -> None:
    """Open the restored state ``state`` in a worker process for the computation path ``path``.

    On ``export`` the worker imports the package the parent has exported into the state; on
    ``modelx`` it reads the model of the state. Nothing is exported and nothing is written.
    """
    global _worker_session
    product = Path(state) / PRODUCT_FOLDER
    if path == "modelx":
        _worker_session = ReferenceModelSession(_read_model(product))
    else:
        exported = _load_package(product / EXPORT_FOLDER, _export_module_name())
        _worker_session = ReferenceModelSession(None, exported)


def _project_in_worker(item: tuple) -> tuple[str, object]:
    """One point in a worker, ``item`` being ``(projector, index, *arguments)``: the session method that
    projects a row, the row, and its further arguments. ``("ok", periods)`` or ``("failed", message)``."""
    projector, *arguments = item
    return worker_outcome(getattr(_worker_session, projector), *arguments)


class ReferenceModelSession:
    time_basis = TIME_BASIS
    quantities = [(name, unit) for name, unit, _, _ in QUANTITIES]

    def __init__(self, model, computing=None, workers: int = 1, state: Path | None = None):
        """``model`` is the modelx model; ``computing`` the model the points are projected
        through: the exported one on the path ``export``, ``model`` itself on ``modelx``.

        ``project_many`` and ``project_target`` project the points in ``workers`` worker processes
        that open the restored state ``state``; without a state, or with one worker, they project
        them here.
        """
        self._model = model
        self._workers, self._state = workers, state
        self._path = "modelx" if computing is None else "export"
        self._computing = model if computing is None else computing
        # The top-level module of the exported package; its formulas name a failure.
        self._package = None if computing is None else type(computing).__module__.partition(".")[0]
        self._table = None

    def _failure(self, output: str, exc: Exception, projection, index: int) -> str:
        """The one-line message of ``output`` that raised ``exc`` while the point ``index`` was
        projected: ``<output> raised <Kind>: <cause> in <formula>``, see "Failed model points".

        The formula of a modelx ``FormulaError`` is read by :func:`formula_error`. Under the
        export it is the innermost frame of an exported formula, named as modelx names it.
        Without a formula the form is ``<output> raised <Kind>: <last line of the message>``.
        """
        readable = formula_error(exc) if isinstance(exc, mx_errors.FormulaError) else None
        if readable is None and self._package is not None:
            formula = _exported_formula(exc, self._package, projection, index)
            if formula is not None:
                cause = "".join(traceback.format_exception_only(exc)).splitlines()[0].strip()
                readable = f"{cause} in {formula}"
        if readable is not None:
            return f"{output} raised {readable}"
        reason = str(exc).strip().splitlines()
        return f"{output} raised {type(exc).__name__}" + (f": {reason[-1]}" if reason else "")

    @contextmanager
    def _projection(self, index: int, output: str):
        """The projection of the point of row ``index``. When ``Projection[index]`` raises, the
        failure names ``output``. The point's ItemSpace is released when the block ends, also
        after a failure: a run would otherwise keep one per point alive (memory per run)."""
        try:
            try:
                projection = self._computing.Projection[index]
            except Exception as exc:  # a modelx FormulaError wraps the cause
                raise ModelPointFailure(self._failure(output, exc, None, index)) from None
            yield projection
        finally:
            with suppress(KeyError):  # absent when Projection[index] raised
                del self._computing.Projection[index]

    def _points(self):
        if self._table is None:
            self._table = self._model.Data.model_point_table()
        return self._table

    def model_point_ids(self) -> list[str]:
        with _readable_formula_errors():
            return [str(value) for value in self._points()[MODEL_POINT_ID_COLUMN]]

    def project(self, model_point_id: str) -> list[tuple[int, list[float]]]:
        return self._project_index(self._index(model_point_id))

    def project_many(self, model_point_ids: list[str]) -> list:
        """The outcome of each id in the given order: its periods or its :class:`ModelPointFailure`.

        The parent maps each id to its row; the workers project by row and return the periods
        or the message of a failure, so a message is the same on every worker count.
        """
        return self._project_rows(model_point_ids, "_project_index")

    def project_target(self, model_point_ids: list[str], quantities: list[str],
                       periods: tuple[int, int] | None) -> list:
        """The outcome of each id in the given order: the periods of its target window, with one value
        per name of ``quantities``, or its :class:`ModelPointFailure`; see "Target-only runs"."""
        return self._project_rows(model_point_ids, "_project_target_index", tuple(quantities),
                                  None if periods is None else tuple(periods))

    def _project_rows(self, model_point_ids: list[str], projector: str, *arguments) -> list:
        """The outcome of each id in the given order through the method ``projector``, called with the
        row of the id and ``arguments``, here or in the worker processes."""
        outcomes, rows = {}, {}
        for model_point_id in dict.fromkeys(model_point_ids):
            try:
                rows[model_point_id] = self._index(model_point_id)
            except ModelPointFailure as failure:
                outcomes[model_point_id] = failure
        if self._workers <= 1 or len(rows) <= 1 or self._state is None:
            for model_point_id, index in rows.items():
                interruption.check()  # modelx takes Ctrl+C for an error of a formula, which fails the point before
                try:
                    outcomes[model_point_id] = getattr(self, projector)(index, *arguments)
                except ModelPointFailure as failure:
                    outcomes[model_point_id] = failure
        else:
            results = ordered_map(_start_worker, (str(self._state), self._path), _project_in_worker,
                                  [(projector, index, *arguments) for index in rows.values()], self._workers,
                                  preload=[__name__])
            for model_point_id, result in zip(rows, results):
                outcomes[model_point_id] = from_worker_outcome(result)
        return [outcomes[model_point_id] for model_point_id in model_point_ids]

    def _project_target_index(self, index: int, quantities: tuple[str, ...],
                              periods: tuple[int, int] | None) -> list[tuple[int, list[float]]]:
        """The target window of the point of row ``index``. Raises :class:`ModelPointFailure`."""
        calls = [call for name, _, _, call in QUANTITIES if name in quantities]
        with self._projection(index, "Projection") as projection:
            def value(cell: str, *arguments, convert=float):
                try:
                    result = getattr(projection, cell)(*arguments)
                except Exception as exc:  # a modelx FormulaError wraps the cause
                    raise ModelPointFailure(self._failure(cell, exc, projection, index)) from None
                try:
                    return convert(result)
                except Exception as exc:
                    raise _form_failure(cell, exc) from None

            month = VALUATION_MONTH if hasattr(projection, VALUATION_MONTH) else BEFORE_RENAME
            start, end = value(month, convert=int), value("proj_len", convert=int) - 1
            first, last = target_window(TIME_BASIS, start, end, periods)
            return [(t, [value(cell, t, *arguments) for cell, *arguments in calls])
                    for t in range(first, last + 1)]

    def _index(self, model_point_id: str) -> int:
        """The row of the model point table that holds ``model_point_id``."""
        table = self._points()
        matches = table.index[table[MODEL_POINT_ID_COLUMN].astype(str) == model_point_id]
        if len(matches) != 1:
            raise ModelPointFailure(f"The model point table holds {len(matches)} rows with this id.")
        return int(matches[0])

    def _project_index(self, index: int) -> list[tuple[int, list[float]]]:
        """The periods of the point of row ``index``. Raises :class:`ModelPointFailure`."""
        with self._projection(index, "result_cf") as projection:
            try:
                frame = projection.result_cf()
            except Exception as exc:  # a modelx FormulaError wraps the cause
                raise ModelPointFailure(self._failure("result_cf", exc, projection, index)) from None
            problems = []
            for check in CHECKS:
                try:
                    if not bool(getattr(projection, check)()):
                        problems.append(f"{check} is false")
                except Exception as exc:
                    problems.append(self._failure(check, exc, projection, index))
            if problems:
                raise ModelPointFailure("; ".join(problems))
            try:
                columns = [[float(value) for value in frame[column]] for _, _, column, _ in QUANTITIES]
                periods = [int(period) for period in frame.index]
            except Exception as exc:
                raise _form_failure("result_cf", exc) from None
            return [(period, [column[row] for column in columns]) for row, period in enumerate(periods)]

    def parameters(self) -> list[dict]:
        with _readable_formula_errors():
            return self._parameters()

    def _parameters(self) -> list[dict]:
        inventory: dict[str, dict] = {}

        def add(parameter: dict) -> None:
            if parameter["name"] in inventory:
                raise RuntimeError(f"two parameters of the model have the name {parameter['name']}")
            inventory[parameter["name"]] = parameter

        for space in (self._model.Projection, self._model.Data):
            for name, value in space.refs.items():
                if not name.startswith("_") and name not in NOT_A_PARAMETER and _is_scalar(value):
                    add({"name": name, "type": "scalar", "value": _plain(value)})
        for name in PARAMETER_TABLES:
            frame = getattr(self._model.Data, name)()
            value_columns = [str(c) for c in frame.columns if c not in NOT_A_VALUE_COLUMN]
            rows = []
            for key, values in zip(frame.index, frame[value_columns].itertuples(index=False, name=None)):
                key = list(key) if isinstance(key, tuple) else [key]
                rows.append({"key": [_plain(k) for k in key], "values": [_plain(v) for v in values]})
            add({"name": name, "type": "keyed_table",
                 "key_columns": [str(c) for c in frame.index.names],
                 "value_columns": value_columns, "rows": rows})
        return [inventory[name] for name in sorted(inventory)]


class ReferenceModel:
    """The engine of the stage ``liability_cashflow``: modelx with the model ``RLV_DE_S``,
    computed through its export or through modelx, as the engine version names."""

    # The stage of the domain reference of the pack, under the pair the pack reserves for it.
    stages = {STAGE: StageDeclaration(LIABILITY_CASHFLOW, tuple(STAGE_QUANTITIES[STAGE]))}
    realisations = frozenset({changes_contract.TEXT_PATCH, changes_contract.REVISION, REVISION_ELEMENT})
    determines = DETERMINED_KINDS
    holdable = {"input_data": frozenset({"data"})}  # the model point table, the class ``data``

    def __init__(self, workers: int | None = None):
        """``workers`` is the number of worker processes of a session, see :func:`worker_count`."""
        self.workers = worker_count(workers)
        # The packages exported by this object, by the files of the product folder; see
        # "Computation paths". The folder that holds them is created on first use.
        self._exports: dict[tuple[tuple[str, str], ...], Path] = {}
        self._export_folder: tempfile.TemporaryDirectory | None = None

    def repositories_folder(self, given: Path | str | None) -> Path:
        """The folder that holds the clone: see :func:`repositories_folder`."""
        return repositories_folder(given)

    @staticmethod
    def demo_repositories(folder: Path, given: str | None) -> Path | None:
        """The repositories folder the commands of the guided quick start are given, worked out from
        the working directory before the demo changes into its folder ``folder``; ``None`` when no
        command gets ``--repositories``. Not part of the engine protocol: the demo's own question to
        the reference model.

        The folder is the given one, or the one ``DELTARECON_REPOSITORIES`` names when it is relative,
        or, when no folder ``repositories/`` holding the clone is found upward, ``repositories/`` in the
        working directory (the folder :func:`repositories_folder` falls back to); and also the clone
        folder found upward when the search upward from the resolved demo folder would find another
        clone or none (``runs`` a symbolic link to a folder elsewhere, which may hold a
        ``repositories/`` of its own). Otherwise ``None``, and each command finds the clone itself
        (upward from the demo folder, or the absolute folder the variable names)."""
        named = os.environ.get(REPOSITORIES_VARIABLE)
        if given is None and named and Path(named).is_absolute():
            return None
        found = repositories_folder(given)
        if given is None and not named and (found / CLONE_NAME).is_dir() and nearest_from(folder) == found.resolve():
            return None
        return found

    def _export_slot(self, files: dict[str, str]) -> tuple[tuple, Path | None, Path]:
        """The key of the product folder of ``files``, the package exported for it before (or
        ``None``), and the folder a new export of it is kept in."""
        key = tuple(sorted((path, blob) for path, blob in files.items()
                           if path.startswith(f"{PRODUCT_FOLDER}/")))
        if self._export_folder is None:
            self._export_folder = tempfile.TemporaryDirectory(prefix=SCRATCH_PREFIX)
        return key, self._exports.get(key), Path(self._export_folder.name) / uuid.uuid4().hex

    def _locate(self, release: dict, repositories: Path) -> tuple[Path, dict[str, str]]:
        """The clone and the files of the release state: path and blob id.

        The files are those of the state commit, with the model point table of the
        input-data commit in place of its own.
        """
        revision, input_revision = parse_identity(release)
        clone = find_clone(repositories)
        return clone, self._files(clone, revision, input_revision)

    @staticmethod
    def _files(clone: Path, revision: str, input_revision: str) -> dict[str, str]:
        files = read_tree(clone, revision)
        input_files = files if input_revision == revision else read_tree(clone, input_revision)
        if not any(path.startswith(f"{PRODUCT_FOLDER}/{MODEL_NAME}/") for path in files):
            raise Rejection("unknown_reference", f"The commit {revision} holds no model "
                            f"{PRODUCT_FOLDER}/{MODEL_NAME}.")
        missing = missing_release_files(files, input_files)
        if missing[:1] == [MODEL_POINT_PATH]:
            raise Rejection("unknown_reference", f"The commit {input_revision} lacks the release file "
                            f"{MODEL_POINT_PATH}.")
        if missing:
            raise Rejection("unknown_reference", f"The commit {revision} lacks the release file "
                            f"{', '.join(missing)}.")
        return {**files, MODEL_POINT_PATH: input_files[MODEL_POINT_PATH]}

    def state_release(self, base: dict, revision: str | None, hold, repositories: Path) -> dict:
        """The identity of the state after ``revision`` on the present engine, with the label of ``base``.

        The engine version is that of the computation path ``base`` names, see
        :func:`path_of`: a state runs on the path of the older record.
        """
        state, input_revision = recorded_identity(base)
        if revision is not None:
            state, input_revision = revision, (input_revision if "input_data" in hold else revision)
        return {"label": base["label"],
                "references": release_references(state, input_revision, release_path(base))}

    def describe(self, stage: str, label: str, revision: str, options, repositories: Path,
                 input_revision: str | None = None) -> dict:
        """The release identity of the commit ``revision`` names in the clone, on the path ``options`` names.

        ``revision`` is read as :func:`resolve_revision` reads it; ``input_revision`` is a full
        hash, used as given. The options are checked before the clone is read.
        """
        path = path_option(options)
        commit = resolve_revision(revision, repositories)
        return {"label": label, "references": release_references(commit, input_revision, path)}

    def input_revision(self, release: dict) -> str:
        """The input-data revision of a recorded identity of any engine version, see :func:`recorded_identity`."""
        return recorded_identity(release)[1]

    def resolve(self, stage: str, release: dict, repositories: Path) -> None:
        # One stage: the run admits only a stage of ``stages``, so ``stage`` selects nothing here.
        self._locate(release, repositories)

    def history(self, older: dict, newer: dict, repositories: Path) -> History:
        """The first-parent history from the state commit of ``older`` to that of ``newer``."""
        old, new = state_revision(older), state_revision(newer)
        clone = find_clone(repositories)
        _refuse_cut_off_history(clone)
        for revision in (old, new):
            _require_commit(clone, revision)
        line = main_line(clone, new)
        if old not in line:
            raise Rejection("unrelated_revisions", f"The revision {old} does not lie on the main line of "
                            f"{new}: it is not reached from it by first parents. Name the older "
                            "result first; a revision inside a merged branch is no point of the main line.")
        between = line[:line.index(old)][::-1]  # after the older commit, oldest first
        messages = log_messages(clone, between)
        revisions = []
        for parent, revision, message in zip([old] + between, between, messages):
            classes = {path_class(path) for path in touched_paths(clone, parent, revision)} - {None}
            revisions.append(Revision(revision, message, frozenset(classes)))
        return History(SOURCE, old, new, tuple(revisions))

    def stage_classes(self, stage: str, older: dict, newer: dict, repositories: Path) -> dict[str, frozenset[str]]:
        """Per revision of :meth:`history` the classes of the paths whose bytes it changes, see "History".

        The one stage uses every path that has a class, so ``stage`` selects nothing. A revision that changes
        the bytes of no such path is not named. It refuses what :meth:`history` refuses.
        """
        history = self.history(older, newer, repositories)
        clone = find_clone(repositories)
        ids = [revision.id for revision in history.revisions]
        classes = {revision: changed_classes(clone, parent, revision)
                   for parent, revision in zip([history.older] + ids, ids)}
        return {revision: changed for revision, changed in classes.items() if changed}

    def revision_files(self, stage: str, revision: str, repositories: Path) -> RevisionFiles:
        """The files the commit ``revision`` names changes against its first parent.

        ``revision`` is read as :func:`resolve_revision` reads it. A path without a class, and one whose
        bytes are the same in both commits, is left out. Both trees are read as a run restores them, so a
        commit that holds another entry than a regular file is refused with ``unknown_reference``.
        """
        clone = find_clone(repositories)
        _refuse_cut_off_history(clone)
        commit = resolve_revision(revision, repositories)
        line = main_line(clone, commit)
        if len(line) == 1:
            raise Rejection("unknown_reference", f"The commit {commit} is the first one of the history; there is no "
                            "state before it.")
        parent = line[1]
        before, after = read_tree(clone, parent), read_tree(clone, commit)
        touched = touched_paths(clone, parent, commit)
        split = [path for path in touched if path_class(path) is not None and before.get(path) != after.get(path)]
        old, new = (file_contents(clone, tree, [path for path in split if path in tree]) for tree in (before, after))
        return RevisionFiles(SOURCE, parent, commit,
                             tuple(ChangedFile(path, path_class(path), old.get(path), new.get(path)) for path in split),
                             tuple(path for path in touched if path not in split))

    def _state_files(self, stage: str, release: dict, enabled: list[dict], repositories: Path, hold,
                     identity) -> tuple[Path, dict[str, str], dict[str, bytes | None], list[dict]]:
        """The clone, the files of the state the arguments of :meth:`open` name (path and blob id), the
        content the enabled elements give (empty without an element), and the enabled text
        patches, which are applied to a written tree only.

        ``identity`` reads the state revision and the input-data revision of ``release``: :meth:`open`
        passes :func:`parse_identity`, which names this engine alone, and :meth:`model_point_tables`
        :func:`recorded_identity`, which reads the identity of any engine version. A state after a
        revision that cannot be restored raises a ``RuntimeError``: the request is accepted.
        """
        # A revision of another history source is a change this engine cannot realise (rule 11).
        foreign = [c["id"] for c in enabled
                   if c["realisation"]["type"] == changes_contract.REVISION and c["realisation"]["source"] != SOURCE]
        if foreign:
            raise Rejection("unsupported_realisation", f"The change {foreign[0]} is a revision of another history "
                            f"source than {SOURCE}, which the reference model cannot realise.", change_ids=foreign)
        revision, input_revision = identity(release)
        clone = find_clone(repositories)
        files = self._files(clone, revision, input_revision)
        revisions = [c["realisation"]["revision"] for c in enabled
                     if c["realisation"]["type"] == changes_contract.REVISION]
        patches = [c for c in enabled if c["realisation"]["type"] == changes_contract.TEXT_PATCH]

        def base_content(name: str) -> bytes | None:
            return file_contents(clone, files, [name])[name] if name in files else None

        # The content of the files the enabled elements touch; empty without an element.
        changed = subset_contents(enabled, SOURCE, lambda name: self.revision_files(stage, name, repositories),
                                  base_content)
        if revisions:  # the state after the last enabled revision; the request's state is the base
            last = revisions[-1]
            try:
                files = self._files(clone, last, input_revision if "input_data" in hold else last)
            except Rejection as rejection:  # the request is accepted; the state cannot be restored
                raise RuntimeError(rejection.message) from None
        return clone, files, changed, patches

    def model_point_tables(self, stage: str, release: dict, enabled: list[dict], manifest_dir: Path | None,
                           repositories: Path, hold=frozenset()) -> tuple[ModelPointTable, ...]:
        """The model point table of the state :meth:`open` restores for the same arguments; see "Model point
        tables". The identity is read as :func:`recorded_identity` reads it, so a release recorded by any
        engine version is read. No model is read. With text patches the tree is written to a scratch folder
        and patched, as :meth:`open` does, and the table is read from there; otherwise from the object store,
        or from the content the enabled elements give it."""
        clone, files, changed, patches = self._state_files(stage, release, enabled, repositories, hold,
                                                           recorded_identity)
        if patches:
            with tempfile.TemporaryDirectory(prefix=SCRATCH_PREFIX) as scratch:
                state = Path(scratch) / CLONE_NAME
                state.mkdir()
                export_tree(clone, files, state, changed)
                changes_contract.apply_changes(state, patches, manifest_dir)
                table = state.joinpath(*MODEL_POINT_PATH.split("/"))
                content = table.read_bytes() if table.is_file() else None
        elif MODEL_POINT_PATH in changed:
            content = changed[MODEL_POINT_PATH]
        else:
            content = file_contents(clone, files, [MODEL_POINT_PATH])[MODEL_POINT_PATH]
        if content is None:
            raise RuntimeError(f"the state holds no {MODEL_POINT_PATH}")
        return (model_point_table(content),)

    @contextmanager
    def open(self, stage: str, release: dict, enabled: list[dict], manifest_dir: Path | None,
             repositories: Path, hold=frozenset()):
        clone, files, changed, patches = self._state_files(stage, release, enabled, repositories, hold,
                                                           parse_identity)
        path = release_path(release)
        with tempfile.TemporaryDirectory(prefix=SCRATCH_PREFIX) as scratch:
            state = Path(scratch) / CLONE_NAME
            state.mkdir()
            # The model point table of the input-data commit lies over the restored tree, and the
            # content the enabled elements give over both.
            export_tree(clone, files, state, changed)
            if patches:
                changes_contract.apply_changes(state, patches, manifest_dir)
            model = _read_model(state / PRODUCT_FOLDER)
            try:
                if path == "modelx":
                    yield ReferenceModelSession(model, workers=self.workers, state=state)
                else:
                    # No fallback: an export or an import that fails ends the run with an error. The
                    # package of an unpatched product folder is exported once per engine object; one with
                    # text patches or elements is exported anew, neither cached nor kept.
                    key, cached, keep = (None, None, None) if patches or changed else self._export_slot(files)
                    with _exported(model, state / PRODUCT_FOLDER, cached,
                                   keep if cached is None else None) as exported:
                        if key is not None and cached is None:
                            self._exports[key] = keep
                        yield ReferenceModelSession(model, exported, self.workers, state)
            finally:
                model.close()
