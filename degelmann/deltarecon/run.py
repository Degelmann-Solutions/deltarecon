"""The run procedure of ``contracts/v3/run.md``.

A run reads a run request and writes, beside it, the response, the per-model-point
export, and the run record. The calculation sits behind the
:class:`~degelmann.deltarecon.protocol.Engine` protocol; this module knows no engine. An
engine restores the release state a request names and applies the enabled changes to it;
this module copies no release and applies no change.

Order of the request checks: JSON profile, contract version, schema, stage, release
references, manifest and patch artifacts, manifest rules, combination rules, the held kinds
of ``changes.hold``, parameter inventory, selection.

An exception that an engine call raises while the engine resolves the release, restores it, reads
the model points, the parameters, the quantities, or the time basis, or closes it after the
projection ends the run with the outcome ``error`` and the diagnostic ``state_not_readable``; one
it raises while it projects the state, or while the outcomes of the projection are read, with the
diagnostic ``state_not_calculated``. This holds for a ``sys.exit`` too, whatever status it names. A
:class:`~degelmann.deltarecon.documents.Rejection` and a :class:`UsageError` keep their meaning, and
Ctrl+C ends the command, whatever handler the engine has set up for it. A state without a model point
gives ``no_model_point``, an id the schema forbids ``invalid_model_point_id``. A
:class:`ModelPointFailure` as the outcome of a model point still fails that point, and an error of the
core, such as another number of outcomes than model points, still stops the procedure. A session may
project the selection at once through ``project_many``; its outcomes are checked in writer order as
those of ``project``.

Every response that repeats a stage the engine declares, whatever its outcome, names after ``stage``
the domain reference the engine declares for it, ``domain_reference``; a rejection with
``unsupported_stage`` names none. The quantity names a session declares are checked against the
quantities of that declaration (rule 7).

A request with ``target`` is a target-only run: the session computes the target quantities
in the target window of each model point through ``project_target`` and evaluates no model
check. A target quantity the session does not declare is rejected with ``unknown_quantity``,
a target the session cannot compute with ``target_not_supported``, and a target period range
whose first period lies after its last with ``schema_violation``. A model point without a
period in its window is not computed and is absent from the response and the export.
"""
from __future__ import annotations

import json
import math
import re
import tempfile
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Mapping, Sequence

from . import changes as changes_contract
from . import interruption
from .documents import (CHANGES_SCHEMA, CONTRACT_VERSION, RECORD_SCHEMA, RUN_REQUEST, RUN_SCHEMA,
                        Rejection, artifact_reference, check_artifact, check_schema, check_version,
                        document_bytes, is_file, key_order, new_record_id, parse_document, read_bytes,
                        read_document, schema_errors, typed_key, validator, write_document, write_new)
from .elements import refuse_span
from .export import write_export
# Re-exported: other modules and the tests import these names from here.
from .protocol import (LIABILITY_CASHFLOW, SCRATCH_PREFIX, DomainReference, Engine, History,  # noqa: F401
                       ModelPointFailure, Revision, Session, StageDeclaration, UsageError, encodable, error_text)

if TYPE_CHECKING:
    from .replay import RecordedRun  # that module imports this one

RESPONSE_NAME = "response.json"
EXPORT_NAME = "results.csv"
RECORD_NAME = "run-record.json"
# The contract versions whose run responses have no member ``domain_reference``: a run written under
# one of them, as the tests write genuine earlier documents, names no domain reference.
WITHOUT_DOMAIN_REFERENCE = ("1.0", "2.0", "3.0", "3.1")
# The contract versions of a manifest whose elements name no span of several revisions.
WITHOUT_SPAN = ("1.0", "2.0", "3.0", "3.1", "3.2", "3.3", "3.4", "3.5", "3.6")


def check_supported_stage(stage: str, stages) -> None:
    """Refuse a stage that is not among ``stages``, the stages an engine declares, with
    ``unsupported_stage``."""
    if stage not in stages:
        raise Rejection("unsupported_stage", f"The stage {stage} is not supported.")


