"""The isolation of ``contracts/v3/localise.md``: the search within one revision for a 1-minimal set of its elements.

An isolation reads a walk folder or a search folder and names one revision. The step of the walk or the
contribution of the search that carries the revision alone leads from the state before the revision to the state
after it. The isolation cuts the revision into its elements as ``elements`` does
(:func:`~degelmann.deltarecon.derive.element_manifest`) and searches them with ``ddmin``, as Zeller and
Hildebrandt published it in 2002, for a set that alone reproduces the deviation of the step or the contribution
and that no longer reproduces without any one of its elements: a 1-minimal set. Nor does it without any one of
its groups, the elements over all files that share an identifier.

- The states before and after the revision are those of the step or the contribution, taken from the folder:
  neither runs.
- A subset of the elements is one run of the run contract on the state before the revision: the release the
  engine records for the state after the revision before it (:meth:`Engine.state_release`), with the held
  kinds taken from the older release and the label of the older record; the elements of the subset enabled,
  in manifest order, from the manifest ``elements.json`` on that label; the selection of the older record;
  no target and nothing in ``changes.hold``. The elements of the classes of held kinds are left out of every
  subset and named.
- A subset run that succeeded reproduces when it agrees with the state after on the target under the
  tolerance profile of the folder, as an interval of a search is judged
  (:func:`~degelmann.deltarecon.search.judgement`): the subset run on the left, the state after on the right.
  The target of a walk is every coordinate, that of a search its target. A run that ends ``rejected`` does not
  apply, one that ends ``failed`` or ``error`` fails in the core; neither reproduces. The comparison of every
  subset run that succeeded with the state after is kept as evidence, as the folder keeps its comparisons:
  under the switch ``target_only`` of a search on the target, a full run named by its target view
  (:func:`~degelmann.deltarecon.search.write_target_view`).
- ``ddmin`` runs in levels, each from the union of the units the level before kept, which reproduces. The first
  three are: over the files, each the unit of its searched elements, in manifest order; over the groups of the
  elements of one file that share an identifier, for the files it kept, ordered by their first element; and over
  the elements of the groups it kept, each a unit of its own. Two elements share an identifier when one token is
  changed by both (:func:`changed_tokens`), and a group is a connected component of them; an element that changes
  no token another one changes stands alone. With an order file, a document ``element_order``
  (:func:`read_order`), the first two are: over its groups in its order, an element left out for held kinds
  dropped and a group left empty dropped, the searched elements it does not name each a group of its own after
  them in manifest order (:func:`order_units`); and over the elements of the groups it kept.
- Elements of which none can be left out alone may still go together, as the places of a renamed parameter: one
  without the other fails in the core, and together they move no value. So the elements selected up to here are
  grouped once more, now over all files (:func:`identifier_groups`), and ``ddmin`` runs over these groups, then
  over the elements of the groups it kept, in turn until a level leaves nothing out
  (:meth:`_Isolation.leave_groups_out`). When the selected elements form one group, or each stands alone, no level
  follows. Of up to three selected elements every combination has been judged by then. Of more, nothing is promised
  on another combination: elements that only run together and share no token, and the places of a rename that a
  common word joins to an element that carries the deviation, may stay selected.
- Each set of elements runs at most once: the outcomes are kept by set; the empty set is the state before and does
  not reproduce, the full searched set is the state after and reproduces, and neither runs. When the levels end,
  the selected set is judged without each of its elements and without each of its groups over all files.
- Known limit: a state before or after that is an inner state the search ran itself under the switch
  ``target_only`` computed only the target quantities, in the target window of each model point, and evaluated no
  model check. Every subset is a full run on the state before, so it may fail where that state computed nothing,
  and the full searched set is taken as reproducing without a run. A check or a value that only a full run computes
  can make every subset with some element fail in the core; the isolation then selects every element, although the
  state it was given reproduces.

Before anything is written, in this order: the output must not exist (a usage error); the name of the revision
is not empty (a usage error, before the folder is read); the folder holds
``walk.result.json`` or ``search.result.json`` (a usage error otherwise); the copies of the two recorded runs its
run record lists pass the checks of a walk before the first run (:func:`~degelmann.deltarecon.walk.prepare`),
with the tolerance file of the folder; a walk folder passes the reader rules of a walk folder and the
environment rule (``walk_not_attributed``, ``walk_mismatch``), a search folder those of a search folder
(:func:`~degelmann.deltarecon.search.read_search_folder`, ``search_mismatch``); the revision is a full
identifier or a prefix that names one revision of the manifest (an ambiguous prefix is a usage error); a step or
a contribution carries it (``revision_not_carried``), and no other revision (``several_revisions``), and a step
contributes to a quantity (``no_deviation``); an order file passes the JSON profile, its version, and its schema
(its diagnostics; a missing file is a usage error); the engine splits the revision (a usage error as for
``elements``); not every element of the revision is of the classes of held kinds (a usage error); the order file
names only elements of the revision, each once (``invalid_order``); and the engine resolves the release of the
subset runs. A refusal raises a
:class:`~degelmann.deltarecon.documents.Rejection` and writes nothing. A file that cannot be read is a usage error,
except the run record of the folder: by the contract such a folder is refused (``walk_mismatch``,
``search_mismatch``).

The output folder receives:

- ``walk/`` or ``search/``: byte copies of the folder as a search copies a walk, so that every reference
  resolves inside;
- ``elements.json``, the manifest of the elements, and ``order.json``, the byte copy of an order file;
- ``run-<n>/`` per subset run, ``n`` of three digits at least: its request, a copy of the manifest, its
  response, its export when it succeeded, and its run record;
- ``run-<n>.compare.*``: the comparison of a subset run that succeeded with the state after; under the switch
  ``target_only`` of a search the target views ``run-<n>.target/`` and ``<state>.target/``;
- ``wall-times.csv``: the wall time of every subset run in seconds, by run id, in run order;
- ``isolate.result.json`` and ``isolate.run-record.json``.

The isolation result names every element by its id and holds no line of a file and no token the grouping
read. It holds no time and references no run record, so the same folder, the same order file or none, the same
revision, and the same history give the same bytes when every run ends as it did.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from .derive import element_manifest
from .documents import (CONTRACT_VERSION, RECORD_SCHEMA, Rejection, artifact_reference, check_schema, check_version,
                        copy_files, document_bytes, is_file, parse_document, read_bytes, read_document,
                        write_document, write_new)
from .elements import changed_lines
from .export import csv_field, format_number
from .protocol import Engine, UsageError
from .run import RunResult, run_record, run_request, run_request_document
from .search import (RECORD_NAME as SEARCH_RECORD_NAME, RESULT_NAME as SEARCH_RESULT_NAME, TARGET_ONLY, VIEW_SUFFIX,
                     Target, judgement, read_search_folder, read_walk_state, restrict_profile, write_target_view)
from .walk import (LOCALISE_SCHEMA, RECORD_NAME as WALK_RECORD_NAME, REQUEST_NAME, RESULT_NAME as WALK_RESULT_NAME,
                   Prepared, States, as_checked, new_folder, prepare, read_walk_folder)

RESULT_NAME = "isolate.result.json"
RECORD_NAME = "isolate.run-record.json"
ELEMENTS_NAME = "elements.json"
ORDER_NAME = "order.json"
WALL_TIMES_NAME = "wall-times.csv"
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


@dataclass
class _Source:
    """The walk or search folder an isolation reads, once it passed its reader rules."""

    procedure: str  # walk or search: the name of the folder of its copy, and of its result's id
    folder: Path
    result: dict = field(repr=False)
    files: list[str] = field(repr=False)  # every file the copy holds, by relative path
    target: Target
    carriers: list[dict] = field(repr=False)  # the steps of a walk, the contributions of a search
    target_only: bool = False  # the search ran its inner states on the target alone

    @property
    def id(self) -> str:
        return self.result[f"{self.procedure}_id"]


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
    """The groups of ``elements``, of one file or of several, that share an identifier: the connected components of
    the relation "both change one token", each in the order of ``elements``, ordered by their first element. An
    element that shares no changed token stands alone."""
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


def read_order(path: Path | str) -> tuple[dict, bytes]:
    """An order file: its document and its bytes, once it passes the JSON profile, its contract version, and its
    schema. A file that is missing or cannot be read is a usage error; one that breaks a rule raises its
    :class:`Rejection`."""
    path = Path(path)
    if not is_file(path):
        raise UsageError(f"no order file at {path}")
    data = read_bytes(path)
    document = parse_document(data)
    check_version(document)
    check_schema(document, LOCALISE_SCHEMA, "element_order")
    return document, data


def order_units(order: dict, manifest: dict, searched: list[str]) -> list[list[str]]:
    """The groups of an order file as units: each group of the file with the elements left out for held kinds
    dropped, a group left empty dropped, then every searched element the file does not name, each a group of its
    own, in manifest order. A file that names an id that is no element of the revision, or one id twice, is
    refused with ``invalid_order``."""
    ids = [change["id"] for change in manifest["changes"]]
    named = [element for group in order["groups"] for element in group]
    unknown = [element for element in named if element not in ids]
    if unknown:
        raise Rejection("invalid_order", f"The order file names {unknown[0]!r}, which is no element of the revision.")
    twice = sorted({element for element in named if named.count(element) > 1}, key=ids.index)
    if twice:
        raise Rejection("invalid_order", f"The order file names the element {twice[0]!r} more than once.")
    chosen = set(searched)
    units = [[element for element in group if element in chosen] for group in order["groups"]]
    return [unit for unit in units if unit] + [[element] for element in searched if element not in set(named)]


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
    except (Rejection, UsageError) as error:  # by the contract also a record that cannot be read is refused
        message = error.message if isinstance(error, Rejection) else error
        raise Rejection(code, f"The run record {record_name} of the folder is not readable: {message}") from None
    found = {}
    for role in ("older_record", "newer_record", "tolerance"):
        paths = [folder / entry["artifact"]["path"] for entry in record["inputs"] if entry["role"] == role]
        if len(paths) > 1 or (role != "tolerance" and not paths) or not all(is_file(path) for path in paths):
            raise Rejection(code, f"The run record {record_name} of the folder does not list one "
                            f"{role.replace('_', ' ')} that the folder holds.")
        found[role] = paths[0] if paths else None
    return found["older_record"], found["newer_record"], found["tolerance"]


def check_name(name: str) -> None:
    """An empty name of a revision is a usage error: a revision is named by its full identifier or a prefix."""
    if not name:
        raise UsageError("the revision is named by its full identifier or a prefix of it, not by an empty text")


def named_revision(name: str, ids: list[str]) -> str | None:
    """The revision of the manifest that ``name`` names, by its full identifier or by a prefix of one; ``None``
    when it names none. An empty name and a prefix of several are usage errors."""
    check_name(name)
    if name in ids:
        return name
    matches = [revision for revision in ids if revision.startswith(name)]
    if len(matches) > 1:
        raise UsageError(f"the revision {name!r} names {len(matches)} revisions of the manifest; name one by a "
                         "longer prefix")
    return matches[0] if matches else None


def carrier(steps: list[dict], name: str, revision: str | None, procedure: str) -> dict:
    """The step of a walk or the contribution of a search that carries the revision alone and contributes to a
    quantity. ``revision`` is the revision of the manifest ``name`` names, ``None`` for none; ``procedure`` is
    ``walk`` or ``search``, the folder the steps come from."""
    part = "step" if procedure == "walk" else "contribution"
    if revision is None:
        raise Rejection("revision_not_carried", f"The name {name!r} names no revision of the manifest of the folder, "
                        f"so no {part} carries it.")
    found = [step for step in steps if revision in step["revisions"]]
    if not found:
        hint = (" A search names no contribution for a revision inside an interval whose ends agree on its target or "
                "that it did not resolve, nor for any revision when it stopped.") if procedure == "search" else ""
        raise Rejection("revision_not_carried", f"No {part} of the folder carries the revision {revision}.{hint}")
    step = found[0]
    where = f"The {part} from state {step['from_state']} to state {step['to_state']}"
    if len(step["revisions"]) > 1:
        raise Rejection("several_revisions", f"{where} carries {len(step['revisions'])} revisions; an isolation "
                        "searches the elements of one.")
    if not any(contribution["contributes"] for contribution in step["contributions"]):
        raise Rejection("no_deviation", f"{where} contributes to no quantity: the state before the revision already "
                        "reproduces it.")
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
        # Under the switch target_only of a search: the side of the state after in a comparison on the target.
        self.target_only, self.after_side = False, None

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
        kept as evidence: the subset run on the left, the state after on the right. Under the switch target_only
        of a search the comparison is on the target, and a full run is named by its target view."""
        (after_paths, after) = self.after
        checked = self.checked(run, request)
        compare_id = f"{self.prefix}-run-{n}-check"
        differs, _ = judgement(self.stage, compare_id, self.profile, checked, after, self.target,
                               self.target.quantities)
        left, right, profile = ((run.response_path, run.record_path), checked), (after_paths, after), None
        if self.target_only:
            view, values = write_target_view(self.output / f"run-{n:03d}{VIEW_SUFFIX}", run.response, checked.values,
                                             self.target, self.elements_bytes)
            left, right, profile = ((view, None), values), self.target_side(), restrict_profile(self.profile,
                                                                                                 self.target)
        compared = self.write_compare(f"run-{n:03d}.compare", compare_id, left[0], right[0], (left[1], right[1]),
                                      profile)
        return not differs, self.reference(compared)

    def target_side(self) -> tuple[tuple[Path, Path | None], object]:
        """The state after in a comparison on the target: a target-only run as it is, a full state by its target
        view ``<state>.target/``, written once at the root of the folder."""
        if self.after_side is None:
            (paths, after), k = self.after, self.after_state
            if "target" in after.response:
                self.after_side = (paths, after)
            else:
                changes = after.response["changes"]
                manifest = (paths[0].parent / changes["manifest"]["path"]).read_bytes() if "manifest" in changes \
                    else None
                view, values = write_target_view(self.output / f"{self.name(k)}{VIEW_SUFFIX}", after.response,
                                                 after.values, self.target, manifest)
                self.after_side = ((view, None), values)
        return self.after_side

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

    def leave_groups_out(self, selected: list[str], changed: dict[str, set[str]], levels: list) -> list[str]:
        """The levels after the elements level, whose ``selected`` elements reproduce and no longer do without any
        one of them: ``ddmin`` over their groups over all files, then over the elements of the groups it kept, in
        turn until a level leaves nothing out. The groups are formed anew each time, since an element that went
        may have joined two of them. Each level is added to ``levels``. Returns the elements left, in manifest
        order; they reproduce, and no longer do without any one of them or any one of their groups."""
        while 1 < len(groups := identifier_groups(selected, changed)) < len(selected):
            levels.append(groups)
            kept = self.ddmin(groups)
            if len(kept) == len(groups):
                break
            levels.append([[element] for unit in kept for element in unit])
            left = self.ddmin(levels[-1])
            selected = self.ordered(element for unit in left for element in unit)
            if len(left) == len(levels[-1]):  # the groups are those the level before kept
                break
        return selected

    def without(self, selected: list[str], units: list[list[str]]) -> list[dict]:
        """Per unit of the selected elements: whether the selected set without it reproduces, and the run of that
        set, which the empty one does not have."""
        entries = []
        for unit in units:
            rest = [element for element in selected if element not in unit]
            reproduces = self.test([rest])
            run = self.known[frozenset(rest)][1]
            entries.append({"reproduces": reproduces, **({"run": run} if run is not None else {})})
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


