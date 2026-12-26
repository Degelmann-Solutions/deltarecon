"""The walk of ``contracts/v3/localise.md``: every state between two recorded results.

A walk reads the records of two succeeded runs without enabled changes, the older one
first, derives the change manifest of the history between the revisions they name, runs
state 0 to state n on the common selection of both records, checks state 0 against the
older and state n against the newer recorded result, compares each state that ran with
the one that ran before it, and writes one walk result: per revision and quantity the
contribution of that revision. This module knows no engine and no kind of reference: it
compares opaque references for equality and asks the engine everything else.

Before anything runs:

- neither record is that of a target-only run (``target_only_record``), and the response of each
  names the domain reference the engine declares for its stage (``domain_reference_mismatch``; a
  response written before 3.2 of a stage other than ``liability_cashflow`` names none,
  ``unsupported_stage``);
- both records name one stage (``stage_mismatch``) and one selection
  (``selection_mismatch``);
- the manifest is derived as by ``derive``;
- a kind the engine can hold whose references are equal in both records is held at the
  older release for every state; every other kind a revision determines moves with the
  states. For each moving kind the engine's identity of the base revision must name what
  the older record names, and its identity of the last revision what the newer record
  names; otherwise the walk refuses with ``reference_mismatch``;
- the engine resolves the release every state is requested on;
- when a kind is held and the engine offers the optional operation ``stage_classes``, the engine
  names, per revision, the classes of the changed paths it uses for the stage
  (:func:`ask_stage_classes`): each held kind of the result then names, in ``not_shown_for_stage``,
  the revisions of ``not_shown`` that change a path of its classes the stage uses. An answer that
  is faulty is a fault of the engine, a :class:`~degelmann.deltarecon.protocol.UsageError`, and no
  refusal.

A refusal raises a :class:`~degelmann.deltarecon.documents.Rejection` and writes nothing. The output
folder must not exist; a walk that is interrupted leaves no folder behind. It receives:

- ``changes.json``, the derived manifest;
- ``older/`` and ``newer/``: request, response, export, and record of the two recorded
  runs, byte for byte, and ``tolerance.json``, the tolerance file as given;
- ``state-00/`` to ``state-<n>/``: one normal run per state, with a copy of the manifest
  from state 1 on;
- at the root, the comparisons the walk keeps: ``step-<k>.compare.*`` for a step that
  contributes, ``state-<k>.check-older.*`` and ``state-<k>.check-newer.*`` for an end
  that is not reproduced;
- ``walk.result.json`` and ``walk.run-record.json``.

Sums are exact: ``math.fsum`` rounds the exact sum once, to the nearest binary64 value, ties
to even. Where ``fsum`` overflows on the way, the walk adds the values as integer multiples of
2**-1074, which every binary64 value is, and rounds that exact sum once in the same way.

The checks before the first run, the folder setup, the run of a state, the checks of the
ends, and the comparisons kept are shared with the search of ``degelmann/deltarecon/search.py``
(:func:`prepare`, :class:`States`), as is the reader of a walk folder
(:func:`read_walk_folder`), which applies the reader rules of a walk folder. The environment rule
(:func:`same_environment`) and the list of the files a copy of a folder holds (:func:`closure`) also serve the
reader of a search folder of ``degelmann/deltarecon/search.py``, which an isolation applies.
"""
from __future__ import annotations

import json
import math
import os
import shutil
from collections.abc import Iterator, Mapping, Set
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path

from . import changes as changes_contract
from .compare import (COMPARE_REQUEST, CheckedRun, CompareResult, align, compare, compare_request_document,
                      compare_runs, domain_reference, read_tolerance, shows_no_deviation)
from .derive import CLASS_ORDER, build_manifest, read_derive_input, remainder
from .documents import (CONTRACT_VERSION, RECORD_SCHEMA, RUN_SCHEMA, SCHEMA_FOLDERS, Rejection, artifact_file,
                        artifact_path, artifact_reference, check_artifact, copy_files, document_bytes, is_file,
                        parse_document, read_bytes, read_document, sha256_file, write_document, write_new)
from .protocol import Engine, UsageError
from .replay import RecordedRun, check_recorded_stage, check_response
from .run import RunResult, run_record, run_request, run_request_document

LOCALISE_SCHEMA = "localise.schema.json"
MANIFEST_NAME = "changes.json"
REQUEST_NAME = "request.json"
TOLERANCE_NAME = "tolerance.json"
RESULT_NAME = "walk.result.json"
RECORD_NAME = "walk.run-record.json"
OLDER, NEWER = "older", "newer"
# The optional operation of an engine that a walk and a search ask when they hold a kind, and the member of a
# held entry that its answer gives.
STAGE_CLASSES = "stage_classes"
NOT_SHOWN_FOR_STAGE = "not_shown_for_stage"
# Every finite binary64 value is an integer multiple of 2**-1074.
_SHIFT = 1074


@dataclass
class WalkResult:
    result: dict = field(repr=False)
    result_path: Path
    record_path: Path

    @property
    def attributed(self) -> bool:
        """Both ends ran and are reproduced, so every revision is attributed."""
        ends = self.result["ends"]
        return ends["zero"]["outcome"] == ends["n"]["outcome"] == "reproduced"


# --- exact sums ------------------------------------------------------------------------


def _scaled(value: float) -> int:
    """``value`` as an integer multiple of 2**-1074, exactly."""
    numerator, denominator = float(value).as_integer_ratio()
    return numerator << (_SHIFT - (denominator.bit_length() - 1))


def written(total: int) -> float | None:
    """An exact sum in units of 2**-1074, rounded to the nearest binary64 value; ``None`` when
    it does not fit a finite one."""
    try:
        return total / (1 << _SHIFT)  # integer division into a float is correctly rounded
    except OverflowError:
        return None


