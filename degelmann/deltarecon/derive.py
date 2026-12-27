"""The manifests the tool writes itself: of a history, and of the elements of one revision or of several.

The derived change manifest of ``contracts/v3/changes.md``
----------------------------------------------------------

A derivation reads the records of two succeeded runs without enabled changes, the older
one first, asks the engine for the history between the revisions their release identities
name, and writes one change manifest: one change per revision on the main line, each with
the change before it as its only prerequisite, realised as a revision. This module knows
no engine and no kind of history; which revision an identity names, what the main line is,
and which class a touched path has are the engine's answers.

- ``stage`` is that of both records, ``base_release`` the label of the older release, and
  ``manifest_id`` is ``history-<older revision>-<newer revision>``.
- ``history.determines`` holds the kinds the engine declares, by name. A kind outside
  them whose references differ between the two release identities is an entry of
  ``history.remainder``, by kind, with the complete references of both sides, each list
  by value and then by the byte hash of the artifact.
- The manifest holds no timestamp and no path, so the same two records give the same
  bytes. The list of changes depends on the two revisions alone.
- A manifest that cannot be derived raises a :class:`~degelmann.deltarecon.documents.Rejection`;
  nothing is written. The output file must not exist and its folder must.

The element manifest
--------------------
:func:`derive_elements` asks the engine for the files one revision changes, has
:mod:`degelmann.deltarecon.elements` split them, and writes one change per element, realised as a
``revision_element`` of the revision-element profile of ``contracts/v3/changes.md`` (contract 3.4; under 3.3 a
type the engine declared). The manifest has no member ``history``: a run
enables any subset of it whose prerequisites are enabled.

- ``base_release`` is the label the caller gives the state before the revision, and
  ``manifest_id`` is ``elements-<revision before>-<revision>``.
- The manifest names each element by its path and its line ranges and holds no line of a file and
  no log message, no timestamp, and no path of the machine. The same revision and label give the
  same bytes.
- Before it is written, all elements together must give the files after the revision, byte for byte.

:func:`element_manifest` builds the manifest without writing it; ``elements`` writes it, and an isolation
(``degelmann/deltarecon/isolate.py``) searches it.

The element manifest of several revisions
-----------------------------------------
:func:`derive_span` asks the engine for the history between an older and a newer revision and for the files each
revision after the older one changes, and writes the elements of all of them into one manifest, in the order of the
history. Each element is the one its revision alone gives, and names in ``span`` the source of the history and the
two revisions, so that a run knows the state the elements apply to and every revision between.

- ``base_release`` is the label the caller gives the older state, and ``manifest_id`` is
  ``elements-<older revision>-<newer revision>``.
- A revision that yields no element is no fault; a span without any element is one.
- Before the manifest is written, all elements together must give the files of the newer state on every path they
  touch, byte for byte. A change that the engine leaves out can stand in the way of that; the span is then refused.
"""
from __future__ import annotations

import re
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

from . import changes as changes_contract
from .documents import CHANGES_SCHEMA, CONTRACT_VERSION, Rejection, schema_errors, write_document
from .elements import REVISION_ELEMENT, split, split_span, subset_contents
from .protocol import Engine, History, RevisionFiles, UsageError
from .replay import RecordedRun, read_recorded_run, refuse_target_only
from .run import request_stage

REVISION = "revision"
CLASS_ORDER = ("data", "parameter", "code")
# The source of a history: a lower-case identifier, as ``history_source`` of the changes schema.
HISTORY_SOURCE = re.compile(r"[a-z][a-z0-9_]*")


@dataclass
class DeriveResult:
    manifest_path: Path
    manifest: dict = field(repr=False)


def read_derive_input(record_path: Path | str, stages) -> RecordedRun:
    """A recorded run a derivation, a walk, or a search starts from: succeeded, full, and without
    enabled changes.

    The state of a run with enabled changes is no revision of the history. The record of a
    target-only run is refused with ``target_only_record``.
    """
    recorded = read_recorded_run(Path(record_path), stages)
    refuse_target_only(recorded)
    if recorded.request["changes"]["enabled"]:
        raise UsageError(f"the run of {recorded.record_path} has enabled changes; a manifest is derived "
                         "from the records of two runs without enabled changes")
    return recorded


