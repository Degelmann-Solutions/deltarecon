"""Replay of a recorded run.

A replay checks the run record (rules 15 to 17 of ``contracts/v3/run.md``) and the
recorded result (rules 6 to 13), repeats the run in the folder ``replay/`` beside the
record, and compares the recorded run, as the left side, with the repeated run, as the
right side, through the compare procedure of ``contracts/v3/compare.md``. Without a
tolerance profile the comparison is exact.

- The replay repeats runs recorded under contract version 2.0, 3.0, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, or 3.7. A run
  record written under 1.0 is read by ``regression``, ``derive``, ``walk``, and ``search``, but it is not
  replayed: the replay rejects it with ``unsupported_version`` (``contracts/v3/README.md``,
  "Version compatibility").

- The replay writes ``replay-compare.request.json``, ``replay-compare.result.json``, and,
  when the outcome of the comparison is ``compared``, ``replay-compare.deviations.csv``
  beside the record, and a run record with the procedure type ``replay`` that lists them.
  It writes no run record of the comparison and no signature table.
- The outcome is ``reproduced_exactly``, ``reproduced_at_decimals``, or
  ``reproduced_within_tolerances``, by what the profile holds, when the comparison reports
  no deviation. Otherwise it is ``not_reproduced``: also when the repeated run does not
  succeed or the comparison is not ``compared``. Deviating coordinates are in the
  deviation file.
- A recorded run with the outcome ``error`` has no export. It is repeated, nothing is
  compared, and it is ``reproduced_exactly`` when the new response is byte for byte the
  recorded one, else ``not_reproduced``; for a run recorded under 2.0, 3.0, or 3.1 apart from
  ``contract_version`` and ``domain_reference``, under 3.2, 3.3, 3.4, 3.5, or 3.6 apart from
  ``contract_version``. The replay record lists the new response only.
- A record whose response names another domain reference than the engine declares for its
  stage is refused with ``domain_reference_mismatch``, and one of a stage other than
  ``liability_cashflow`` whose response names none with ``unsupported_stage``.
- A rejected replay raises a :class:`~degelmann.deltarecon.documents.Rejection` and writes nothing.
  The replay stays strict: the engine resolves the recorded release identity as it is, so
  the run is repeated on the computation path its engine version names.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import changes as changes_contract
from .compare import (COMPARE_REQUEST, CompareResult, compare, compare_request_document, domain_reference,
                      no_deviation, read_tolerance)
from .documents import (CHANGES_SCHEMA, CONTRACT_VERSION, RECORD_SCHEMA, RUN_REQUEST, RUN_SCHEMA,
                        Rejection, artifact_reference, check_artifact, copy_files, document_bytes,
                        parse_document, read_document, same_release, write_document)
from .export import check_export
from .protocol import Engine, StageDeclaration, UsageError
from .run import (ENDS_THE_COMMAND, RECORD_NAME, WITHOUT_DOMAIN_REFERENCE, check_supported_stage, run_record,
                  run_request)

# The contract versions of the run records a replay repeats; a 1.0 record is not replayed.
REPLAY_VERSIONS = ("2.0", "3.0", "3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "3.7")
REPLAY_FOLDER = "replay"
REPLAY_RECORD_NAME = "replay-record.json"
REPLAY_COMPARE_REQUEST_NAME = "replay-compare.request.json"
REPLAY_COMPARE_RESULT_NAME = "replay-compare.result.json"
REPLAY_DEVIATIONS_NAME = "replay-compare.deviations.csv"


@dataclass
class RecordedRun:
    """A recorded run as its record describes it, after rules 15 to 17 and 6 to 13.

    A run with the outcome ``error`` has no export: ``export_ref`` is ``None`` and
    ``values`` is empty.
    """

    record_path: Path
    record: dict = field(repr=False)
    request: dict = field(repr=False)
    response: dict = field(repr=False)
    manifest: dict | None = field(repr=False)
    request_ref: dict
    response_ref: dict
    export_ref: dict | None
    manifest_ref: dict | None
    values: dict = field(repr=False)

    @property
    def folder(self) -> Path:
        return self.record_path.parent

    def files(self) -> list[str]:
        """Request, response, export, and record of a succeeded run, relative to its folder."""
        return [self.request_ref["path"], self.response_ref["path"], self.export_ref["path"], self.record_path.name]


@dataclass
class ReplayResult:
    """What a replay found. Without a comparison, the replay of an ``error`` run, the
    compare members are ``None``."""

    outcome: str
    record_path: Path
    record: dict = field(repr=False)
    compare_result: dict | None = field(repr=False)
    compare_request_path: Path | None
    compare_result_path: Path | None
    comparison: CompareResult | None = field(default=None, repr=False)
    response_path: Path | None = None  # the response of the repeated run


def listed_artifact(entries: list[dict], role: str, required: bool = True, what: str = "a run") -> dict | None:
    """The one artifact of ``entries``, the inputs or outputs of a record of ``what``, with the role ``role``;
    ``None`` when it is not ``required`` and absent."""
    found = [entry["artifact"] for entry in entries if entry["role"] == role]
    if len(found) > 1 or (required and not found):
        raise Rejection("schema_violation",
                        f"The record of {what} lists exactly one artifact with the role {role}.")
    return found[0] if found else None


def check_repeated(request: dict, response: dict) -> None:
    """Rule 6 of the run contract: the response repeats stage, run id, release, changes, selection, and
    the target of a target-only run."""
    if response["stage"] != request["stage"]:
        raise Rejection("stage_mismatch", "The response names another stage than its request.")
    same_changes = (set(response["changes"]["enabled"]) == set(request["changes"]["enabled"])
                    and response["changes"].get("manifest") == request["changes"].get("manifest")
                    and set(response["changes"].get("hold", [])) == set(request["changes"].get("hold", []))
                    and ("hold" in response["changes"]) == ("hold" in request["changes"]))
    same_selection = (response["selection"]["mode"] == request["selection"]["mode"]
                      and set(response["selection"].get("model_point_ids", []))
                      == set(request["selection"].get("model_point_ids", [])))
    if (response["run_id"] != request["run_id"] or not same_changes or not same_selection
            or response.get("target") != request.get("target")
            or not same_release(response["release"], request["release"])):
        raise Rejection("request_mismatch", "The response does not repeat the run id, release "
                        "identity, change set, selection, and target of its request.")


def check_compared_stage(response: dict, declaration: StageDeclaration) -> None:
    """Refuse a response that cannot be compared: one that names no domain reference
    (:func:`~degelmann.deltarecon.compare.domain_reference`) with ``unsupported_stage``, and one that
    names another domain reference than ``declaration``, the engine's declaration of its stage, with
    ``domain_reference_mismatch``."""
    reference = domain_reference(response)
    if reference is None:
        raise Rejection("unsupported_stage", f"The response names no domain reference of its stage "
                        f"{response['stage']}; the stage is not supported.")
    declared = declaration.domain_reference
    if reference != {"id": declared.id, "version": declared.version}:
        raise Rejection("domain_reference_mismatch", f"The recorded run names the domain reference "
                        f"{reference['id']} version {reference['version']}, and the engine declares "
                        f"{declared.id} version {declared.version} for the stage {response['stage']}.")


def check_recorded_stage(recorded: RecordedRun, stages) -> None:
    """:func:`check_compared_stage` of the response of a recorded run against the engine's declaration
    of its stage in ``stages``: before anything runs, for a replay, a regression, a walk, and a search."""
    stage = recorded.record["stage"]
    check_supported_stage(stage, stages)
    check_compared_stage(recorded.response, stages[stage])


def check_response(request: dict, response: dict, folder: Path, values: dict | None = None) -> dict:
    """Rules 6 to 13 of the run contract for a succeeded response. Return the export values.

    Rule 7 is the run's obligation against its engine's declaration; it is checked here, as by a
    comparison, only for a name declared twice. The names are checked against the other side when
    the response is compared.

    ``values`` are the values of a run this process has just made, as the core wrote them into
    its export (:attr:`~degelmann.deltarecon.run.RunResult.values`). With them only rules 6 and 7
    are applied and the export is not read: rules 8 to 13 hold by construction, because the core
    wrote the export and the response from those values.
    """
    check_repeated(request, response)  # rule 6
    names = [q["name"] for q in response["quantities"]]
    problem = "a quantity name is declared twice" if len(set(names)) != len(names) else None  # rule 7
    if problem:
        raise Rejection("quantity_mismatch", f"The response declares its quantities wrongly: {problem}.")
    if values is not None:
        return values
    export_path = check_artifact(folder, response["export"]["artifact"])  # rule 8
    return check_export(response, export_path)  # rules 9 to 13


def read_recorded_run(record_path: Path, stages, allow_error: bool = False) -> RecordedRun:
    """Read the record of a succeeded run and check it and the recorded result.

    ``stages`` are the stages the engine supports. A record of another procedure than a
    run, or of a run that has not succeeded, is a usage error; a broken rule a rejection.
    ``allow_error`` also takes the record of a run with the outcome ``error``; only the
    replay sets it.
    """
    record_path = Path(record_path).resolve()
    folder = record_path.parent
    if not record_path.is_file():
        raise UsageError(f"no run record at {record_path}")
    record = read_document(record_path, RECORD_SCHEMA)
    stage = record["stage"]
    check_supported_stage(stage, stages)
    outcomes = ("succeeded", "error") if allow_error else ("succeeded",)
    if record["procedure"]["type"] != "run" or record["outcome"] not in outcomes:
        taken = "a succeeded run or of one that ended with an error" if allow_error else "a succeeded run"
        raise UsageError(f"only the record of {taken} can be used, not one of the "
                         f"procedure {record['procedure']['type']} with the outcome {record['outcome']}")

    # Rule 15: every artifact of the record exists and has the stated hash.
    for entry in record["inputs"] + record["outputs"]:
        check_artifact(folder, entry["artifact"])
    request_ref = listed_artifact(record["inputs"], "request")
    manifest_ref = listed_artifact(record["inputs"], "change_manifest", required=False)
    response_ref = listed_artifact(record["outputs"], "response")
    export_ref = listed_artifact(record["outputs"], "export", required=record["outcome"] == "succeeded")
    if "/" in request_ref["path"] or "/" in response_ref["path"]:
        raise UsageError("the request and the response of the run must sit beside its record")

    # Rule 16: the record and the documents it lists name one stage.
    request = read_document(folder / request_ref["path"], RUN_REQUEST)
    response = read_document(folder / response_ref["path"], RUN_SCHEMA, "run_response")
    manifest = read_document(folder / manifest_ref["path"], CHANGES_SCHEMA) if manifest_ref else None
    for document in (request, response, manifest):
        if document is not None and document.get("stage") != stage:
            raise Rejection("stage_mismatch", "The record and a document it lists name different stages.")

    # Rule 17: the record holds the release identity of the listed request.
    if len(record["releases"]) != 1 or not same_release(record["releases"][0], request["release"]):
        raise Rejection("request_mismatch",
                        "The record holds another release identity than the request it lists.")
    other_manifest = bool(request["changes"]["enabled"]) and request["changes"]["manifest"] != manifest_ref
    if record["outcome"] == "error":
        if response["outcome"] != "error" or export_ref is not None or other_manifest:
            raise Rejection("request_mismatch", "The record lists other artifacts than its request and "
                            "its response name, or the response is not that of a run with an error.")
        check_repeated(request, response)  # rule 6
        return RecordedRun(record_path, record, request, response, manifest, request_ref, response_ref,
                           None, manifest_ref, {})
    if response["outcome"] != "succeeded" or response["export"]["artifact"] != export_ref or other_manifest:
        raise Rejection("request_mismatch", "The record lists other artifacts than its request and "
                        "its response name, or the response is not that of a succeeded run.")
    values = check_response(request, response, folder)
    return RecordedRun(record_path, record, request, response, manifest, request_ref, response_ref,
                       export_ref, manifest_ref, values)


def refuse_target_only(recorded: RecordedRun) -> None:
    """Refuse the record of a target-only run as the input of a regression, a derivation, a walk, or
    a search: those compare whole recorded results. Rule 1 of ``contracts/v3/localise.md``, "Before
    the first run"; the replay does not apply it."""
    if "target" in recorded.request:
        raise Rejection("target_only_record", f"The record {recorded.record_path} is that of a target-only "
                        "run; a regression, a derivation, a walk, and a search take the records of full runs.")