def exact_sum(terms: list[float], pairs: list[tuple[float, float]], absolute: bool) -> float | None:
    """The exact sum of ``terms`` rounded once to the nearest binary64 value; ``None`` when it does
    not fit a finite one. ``pairs`` are the ``(a, b)`` the terms come from, for the integer method
    when ``fsum`` overflows on the way."""
    try:
        total = math.fsum(terms)
    except OverflowError:
        total = math.inf
    if math.isfinite(total):
        return total + 0.0
    if absolute:
        return written(sum(_scaled(max(a, b)) - _scaled(min(a, b)) for a, b in pairs))
    return written(sum(_scaled(b) - _scaled(a) for a, b in pairs))


def exact_sums(left: CheckedRun, right: CheckedRun,
               names: list[str]) -> tuple[list[float | None], list[float | None]]:
    """Per quantity of ``names``: the sum of ``right - left`` over every coordinate and the sum of
    its absolute values, each the exact sum rounded once to the nearest binary64 value, ``None``
    when it does not fit a finite one. Both runs are aligned on projection periods first, as in a
    comparison; a missing coordinate counts as 0."""
    left, right = align(left), align(right)
    left_index = {quantity["name"]: i for i, quantity in enumerate(left.response["quantities"])}
    right_index = {quantity["name"]: i for i, quantity in enumerate(right.response["quantities"])}
    positions = [(j, left_index.get(name), right_index.get(name)) for j, name in enumerate(names)]
    same_layout = all(a == b for _, a, b in positions)
    pairs: list[list[tuple[float, float]]] = [[] for _ in names]
    for key in left.values.keys() | right.values.keys():
        old, new = left.values.get(key), right.values.get(key)
        if same_layout and old == new:
            continue
        for j, at_left, at_right in positions:
            a = old[at_left] if old is not None and at_left is not None else 0.0
            b = new[at_right] if new is not None and at_right is not None else 0.0
            if a != b:
                pairs[j].append((a, b))
    signed, absolute = [], []
    for found in pairs:
        signed.append(exact_sum([term for a, b in found for term in (b, -a)], found, False))
        absolute.append(exact_sum([term for a, b in found for term in (max(a, b), -min(a, b))], found, True))
    return signed, absolute


# --- reading the two records -------------------------------------------------------------


def _references(release: dict, kind: str) -> list[str]:
    """The references of one kind, as a set: compared for equality and nothing else."""
    return sorted(json.dumps(reference, sort_keys=True, ensure_ascii=False)
                  for reference in release["references"] if reference["kind"] == kind)


def held_kinds(older: dict, newer: dict, holdable, determines) -> list[str]:
    """The determined kinds the engine can hold whose references are present and equal in both identities."""
    return sorted(kind for kind in holdable if kind in determines
                  and _references(older, kind) and _references(older, kind) == _references(newer, kind))


def _selection(request: dict) -> tuple[str, frozenset]:
    selection = request["selection"]
    return selection["mode"], frozenset(selection.get("model_point_ids", []))


def as_checked(run) -> CheckedRun:
    """The checked values of a recorded run, or of a run whose values were read, as they are held."""
    return CheckedRun(run.response, run.values)


def compare_in_memory(stage: str, compare_id: str, tolerance: dict, left: CheckedRun,
                      right: CheckedRun) -> tuple[dict, list[dict]]:
    """:func:`~degelmann.deltarecon.compare.compare_runs` on two checked runs, with a request held in
    memory only: nothing is written."""
    return compare_runs({"stage": stage, "compare_id": compare_id, "tolerance": tolerance}, left, right)


# --- the checks before the first run --------------------------------------------------


@dataclass
class Prepared:
    """What the checks before the first run establish, for a walk and for a search."""

    older: RecordedRun = field(repr=False)
    newer: RecordedRun = field(repr=False)
    profile: dict
    manifest: dict = field(repr=False)
    hold: list[str]
    base: dict
    holdable: dict = field(repr=False)
    # Per revision the classes of the changed paths the engine uses for the stage, once a walk or a search asked
    # the engine (:func:`ask_stage_classes`); ``None`` when the engine was not asked.
    stage_classes: dict | None = field(default=None, repr=False)

    @property
    def stage(self) -> str:
        return self.older.record["stage"]

    @property
    def ids(self) -> list[str]:
        return [change["id"] for change in self.manifest["changes"]]

    @property
    def releases(self) -> tuple[dict, dict]:
        return self.older.record["releases"][0], self.newer.record["releases"][0]

    def held(self) -> list[dict]:
        """Per held kind: its classes and the revisions whose effect on it is not shown; once the engine named
        the classes each revision changes for the stage, also those of these revisions that change a path of the
        kind's classes the stage uses, in history order."""
        classes = {change["id"]: change["class"] for change in self.manifest["changes"]}
        ids = self.ids
        entries = []
        for kind in self.hold if ids else ():
            carried = set(self.holdable[kind])
            entry = {"kind": kind, "classes": [name for name in CLASS_ORDER if name in carried],
                     "not_shown": [i for i in ids if set(classes[i]) & carried]}
            if self.stage_classes is not None:
                entry[NOT_SHOWN_FOR_STAGE] = [i for i in entry["not_shown"]
                                              if self.stage_classes.get(i, frozenset()) & carried]
            entries.append(entry)
        return entries