def _reference_order(reference: dict):
    artifact = reference.get("artifact")
    # A reference without an artifact stands before one with the same value.
    return (reference["value"], artifact is not None, (artifact or {}).get("sha256", ""),
            (artifact or {}).get("path", ""))


def remainder(older: dict, newer: dict, determines) -> list[dict]:
    """The kinds no revision fixes whose references differ between two release identities."""
    def of_kind(release: dict, kind: str) -> list[dict]:
        return sorted((reference for reference in release["references"] if reference["kind"] == kind),
                      key=_reference_order)

    kinds = {reference["kind"] for release in (older, newer) for reference in release["references"]}
    entries = []
    for kind in sorted(kinds - set(determines)):
        before, after = of_kind(older, kind), of_kind(newer, kind)
        if before != after:
            entries.append({"kind": kind, "from": before, "to": after})
    return entries


def description(message: str, revision: str) -> str:
    """The log message without the line breaks at its end, or the identifier when it is empty."""
    return message.rstrip("\r\n") or revision


def _check_source(source) -> None:
    if not isinstance(source, str) or not HISTORY_SOURCE.fullmatch(source):
        raise RuntimeError(f"the engine returns a history source that is not a lower-case identifier: "
                           f"{source!r}")


def _check_classes(classes) -> None:
    unknown = sorted(set(classes) - set(CLASS_ORDER))
    if unknown:
        raise RuntimeError(f"the engine returns a class the changes contract does not define: {unknown[0]}")


def new_file(output: Path | str, what: str) -> Path:
    """The path of a file to write: one that does not exist, in a folder that does. ``what`` names the
    file in the message, for example ``the manifest``."""
    output = Path(output).resolve()
    if output.exists():
        raise UsageError(f"{output} exists already; no file is overwritten")
    if not output.parent.is_dir():
        raise UsageError(f"the folder {output.parent} does not exist; {what} is written into an "
                         "existing folder")
    return output


def _check_history(history: History) -> None:
    _check_source(history.source)
    ids = [revision.id for revision in history.revisions]
    if ids and (ids[-1] != history.newer or history.older in ids) or (not ids and history.older != history.newer):
        raise RuntimeError("the engine returns a history that does not lead from the older to the newer revision")


def _new_manifest(output: Path | str) -> Path:
    """The path of a manifest to write: a file that does not exist, in a folder that does."""
    return new_file(output, "the manifest")


def build_manifest(history: History, stage: str, base_release: str, determines, rest: list[dict]) -> dict:
    """The manifest of a history: one change per revision, chained by one prerequisite each."""
    _check_history(history)
    ids = [revision.id for revision in history.revisions]
    changes = []
    for index, revision in enumerate(history.revisions):
        _check_classes(revision.classes)
        changes.append({
            "id": revision.id,
            "class": [name for name in CLASS_ORDER if name in revision.classes],
            "description": description(revision.message, revision.id),
            "prerequisites": ids[index - 1:index] if index else [],
            "conflicts": [],
            "realisation": {"type": REVISION, "source": history.source, "revision": revision.id},
        })
    return {
        "document": "change_manifest", "contract_version": CONTRACT_VERSION, "stage": stage,
        "manifest_id": f"history-{history.older}-{history.newer}", "base_release": base_release,
        "history": {"source": history.source, "from": history.older, "to": history.newer,
                    "determines": sorted(determines), "remainder": rest},
        "changes": changes,
    }