def request_stage(stage: str | None, stages) -> str:
    """The stage a command names, once it is among ``stages``; without one the engine's only stage.

    Raises :class:`UsageError` when none is named and the engine declares several.
    """
    if stage is not None:
        check_supported_stage(stage, stages)
        return stage
    declared = list(stages)
    if len(declared) != 1:
        raise UsageError(f"the engine declares the stages {', '.join(declared)}; name one with --stage")
    return declared[0]


def worker_outcome(call, *arguments) -> tuple[str, object]:
    """The outcome of ``call(*arguments)`` in a form a worker process returns: ``("ok", value)``, or
    ``("failed", message)`` when it raises :class:`ModelPointFailure`. Any other exception propagates."""
    try:
        return "ok", call(*arguments)
    except ModelPointFailure as failure:
        return "failed", str(failure)


def from_worker_outcome(outcome: tuple[str, object]):
    """The value of a :func:`worker_outcome`, or the :class:`ModelPointFailure` it holds."""
    kind, value = outcome
    return value if kind == "ok" else ModelPointFailure(value)


@dataclass
class RunResult:
    outcome: str
    response: dict
    response_path: Path
    record_path: Path | None = None
    export_path: Path | None = None
    record: dict | None = field(default=None, repr=False)
    # The values of a succeeded run as ``check_export`` reads them back from the export, by model
    # point id and period; ``None`` for a run that has not succeeded or once a caller took them.
    values: dict[tuple[str, int], list[float]] | None = field(default=None, repr=False)


def quantity_errors(domain: Sequence[str], names: list[str]) -> str | None:
    """Rule 7: declared names are names of ``domain``, unique, and in its order.

    ``domain`` holds the quantity names of the domain reference of a stage, in domain order.
    """
    domain = list(domain)
    if not names:
        return "no quantity is declared"
    if len(set(names)) != len(names):
        return "a quantity name is declared twice"
    unknown = [name for name in names if name not in domain]
    if unknown:
        return f"the domain reference defines no quantity {unknown[0]!r}"
    if names != [name for name in domain if name in names]:
        return "the quantity names stand in another order than the domain reference"
    return None


def load_change_set(request: dict, manifest_path: Path, realisations, holdable) -> list[dict]:
    """Check the change set of a request against its manifest. Return the enabled changes.

    Order: the manifest as a document, the artifacts of the enabled changes, the
    manifest rules, the combination rules. The caller has checked the manifest artifact.
    ``realisations`` are the types the engine declares; they are passed on uncut. The engine
    does not see the version of the manifest, so an element that names a span in a manifest
    of an earlier version is refused here, by rule 13. Rule 12 comes first, so the held kinds
    of the request are judged before that; ``holdable`` are the kinds the engine can hold.
    """
    manifest = read_document(manifest_path, CHANGES_SCHEMA)
    enabled = set(request["changes"]["enabled"])
    for change in manifest["changes"]:
        if change["id"] not in enabled:
            continue
        for artifact in changes_contract.artifacts(change["realisation"]):
            try:
                check_artifact(manifest_path.parent, artifact)
            except Rejection as rejection:
                rejection.change_ids = [change["id"]]
                raise
    changes_contract.check_manifest_rules(manifest)
    selected = changes_contract.check_combination(manifest, request, frozenset(realisations))
    if manifest["contract_version"] in WITHOUT_SPAN:
        changes_contract.check_hold(request, selected, holdable)
        refuse_span(selected)
    return selected


def select(request: dict, available: list[str]) -> list[str]:
    """Rule 5: the selected model point ids, in writer order."""
    selection = request["selection"]
    if selection["mode"] == "full":
        return sorted(set(available))
    unknown = sorted(set(selection["model_point_ids"]) - set(available))
    if unknown:
        raise Rejection("unknown_model_point", "The release holds no model point with this id.",
                        model_point_ids=unknown)
    return sorted(selection["model_point_ids"])