def prepare(older_record: Path | str, newer_record: Path | str, engine: Engine, repositories: Path,
            tolerance: Path | str | None, procedure: str = "walk") -> Prepared:
    """The checks of ``localise.md`` before the first run. A refusal raises a :class:`Rejection`."""
    # The states are compared: a record that names another domain reference than the engine
    # declares, or none, is refused before anything runs, after the other refusals of the same
    # record, as for a regression.
    older = read_derive_input(older_record, engine.stages)
    check_recorded_stage(older, engine.stages)
    newer = read_derive_input(newer_record, engine.stages)
    check_recorded_stage(newer, engine.stages)
    stage = older.record["stage"]
    if newer.record["stage"] != stage:
        raise Rejection("stage_mismatch", f"The older record names the stage {stage}, the newer one "
                        f"the stage {newer.record['stage']}.")
    if _selection(older.request) != _selection(newer.request):
        runs = "every state" if procedure == "walk" else "its states"
        raise Rejection("selection_mismatch", f"The two records hold different selections; a {procedure} runs "
                        f"{runs} on the common selection of both.")
    profile = read_tolerance(tolerance, older.response["quantities"])
    old_release, new_release = older.record["releases"][0], newer.record["releases"][0]
    history = engine.history(old_release, new_release, repositories)
    manifest = build_manifest(history, stage, old_release["label"], engine.determines,
                              remainder(old_release, new_release, engine.determines))
    changes_contract.check_manifest_rules(manifest)

    holdable = engine.holdable
    hold = held_kinds(old_release, new_release, holdable, engine.determines)
    base = engine.state_release(old_release, None, frozenset(), repositories)
    start = engine.state_release(old_release, history.older, frozenset(), repositories)
    end = engine.state_release(old_release, history.newer, frozenset(hold), repositories)
    for kind in sorted(set(engine.determines) - set(hold)):
        for side, state, recorded in ((OLDER, start, old_release), (NEWER, end, new_release)):
            if _references(state, kind) != _references(recorded, kind):
                raise Rejection("reference_mismatch", f"The references of the kind {kind} move with the states, "
                                f"and the {'base' if side == OLDER else 'last'} revision does not name what the "
                                f"{side} record names.")
    engine.resolve(stage, base, repositories)
    return Prepared(older, newer, profile, manifest, hold, base, dict(holdable))


def checked_stage_classes(answer, manifest: dict, stage: str) -> dict[str, frozenset[str]]:
    """The answer of ``stage_classes`` once it passed its checks: a mapping from revisions of ``manifest`` to
    sets of classes, each class one that ``history`` gives for the revision. Anything else is a fault of the
    engine and raises a :class:`UsageError`."""
    given = {change["id"]: set(change["class"]) for change in manifest["changes"]}
    fault = f"the engine gives a faulty answer of {STAGE_CLASSES} for the stage {stage}: "
    form = fault + "it is no mapping from revisions to sets of classes"
    if not isinstance(answer, Mapping):
        raise UsageError(form)
    checked = {}
    for revision, classes in answer.items():
        if not isinstance(revision, str) or not isinstance(classes, Set):
            raise UsageError(form)
        if revision not in given:
            raise UsageError(fault + f"it names the revision {revision}, which the history between the two "
                             "records does not hold")
        further = sorted(str(name) for name in classes if name not in given[revision])
        if further:
            raise UsageError(fault + f"for the revision {revision} it names {', '.join(further)}, which is no "
                             "class of the paths the revision touches")
        checked[revision] = frozenset(classes)
    return checked


def ask_stage_classes(prepared: Prepared, engine: Engine, repositories: Path) -> None:
    """Ask the engine which classes of changed paths it uses for the stage, per revision, and keep the checked
    answer on ``prepared``, so that :meth:`Prepared.held` names per held kind the revisions that change a path
    the stage uses. The engine is asked once, with the two recorded release identities as ``history`` is, and
    only when it offers the optional operation ``stage_classes`` and a kind is held.

    A walk and a search call it after the checks before the first run and before they read a target or a walk
    folder, run a state, or create their folder. :func:`prepare` does not ask: an isolation shares it and
    needs no answer. A :class:`Rejection` and a :class:`UsageError` of the engine pass, as those of ``history``
    do. Any other exception, raised by the operation or by its answer while it is read, and an answer that
    fails :func:`checked_stage_classes` are faults of the engine and raise a :class:`UsageError`."""
    operation = getattr(engine, STAGE_CLASSES, None)
    if not callable(operation) or not prepared.held():
        return
    stage = prepared.stage
    try:  # the answer is read here as well: a mapping or a set of the engine may fail when it is iterated
        prepared.stage_classes = checked_stage_classes(operation(stage, *prepared.releases, repositories),
                                                       prepared.manifest, stage)
    except (Rejection, UsageError):
        raise
    except Exception as error:  # noqa: BLE001  (the engine's fault ends the command)
        lines = str(error).strip().splitlines()
        raise UsageError(f"the engine cannot name the classes of the changed paths it uses for the stage {stage}: "
                         f"{type(error).__name__}" + (f": {lines[-1].strip()}" if lines else "")) from None


def held_mismatch(stored: list[dict], prepared: Prepared, procedure: str = "walk") -> str | None:
    """What the held entries of a stored walk or search result differ in from those of ``prepared``, as the
    message of the refusal, or ``None`` when they agree. The entries pair by position and agree in ``kind``,
    ``classes``, and ``not_shown``; ``not_shown_for_stage`` is compared only when both entries carry it. A
    stored entry carries it when the engine of its walk or search offered ``stage_classes``, an entry of
    ``prepared`` when the present engine was asked: an isolation asks no engine and so compares the three
    members alone."""
    present = prepared.held()
    if len(stored) != len(present) or any(one[member] != other[member] for one, other in zip(stored, present)
                                           for member in ("kind", "classes", "not_shown")):
        return f"The {procedure} holds other kinds."
    for one, other in zip(stored, present):
        if (NOT_SHOWN_FOR_STAGE in one and NOT_SHOWN_FOR_STAGE in other
                and one[NOT_SHOWN_FOR_STAGE] != other[NOT_SHOWN_FOR_STAGE]):
            return (f"The {procedure} names other revisions that change a path the stage uses for the held kind "
                    f"{one['kind']}.")
    return None