def derive(older_record: Path | str, newer_record: Path | str, output: Path | str, engine: Engine,
           repositories: Path | str | None = None) -> DeriveResult:
    """Derive the change manifest between two recorded runs and write it to ``output``."""
    output = _new_manifest(output)
    repositories = engine.repositories_folder(repositories)
    older = read_derive_input(older_record, engine.stages)
    newer = read_derive_input(newer_record, engine.stages)
    stage = older.record["stage"]
    if newer.record["stage"] != stage:
        raise Rejection("stage_mismatch", f"The older record names the stage {stage}, the newer one "
                        f"the stage {newer.record['stage']}.")
    old_release, new_release = older.record["releases"][0], newer.record["releases"][0]
    history = engine.history(old_release, new_release, repositories)
    manifest = build_manifest(history, stage, old_release["label"], engine.determines,
                              remainder(old_release, new_release, engine.determines))
    changes_contract.check_manifest_rules(manifest)
    write_document(output, manifest, CHANGES_SCHEMA)
    return DeriveResult(output, manifest)


# --- the elements of one revision -------------------------------------------------------


@dataclass
class ElementsResult:
    manifest_path: Path
    manifest: dict = field(repr=False)
    files: RevisionFiles = field(repr=False)  # the two revisions, the files, and the paths left out


def _check_files(files: RevisionFiles) -> None:
    _check_source(files.source)
    _check_classes(file.change_class for file in files.files)
    paths = [file.path for file in files.files]
    if len(set(paths)) != len(paths) or set(paths) & set(files.left_out):
        raise RuntimeError(f"the engine returns a path of the revision {files.revision} more than once")


def _element_document(changes: list[dict], stage: str, base_release: str, older: str, newer: str) -> dict:
    """The manifest of the elements ``changes`` on the state after the revision ``older``."""
    return {
        "document": "change_manifest", "contract_version": CONTRACT_VERSION, "stage": stage,
        "manifest_id": f"elements-{older}-{newer}", "base_release": base_release,
        "changes": changes,
    }


def _checked(manifest: dict) -> dict:
    """``manifest`` once it keeps its schema and the manifest rules; a broken schema is a usage error."""
    errors = schema_errors(manifest, CHANGES_SCHEMA)
    if errors:
        raise UsageError(f"the manifest would violate its schema at {errors[0]}")
    changes_contract.check_manifest_rules(manifest)
    return manifest


def build_element_manifest(files: RevisionFiles, stage: str, base_release: str) -> dict:
    """The manifest of the elements of one revision, once all of them together give its files.

    Raises :class:`UsageError` when the revision yields no element or one that no manifest can hold.
    """
    _check_files(files)
    changes = split(files)
    if not changes:
        raise UsageError(f"the revision {files.revision} yields no element: it changes the content of no file that "
                         "has a class and that the engine uses for the stage")
    contents = subset_contents(changes, files.source, lambda revision: files,
                               {file.path: file.before for file in files.files}.get)
    if contents != {file.path: file.after for file in files.files if file.before != file.after}:
        raise RuntimeError(f"the elements of the revision {files.revision} together do not give its files")
    return _element_document(changes, stage, base_release, files.before, files.revision)


def splitter(engine: Engine):
    """The engine's operation ``revision_files``. Raises :class:`UsageError` when the engine does not offer it
    or does not declare the realisation type ``revision_element``."""
    revision_files = getattr(engine, "revision_files", None)
    if revision_files is None or REVISION_ELEMENT not in engine.realisations:
        raise UsageError("the engine does not split a revision into elements: it does not offer the operation "
                         f"revision_files or does not declare the realisation type {REVISION_ELEMENT}")
    return revision_files


def element_manifest(engine: Engine, stage: str, label: str, revision: str,
                     repositories: Path) -> tuple[dict, RevisionFiles]:
    """The manifest of the elements of the revision ``revision`` names, of the stage ``stage``, on the state
    before the revision under the label ``label``, and the files the engine read for it. Nothing is written.

    Raises :class:`UsageError` when the engine does not split a revision, when the revision yields no element
    or one no manifest can hold, and when the manifest would violate its schema.
    """
    files = splitter(engine)(stage, revision, repositories)
    return _checked(build_element_manifest(files, stage, label)), files