def check_parameters(parameters: list[dict]) -> None:
    """Reject a release state whose parameter inventory holds a non-finite number."""
    def finite(value) -> bool:
        if isinstance(value, (bool, str)):
            return True
        try:  # an integer too large for binary64 cannot be read back from the record
            return math.isfinite(float(value))
        except OverflowError:
            return False

    for parameter in parameters:
        if parameter["type"] == "scalar":
            values = [parameter["value"]]
        else:
            values = [value for row in parameter["rows"] for value in row["key"] + row["values"]]
        if not all(finite(value) for value in values):
            raise Rejection("non_finite_value", f"The parameter {parameter['name']} of the release "
                            "state holds a value that is not a finite number.")


class _EngineError(Exception):
    """An exception an engine call raised. The run ends with the outcome ``error`` and the diagnostic ``code``."""

    def __init__(self, error: BaseException, code: str):
        super().__init__(f"{type(error).__name__}: {error_text(error)}")
        self.error, self.code = error, code


class _StateError(Exception):
    """The restored state cannot be run: the outcome ``error`` with a diagnostic of its own."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.rejection = Rejection(code, message)


def _engine(call, *arguments, code: str = "state_not_readable"):
    """Call the engine. A rejection and a usage error pass, and Ctrl+C, which ends the command; any other exception
    is an engine error, which ends the run with the diagnostic ``code``, also one that is no ``Exception``, as a
    ``sys.exit`` raises it, or an extension written in Rust when it panics."""
    try:
        return call(*arguments)
    except (Rejection, UsageError, KeyboardInterrupt):
        raise
    except BaseException as error:
        raise _EngineError(error, code) from error


def check_release(engine: Engine, stage: str, release: dict, repositories: Path) -> None:
    """Have the engine check a release that a run is about to restore. A rejection, a usage error and Ctrl+C pass; any
    other exception is left to the run, which records it as its outcome."""
    with suppress(_EngineError):
        _engine(engine.resolve, stage, release, repositories)


@contextmanager
def _opened(engine: Engine, stage: str, release: dict, enabled: list[dict], manifest_dir: Path | None,
            repositories: Path, hold: frozenset[str] = frozenset()):
    """``engine.open`` with every exception of entering or leaving it as an engine error.

    An exception of the body wins over one that leaving raises while the body unwinds, but not over an
    interruption: Ctrl+C ends the command also while a state is closed after an error.
    """
    context = _engine(engine.open, stage, release, enabled, manifest_dir, repositories, hold)
    session = _engine(context.__enter__)
    try:
        yield session
    except BaseException as inside:
        try:
            context.__exit__(type(inside), inside, inside.__traceback__)
        except KeyboardInterrupt:
            raise
        except BaseException:  # noqa: BLE001  (the exception of the body is raised below)
            pass
        raise
    else:
        _engine(context.__exit__, None, None, None)


def _without_the_folder(text: str, folder: str, placeholder: str, rest: str) -> str:
    """``text`` with ``placeholder`` in the place of ``folder`` and of what the pattern ``rest`` matches after it: first
    as the system writes the folder, then with any separators, as a file error on Windows doubles every backslash."""
    folder = encodable(folder)  # as the text of an error writes it
    any_separators = r"[/\\]+".join(re.escape(part) for part in re.split(r"[/\\]+", folder))
    for pattern in (re.escape(folder), any_separators):
        text = re.sub(pattern + rest, placeholder, text)
    return text


def error_message(error: BaseException, repositories: Path) -> str:
    """``<kind>: <last line>`` of an exception, with the scratch and repositories folders as placeholders.

    So a repeated run that ends with the same error writes the same text, also with other folders. Only the absolute
    path of the two folders is replaced, as given and with every link in it resolved; any other path stands as the
    error words it, also that of one of the two whose name the error writes with escapes of its own, such as ``\\xa0``.
    A text does not tell where a path begins, so the folder is also replaced within a longer one that holds its whole
    path.
    """
    lines = error_text(error).strip().splitlines()
    text = type(error).__name__ + (f": {lines[-1].strip()}" if lines else "")
    temporary = {tempfile.gettempdir(), str(Path(tempfile.gettempdir()).resolve())}
    for folder in sorted(temporary, key=len, reverse=True):
        text = _without_the_folder(text, str(Path(folder) / SCRATCH_PREFIX), "<scratch>", r"[^/\\\s'\"]*")
    places = {str(Path(repositories).resolve()), str(Path(repositories).absolute())}
    for folder in sorted(places, key=len, reverse=True):
        if folder.strip("/"):  # the root of the system has no name
            # Not the beginning of another name, such as ``repos-old`` or ``repos.bak`` beside ``repos``.
            text = _without_the_folder(text, folder.rstrip("/\\"), "<repositories>", r"(?!-*\w|\.\w)")
    return text


def _check_model_point_ids(ids: list) -> None:
    """Every id the state yields is a string that the schema of an id allows."""
    id_schema = validator("common.schema.json#/$defs/id")
    for model_point_id in ids:
        if not isinstance(model_point_id, str) or not id_schema.is_valid(model_point_id):
            shown = json.dumps(model_point_id, ensure_ascii=False, default=str)
            raise _StateError("invalid_model_point_id", f"The release state yields the model point id "
                              f"{shown}, which the schema of an id forbids: an id is a non-empty string "
                              "without a control character.")


def read_inventory(session: Session) -> list[dict]:
    """The parameter inventory of a release state, as the run record holds it.

    The inventory an engine returns is checked against the schema of the record before
    anything is written, and brought into one order for every engine: parameters by name,
    the rows of a keyed table by key.
    """
    inventory = _engine(lambda: list(session.parameters()))
    errors = schema_errors(inventory, "common.schema.json#/$defs/parameter_inventory")
    names = [parameter["name"] for parameter in inventory] if not errors else []
    if not errors and len(set(names)) != len(names):
        errors = ["two parameters have the same name"]
    for parameter in inventory if not errors else []:
        rows = parameter.get("rows", [])
        if any(len(row["key"]) != len(parameter["key_columns"])
               or len(row["values"]) != len(parameter["value_columns"]) for row in rows):
            errors = [f"{parameter['name']}: a row does not hold one element per column"]
        elif len({typed_key(row["key"]) for row in rows}) != len(rows):
            errors = [f"{parameter['name']}: two rows have the same key"]
    if errors:
        raise RuntimeError(f"the engine returns a parameter inventory the record does not allow: {errors[0]}")
    check_parameters(inventory)
    ordered = [{**parameter, "rows": sorted(parameter["rows"], key=lambda row: key_order(row["key"]))}
               if parameter["type"] == "keyed_table" else parameter for parameter in inventory]
    return sorted(ordered, key=lambda parameter: parameter["name"])


def _projected(call, model_point_ids: list[str], *arguments) -> list:
    """The outcomes of ``call``, one per model point. An exception it raises, also while its outcomes are read
    one by one, ends the run with ``state_not_calculated``; another number of outcomes is an error of the core.
    Nothing is projected once the user has interrupted the command."""
    interruption.check()
    outcomes = _engine(lambda: list(call(model_point_ids, *arguments)), code="state_not_calculated")
    if len(outcomes) != len(model_point_ids):
        raise RuntimeError(f"the engine returns {len(outcomes)} outcomes for {len(model_point_ids)} "
                           "model points")
    return outcomes


def project_selection(session: Session, model_point_ids: list[str]) -> list:
    """The outcome of each id, in the given order: its periods, or its :class:`ModelPointFailure`.

    Through ``session.project_many`` when the session offers it, else ``project`` per id.
    """
    def one_by_one(model_point_ids: list[str]) -> list:
        outcomes = []
        for model_point_id in model_point_ids:
            interruption.check()  # the engine may have taken Ctrl+C for a failure of the point before
            try:
                outcomes.append(session.project(model_point_id))
            except ModelPointFailure as failure:
                outcomes.append(failure)
        return outcomes

    return _projected(getattr(session, "project_many", None) or one_by_one, model_point_ids)


def target_names(target: dict, names: list[str]) -> list[str]:
    """The target quantities among the declared ``names``, in declared order."""
    return [name for name in names if name in target["quantities"]]


def project_target(session: Session, model_point_ids: list[str], target: dict, names: list[str]) -> list:
    """The outcome of each id, in the given order, through ``session.project_target``."""
    periods = target.get("periods")
    window = None if periods is None else (periods["first"], periods["last"])
    return _projected(session.project_target, model_point_ids, target_names(target, names), window)


def calculate(session: Session, domain: Sequence[str], selected: list[str], available: list[str],
              names: list[str] | None = None, target: dict | None = None):
    """Project the selection. Return the export rows, the period ranges, and the failures.

    ``domain`` holds the quantity names of the stage of the request, as the engine declares them.
    ``names`` are the quantity names the session declares; without them they are read. With
    ``target`` only the target quantities are projected, in the target window of each point; a
    point without a period in its window is left out.
    """
    if names is None:
        names = [name for name, _ in _engine(lambda: list(session.quantities))]
    problem = quantity_errors(domain, names)
    if problem:
        raise RuntimeError(f"the engine declares quantities the stage does not allow: {problem}")
    # An id the release holds more than once fails in the core and is never projected.
    single = [model_point_id for model_point_id in dict.fromkeys(selected)
              if available.count(model_point_id) <= 1]
    if target is None:
        outcomes = dict(zip(single, project_selection(session, single)))
    else:
        outcomes = dict(zip(single, project_target(session, single, target, names)))
        names = target_names(target, names)
    rows, ranges, failures = [], [], []
    for model_point_id in selected:
        try:
            if available.count(model_point_id) > 1:
                raise ModelPointFailure("The release holds this model point id more than once.")
            periods = outcomes[model_point_id]
            if isinstance(periods, ModelPointFailure):
                raise periods
            if not periods and target is not None:
                continue  # no period in the target window: the point is not computed
            if not periods:
                raise ModelPointFailure("The model point has no period.")
            first = periods[0][0]
            for offset, (period, values) in enumerate(periods):
                if period != first + offset:
                    raise ModelPointFailure("The periods of the model point are not contiguous.")
                if len(values) != len(names):
                    raise ModelPointFailure("A period does not hold one value per quantity.")
                for name, value in zip(names, values):
                    if not math.isfinite(value):
                        raise ModelPointFailure(f"The value of {name} in period {period} is not finite.")
        except ModelPointFailure as failure:
            failures.append({"model_point_id": model_point_id,
                             "message": error_text(failure) or "The model point could not be calculated."})
            continue
        rows.extend((model_point_id, period, values) for period, values in periods)
        ranges.append({"model_point_id": model_point_id, "first_period": first,
                       "last_period": first + len(periods) - 1})
    return rows, ranges, failures


def _repeatable(document: dict, member: str, definition: str) -> bool:
    return member in document and not list(
        validator(f"common.schema.json#/$defs/{definition}").iter_errors(document[member]))


def domain_reference_member(stage: str, stages) -> dict:
    """The member ``domain_reference`` of a response of ``stage``, placed after ``stage``: the domain
    reference the engine declares for it in ``stages``. Empty for a stage the engine does not declare,
    whose rejection with ``unsupported_stage`` names none, and when the tool writes a version without
    the member."""
    if CONTRACT_VERSION in WITHOUT_DOMAIN_REFERENCE or stage not in stages:
        return {}
    reference = stages[stage].domain_reference
    return {"domain_reference": {"id": reference.id, "version": reference.version}}


def rejected_response(document, rejection: Rejection, stages=None) -> dict:
    """A rejected response. Stage and run id are repeated where they can be read, and after the stage
    the domain reference ``stages``, the engine's declaration, names for it."""
    response = {"document": "run_response", "contract_version": CONTRACT_VERSION}
    if isinstance(document, dict):
        if _repeatable(document, "stage", "stage"):
            response["stage"] = document["stage"]
            response.update(domain_reference_member(document["stage"], stages or {}))
        if _repeatable(document, "run_id", "id"):
            response["run_id"] = document["run_id"]
    response["outcome"] = "rejected"
    response["diagnostics"] = [rejection.diagnostic()]
    return response