def state_request(prepared: Prepared, k: int) -> tuple[dict, list[str], list[str] | None, dict]:
    """The release, the enabled changes, the held kinds (``None`` when none is held), and the
    selection of the request of state ``k``."""
    hold = list(prepared.hold) if k and prepared.hold else None
    return prepared.base, prepared.ids[:k], hold, prepared.older.request["selection"]


@contextmanager
def new_folder(output: Path):
    """Create ``output``; an error or an interruption removes it again, so that no folder blocks the next attempt."""
    output.mkdir(parents=True)
    try:
        yield
    except BaseException:
        shutil.rmtree(output, ignore_errors=True)
        raise


# --- the states ----------------------------------------------------------------------


class States:
    """The states of one walk or search while it writes its folder: the runs, the end checks,
    and the comparisons it keeps."""

    procedure = "walk"
    record_name = RECORD_NAME

    def __init__(self, output: Path, engine: Engine, repositories: Path, prepared: Prepared, prefix: str):
        self.output, self.engine, self.repositories = output, engine, repositories
        self.prepared = prepared
        self.older, self.newer, self.manifest = prepared.older, prepared.newer, prepared.manifest
        self.base, self.hold, self.profile = prepared.base, prepared.hold, prepared.profile
        self.stage = prepared.stage
        self.prefix = prefix
        self.ids = prepared.ids
        self.width = max(2, len(str(len(self.ids))))
        self.names = [quantity["name"] for quantity in self.older.response["quantities"]]
        self.manifest_bytes = document_bytes(self.manifest)
        self.states, self.findings = [], []
        self.compares: list[Path] = []  # the compare results written, in the order of writing

    def name(self, k: int) -> str:
        return f"state-{k:0{self.width}d}"

    def setup(self, tolerance: Path | str | None) -> None:
        """The manifest, the copies of the two recorded runs, and the tolerance file."""
        write_new(self.output / MANIFEST_NAME, self.manifest_bytes)
        self.copy_recorded(self.older, OLDER)
        self.copy_recorded(self.newer, NEWER)
        if tolerance is not None:
            write_new(self.output / TOLERANCE_NAME, Path(tolerance).read_bytes())

    # The recorded runs, byte for byte.
    def copy_recorded(self, recorded: RecordedRun, side: str) -> None:
        copy_files(recorded.folder, self.output / side, recorded.files())

    def recorded_files(self, recorded: RecordedRun, side: str) -> tuple[Path, Path]:
        return (artifact_path(self.output / side, recorded.response_ref),
                self.output / side / recorded.record_path.name)

    def state_changes(self, k: int) -> tuple[list[str], list[str] | None]:
        """The enabled changes and the held kinds of the request of state ``k``."""
        return state_request(self.prepared, k)[1:3]

    def carried(self, k: int, outcome: str) -> str:
        return (f"State {k} ended with the outcome {outcome}; its revisions are carried "
                "by the next state that runs.")

    # One state: a normal run of the run contract in a folder of its own; with ``target`` a target-only run.
    def run_state(self, k: int, target: dict | None = None) -> tuple[RunResult, dict]:
        folder = self.output / self.name(k)
        folder.mkdir()
        enabled, hold = self.state_changes(k)
        changes = {"enabled": enabled}
        if k:
            write_new(folder / MANIFEST_NAME, self.manifest_bytes)
            changes["manifest"] = artifact_reference(folder, folder / MANIFEST_NAME)
            if hold:
                changes["hold"] = hold
        request = run_request_document(self.stage, f"{self.prefix}-state-{k}", self.base, changes,
                                       self.older.request["selection"], f"the request of state {k}", target)
        write_new(folder / REQUEST_NAME, document_bytes(request))
        run = run_request(folder / REQUEST_NAME, self.engine, self.repositories)
        self.add_state(k, self.ids[k - 1] if k else None, request["run_id"], run)
        return run, request

    def add_state(self, k: int, revision: str | None, run_id: str, run: RunResult, reused: bool = False) -> None:
        """The entry of state ``k`` among the states of the result, and its finding when it did not
        succeed. ``reused``: the state is taken from a walk; the member stands before ``response``."""
        entry = {"state": k, **({"revision": revision} if k else {}), "run_id": run_id, "outcome": run.outcome,
                 **({"reused": True} if reused else {}),
                 "response": artifact_reference(self.output, run.response_path)}
        if run.outcome == "succeeded":
            entry["export"] = artifact_reference(self.output, run.export_path)
        self.states.append(entry)
        if run.outcome != "succeeded":
            self.did_not_run(k, run)

    def did_not_run(self, k: int, run: RunResult) -> None:
        """The finding ``state_did_not_run`` of state ``k``, built from the response of its run."""
        response = run.response
        if run.outcome == "failed":
            diagnostic = Rejection("model_point_failed", "A model point of the state could not be calculated.",
                                   model_point_ids=sorted({point["model_point_id"]
                                                           for point in response["failed_model_points"]}))
            diagnostic = diagnostic.diagnostic()
        else:
            diagnostic = response["diagnostics"][0]
        finding = {"code": "state_did_not_run", "message": self.carried(k, run.outcome), "state": k}
        if k:
            finding["revisions"] = [self.ids[k - 1]]
        finding["diagnostic"] = diagnostic
        self.findings.append(finding)

    def checked(self, run: RunResult, request: dict) -> CheckedRun:
        """The checked values of a state. The values the run holds in memory are taken from it, so
        that it does not keep them; a run whose values were taken is read again from its export."""
        values, run.values = run.values, None
        return CheckedRun(run.response, check_response(request, run.response, run.response_path.parent, values))

    # A comparison the procedure keeps, written at the root of the folder. ``runs`` are the two
    # sides, already checked, so that the comparison does not read their exports again. A side
    # without a run record names its response alone; ``profile`` replaces the tolerance profile.
    def write_compare(self, prefix: str, compare_id: str, left: tuple[Path, Path | None],
                      right: tuple[Path, Path | None],
                      runs: tuple[CheckedRun, CheckedRun] | None = None,
                      profile: dict | None = None) -> CompareResult:
        def side(paths: tuple[Path, Path | None]) -> tuple[dict, dict | None]:
            return tuple(None if path is None else artifact_reference(self.output, path) for path in paths)

        request = compare_request_document(self.stage, compare_id, side(left), side(right),
                                           self.profile if profile is None else profile)
        request_path = self.output / f"{prefix}.request.json"
        write_document(request_path, request, COMPARE_REQUEST)
        compared = compare(request_path, result_name=f"{prefix}.result.json",
                           record_name=f"{prefix}.run-record.json",
                           signature_name=f"{prefix}.signature-table.json",
                           deviations_name=f"{prefix}.deviations.csv", runs=runs)
        self.compares.append(compared.result_path)
        return compared

    def reference(self, compared: CompareResult) -> dict:
        reference = {"result": artifact_reference(self.output, compared.result_path)}
        if compared.deviations_path is not None:
            reference["deviations"] = artifact_reference(self.output, compared.deviations_path)
        return reference

    def check_end(self, k: int, state: CheckedRun, run: RunResult, recorded: RecordedRun, side: str) -> dict:
        """State ``k`` against the recorded result of one end: no deviation, no added or removed coordinate."""
        compare_id = f"{self.prefix}-state-{k}-check-{side}"
        checked = as_checked(recorded)  # built once, so that its alignment is built once
        result, deviations = compare_in_memory(self.stage, compare_id, self.profile, checked, state)
        if shows_no_deviation(result, deviations):
            return {"state": k, "outcome": "reproduced"}
        compared = self.write_compare(f"{self.name(k)}.check-{side}", compare_id,
                                      self.recorded_files(recorded, side), (run.response_path, run.record_path),
                                      (checked, state))
        end = {"state": k, "outcome": "not_reproduced", "compare": self.reference(compared)}
        code = "state_zero_not_reproduced" if side == OLDER else "state_n_not_reproduced"
        self.findings.append({"code": code, "message": f"State {k} does not reproduce the {side} recorded result "
                              f"under the tolerance of the {self.procedure}.", "state": k,
                              "compare": end["compare"]})
        return end

    def contributions(self, from_k: int, to_k: int, left: CheckedRun, right: CheckedRun, names: list[str],
                      contributes: list[bool], table: dict | None) -> list[dict]:
        """One contribution per quantity of ``names``: the flag, the exact sums, and the signature row."""
        revisions = self.ids[from_k:to_k]
        signed, absolute = exact_sums(left, right, names)
        rows = {row["quantity"]: row for row in (table or {}).get("rows", [])}
        entries = []
        for name, flag, total, size in zip(names, contributes, signed, absolute):
            contribution = {"quantity": name, "contributes": flag}
            for member, value in (("sum", total), ("absolute_sum", size)):
                if value is None:
                    self.findings.append({
                        "code": "non_finite_difference",
                        "message": f"The {member.replace('_', ' ')} of {name} from state {from_k} to state {to_k} "
                                   "does not fit a finite binary64 number and is not written.",
                        "state": to_k, "revisions": revisions, "quantity": name})
                else:
                    contribution[member] = value
            if flag and name in rows:  # a quantity that does not contribute holds no signature row
                contribution["signature"] = rows[name]
            entries.append(contribution)
        return entries

    def write_record(self, outcome: str, result_path: Path, tolerance: Path | str | None,
                     further_inputs: list[dict] = (), switches: list[str] = ()) -> Path:
        """The run record of the procedure: the two recorded runs as copied, the tolerance file, the
        manifest, the result, every comparison kept, and the opt-in switches that were on."""
        output = self.output
        inputs = [{"role": "older_record",
                   "artifact": artifact_reference(output, self.recorded_files(self.older, OLDER)[1])},
                  {"role": "newer_record",
                   "artifact": artifact_reference(output, self.recorded_files(self.newer, NEWER)[1])}]
        if tolerance is not None:
            inputs.append({"role": "tolerance", "artifact": artifact_reference(output, output / TOLERANCE_NAME)})
        inputs += list(further_inputs)
        outputs = [{"role": "change_manifest", "artifact": artifact_reference(output, output / MANIFEST_NAME)},
                   {"role": "result", "artifact": artifact_reference(output, result_path)}]
        outputs += [{"role": "compare_result", "artifact": artifact_reference(output, path)}
                    for path in self.compares]
        record = run_record(self.stage, self.procedure, outcome, inputs, list(self.prepared.releases), [], outputs,
                            switches)
        record_path = output / self.record_name
        write_document(record_path, record, RECORD_SCHEMA)
        return record_path


