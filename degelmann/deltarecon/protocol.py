"""The protocol between the core and a calculation engine, and the types an engine needs.

This module uses the standard library alone, so that an engine can import it without
loading the core (no jsonschema, no modelx). The core modules import these names from here;
:mod:`degelmann.deltarecon.run`, :mod:`degelmann.deltarecon.documents` and
:mod:`degelmann.deltarecon.errors` re-export them, so each name is one class wherever it is
imported from.
"""
from __future__ import annotations

import copyreg
import io
import json
import pickle
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import ContextManager, Mapping, Protocol

# An engine restores a release into a folder of the system's temporary folder whose name
# starts with this prefix. A message of the outcome ``error`` names it ``<scratch>``.
SCRATCH_PREFIX = "deltarecon-"


def encodable(text: str) -> str:
    """``text`` as a document can hold it: a character that UTF-8 cannot encode, as Python reads one from the name
    of a file that is not UTF-8, as its escape, for example ``\\udce9``."""
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def error_text(error: BaseException) -> str:
    """The text of an exception as a document can hold it, ``""`` when its class raises while it words it."""
    try:
        return encodable(str(error))
    except Exception:  # noqa: BLE001  (whatever the class of an engine raises)
        return ""


def base_of(error: BaseException) -> type:
    """The class of this module that a report of an engine is of; for any other error ``RuntimeError``, and
    ``BaseException`` for one that is no ``Exception``, such as a ``SystemExit``."""
    return next((kind for kind in type(error).__mro__ if kind.__module__ == __name__),
                RuntimeError if isinstance(error, Exception) else BaseException)


class _Whole(pickle.Pickler):
    """Takes every report in a value with all that it holds. Were each taken in its parts, as it is by any other
    pickler, two that lead to each other would be taken without end."""

    def reducer_override(self, value):
        if isinstance(value, _Report):
            return copyreg.__newobj__, (type(value), *value.args), vars(value)  # not through ``__init__``
        return NotImplemented


def _pickled(value) -> bytes:
    """``value`` by itself, ``b""`` where pickle refuses it."""
    file = io.BytesIO()
    try:
        _Whole(file).dump(value)
    except Exception:  # noqa: BLE001  (whatever a class raises that does not travel)
        return b""
    return file.getvalue()


def members_of(error: BaseException) -> dict:
    """What the core reads of a rejection, its diagnostic, under the names it has in ``Rejection`` and as JSON holds it:
    the process it goes to may not know the class of a text. ``{}`` for any other error, and where the method of the
    rejection fails; in the command it may know more, or fails as well."""
    if not isinstance(error, Rejection):
        return {}
    try:
        return {"model_point_ids": [], "change_ids": []} | json.loads(json.dumps(error.diagnostic()))
    except Exception:  # noqa: BLE001  (whatever the method of the engine raises)
        return {}


def _rebuilt(base: type, text: str, members: dict, cause: str | None, kind: bytes, arguments: bytes,
             attributes: list[bytes]) -> Exception:
    """A report in the process it has come to, with the attributes that can be loaded there: of its class where that
    gives it its text and its diagnostic, from its arguments or from this text, else of the class ``base`` of this
    module. For the error it came from, which its class may name, it has one with the text ``cause``."""
    held = {}
    for attribute in attributes:
        with suppress(Exception):  # whatever a class raises that is not rebuilt
            held.update(pickle.loads(attribute))
    for taken in (arguments, pickle.dumps((text,))):
        with suppress(Exception):
            report = copyreg.__newobj__(pickle.loads(kind), *pickle.loads(taken))  # not through ``__init__``
            vars(report).update(held)
            if cause is not None:
                report.__cause__ = RuntimeError(cause)
            # Its name may stand for a class of another kind here, where a worker has this package of another state.
            if isinstance(report, base) and error_text(report) == text and members in ({}, members_of(report)):
                return report
    report = base.__new__(base, text)
    vars(report).update(held | members)
    return report