def _source(folder: Path, engine: Engine, repositories: Path) -> tuple[_Source, Prepared]:
    """The walk or search folder ``folder`` once it passed the checks of a walk before the first run, on the copies
    of its two records, and its reader rules."""
    if is_file(folder / WALK_RESULT_NAME):
        older, newer, tolerance = _recorded(folder, WALK_RECORD_NAME, "walk_mismatch")
        prepared = prepare(older, newer, engine, repositories, tolerance)
        walked = read_walk_folder(folder, prepared)
        target = Target(tuple(quantity["name"] for quantity in prepared.older.response["quantities"]))
        return _Source("walk", folder, walked.result, walked.files, target, walked.result["steps"]), prepared
    if is_file(folder / SEARCH_RESULT_NAME):
        older, newer, tolerance = _recorded(folder, SEARCH_RECORD_NAME, "search_mismatch")
        prepared = prepare(older, newer, engine, repositories, tolerance, procedure="search")
        searched = read_search_folder(folder, prepared)
        return _Source("search", folder, searched.result, searched.files, searched.target,
                       searched.result["contributions"], TARGET_ONLY in searched.switches), prepared
    raise UsageError(f"{folder} holds neither {WALK_RESULT_NAME} nor {SEARCH_RESULT_NAME}; an isolation reads a walk "
                     "or a search folder")