# --- the walk --------------------------------------------------------------------------


class _Walk(States):
    """The state of one walk while it writes its folder."""

    def step(self, from_k: int, to_k: int, left: CheckedRun, right: CheckedRun,
             left_run: RunResult, right_run: RunResult) -> None:
        """The step from state ``from_k`` to state ``to_k`` and the revisions it carries."""
        revisions = self.ids[from_k:to_k]
        compare_id = f"{self.prefix}-step-{to_k}"
        result, deviations = compare_in_memory(self.stage, compare_id, self.profile, left, right)
        contributes = flags(result, deviations, self.names)
        entry = {"from_state": from_k, "to_state": to_k, "revisions": revisions}
        table = None
        if any(contributes):
            compared = self.write_compare(f"step-{to_k:0{self.width}d}.compare", compare_id,
                                          (left_run.response_path, left_run.record_path),
                                          (right_run.response_path, right_run.record_path), (left, right))
            entry["compare"] = self.reference(compared)
            table = compared.table
            if compared.outcome != "compared":
                self.findings.append({
                    "code": "step_not_compared",
                    "message": f"The comparison of state {from_k} with state {to_k} has the outcome "
                               f"{compared.outcome}; the sums are kept and every quantity contributes.",
                    "state": to_k, "revisions": revisions, "diagnostic": compared.result["diagnostics"][0],
                    "compare": entry["compare"]})
        entry["contributions"] = self.contributions(from_k, to_k, left, right, self.names, contributes, table)
        self.steps.append(entry)

    def totals(self) -> list[dict]:
        """The deviation between the two recorded results, per quantity."""
        signed, _ = exact_sums(as_checked(self.older), as_checked(self.newer), self.names)
        totals = []
        for name, value in zip(self.names, signed):
            totals.append({"quantity": name, **({"sum": value} if value is not None else {})})
            if value is None:
                self.findings.append({"code": "non_finite_difference",
                                      "message": f"The deviation of {name} between the two recorded results does "
                                                 "not fit a finite binary64 number and is not written.",
                                      "quantity": name})
        return totals

    def run(self) -> tuple[dict, dict, list[str]]:
        """Run every state. Return the two ends and the revisions left unattributed."""
        self.steps = []
        n = len(self.ids)
        not_run = {"state": n, "outcome": "not_run"}
        run, request = self.run_state(0)
        if run.outcome != "succeeded":
            return {"state": 0, "outcome": "not_run"}, not_run, list(self.ids)
        state = self.checked(run, request)
        zero = self.check_end(0, state, run, self.older, OLDER)
        if zero["outcome"] != "reproduced":
            last = self.check_end(0, state, run, self.newer, NEWER) if n == 0 else not_run
            return zero, last, list(self.ids)
        previous = (0, state, run)
        for k in range(1, n + 1):
            run, request = self.run_state(k)
            if run.outcome != "succeeded":
                continue
            state = self.checked(run, request)
            self.step(previous[0], k, previous[1], state, previous[2], run)
            previous = (k, state, run)
        if previous[0] != n:
            return zero, not_run, self.ids[previous[0]:]
        return zero, self.check_end(n, previous[1], previous[2], self.newer, NEWER), []