def reproduction(result: dict, folder: Path) -> str:
    """The outcome of a replay, from the compare result stored in ``folder`` and what its
    tolerance profile holds."""
    if not no_deviation(result, folder):
        return "not_reproduced"
    entries = result["tolerance"]["per_quantity"].values()
    if any(part > 0 for entry in entries for bound in (entry["upper"], entry["lower"])
           for part in bound.values()):
        return "reproduced_within_tolerances"
    if any("decimals" in entry for entry in entries):
        return "reproduced_at_decimals"
    return "reproduced_exactly"


def replay(record_path: Path, engine: Engine, repositories: Path | str | None = None,
           tolerance: Path | str | None = None) -> ReplayResult:
    """Repeat the run a run record describes and state whether it is reproduced.

    ``tolerance`` names a tolerance file; without it the comparison is exact.
    """
    record_path = Path(record_path).resolve()
    repositories = engine.repositories_folder(repositories)
    folder = record_path.parent
    if not record_path.is_file():
        raise UsageError(f"no run record at {record_path}")
    replay_dir, replay_record_path = folder / REPLAY_FOLDER, folder / REPLAY_RECORD_NAME
    compare_request_path = folder / REPLAY_COMPARE_REQUEST_NAME
    compare_result_path = folder / REPLAY_COMPARE_RESULT_NAME
    deviations_path = folder / REPLAY_DEVIATIONS_NAME
    targets = (replay_dir, replay_record_path, compare_request_path, compare_result_path, deviations_path)
    for target in targets:
        if target.exists():
            raise UsageError(f"{target} exists already; a replay overwrites no file")
    if tolerance is not None and not Path(tolerance).is_file():
        raise UsageError(f"no tolerance file at {tolerance}")

    recorded = read_recorded_run(record_path, engine.stages, allow_error=True)
    check_recorded_stage(recorded, engine.stages)
    if recorded.record["contract_version"] not in REPLAY_VERSIONS:
        raise Rejection("unsupported_version",
                        f"The replay repeats only runs recorded under contract version "
                        f"{' or '.join(REPLAY_VERSIONS)}, not {recorded.record['contract_version']}.")
    record, request, manifest = recorded.record, recorded.request, recorded.manifest
    request_ref, manifest_ref = recorded.request_ref, recorded.manifest_ref
    failed_before = recorded.response["outcome"] == "error"
    profile = None if failed_before else read_tolerance(tolerance, recorded.response["quantities"])

    # What the repeated run needs is checked before anything is written. A rejection
    # refuses the replay. For a run that ended with an error, any other exception of the
    # engine is left to the repeated run, which records it as its outcome.
    try:
        engine.resolve(request["stage"], request["release"], repositories)
    except (Rejection, UsageError, *ENDS_THE_COMMAND):
        raise
    except BaseException:
        if not failed_before:
            raise
    copies = [request_ref["path"]]
    if request["changes"]["enabled"]:
        manifest_path = folder / manifest_ref["path"]
        copies.append(manifest_ref["path"])
        enabled = set(request["changes"]["enabled"])
        for change in manifest["changes"]:
            if change["id"] not in enabled:  # the run reads no file of a change that is not enabled
                continue
            for artifact in changes_contract.artifacts(change["realisation"]):
                stored = check_artifact(manifest_path.parent, artifact)
                copies.append(stored.relative_to(folder).as_posix())

    # The repeated run is a normal, self-contained run in its own folder.
    replay_dir.mkdir()
    try:
        copy_files(folder, replay_dir, copies)
        result = run_request(replay_dir / request_ref["path"], engine, repositories)
        if failed_before:
            return _replay_of_an_error(recorded, result, replay_record_path)

        # The recorded run is the left side, the repeated run the right side.
        compare_request = compare_request_document(
            record["stage"], f"compare-replay-{request['run_id']}",
            (dict(recorded.response_ref), artifact_reference(folder, record_path)),
            (artifact_reference(folder, result.response_path), artifact_reference(folder, replay_dir / RECORD_NAME)),
            profile)
        write_document(compare_request_path, compare_request, COMPARE_REQUEST)
        compared = compare(compare_request_path, result_name=REPLAY_COMPARE_RESULT_NAME,
                           record_name=None, signature_name=None, deviations_name=REPLAY_DEVIATIONS_NAME)
        outcome = reproduction(compared.result, folder)

        outputs = [{"role": "response", "artifact": artifact_reference(folder, result.response_path)}]
        if result.export_path is not None:
            outputs.append({"role": "export", "artifact": artifact_reference(folder, result.export_path)})
        outputs.append({"role": "run_record", "artifact": artifact_reference(folder, replay_dir / RECORD_NAME)})
        outputs.append({"role": "compare_request",
                        "artifact": artifact_reference(folder, compare_request_path)})
        outputs.append({"role": "compare_result",
                        "artifact": artifact_reference(folder, compare_result_path)})
        if compared.deviations_path is not None:
            outputs.append({"role": "deviations", "artifact": artifact_reference(folder, deviations_path)})
        replay_record = run_record(
            record["stage"], "replay", outcome,
            [{"role": "run_record", "artifact": artifact_reference(folder, record_path)}],
            record["releases"], result.record["parameters"], outputs)
        write_document(replay_record_path, replay_record, RECORD_SCHEMA)
    except BaseException:  # also an interruption: leave nothing that blocks the next replay
        shutil.rmtree(replay_dir, ignore_errors=True)
        for target in (replay_record_path, compare_request_path, compare_result_path, deviations_path):
            target.unlink(missing_ok=True)
        raise
    return ReplayResult(outcome, replay_record_path, replay_record, compared.result,
                        compare_request_path, compare_result_path, compared, result.response_path)