class _Report(Exception):
    """What an engine reports to the core by an exception of its own kind. It arrives as that kind, with its text and
    its diagnostic, also when a worker process raises it or returns it, whatever its class takes and whatever it holds:
    it travels in parts, and what cannot be loaded where it arrives is left out. One that a call returns, and whose
    class has a ``__reduce__`` of its own, travels as that says."""

    def __reduce__(self):
        cause = self.__cause__
        return _rebuilt, (base_of(self), error_text(self), members_of(self),
                          None if cause is None else error_text(cause), _pickled(type(self)), _pickled(self.args),
                          [_pickled({name: value}) for name, value in vars(self).items()])


class Rejection(_Report):
    """A broken rule of the contracts, with the diagnostic it leads to."""

    def __init__(self, code: str, message: str, *, model_point_ids=None, change_ids=None):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.model_point_ids = list(model_point_ids or [])
        self.change_ids = list(change_ids or [])

    def diagnostic(self) -> dict:
        entry = {"code": self.code, "message": encodable(self.message)}
        if self.model_point_ids:
            entry["model_point_ids"] = self.model_point_ids
        if self.change_ids:
            entry["change_ids"] = self.change_ids
        return entry


class UsageError(_Report):
    """The procedure cannot start because of how it was called.

    A file or folder it reads is missing or unreadable, or an input it reads is not of the kind
    it takes (such as a tolerance file that violates its schema, or a recorded run with enabled
    changes where a run without one is required); a request it is about to write, such as a
    state request a walk or a search builds, would violate its schema; an output exists already;
    a number of workers is not a whole number of at least 1; a switch is given without the
    switch or the value it needs; an option has a value it does not take; the engine a command
    selects cannot be loaded or called, or does not offer the operation the command needs; a
    revision, or every one of a span, yields no element; a revision yields one no manifest can hold;
    the elements of a span do not give its newer state, or are not sure to; or the history of a clone
    is cut off. It writes no document and is not a :class:`Rejection`.
    """


class ModelPointFailure(_Report):
    """The engine could not calculate one model point."""


class Session(Protocol):
    """One release state, opened for a run."""

    time_basis: str
    quantities: list[tuple[str, str]]  # name and unit, in export column order

    def model_point_ids(self) -> list[str]:
        """The public id of every model point of the release state, repeats included."""

    def project(self, model_point_id: str) -> list[tuple[int, list[float]]]:
        """The periods of one model point with one value per quantity.

        Raises :class:`ModelPointFailure` when the model point cannot be calculated. A
        :class:`Rejection` rejects the request, and a :class:`UsageError` ends the command. Any other
        exception ends the run with the outcome ``error``, as one of :meth:`Engine.open` does.
        """

    # A session may also offer ``project_many(model_point_ids)``: the outcome of each id in
    # the given order, its periods as ``project`` returns them or the ModelPointFailure that
    # ``project`` would raise. An exception it raises, also while its outcomes are read, means
    # what it means in ``project``, but for a ModelPointFailure: as an outcome it fails its model
    # point, raised by the call it names none and ends the run with the outcome ``error``. A
    # session without it is projected point by point through ``project``.
    #
    # A session that computes a target offers ``project_target(model_point_ids, quantities,
    # periods)``: ``quantities`` are names the session declares, in its declared order, and
    # ``periods`` is ``(first, last)`` in projection periods or ``None``. The outcome of each id
    # in the given order is a ModelPointFailure or the periods of its target window, with one
    # value per name of ``quantities``: from the period of its valuation date s plus ``first`` to
    # the lesser of s plus ``last`` and its last period, or every period without ``periods``. A
    # point whose window is empty has no period. No model check is evaluated: a point fails only
    # when a target value cannot be calculated. An exception it raises means what it means in
    # ``project_many``. A session without it cannot run a target.

    def parameters(self) -> list[dict]:
        """The parameter inventory of the release state, in the form of the run record.

        The order of the parameters and of the rows of a keyed table carries no meaning.
        """


@dataclass(frozen=True)
class DomainReference:
    """The domain reference of a stage, by its label: what the quantities, their units and signs,
    and the time basis of the stage mean. Both members are opaque non-empty strings; ``version``
    changes only when the text of the reference changes meaning."""

    id: str
    version: str