def derive_elements(engine: Engine, output: Path | str, *, stage: str | None, label: str, revision: str,
                    repositories: Path | str | None = None) -> ElementsResult:
    """Split the revision ``revision`` names into its elements and write their manifest to ``output``.

    The base release of the manifest is the state before the revision, under the label ``label``.
    Without ``stage`` the manifest is of the engine's only stage.
    """
    output = _new_manifest(output)
    splitter(engine)
    stage = request_stage(stage, engine.stages)
    manifest, files = element_manifest(engine, stage, label, revision, engine.repositories_folder(repositories))
    write_document(output, manifest, CHANGES_SCHEMA)
    return ElementsResult(output, manifest, files)


# --- the elements of several revisions ---------------------------------------------------


@dataclass
class SpanResult:
    manifest_path: Path
    manifest: dict = field(repr=False)
    span: dict  # the source of the history and the older and the newer revision, as each element names them
    revisions: list[RevisionFiles] = field(repr=False)  # the oldest first, those without an element included


def build_span_manifest(span: dict, revisions: list[RevisionFiles], stage: str, base_release: str) -> dict:
    """The manifest of the elements of every revision of a span, once all of them together give the files of the
    newer state on every path they touch.

    ``revisions`` is what each revision after ``span["from"]`` up to ``span["to"]`` changes, the oldest first. Raises
    :class:`UsageError` when none of them yields an element, when one of them has a change that no manifest can hold,
    and, with the path, when all elements together do not give a file of the newer state.
    """
    last = span["from"]
    for files in revisions:
        _check_files(files)
        if files.source != span["source"] or files.before != last:
            raise RuntimeError(f"the engine returns for the revision {files.revision} another source or another "
                               "revision before it than its history names")
        last = files.revision
    changes = split_span(span, revisions)
    if not changes:
        raise UsageError(f"no revision after {span['from']} up to {span['to']} yields an element: none changes the "
                         "content of a file that has a class and that the engine uses for the stage")
    older: dict[str, bytes | None] = {}
    newer: dict[str, bytes | None] = {}
    for files in revisions:
        for file in files.files:
            older.setdefault(file.path, file.before)
            newer[file.path] = file.after
    paths = {change["id"]: change["realisation"]["path"] for change in changes}
    try:
        contents = subset_contents(changes, span["source"], {files.revision: files for files in revisions}.__getitem__,
                                   older.get)
        wrong = [path for path in paths.values() if contents.get(path) != newer[path]]
    except Rejection as rejection:  # an element does not fit: the engine leaves out a change before it
        wrong = [paths[rejection.change_ids[0]]]
    if wrong:
        raise UsageError(f"all elements together do not give the file {wrong[0]!r} of the revision {span['to']}: the "
                         "split leaves out a change of the file between two of them")
    return _element_document(changes, stage, base_release, span["from"], span["to"])


def derive_span(engine: Engine, output: Path | str, *, stage: str | None, label: str, older: str, newer: str,
                repositories: Path | str | None = None) -> SpanResult:
    """Split every revision after ``older`` up to ``newer`` into its elements and write one manifest of all of them to
    ``output``.

    The base release of the manifest is the state after the revision ``older``, under the label ``label``. The engine
    reads the two names as it reads the one of a request, and a :class:`Rejection` with ``unrelated_revisions`` says
    that the older revision does not lie on the main line of the newer one. Without ``stage`` the manifest is of the
    engine's only stage. A history that is cut off is a :class:`UsageError`, also where it lacks one of the two.
    """
    output = _new_manifest(output)
    revision_files = splitter(engine)
    stage = request_stage(stage, engine.stages)
    repositories = engine.repositories_folder(repositories)

    def release(name: str) -> dict:
        try:
            return engine.describe(stage, label, name, {}, repositories)
        except Rejection:
            with suppress(Rejection):  # the split of the name says so when the history is cut off before it
                revision_files(stage, name, repositories)
            raise

    history = engine.history(release(older), release(newer), repositories)
    _check_history(history)
    span = {"source": history.source, "from": history.older, "to": history.newer}
    revisions = [revision_files(stage, revision.id, repositories) for revision in history.revisions]
    manifest = _checked(build_span_manifest(span, revisions, stage, label))
    write_document(output, manifest, CHANGES_SCHEMA)
    return SpanResult(output, manifest, span, revisions)