def flags(result: dict, deviations: list[dict], names: list[str]) -> list[bool]:
    """Per quantity of ``names``: whether a comparison differs for it. A coordinate of the quantity
    deviates, or a coordinate is added or removed; a comparison without the outcome ``compared``
    differs for every quantity."""
    if result["outcome"] != "compared":
        return [True] * len(names)
    coverage = bool(result["added"] or result["removed"])
    deviating = {deviation["quantity"] for deviation in deviations}
    return [coverage or name in deviating for name in names]


def walk(older_record: Path | str, newer_record: Path | str, output: Path | str, engine: Engine,
         repositories: Path | str | None = None, tolerance: Path | str | None = None) -> WalkResult:
    """Walk every state between two recorded runs and write the walk result into ``output``."""
    output = Path(output).resolve()
    repositories = engine.repositories_folder(repositories)
    if output.exists():
        raise UsageError(f"{output} exists already; a walk overwrites no file")
    prepared = prepare(older_record, newer_record, engine, repositories, tolerance)
    ask_stage_classes(prepared, engine, repositories)
    older, newer = prepared.older, prepared.newer
    old_release, new_release = prepared.releases

    with new_folder(output):
        state = _Walk(output, engine, repositories, prepared,
                      f"walk-{older.request['run_id']}-{newer.request['run_id']}")
        state.setup(tolerance)
        zero, last, unattributed = state.run()
        held = prepared.held()
        totals = state.totals()
        result = {
            "document": "walk_result", "contract_version": CONTRACT_VERSION, "stage": prepared.stage,
            "walk_id": state.prefix,
            "manifest": artifact_reference(output, output / MANIFEST_NAME),
            "older": {"run_id": older.request["run_id"], "release_label": old_release["label"]},
            "newer": {"run_id": newer.request["run_id"], "release_label": new_release["label"]},
            "tolerance": prepared.profile, "held": held, "remainder": prepared.manifest["history"]["remainder"],
            "ends": {"zero": zero, "n": last}, "states": state.states, "steps": state.steps,
            "unattributed": unattributed, "totals": totals, "findings": state.findings,
        }
        result_path = output / RESULT_NAME
        write_document(result_path, result, LOCALISE_SCHEMA)
        outcome = "attributed" if zero["outcome"] == last["outcome"] == "reproduced" else "not_attributed"
        record_path = state.write_record(outcome, result_path, tolerance)
    return WalkResult(result, result_path, record_path)


# --- reading a walk folder -----------------------------------------------------------


@dataclass
class WalkFolder:
    """A walk folder that passed the reader rules of ``localise.md`` and fits a search."""

    folder: Path
    result: dict = field(repr=False)
    record: dict = field(repr=False)
    files: list[str] = field(repr=False)  # the walk documents and what they reference, see :func:`closure`


def _mismatch(message: str, code: str = "walk_mismatch") -> Rejection:
    return Rejection(code, message)


def _artifact_nodes(node) -> Iterator[tuple[dict, bool]]:
    """Every artifact reference of a document, an object with exactly ``path`` and ``sha256``, each with whether a
    folder has to hold the file. It need not hold the manifest of a change set that enables no change: a request may
    name one and its response then repeats it, but a run does not read it, and the copy of a recorded run does not
    hold it. A member ``manifest`` of such a set that is no reference is passed over with all it holds.

    A release reference in a release identity or in a remainder is opaque and is not followed: the copy of a recorded
    run does not hold its artifact either. So the members ``release`` and ``releases`` are passed over, and a member
    ``remainder`` in the form the schemas give it, a list of objects with exactly ``kind``, ``from``, and ``to``. One
    of another form, as a realisation of a type of the engine's own may hold it, is followed like any other member."""
    if isinstance(node, dict):
        if set(node) == {"path", "sha256"}:
            yield node, True
        for key, value in node.items():
            if key == "manifest" and node.get("enabled") == []:
                if isinstance(value, dict) and set(value) == {"path", "sha256"}:
                    yield value, False
            elif key == "remainder" and isinstance(value, list) and all(
                    isinstance(entry, dict) and set(entry) == {"kind", "from", "to"} for entry in value):
                continue
            elif key not in ("release", "releases"):
                yield from _artifact_nodes(value)
    elif isinstance(node, list):
        for value in node:
            yield from _artifact_nodes(value)