# The domain reference of ``liability_cashflow`` as published in version 3 of the contract pack,
# ``contracts/v3/domain/liability_cashflow.md``. The pair is reserved for that text.
LIABILITY_CASHFLOW = DomainReference("liability_cashflow", "3")


@dataclass(frozen=True)
class StageDeclaration:
    """A stage an engine declares: its domain reference and the quantity names that reference
    defines, in domain order."""

    domain_reference: DomainReference
    quantities: tuple[str, ...]


@dataclass(frozen=True)
class Revision:
    """One revision on the main line of a history, as an engine reports it."""

    id: str                 # the full identifier of the revision
    message: str            # its log message as written; it may be empty
    classes: frozenset[str]  # the classes of the paths it touches: data, parameter, code


@dataclass(frozen=True)
class History:
    """The history between two release identities."""

    # The kind of history, a lower-case identifier: ``git``, whose main line follows first parents,
    # or a source the engine names, whose main line it defines.
    source: str
    older: str                 # the identifier of the older revision
    newer: str                 # the identifier of the newer revision
    revisions: tuple[Revision, ...]  # the main line after ``older`` up to ``newer``, oldest first


@dataclass(frozen=True)
class ChangedFile:
    """One file a revision adds, deletes, or alters, with its bytes on both sides."""

    path: str             # with forward slashes, relative to the root of the history
    change_class: str     # the class of the path: data, parameter, or code
    before: bytes | None  # the bytes before the revision, ``None`` for a file it adds
    after: bytes | None   # the bytes after the revision, ``None`` for a file it deletes


@dataclass(frozen=True)
class RevisionFiles:
    """What one revision changes against the revision before it on the main line."""

    source: str                      # the kind of history, as in :class:`History`
    before: str                      # the full identifier of the revision before
    revision: str                    # the full identifier of the revision
    files: tuple[ChangedFile, ...]   # the changed files the engine uses for the stage, each path once
    # The other paths the revision touches: without a class, not used for the stage, or with the
    # same bytes on both sides, as when only the mode of a file changed.
    left_out: tuple[str, ...]


@dataclass(frozen=True)
class TableColumn:
    """One column of a model point table, with the kind the engine declares for it."""

    name: str
    # ``category``, ``number``, ``date``, or ``key``. A key column is never an attribute; the other
    # three are attributes of the model points. An engine that wants a comparison broken down by the
    # values of a key gives them once more in a second column: a ``category`` under a name of its own,
    # directly behind the key column, with the text of the key in every row. Nothing marks such a column,
    # so no command checks its place or its texts. Which kind a column has is the engine's statement per
    # table, fixed when its adapter is built.
    kind: str


@dataclass(frozen=True)
class ModelPointTable:
    """One table of the model points of a release state, as the state holds it.

    Each row of ``rows`` is a tuple of one value per column, in column order, as text as it stands
    in the source; an empty text is a missing value, and the engine gives a placeholder of an absent
    value as one. An engine may give a number of a ``number`` column in the reader grammar of the
    number format instead of its text in the source, when the decimal value stays the same, such as
    ``0.50`` for ``.50``. The first column of the first table is a key column that holds the model point
    id, the one under which the run names the model point; an engine may build it from several values of
    its source, such as a folder, a location, and a factor. Every other value stays the text of its
    source; the core reads no source and compares nothing with it.
    A further table names in ``links`` the key columns, which the first table also has, by which its
    rows belong to a model point: a row belongs to every model point whose values in these columns are
    the row's.

    The engine gives every row the source holds, also one that breaks reader rule 21 or 22 of
    ``contracts/v3/run.md``. Three things hold only for the rows that belong to a model point of the
    run whose state is read: each id stands once, a number is text under the reader grammar of the
    number format, such as ``35``, ``0.5``, or ``2e3``, and a date is ``YYYY-MM-DD`` of the Gregorian
    calendar in the years 0001 to 9999. The core refuses a table in which such a row breaks one of them. It
    leaves out every other row that does, and a row of the first table without a model point id
    (:func:`degelmann.deltarecon.attributes.check_tables`).
    """

    name: str                            # a lower-case identifier, the name of its file
    columns: tuple[TableColumn, ...]
    rows: tuple[tuple[str, ...], ...]
    links: tuple[str, ...] = ()           # empty for the first table