def recorded_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_record(stage: str, procedure: str, outcome: str, inputs: list[dict], releases: list[dict],
               parameters: list[dict], outputs: list[dict], switches: list[str] = ()) -> dict:
    """The run record of one execution of ``procedure``, with a new record id and the present time.
    ``switches`` are the opt-in switches that were on, by name; the member is absent when none was on."""
    return {
        "document": "run_record", "contract_version": CONTRACT_VERSION, "stage": stage,
        "record_id": new_record_id(), "procedure": {"type": procedure},
        **({"switches": sorted(switches)} if switches else {}),
        "outcome": outcome, "recorded_at": recorded_now(), "inputs": inputs,
        "releases": releases, "parameters": parameters, "outputs": outputs,
    }


def run_request_document(stage: str, run_id: str, release: dict, changes: dict, selection: dict,
                         subject: str, target: dict | None = None) -> dict:
    """A run request the tool writes; with ``target`` a target-only run. A request that would
    violate its schema is a usage error that names ``subject``, for example "the request of state 3"."""
    request = {
        "document": "run_request", "contract_version": CONTRACT_VERSION, "stage": stage,
        "run_id": run_id, "release": release, "changes": changes, "selection": selection,
        **({"target": target} if target is not None else {}),
    }
    errors = schema_errors(request, RUN_REQUEST)
    if errors:
        raise UsageError(f"{subject} would violate its schema at {errors[0]}")
    return request