def isolate(folder: Path | str, revision: str, output: Path | str, engine: Engine,
            repositories: Path | str | None = None, order: Path | str | None = None) -> IsolationResult:
    """Search the revision ``revision`` names, carried alone by a step of the walk folder or a contribution of the
    search folder ``folder``, for a set of its elements that reproduces it and no longer does without any one of
    its elements or of its groups over all files, and write the isolation result into ``output``. With ``order``,
    an order file, its groups and their order form the first level of the search."""
    output = Path(output).resolve()
    repositories = engine.repositories_folder(repositories)
    if output.exists():
        raise UsageError(f"{output} exists already; an isolation overwrites no file")
    check_name(revision)  # before the folder is read
    source, prepared = _source(Path(folder).resolve(), engine, repositories)
    named = named_revision(revision, prepared.ids)
    step = carrier(source.carriers, revision, named, source.procedure)
    a, b = step["from_state"], step["to_state"]
    stage, old_release = prepared.stage, prepared.releases[0]
    target = source.target
    order_document, order_bytes = read_order(order) if order is not None else (None, None)

    manifest, files = element_manifest(engine, stage, old_release["label"], named, repositories)
    changed = {element: changed_tokens(*lines) for element, lines in changed_lines(files).items()}
    before = prepared.ids[a - 1] if a else prepared.manifest["history"]["from"]
    if (files.before, files.revision) != (before, named):
        raise RuntimeError(f"the engine splits the revision {named} against {files.before}, not against the "
                           f"revision before it on the main line, {before}")
    held, left_out = [], set()
    for entry in prepared.held():
        elements = [change["id"] for change in manifest["changes"] if change["class"] in entry["classes"]]
        held.append({"kind": entry["kind"], "classes": entry["classes"], "elements": elements})
        left_out.update(elements)
    searched = [change["id"] for change in manifest["changes"] if change["id"] not in left_out]
    if not searched:
        raise UsageError(f"every element of the revision {named} is of the classes of held kinds; no subset is left "
                         "to search")
    if order_document is not None:
        first = order_units(order_document, manifest, searched)
    release = engine.state_release(old_release, prepared.ids[a - 1] if a else None, frozenset(prepared.hold),
                                   repositories)
    engine.resolve(stage, release, repositories)

    with new_folder(output):
        prefix = f"isolate-{source.id}-{b}"
        isolation = _Isolation(output, engine, repositories, prepared, prefix, release, manifest, searched, target)
        copy = output / source.procedure
        copy_files(source.folder, copy, source.files)  # byte copies, in their layout
        write_new(output / ELEMENTS_NAME, document_bytes(manifest))
        if order_bytes is not None:
            write_new(output / ORDER_NAME, order_bytes)
        copied = copy / (WALK_RESULT_NAME if source.procedure == "walk" else SEARCH_RESULT_NAME)
        state = next(entry for entry in source.result["states"] if entry["state"] == b)
        code = f"{source.procedure}_mismatch"
        run, _ = read_walk_state(copy, state, values=True, code=code)
        isolation.after, isolation.after_state = ((run.response_path, run.record_path), as_checked(run)), b
        isolation.target_only = source.target_only

        if order_document is None:  # the files, then the groups that share an identifier
            position = {element: index for index, element in enumerate(isolation.manifest_order)}
            levels = [file_units(manifest, searched)]
            kept = isolation.ddmin(levels[-1])
            levels.append(sorted((group for unit in kept for group in identifier_groups(unit, changed)),
                                 key=lambda group: position[group[0]]))
        else:  # the groups of the order file
            levels = [first]
        kept = isolation.ddmin(levels[-1])
        levels.append([[element] for unit in kept for element in unit])
        selected = isolation.ordered(element for unit in isolation.ddmin(levels[-1]) for element in unit)
        selected = isolation.leave_groups_out(selected, changed, levels)
        groups = identifier_groups(selected, changed)
        without = [{"element": element, **outcome} for element, outcome in
                   zip(selected, isolation.without(selected, [[element] for element in selected]))]
        without_groups = [{"elements": group, **outcome} for group, outcome in
                          zip(groups, isolation.without(selected, groups))]
        result = {
            "document": "isolation_result", "contract_version": CONTRACT_VERSION, "stage": stage,
            "isolation_id": prefix,
            source.procedure: {f"{source.procedure}_id": source.id, "result": artifact_reference(output, copied)},
            "step": {"from_state": a, "to_state": b, "revision": named,
                     "compare": _in_copy(step["compare"], source.procedure)},
            "tolerance": prepared.profile, "target": target.document(),
            "manifest": artifact_reference(output, output / ELEMENTS_NAME),
            **({"order": artifact_reference(output, output / ORDER_NAME)} if order_bytes is not None else {}),
            "held": held,
            "elements": [element for unit in levels[0] for element in unit]
                        + [change["id"] for change in manifest["changes"] if change["id"] in left_out],
            "levels": [{"units": units} for units in levels],
            "runs": isolation.runs, "selected": selected, "without": without, "without_groups": without_groups,
            "counts": isolation.counts(),
        }
        result_path = output / RESULT_NAME
        write_document(result_path, result, LOCALISE_SCHEMA)
        wall_times = isolation.write_wall_times()
        inputs = [{"role": f"{source.procedure}_result", "artifact": artifact_reference(output, copied)}]
        if order_bytes is not None:
            inputs.append({"role": "element_order", "artifact": artifact_reference(output, output / ORDER_NAME)})
        record_path = isolation.write_isolation_record(inputs, result_path, wall_times)
    return IsolationResult(result, result_path, record_path)