class Engine(Protocol):
    """A calculation engine behind the run contract.

    The command line loads the engine class from ``--engine <module>:<class>``, else from the
    environment variable ``DELTARECON_ENGINE``, else it takes
    ``degelmann.deltarecon.engines.reference_model:ReferenceModel``, and calls the class with
    the worker count alone: ``cls()`` when the command is given no ``--workers``, so the engine
    takes its count from the environment itself; ``cls(N)`` with ``--workers N``; and ``cls(1)``
    for ``request``, ``derive``, ``elements``, ``model-points``, and ``breakdown``, which project no
    model point. The core does not
    read ``DELTARECON_WORKERS``. An engine that has no use for workers accepts the argument and
    ignores it.

    ``request`` writes the release identity :meth:`describe` gives for the revision and the engine
    options it is given, and checks it through :meth:`resolve` before anything is written.
    ``regression``, and ``request`` with ``--input-data-from``, describe their release with
    :meth:`describe`, given the input revision :meth:`input_revision` reads from the release
    identity of the recorded run. ``elements`` with ``--older`` and ``--newer`` describes both
    revisions, without an engine option, and passes the two identities to :meth:`history`.

    Every command that reads a release asks :meth:`repositories_folder` for the folder that holds
    what the engine restores a release from, given ``--repositories`` or the library argument, and
    passes the folder it returns to the other operations. The core looks up no folder itself, so
    each engine finds its own history.

    Three operations are optional, all described at the end of this class. ``revision_files``: an
    engine offers it together with the realisation type ``revision_element``, and ``elements`` then
    splits a revision, or every revision between two states, into changes a run can enable one by
    one. ``model_point_tables``: with it ``model-points`` writes the model point tables of a recorded
    run, and ``breakdown`` breaks a comparison down by the attributes of its model points.
    ``stage_classes``: with it ``walk`` and ``search`` name, for each kind they hold, the revisions
    that change a path the stage uses. An engine without one of them works with every other command,
    and ``walk`` and ``search`` work without ``stage_classes``.
    """

    # Each stage the engine supports, with its declaration: the domain reference the engine names
    # for it and the quantity names of that reference in domain order. The core admits a request
    # of a stage named here alone, checks the names a session declares against the declared
    # quantities (rule 7 of the run contract), and writes the domain reference into every response
    # of the stage. A comparison checks no list of its own: both sides name the same stage, domain
    # reference, and quantities. Walk, search, regression, and replay refuse a record whose domain
    # reference differs from the one declared here for its stage.
    stages: Mapping[str, StageDeclaration]
    realisations: frozenset[str]  # the realisation types of a change the engine can apply
    determines: frozenset[str]    # the kinds of release reference one revision fixes
    # The kinds the engine can hold at the release of a request while revisions are enabled,
    # each with the classes of the paths that carry it, for example ``input_data``: ``data``.
    holdable: Mapping[str, frozenset[str]]

    def repositories_folder(self, given: Path | str | None) -> Path:
        """The folder that holds what the engine restores a release from.

        ``given`` is the folder ``--repositories`` or the library argument names, ``None`` when
        absent; without it the engine takes its own default. Nothing is read beyond the lookup,
        and the folder need not exist.
        """

    def resolve(self, stage: str, release: dict, repositories: Path) -> None:
        """Check that the release identity names a state of the stage ``stage`` the engine can restore.

        ``stage`` is the stage of the request, one of ``stages``.

        ``repositories`` is the folder that holds what the engine restores a release from,
        for example local clones. Nothing is restored and nothing is written.

        Raises a :class:`Rejection` with ``unknown_reference`` when the references cannot
        be resolved.
        """

    def describe(self, stage: str, label: str, revision: str, options: Mapping[str, str], repositories: Path,
                 input_revision: str | None = None) -> dict:
        """The release identity of the run contract for the revision ``revision`` of the stage ``stage``.

        The result is ``{"label": label, "references": [...]}``: the complete set of references
        that names the state of ``revision``, as :meth:`resolve` reads it. How ``revision`` is
        named is the engine's matter, for example a hash, a branch, a tag, or ``HEAD``.
        ``input_revision``, when given, is the identifier of a revision as a recorded release
        identity holds it, taken as given and not resolved again; the input data is then that
        of this revision. ``options`` are the engine options of the command line, by key, for
        example a computation path.

        Nothing is restored and nothing is written. Raises a :class:`UsageError` for an option
        the engine does not take, a key or a value, before it reads the revision, and a
        :class:`Rejection` with ``unknown_reference`` when ``revision`` names nothing.
        """

    def input_revision(self, release: dict) -> str:
        """The identifier of the revision the recorded release identity ``release`` takes its input data from.

        ``release`` is a recorded release identity of any engine version or computation path.
        The result is the identifier in the form :meth:`describe` takes for ``input_revision``.
        Nothing is restored and nothing is written. Raises a :class:`Rejection` with
        ``unknown_reference`` when ``release`` names no state the engine can read.
        """

    def open(self, stage: str, release: dict, enabled: list[dict], manifest_dir: Path | None,
             repositories: Path, hold: frozenset[str] = frozenset()) -> ContextManager[Session]:
        """Restore the release state of the stage ``stage``, apply the enabled changes, and open it for reading.

        ``stage`` is the stage of the request, one of ``stages``.

        ``enabled`` holds the enabled changes in application order; every one has a
        realisation type the engine declares. ``manifest_dir`` is the folder of the change
        manifest, which the paths of its artifacts are relative to; it is ``None`` when no
        change is enabled. What ``repositories`` holds is never altered. A scratch folder
        is created in the system's temporary folder with a name that starts with
        :data:`SCRATCH_PREFIX`.

        For changes of the type ``revision`` the engine restores the state after the last
        enabled revision. ``hold`` names the kinds of release reference it then takes from
        ``release`` instead of from that revision; each is a kind of ``holdable``.

        For changes of the type ``revision_element``, which only an engine that declares the type
        receives, the state is the one ``release`` names with the enabled elements applied to its
        files: elements of one revision, or of several when each one names the span of its manifest.
        The engine passes them on as it received them and takes the new content of each touched file
        from :func:`degelmann.deltarecon.elements.subset_contents`, which also refuses an element that
        is faulty or does not fit. It passes a function that gives the files of a revision, which is
        asked for every revision of a span, and one that reads a file of the release, ``None`` for a
        path that is no file of it, also when it is a folder. That function returns the content the
        run computes from: a table that a state holds twice, in a package and as input data, is read
        from the input data. A run with elements raises a :class:`UsageError` when the history at hand
        is cut off.

        The engine realises revisions of its own history source only: an enabled change of the
        type ``revision`` whose ``source`` is not the engine's is a change it cannot realise,
        and it raises a :class:`Rejection` with ``unsupported_realisation`` before it restores
        anything (rule 11 of ``contracts/v3/changes.md``).

        Raises a :class:`Rejection` with ``invalid_manifest`` when a change does not apply, and with
        ``elements_not_applicable`` when an element of several revisions does not fit because a change
        of an earlier one is not enabled.
        Any other exception, here or from a call of the session, ends the run with the outcome
        ``error``, that of a ``sys.exit`` included. A :class:`UsageError` ends the command, and so does
        Ctrl+C or another signal that asks the command to end, whatever handler the engine has set up
        for it, also when a time limit of the engine sends it. The :class:`ModelPointFailure` of a model
        point fails that point.
        """

    def history(self, older: dict, newer: dict, repositories: Path) -> History:
        """The history between the revisions two release identities name.

        ``source`` of the result is a lower-case identifier: ``git``, whose main line is the
        chain of first parents, or a source the engine names, whose main line it defines.
        Which references of an identity name its revision is the engine's matter; it reads
        no reference that a revision does not fix and does not check its own version. The
        result lists every revision on the main line after the older one, up to and
        including the newer one, each with its log message and the classes of the paths it
        touches against the revision before it. It is empty when both identities name one
        revision. Nothing is restored and nothing is written.

        The message is the text of the revision as it was written, decoded by the engine:
        bytes that are not UTF-8 become U+FFFD. The line breaks at its end stay; the caller
        removes them and puts the identifier in the place of an empty message.

        Raises a :class:`Rejection` with ``unknown_reference`` when an identity names no
        revision the engine can read, and with ``unrelated_revisions`` when the older
        revision does not lie on the main line of the newer one. Raises a
        :class:`UsageError` when the history at hand is cut off.
        """

    def state_release(self, base: dict, revision: str | None, hold: frozenset[str],
                      repositories: Path) -> dict:
        """The release identity of the state after ``revision``, as this engine would record it.

        ``base`` is a recorded release identity, of any engine version. The result has the
        label of ``base``, names the present engine, on the computation path ``base`` names
        when the engine has several, and names the state after ``revision``
        with the kinds in ``hold`` taken from ``base``; for ``revision`` ``None`` it names
        the state of ``base`` itself. Nothing is restored and nothing is written.

        Raises a :class:`Rejection` with ``unknown_reference`` when ``base`` names no state
        the engine can read.
        """

    # An engine may also offer ``revision_files(stage, revision, repositories)``: the
    # :class:`RevisionFiles` of the revision ``revision`` names, as :meth:`describe` reads a name,
    # for the stage ``stage``. The revision before it is the one before it on the main line; a merge
    # of the source ``git`` is read against its first parent. The engine reads the files and their
    # classes; the core splits them into elements, see :mod:`degelmann.deltarecon.elements`. Renames
    # are not detected: a moved file is one deleted and one added file. A run with elements of several
    # revisions reads the span of its manifest from the newer end back: it asks for each revision by
    # its full identifier, and ``before`` names the next one to ask for. Nothing is restored and
    # nothing is written. It raises a :class:`Rejection` with ``unknown_reference`` when the history
    # holds no such revision or none before it, and a :class:`UsageError` when the history at hand
    # is cut off. An engine that offers it declares ``revision_element`` in ``realisations`` and
    # realises it in :meth:`open`.
    #
    # An engine may also offer ``model_point_tables(stage, release, enabled, manifest_dir,
    # repositories, hold)``: the :class:`ModelPointTable` objects of the release state :meth:`open`
    # restores for the same arguments, the first one first, as the run reads them: the release, the
    # enabled changes of every type, and the held kinds. ``release`` is a recorded release identity of
    # any engine version or computation path, so the state is named as :meth:`state_release` and
    # :meth:`input_revision` read one; it reads no model. Nothing is written but a scratch folder
    # where a change needs one, as :meth:`open` writes it. It raises a :class:`Rejection` as
    # :meth:`open` does; any other exception is a fault of the engine, and the command that called
    # it writes nothing.
    #
    # An engine may also offer ``stage_classes(stage, older, newer, repositories)``: a mapping from
    # the full identifier of a revision to a frozenset of ``data``, ``parameter``, and ``code``. For
    # the history :meth:`history` gives for the same two release identities, it names per revision
    # the classes of the changed paths the engine uses for the stage ``stage``. A revision the
    # mapping does not name changes no such path. A path whose bytes stay the same, as when only the
    # mode of a file changed, counts as unchanged, although :meth:`history` lists it as touched; so
    # the classes of a revision are among those :meth:`history` gives for it. :meth:`history` keeps
    # its result: it names the classes of every path a revision touches, whatever stage uses it.
    # ``walk`` and ``search`` ask once, with the two recorded release identities and only when they
    # hold a kind, after their checks before the first run and before anything is run or written.
    # Each held kind of their result then names, beside the revisions of its classes, those among
    # them that change a path of these classes the stage uses. Nothing is restored and nothing is
    # written. It raises a :class:`Rejection` and a :class:`UsageError` as :meth:`history` does. A
    # mapping that names a revision outside that history, or for a revision a class :meth:`history`
    # does not give for it, an answer of another form, and any other exception are faults of the
    # engine: the command ends as for a :class:`UsageError`, and nothing is run or written.