def _replay_of_an_error(recorded: RecordedRun, result, replay_record_path: Path) -> ReplayResult:
    """Write the replay record of a run that ended with an error. Nothing is compared.

    The repeated response must equal the recorded one byte for byte. For a run recorded under 2.0,
    3.0, or 3.1 the two may differ in ``contract_version`` and ``domain_reference`` only: the member
    ``domain_reference`` is removed from the repeated response and the recorded version is set in it,
    its members in their order, before the bytes are compared. For a run recorded under 3.2, 3.3, 3.4,
    3.5, or 3.6 they may differ in ``contract_version`` only.
    """
    folder = recorded.folder
    repeated = result.response_path.read_bytes()
    stored = (folder / recorded.response_ref["path"]).read_bytes()
    version = recorded.response["contract_version"]
    if version != CONTRACT_VERSION:
        document = parse_document(repeated)
        if version in WITHOUT_DOMAIN_REFERENCE:
            document.pop("domain_reference", None)
        repeated = document_bytes({**document, "contract_version": version})
    same = repeated == stored
    outcome = "reproduced_exactly" if same else "not_reproduced"
    replay_record = run_record(
        recorded.record["stage"], "replay", outcome,
        [{"role": "run_record", "artifact": artifact_reference(folder, recorded.record_path)}],
        recorded.record["releases"], result.record["parameters"],
        [{"role": "response", "artifact": artifact_reference(folder, result.response_path)}])
    write_document(replay_record_path, replay_record, RECORD_SCHEMA)
    return ReplayResult(outcome, replay_record_path, replay_record, None, None, None, None,
                        result.response_path)
