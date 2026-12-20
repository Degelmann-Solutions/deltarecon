"""The isolation of ``contracts/v3/localise.md``: the search within one revision for a 1-minimal set of its elements.

An isolation reads a walk folder and names one revision. The step of the walk that carries the revision alone
leads from the state before the revision to the state after it. The isolation cuts the revision into its
elements as ``elements`` does (:func:`~degelmann.deltarecon.derive.element_manifest`) and searches them with
``ddmin``, as Zeller and Hildebrandt published it in 2002, for a set that alone reproduces the deviation of the
step and that no longer reproduces without any one of its elements: a 1-minimal set.

- The states before and after the revision are those of the step, taken from the folder: neither runs.
- A subset of the elements is one run of the run contract on the state before the revision: the release the
  engine records for the state after the revision before it (:meth:`Engine.state_release`), with the held
  kinds taken from the older release and the label of the older record; the elements of the subset enabled,
  in manifest order, from the manifest ``elements.json`` on that label; the selection of the older record;
  no target and nothing in ``changes.hold``. The elements of the classes of a held kind are left out of every
  subset and named.
- A subset run that succeeded reproduces when it agrees with the state after on the target under the
  tolerance profile of the folder, as an interval of a search is judged
  (:func:`~degelmann.deltarecon.search.judgement`): the subset run on the left, the state after on the right.
  The target of a walk is every coordinate. A run that ends ``rejected`` does not apply, one that ends
  ``failed`` or ``error`` fails in the core; neither reproduces. The comparison of every subset run that
  succeeded with the state after is kept as evidence.
- ``ddmin`` runs in three levels, each from the union of the units the level before kept, which reproduces:
  over the files, each the unit of its searched elements, in manifest order; over the groups of the elements of
  the files it kept that share an identifier, ordered by their first element; and over the elements of the
  groups it kept, each a unit of its own. Two elements of one file share an identifier when one token is
  changed by both (:func:`changed_tokens`), and a group is a connected component of them; an element that changes
  no token another one changes stands alone. Each set of elements runs at most once: the outcomes are kept by
  set; the empty set is the state before and does not reproduce, the full searched set is the state after and
  reproduces, and neither runs. When ``ddmin`` ends, the selected set is judged without each of its elements.

Before anything is written, in this order: the output must not exist (a usage error); the folder holds
``walk.result.json`` (a usage error otherwise); the copies of the two recorded runs its run record lists pass
the checks of a walk before the first run (:func:`~degelmann.deltarecon.walk.prepare`), with the tolerance
file of the folder; the folder passes the reader rules of a walk folder and the environment rule
(``walk_not_attributed``, ``walk_mismatch``); the revision is a full identifier or a prefix that names one
revision of the manifest (an ambiguous prefix is a usage error); a step carries it (``revision_not_carried``),
and no other revision (``several_revisions``), and contributes to a quantity (``no_deviation``); the engine
splits the revision (a usage error as for ``elements``); and the engine resolves the release of the subset
runs. A refusal raises a :class:`~degelmann.deltarecon.documents.Rejection` and writes nothing.

The output folder receives:

- ``walk/``: byte copies of the walk folder as a search copies it, so that every reference resolves inside;
- ``elements.json``, the manifest of the elements;
- ``run-<n>/`` per subset run, ``n`` of three digits at least: its request, a copy of the manifest, its
  response, its export when it succeeded, and its run record;
- ``run-<n>.compare.*``: the comparison of a subset run that succeeded with the state after;
- ``wall-times.csv``: the wall time of every subset run in seconds, by run id, in run order;
- ``isolate.result.json`` and ``isolate.run-record.json``.

The isolation result names every element by its id and holds no line of a file. It holds no time and
references no run record, so the same folder, revision, and history give the same bytes.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from .derive import CLASS_ORDER, element_manifest
from .documents import (CONTRACT_VERSION, RECORD_SCHEMA, Rejection, artifact_reference, copy_files, document_bytes,
                        read_document, write_document, write_new)
from .elements import changed_lines
from .export import csv_field, format_number
from .protocol import Engine, UsageError
from .run import RunResult, run_record, run_request, run_request_document
from .search import RESULT_NAME as SEARCH_RESULT_NAME, Target, judgement, read_walk_state
from .walk import (LOCALISE_SCHEMA, RECORD_NAME as WALK_RECORD_NAME, REQUEST_NAME, RESULT_NAME as WALK_RESULT_NAME,
                   Prepared, States, as_checked, new_folder, prepare, read_walk_folder)

RESULT_NAME = "isolate.result.json"
RECORD_NAME = "isolate.run-record.json"
ELEMENTS_NAME = "elements.json"
WALL_TIMES_NAME = "wall-times.csv"
WALK_FOLDER = "walk"
PROCEDURE = "isolate"
OUTCOME = "minimal"
# The outcomes of a subset run that are counted apart, by the member of ``counts`` that counts them.
COUNTED = {"succeeded": "succeeded", "rejected": "does_not_apply", "failed": "fails_in_core", "error": "fails_in_core"}
# A run of ASCII letters, digits, and the underscore; a maximal one that starts with a letter or ``_`` is a token.
RUN = re.compile(r"[A-Za-z0-9_]+")


@dataclass
class IsolationResult:
    result: dict = field(repr=False)
    result_path: Path
    record_path: Path


# --- the units of the levels ---------------------------------------------------------------


def tokens(lines: list[bytes]) -> set[str]:
    """The tokens of lines read as UTF-8: every maximal run of ASCII letters, digits, and ``_`` that starts with a
    letter or ``_``. No grammar is read, so the rule holds for a file of any language."""
    return {run for line in lines for run in RUN.findall(line.decode("utf-8")) if not run[0].isdigit()}


def changed_tokens(removed: list[bytes], added: list[bytes]) -> set[str]:
    """The tokens an element changes: those that stand in its added lines and not in its removed lines, or the
    reverse. The context lines of a hunk are not read."""
    return tokens(added) ^ tokens(removed)


def identifier_groups(elements: list[str], changed: dict[str, set[str]]) -> list[list[str]]:
    """The groups of the elements of one file that share an identifier: the connected components of the relation
    "both change one token", each in the order of ``elements``, ordered by their first element. An element that
    shares no changed token stands alone."""
    root = {element: element for element in elements}

    def find(element: str) -> str:
        while root[element] != element:
            element = root[element]
        return element

    owner: dict[str, str] = {}
    for element in elements:
        for token in sorted(changed[element]):
            if token in owner:
                first, second = find(owner[token]), find(element)
                if first != second:
                    root[max(first, second, key=elements.index)] = min(first, second, key=elements.index)
            else:
                owner[token] = element
    groups: dict[str, list[str]] = {}
    for element in elements:
        groups.setdefault(find(element), []).append(element)
    return list(groups.values())


def file_units(manifest: dict, searched: list[str]) -> list[list[str]]:
    """The searched elements by file, the files in the order of their first element in the manifest."""
    units: dict[str, list[str]] = {}
    chosen = set(searched)
    for change in manifest["changes"]:
        if change["id"] in chosen:
            units.setdefault(change["realisation"]["path"], []).append(change["id"])
    return list(units.values())


# --- the checks before anything is written -------------------------------------------------


def _recorded(folder: Path, record_name: str, code: str) -> tuple[Path, Path, Path | None]:
    """The copies of the two recorded runs and the tolerance file that the run record of a walk folder lists as
    its inputs. A record that is not readable, or that does not list each copy once, is refused with ``code``."""
    try:
        record = read_document(folder / record_name, RECORD_SCHEMA, "run_record")
    except (OSError, Rejection) as error:
        message = error.message if isinstance(error, Rejection) else "it cannot be read"
        raise Rejection(code, f"The run record {record_name} of the folder is not readable: {message}") from None
    found = {}
    for role in ("older_record", "newer_record", "tolerance"):
        paths = [folder / entry["artifact"]["path"] for entry in record["inputs"] if entry["role"] == role]
        if len(paths) > 1 or (role != "tolerance" and not paths) or not all(path.is_file() for path in paths):
            raise Rejection(code, f"The run record {record_name} of the folder does not list one "
                            f"{role.replace('_', ' ')} that the folder holds.")
        found[role] = paths[0] if paths else None
    return found["older_record"], found["newer_record"], found["tolerance"]


def named_revision(name: str, ids: list[str]) -> str | None:
    """The revision of the manifest that ``name`` names, by its full identifier or by a prefix of one; ``None``
    when it names none. A prefix of several is a usage error."""
    if not name:
        raise UsageError("the revision is named by its full identifier or a prefix of it, not by an empty text")
    if name in ids:
        return name
    matches = [revision for revision in ids if revision.startswith(name)]
    if len(matches) > 1:
        raise UsageError(f"the revision {name!r} names {len(matches)} revisions of the manifest; name one by a "
                         "longer prefix")
    return matches[0] if matches else None


def carrier(steps: list[dict], name: str, revision: str | None) -> dict:
    """The step that carries the revision alone and contributes to a quantity."""
    found = [step for step in steps if revision is not None and revision in step["revisions"]]
    if not found:
        raise Rejection("revision_not_carried", f"No step of the folder carries the revision {name}.")
    step = found[0]
    if len(step["revisions"]) > 1:
        raise Rejection("several_revisions", f"The step from state {step['from_state']} to state {step['to_state']} "
                        f"carries {len(step['revisions'])} revisions; an isolation searches the elements of one.")
    if not any(contribution["contributes"] for contribution in step["contributions"]):
        raise Rejection("no_deviation", f"The step from state {step['from_state']} to state {step['to_state']} "
                        "contributes to no quantity: the state before the revision already reproduces it.")
    return step


def _in_copy(reference: dict, copy: str) -> dict:
    """A comparison the folder references, by the paths of its copy below the folder ``copy``."""
    return {member: {**artifact, "path": f"{copy}/{artifact['path']}"} for member, artifact in reference.items()}


# --- the runs -----------------------------------------------------------------------------


class _Isolation(States):
    """The isolation while it writes its folder: the subset runs, their judgement, and ``ddmin``."""

    procedure = PROCEDURE
    record_name = RECORD_NAME

    def __init__(self, output: Path, engine: Engine, repositories: Path, prepared: Prepared, prefix: str,
                 release: dict, manifest: dict, searched: list[str], target: Target):
        super().__init__(output, engine, repositories, prepared, prefix)
        self.release, self.target = release, target
        self.elements_bytes = document_bytes(manifest)
        self.manifest_order = [change["id"] for change in manifest["changes"]]
        self.searched = searched
        # The outcome of every set of elements judged, by set: whether it reproduces, and its run, None without one.
        self.known: dict[frozenset, tuple[bool, int | None]] = {frozenset(): (False, None),
                                                               frozenset(searched): (True, None)}
        self.runs: list[dict] = []
        self.wall_times: list[tuple[str, float]] = []
        self.after: tuple[tuple[Path, Path], object] | None = None  # the paths of the state after and its values

    def ordered(self, elements) -> list[str]:
        """Element ids in manifest order."""
        chosen = set(elements)
        return [identifier for identifier in self.manifest_order if identifier in chosen]

    def test(self, units: list[list[str]]) -> bool:
        """Whether the set of the elements of ``units`` reproduces; it runs unless its outcome is known."""
        elements = frozenset(identifier for unit in units for identifier in unit)
        if elements not in self.known:
            self.known[elements] = (self.run_subset(elements), len(self.runs))
        return self.known[elements][0]

    def run_subset(self, elements: frozenset) -> bool:
        """Run one subset of the elements in a folder of its own and judge it against the state after."""
        n = len(self.runs) + 1
        name = f"run-{n:03d}"
        folder = self.output / name
        folder.mkdir()
        write_new(folder / ELEMENTS_NAME, self.elements_bytes)
        enabled = self.ordered(elements)
        changes = {"enabled": enabled, "manifest": artifact_reference(folder, folder / ELEMENTS_NAME)}
        run_id = f"{self.prefix}-run-{n}"
        request = run_request_document(self.stage, run_id, self.release, changes, self.older.request["selection"],
                                       f"the request of run {n}")
        write_new(folder / REQUEST_NAME, document_bytes(request))
        started = time.monotonic()
        run = run_request(folder / REQUEST_NAME, self.engine, self.repositories)
        self.wall_times.append((run_id, time.monotonic() - started))
        entry = {"run": n, "run_id": run_id, "elements": enabled, "outcome": run.outcome, "reproduces": False,
                 "response": artifact_reference(self.output, run.response_path)}
        if run.outcome == "succeeded":
            entry["reproduces"], entry["compare"] = self.judge(n, run, request)
        self.runs.append(entry)
        return entry["reproduces"]

    def judge(self, n: int, run: RunResult, request: dict) -> tuple[bool, dict]:
        """Whether a subset run that succeeded agrees with the state after on the target, and the comparison
        kept as evidence: the subset run on the left, the state after on the right."""
        (after_paths, after) = self.after
        checked = self.checked(run, request)
        compare_id = f"{self.prefix}-run-{n}-check"
        differs, _ = judgement(self.stage, compare_id, self.profile, checked, after, self.target,
                               self.target.quantities)
        compared = self.write_compare(f"run-{n:03d}.compare", compare_id, (run.response_path, run.record_path),
                                      after_paths, (checked, after))
        return not differs, self.reference(compared)

    def ddmin(self, units: list[list[str]]) -> list[list[str]]:
        """``ddmin`` from ``units``, whose elements together reproduce: a list of the units it keeps."""
        c, n = units, 2
        while len(c) > 1:
            n = min(n, len(c))
            parts = [c[i * len(c) // n:(i + 1) * len(c) // n] for i in range(n)]
            reduced = next((part for part in parts if self.test(part)), None)
            if reduced is not None:
                c, n = reduced, 2
                continue
            complements = ([unit for j, part in enumerate(parts) if j != i for unit in part] for i in range(n))
            reduced = next((complement for complement in complements if self.test(complement)), None)
            if reduced is not None:
                c, n = reduced, max(n - 1, 2)
                continue
            if n >= len(c):
                break
            n = min(2 * n, len(c))
        return c

    def without(self, selected: list[str]) -> list[dict]:
        """Per selected element: whether the selected set without it reproduces, and its run."""
        entries = []
        for element in selected:
            reproduces = self.test([[other] for other in selected if other != element])
            run = self.known[frozenset(selected) - {element}][1]
            entries.append({"element": element, "reproduces": reproduces, **({"run": run} if run else {})})
        return entries

    def counts(self) -> dict:
        counts = {"succeeded": 0, "does_not_apply": 0, "fails_in_core": 0}
        for entry in self.runs:
            counts[COUNTED[entry["outcome"]]] += 1
        return counts

    def write_wall_times(self) -> Path:
        """The wall time of every subset run under the CSV profile: ``run_id,seconds``, in run order."""
        lines = ["run_id,seconds"] + [f"{csv_field(run_id)},{format_number(seconds)}"
                                      for run_id, seconds in self.wall_times]
        path = self.output / WALL_TIMES_NAME
        write_new(path, ("\n".join(lines) + "\n").encode("utf-8"))
        return path

    def write_isolation_record(self, inputs: list[dict], result_path: Path, wall_times: Path) -> Path:
        """The run record of the isolation: its inputs, the manifest, the result, every comparison kept, and the
        wall times, with the release identities of the older and the newer record."""
        output = self.output
        outputs = [{"role": "change_manifest", "artifact": artifact_reference(output, output / ELEMENTS_NAME)},
                   {"role": "result", "artifact": artifact_reference(output, result_path)}]
        outputs += [{"role": "compare_result", "artifact": artifact_reference(output, path)} for path in self.compares]
        outputs.append({"role": "wall_times", "artifact": artifact_reference(output, wall_times)})
        record = run_record(self.stage, self.procedure, OUTCOME, inputs, list(self.prepared.releases), [], outputs)
        record_path = output / self.record_name
        write_document(record_path, record, RECORD_SCHEMA)
        return record_path


# --- the isolation ------------------------------------------------------------------------


def isolate(folder: Path | str, revision: str, output: Path | str, engine: Engine,
            repositories: Path | str | None = None) -> IsolationResult:
    """Search the revision ``revision`` names, carried alone by a step of the walk folder ``folder``, for a
    1-minimal set of its elements, and write the isolation result into ``output``."""
    output = Path(output).resolve()
    repositories = engine.repositories_folder(repositories)
    if output.exists():
        raise UsageError(f"{output} exists already; an isolation overwrites no file")
    folder = Path(folder).resolve()
    if not (folder / WALK_RESULT_NAME).is_file():
        what = "a search folder, which this version does not read" if (folder / SEARCH_RESULT_NAME).is_file() \
            else f"no {WALK_RESULT_NAME}"
        raise UsageError(f"{folder} holds {what}; an isolation reads a walk folder")
    older_record, newer_record, tolerance = _recorded(folder, WALK_RECORD_NAME, "walk_mismatch")
    prepared = prepare(older_record, newer_record, engine, repositories, tolerance)
    walked = read_walk_folder(folder, prepared)
    named = named_revision(revision, prepared.ids)
    step = carrier(walked.result["steps"], revision, named)
    a, b = step["from_state"], step["to_state"]
    stage, old_release = prepared.stage, prepared.releases[0]
    target = Target(tuple(quantity["name"] for quantity in prepared.older.response["quantities"]))

    manifest, files = element_manifest(engine, stage, old_release["label"], named, repositories)
    changed = {element: changed_tokens(*lines) for element, lines in changed_lines(files).items()}
    before = prepared.ids[a - 1] if a else prepared.manifest["history"]["from"]
    if (files.before, files.revision) != (before, named):
        raise RuntimeError(f"the engine splits the revision {named} against {files.before}, not against the "
                           f"revision before it on the main line, {before}")
    held, left_out = [], set()
    for kind in prepared.hold:
        classes = [name for name in CLASS_ORDER if name in prepared.holdable[kind]]
        elements = [change["id"] for change in manifest["changes"] if change["class"] in classes]
        held.append({"kind": kind, "classes": classes, "elements": elements})
        left_out.update(elements)
    searched = [change["id"] for change in manifest["changes"] if change["id"] not in left_out]
    if not searched:
        raise UsageError(f"every element of the revision {named} is of a class of a held kind; no subset is left "
                         "to search")
    release = engine.state_release(old_release, prepared.ids[a - 1] if a else None, frozenset(prepared.hold),
                                   repositories)
    engine.resolve(stage, release, repositories)

    with new_folder(output):
        prefix = f"isolate-{walked.result['walk_id']}-{b}"
        isolation = _Isolation(output, engine, repositories, prepared, prefix, release, manifest, searched, target)
        copy_files(walked.folder, output / WALK_FOLDER, walked.files)  # byte copies, in their layout
        write_new(output / ELEMENTS_NAME, document_bytes(manifest))
        copied = output / WALK_FOLDER / WALK_RESULT_NAME
        state = next(entry for entry in walked.result["states"] if entry["state"] == b)
        run, _ = read_walk_state(output / WALK_FOLDER, state, values=True)
        isolation.after = ((run.response_path, run.record_path), as_checked(run))

        order = {element: position for position, element in enumerate(isolation.manifest_order)}
        levels = [file_units(manifest, searched)]
        kept = isolation.ddmin(levels[-1])
        levels.append(sorted((group for unit in kept for group in identifier_groups(unit, changed)),
                             key=lambda group: order[group[0]]))
        kept = isolation.ddmin(levels[-1])
        levels.append([[element] for unit in kept for element in unit])
        selected = isolation.ordered(element for unit in isolation.ddmin(levels[-1]) for element in unit)
        without = isolation.without(selected)
        result = {
            "document": "isolation_result", "contract_version": CONTRACT_VERSION, "stage": stage,
            "isolation_id": prefix,
            "walk": {"walk_id": walked.result["walk_id"], "result": artifact_reference(output, copied)},
            "step": {"from_state": a, "to_state": b, "revision": named,
                     "compare": _in_copy(step["compare"], WALK_FOLDER)},
            "tolerance": prepared.profile, "target": target.document(),
            "manifest": artifact_reference(output, output / ELEMENTS_NAME),
            "held": held,
            "elements": searched + [change["id"] for change in manifest["changes"] if change["id"] in left_out],
            "levels": [{"units": units} for units in levels],
            "runs": isolation.runs, "selected": selected, "without": without, "counts": isolation.counts(),
        }
        result_path = output / RESULT_NAME
        write_document(result_path, result, LOCALISE_SCHEMA)
        wall_times = isolation.write_wall_times()
        inputs = [{"role": "walk_result", "artifact": artifact_reference(output, copied)}]
        record_path = isolation.write_isolation_record(inputs, result_path, wall_times)
    return IsolationResult(result, result_path, record_path)