def _referenced(folder: Path, relative: str, reference: dict, code: str, procedure: str) -> str:
    """The file that ``reference`` in the file ``relative`` of a walk or a search folder names, which exists below
    ``folder`` with its hash. By relative path, as the reference names it: a link keeps its own name, and the file it
    leads to has to lie below ``folder`` as well. The reference is followed from the name of the file that holds it,
    also when that file is a link, and not from the place its link leads to."""
    try:
        path = Path(os.path.normpath(artifact_path((folder / relative).parent, reference)))
        inner = path.relative_to(folder).as_posix()
        path.resolve().relative_to(folder)
    except (Rejection, ValueError):  # a path that names a drive, or one that leads out of the folder, also by a link
        raise _mismatch(f"The file {relative} references a file outside the {procedure} folder.", code) from None
    if not is_file(path) or sha256_file(path) != reference["sha256"]:
        raise _mismatch(f"The file {inner}, which {relative} references, is missing or has another hash.", code)
    return inner


def closure(folder: Path, starts: list[str], code: str = "walk_mismatch", procedure: str = "walk",
            whole: bool = False) -> list[str]:
    """The files ``starts`` name and every file their documents reference outside the release references of a
    release identity or of a remainder, directly or through a referenced document, each referenced one existing
    below ``folder`` with its hash. By relative path, as its reference names it, so that a copy holds it where the
    reference leads, also when it is a link in ``folder`` (:func:`_referenced`). The files of ``starts`` are taken by
    their name: none of these documents states the hash of the run record of a walk, a search, or a state, and such a
    record may be a link that leads out of ``folder``. A file that is missing, a referenced one outside the folder,
    as every path that names a drive, or of another hash, and a ``.json`` file that is not readable as a document,
    are refused with ``code``; ``procedure`` names the folder in the message.

    The manifest of a change set that enables no change is not asked for (:func:`_artifact_nodes`). Where ``folder``
    holds it and every file it references in turn, each with its hash, they are among the files, and so in every copy
    of the folder; else that reference is passed over. ``whole`` is for this second case alone, the files of such a
    manifest: a further one that they name is asked for, and a file that is no document has no references."""
    seen: dict[str, None] = {}
    manifests: list[tuple[str, dict]] = []  # those not asked for, each with the file that references it
    pending = list(starts)
    while pending:
        relative = pending.pop(0)
        if relative in seen:
            continue
        path = folder / relative
        if not is_file(path):
            raise _mismatch(f"The {procedure} folder holds no file {relative}.", code)
        seen[relative] = None
        try:
            document = parse_document(path.read_bytes())
        except Rejection as rejection:
            if whole or path.suffix != ".json":  # an export or a deviation file; a document may have another suffix
                continue
            raise _mismatch(f"The file {relative} of the {procedure} folder is not readable: {rejection.message}",
                            code) from None
        for reference, needed in _artifact_nodes(document):
            if needed or whole:
                pending.append(_referenced(folder, relative, reference, code, procedure))
            else:
                manifests.append((relative, reference))
    for relative, reference in manifests:
        # Passed over: a file is missing, altered, not readable, or nested too deeply, or a path is no text.
        with suppress(Rejection, UsageError, RecursionError, TypeError):
            manifest = _referenced(folder, relative, reference, code, procedure)
            seen |= dict.fromkeys(closure(folder, [manifest], code, procedure, whole=True))
    return sorted(seen)


def same_manifest(path: Path, manifest: dict) -> bool:
    """Whether the stored manifest at ``path`` is ``manifest`` byte for byte, apart from its contract
    version: a walk folder written under an earlier version the tool reads holds the same manifest
    with that version."""
    data = read_bytes(path)
    try:
        version = parse_document(data).get("contract_version")
    except Rejection:
        return False
    return (isinstance(version, str) and version in SCHEMA_FOLDERS
            and data == document_bytes({**manifest, "contract_version": version}))