def _recorded_input_revision(engine: Engine, recorded: RecordedRun, stage: str, enable: Sequence[str],
                             manifest: Path | None) -> str:
    """The input revision of the recorded run ``recorded`` for a request of ``stage``.

    Refuses a recorded run with enabled changes or of another stage, and an enabled change of the type
    ``revision``, whose run would not take its input data from ``recorded``.
    """
    if recorded.request["changes"]["enabled"]:  # its release does not say which input data the run used
        raise UsageError("the recorded run has enabled changes; a request takes the input data of a run without "
                         "enabled changes")
    if recorded.record["stage"] != stage:
        raise Rejection("stage_mismatch", f"The request is of the stage {stage}, the recorded run of the stage "
                        f"{recorded.record['stage']}.")
    if enable and manifest is not None:
        revisions = [change["id"] for change in read_document(manifest, CHANGES_SCHEMA)["changes"]
                     if change["id"] in enable and change["realisation"]["type"] == changes_contract.REVISION]
        if revisions:
            raise UsageError(f"the enabled change {revisions[-1]} is of the type revision: the run would take its "
                             "input data from that revision, not from the recorded run; name the revision with "
                             "--revision instead of enabling it")
    return engine.input_revision(recorded.record["releases"][0])


def write_request(engine: Engine, output: Path, *, stage: str | None, label: str, revision: str,
                  options: Mapping[str, str], run_id: str, subset: Sequence[str], enable: Sequence[str],
                  manifest: Path | None, repositories: Path, recorded: RecordedRun | None = None) -> Path:
    """Write the run request of the release the engine describes for ``revision`` to the new file
    ``output`` and return its path.

    Without ``stage`` the request is of the engine's only stage. The request names a release only
    if a run would accept it: the release identity :meth:`Engine.describe` gives is checked through
    :meth:`Engine.resolve` before anything is written. ``subset`` names the model points of a
    subset run, none a full run; ``enable`` the ids of the enabled changes of ``manifest``.
    ``recorded`` is a succeeded run :func:`degelmann.deltarecon.replay.read_recorded_run` has read:
    the release takes the input data from it, and every other reference from ``revision`` as without it.

    Raises :class:`UsageError` when ``output`` exists, ``manifest`` is no file in the folder of the
    request or below it or cannot be read, no stage is named and the engine declares several, the
    engine does not take an option, or ``recorded`` has enabled changes or stands beside an enabled
    change of the type ``revision``, whose run takes its input data from the last such revision;
    :class:`Rejection` with ``unsupported_stage`` for a stage the engine does not declare, with
    ``stage_mismatch`` when ``recorded`` is of another stage, with the diagnostic of its fault for a
    ``manifest`` that is read beside ``recorded`` and ``enable``, and with ``unknown_reference`` when
    the revision or the release cannot be resolved. Nothing is written then.
    """
    output = Path(output).resolve()
    if output.exists():
        raise UsageError(f"{output} exists already; no file is overwritten")
    changes = {"enabled": list(enable)}
    if manifest is not None:
        manifest = Path(manifest).resolve()
        if not is_file(manifest) or output.parent not in manifest.parents:
            raise UsageError("the manifest must be a file in the folder of the request or below it")
        changes["manifest"] = artifact_reference(output.parent, manifest)
    stage = request_stage(stage, engine.stages)
    # The engine is called directly: a usage error and a rejection of it keep their meaning. Without a recorded run
    # it is asked for no input revision, so an engine whose describe takes none still serves.
    given = () if recorded is None else (_recorded_input_revision(engine, recorded, stage, enable, manifest),)
    described = engine.describe(stage, label, revision, options, repositories, *given)
    release = {"label": label, "references": described["references"]}
    engine.resolve(stage, release, repositories)
    chosen = {"mode": "subset", "model_point_ids": list(subset)} if subset else {"mode": "full"}
    request = run_request_document(stage, run_id, release, changes, chosen, "the request")
    output.parent.mkdir(parents=True, exist_ok=True)
    write_new(output, document_bytes(request))
    return output