def read_walk_folder(folder: Path | str, prepared: Prepared) -> WalkFolder:
    """A walk folder that passes the reader rules of ``localise.md`` and is a reference for a
    search of ``prepared``: the same records, manifest, tolerance profile, and held kinds
    (:func:`held_mismatch`), and for every state the request the search would send on the present engine.

    Raises a :class:`Rejection` with ``walk_not_attributed`` or ``walk_mismatch``, and a :class:`UsageError`
    for a file that cannot be read.
    """
    folder = Path(folder).resolve()
    record_path, result_path = folder / RECORD_NAME, folder / RESULT_NAME
    if not is_file(record_path) or not is_file(result_path):
        raise _mismatch(f"The folder holds no {RECORD_NAME} or no {RESULT_NAME}.")
    try:
        record = read_document(record_path, RECORD_SCHEMA, "run_record")
        result = read_document(result_path, LOCALISE_SCHEMA, "walk_result")
        for entry in record["inputs"] + record["outputs"]:  # rule 15
            check_artifact(folder, entry["artifact"])
    except Rejection as rejection:
        raise _mismatch(f"The walk folder fails a reader rule: {rejection.message}") from None
    if record["procedure"] != {"type": "walk"}:
        raise _mismatch("The run record of the folder is not that of a walk.")
    results = [entry["artifact"] for entry in record["outputs"] if entry["role"] == "result"]
    if [artifact["path"] for artifact in results] != [RESULT_NAME]:
        raise _mismatch(f"The run record of the walk does not list {RESULT_NAME} as its result.")
    if not record["stage"] == result["stage"] == prepared.stage:  # rule 16
        raise _mismatch("The walk names another stage than the two records.")
    if record["outcome"] != "attributed" or not (
            result["ends"]["zero"]["outcome"] == result["ends"]["n"]["outcome"] == "reproduced"):
        raise Rejection("walk_not_attributed", "The walk does not attribute every revision; it is no reference.")

    older, newer = prepared.older, prepared.newer
    walk_id = f"walk-{older.request['run_id']}-{newer.request['run_id']}"
    if result["walk_id"] != walk_id:
        raise _mismatch(f"The walk has the id {result['walk_id']}, not {walk_id}.")
    if record["releases"] != list(prepared.releases):  # rule 17
        raise _mismatch("The run record of the walk holds other release identities than the two records.")
    for role, recorded in (("older_record", older), ("newer_record", newer)):
        copies = [entry["artifact"] for entry in record["inputs"] if entry["role"] == role]
        if len(copies) != 1 or copies[0]["sha256"] != sha256_file(recorded.record_path):
            raise _mismatch(f"The walk was not started from the {role.split('_')[0]} record given.")
    manifest_path = artifact_file(folder, result["manifest"])
    if (manifest_path is None or sha256_file(manifest_path) != result["manifest"]["sha256"]
            or not same_manifest(manifest_path, prepared.manifest)):
        raise _mismatch("The manifest of the walk is not the one derived again.")
    if result["tolerance"] != prepared.profile:
        raise _mismatch("The walk has another tolerance profile.")
    difference = held_mismatch(result["held"], prepared)
    if difference is not None:
        raise _mismatch(difference)

    ids = prepared.ids
    n = len(ids)
    if [state["state"] for state in result["states"]] != list(range(n + 1)):
        raise _mismatch(f"The states of the walk are not the states 0 to {n}, each once and in order.")
    for state in result["states"]:
        k = state["state"]
        if (state.get("revision") != (ids[k - 1] if k else None)
                or state["run_id"] != f"{walk_id}-state-{k}"):
            raise _mismatch(f"State {k} of the walk does not name revision {k} of the manifest and its run id.")
    if result["ends"]["zero"]["state"] != 0 or result["ends"]["n"]["state"] != n or not (
            result["states"][0]["outcome"] == result["states"][n]["outcome"] == "succeeded"):
        raise _mismatch("The ends of the walk do not agree with the outcomes of state 0 and state n.")
    ran = [state["state"] for state in result["states"] if state["outcome"] == "succeeded"]
    expected = [(a, b, ids[a:b]) for a, b in zip(ran, ran[1:])]
    if [(step["from_state"], step["to_state"], step["revisions"]) for step in result["steps"]] != expected:
        raise _mismatch("The steps of the walk do not lead from each state that ran to the next one.")

    # Same environment: the walk ran every state on the request the search would send.
    starts = [RESULT_NAME, RECORD_NAME] + same_environment(folder, result["states"], prepared)
    return WalkFolder(folder, result, record, closure(folder, starts))


def same_environment(folder: Path, states: list[dict], prepared: Prepared, code: str = "walk_mismatch",
                     procedure: str = "walk", target=lambda k: None) -> list[str]:
    """The environment rule of ``localise.md`` for the states of a walk or a search folder: every state ran on
    the request a walk or a search of ``prepared`` would send on the present engine, its request names the target
    ``target(k)`` or none, and the response of a state that succeeded names the domain reference of the two
    records. Return the request and the run record of every state, by relative path. A state that breaks the
    rule is refused with ``code``; ``procedure`` names the folder in the message."""
    names = []
    for state in states:
        k = state["state"]
        try:
            response_path = artifact_path(folder, state["response"])
        except Rejection as rejection:
            raise _mismatch(f"The {procedure} folder holds no response of state {k}: {rejection.message}",
                            code) from None
        request_path, record_path = response_path.parent / REQUEST_NAME, response_path.parent / "run-record.json"
        for path in (request_path, record_path, response_path):
            if not is_file(path):
                raise _mismatch(f"The {procedure} folder holds no file {path.relative_to(folder).as_posix()}.", code)
        names += [path.relative_to(folder).as_posix() for path in (request_path, record_path)]
        try:
            request = read_document(request_path, RUN_SCHEMA, "run_request")
            state_record = read_document(record_path, RECORD_SCHEMA, "run_record")
        except Rejection:
            raise _mismatch(f"The folder of state {k} holds no readable request or run record.", code) from None
        if request.get("target") != target(k):
            if target(k) is None and procedure == "walk":  # a walk runs every state in full
                raise _mismatch(f"The request of state {k} of the walk names a target; a walk runs no target-only "
                                "state.", code)
            raise _mismatch(f"The request of state {k} of the {procedure} names another target than the "
                            f"{procedure} runs it on.", code)
        if state["outcome"] == "succeeded":  # its response names the domain reference of the two records
            try:
                response = read_document(response_path, RUN_SCHEMA, "run_response")
            except Rejection:
                raise _mismatch(f"The folder of state {k} holds no readable response.", code) from None
            if domain_reference(response) != domain_reference(prepared.older.response):
                raise _mismatch(f"The response of state {k} of the {procedure} names another domain reference than "
                                "the two records.", code)
        release, enabled, hold, selection = state_request(prepared, k)
        changes = request.get("changes", {})
        if (request.get("release") != release or changes.get("enabled") != enabled
                or changes.get("hold") != hold or request.get("selection") != selection
                or state_record.get("releases") != [release]):
            raise _mismatch(f"State {k} of the {procedure} ran on another request or another engine than the "
                            "present engine would run.", code)
        if enabled:  # they are revisions of the manifest derived again
            state_manifest = artifact_file(response_path.parent, changes["manifest"])
            if state_manifest is None or not same_manifest(state_manifest, prepared.manifest):
                raise _mismatch(f"State {k} of the {procedure} ran on another manifest than the one derived again.",
                                code)
    return names