def check_target_periods(target: dict | None) -> None:
    """The period range of a target names its first period before or at its last."""
    periods = (target or {}).get("periods")
    if periods is not None and periods["first"] > periods["last"]:
        raise Rejection("schema_violation", "The period range of the target starts after its last period.")


def check_target(session: Session, target: dict) -> None:
    """A target names quantities the session declares, and the session can compute a target."""
    declared = _engine(lambda: [name for name, _ in session.quantities])
    unknown = [name for name in target["quantities"] if name not in declared]
    if unknown:
        raise Rejection("unknown_quantity", f"The target names the quantity {unknown[0]}, which the engine "
                        "does not declare.")
    if getattr(session, "project_target", None) is None:
        raise Rejection("target_not_supported", "The engine cannot compute a target-only run.")


def run_request(request_path: Path, engine: Engine, repositories: Path | str | None = None) -> RunResult:
    """Run the request stored at ``request_path`` and write the documents of the run beside it."""
    request_path = Path(request_path).resolve()
    repositories = engine.repositories_folder(repositories)
    folder = request_path.parent
    if not is_file(request_path):
        raise UsageError(f"no request at {request_path}")
    response_path, export_path, record_path = (
        folder / RESPONSE_NAME, folder / EXPORT_NAME, folder / RECORD_NAME)
    for target in (response_path, export_path, record_path):
        if target.exists():
            raise UsageError(f"{target} exists already; a run overwrites no file")

    # JSON profile, contract version, schema. A request that fails here has no stage and
    # no release identity to record, so only the rejected response is written.
    request = None
    try:
        request = parse_document(read_bytes(request_path))
        check_version(request)
        check_schema(request, RUN_REQUEST)
        check_target_periods(request.get("target"))
    except Rejection as rejection:
        response = rejected_response(request, rejection, engine.stages)
        write_document(response_path, response, RUN_SCHEMA)
        return RunResult("rejected", response, response_path)

    repeated = {"stage": request["stage"], **domain_reference_member(request["stage"], engine.stages),
                "run_id": request["run_id"]}
    carried = {name: request[name] for name in ("release", "changes", "selection", "target") if name in request}
    target = request.get("target")
    head = {"document": "run_response", "contract_version": CONTRACT_VERSION, **repeated}
    manifest_path, parameters, rows, values = None, [], None, None
    try:
        check_supported_stage(request["stage"], engine.stages)
        _engine(engine.resolve, request["stage"], request["release"], repositories)
        enabled = []
        if request["changes"]["enabled"]:  # the empty set is always valid and needs no manifest
            manifest_path = check_artifact(folder, request["changes"]["manifest"])
            enabled = load_change_set(request, manifest_path, engine.realisations, engine.holdable)
        hold = changes_contract.check_hold(request, enabled, engine.holdable)
        manifest_dir = manifest_path.parent if enabled else None
        with _opened(engine, request["stage"], request["release"], enabled, manifest_dir, repositories,
                     hold) as session:
            inventory = read_inventory(session)
            parameters = inventory
            available = _engine(lambda: list(session.model_point_ids()))
            if any(not isinstance(model_point_id, str) for model_point_id in available):
                _check_model_point_ids(available)
            selected = select(request, available)
            if target is not None:
                check_target(session, target)
            # The request has passed every check. From here the outcome is succeeded, failed, or error, unless the
            # engine rejects it after all.
            if not selected:
                raise _StateError("no_model_point", "The release state holds no model point.")
            _check_model_point_ids(selected)
            declared = _engine(lambda: [(name, unit) for name, unit in session.quantities])
            time_basis = {"id": _engine(lambda: session.time_basis)}
            rows, ranges, failures = calculate(session, engine.stages[request["stage"]].quantities, selected,
                                               available, [name for name, _ in declared], target)
            quantities = [{"name": name, "unit": unit} for name, unit in declared
                          if target is None or name in target["quantities"]]
    except Rejection as rejection:
        response, parameters = rejected_response(request, rejection, engine.stages), []
    except _EngineError as error:
        response = {**head, "outcome": "error", **carried, "diagnostics": [Rejection(
            error.code, error_message(error.error, repositories)).diagnostic()]}
    except _StateError as error:
        response = {**head, "outcome": "error", **carried, "diagnostics": [error.rejection.diagnostic()]}
    else:
        if failures:
            response = {**head, "outcome": "failed", **carried, "failed_model_points": failures}
        else:
            write_export(export_path, [quantity["name"] for quantity in quantities], rows)
            values = written_values(rows)
            response = {**head, "outcome": "succeeded", **carried, "time_basis": time_basis,
                        "quantities": quantities, "model_points": ranges,
                        "export": {"artifact": artifact_reference(folder, export_path),
                                   "data_rows": len(rows)}}
    outcome = response["outcome"]
    write_document(response_path, response, RUN_SCHEMA)

    if outcome == "error" and manifest_path is None and request["changes"]["enabled"]:
        # The engine raised before the manifest was checked. It is listed when it passes its
        # artifact check now, so that a replay can repeat the run; otherwise it is left out.
        try:
            manifest_path = check_artifact(folder, request["changes"]["manifest"])
        except (Rejection, UsageError):
            pass
    inputs = [{"role": "request", "artifact": artifact_reference(folder, request_path)}]
    if manifest_path is not None:
        # Listed once the manifest file has passed its artifact check, so the stored hash
        # is the one the request states.
        inputs.append({"role": "change_manifest", "artifact": dict(request["changes"]["manifest"])})
    outputs = [{"role": "response", "artifact": artifact_reference(folder, response_path)}]
    if outcome == "succeeded":
        outputs.append({"role": "export", "artifact": artifact_reference(folder, export_path)})
    record = run_record(request["stage"], "run", outcome, inputs, [request["release"]], parameters, outputs)
    write_document(record_path, record, RECORD_SCHEMA)
    return RunResult(outcome, response, response_path, record_path,
                     export_path if outcome == "succeeded" else None, record, values)


def written_values(rows) -> dict[tuple[str, int], list[float]]:
    """The export rows as ``check_export`` reads them back from the written export: in writer order,
    keyed by model point id and period, each value a float. The writer form writes every zero as
    ``0``, so ``-0.0`` becomes ``0.0``; every other finite value round-trips exactly."""
    return {(model_point_id, int(period)): [float(value) + 0.0 for value in numbers]
            for model_point_id, period, numbers in sorted(rows, key=lambda row: (row[0], row[1]))}
