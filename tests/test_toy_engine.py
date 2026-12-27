"""The toy engine of ``examples/toy_engine``: an engine with two stages, built against the protocol
module alone, whose history is a folder and not a Git repository.

Each stage runs through ``request``, ``run``, ``regression``, ``compare``, and ``search`` on the
command line, with the engine loaded through ``--engine`` and ``--engine-path`` and its default
repositories folder, the history beside the module; ``derive`` and ``walk`` show that every manifest
names the history source ``toy_folders``. A walk and a search that hold ``input_data`` name the
revisions that change a file the stage uses, which the engine gives through ``stage_classes``;
without a held kind both write and print what they did before the engine offered the operation.
"""
from __future__ import annotations

import ast
import csv
import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from degelmann.deltarecon.__main__ import ENGINE_PATH_VARIABLE, ENGINE_VARIABLE, main
from degelmann.deltarecon.compare import compare_request_document
from degelmann.deltarecon.documents import (CHANGES_SCHEMA, artifact_reference, document_bytes, read_document,
                                            schema_errors, sha256_file)

from conftest import ROOT, assert_documents_valid, folder_hashes, stored, text_digest, written_under

TOY = ROOT / "examples" / "toy_engine"
ENGINE = ["--engine", "toy_engine:ToyEngine", "--engine-path", "examples/toy_engine"]
REFERENCE_MODULE = "degelmann.deltarecon.engines.reference_model"
# The quantity each stage is searched on, and the revisions that change it between r1 and r5.
TARGETS = {"toy_premium": ("premium", {"r2", "r4"}), "toy_claims": ("expected_claims", {"r2", "r4", "r5"})}
QUANTITIES = {"toy_premium": [{"name": "policies", "unit": "policies"}, {"name": "premium", "unit": "EUR"}],
              "toy_claims": [{"name": "expected_claims", "unit": "EUR"}]}
# Exit status of each command of the walkthrough: request and run of r1 and r5, a regression and a
# comparison that find deviations, and a search whose two ends are reproduced.
STATUSES = [0, 0, 0, 0, 1, 1, 0]


def walkthrough(folder: Path, stage: str) -> list[int]:
    """The five commands of one stage through ``main``, from the root of the checkout, without
    ``--repositories``. Return the exit status of each."""
    statuses = []
    for revision in ("r1", "r5"):
        request = folder / revision / "request.json"
        statuses.append(main(["request", "--revision", revision, "--stage", stage, "--label", revision,
                              "--run-id", f"run-{revision}", "--output", str(request), *ENGINE]))
        statuses.append(main(["run", str(request), *ENGINE]))
    statuses.append(main(["regression", str(folder / "r1" / "run-record.json"), "--revision", "r5",
                          "--output", str(folder / "regression"), *ENGINE]))
    sides = [tuple(artifact_reference(folder, folder / revision / name) for name in ("response.json", "run-record.json"))
             for revision in ("r1", "r5")]
    compare_path = folder / "compare.request.json"
    compare_path.write_bytes(document_bytes(compare_request_document(stage, f"compare-{stage}", *sides,
                                                                     {"per_quantity": {}})))
    statuses.append(main(["compare", str(compare_path)]))
    statuses.append(main(["search", str(folder / "r1" / "run-record.json"), str(folder / "r5" / "run-record.json"),
                          "--quantity", TARGETS[stage][0], "--output", str(folder / "search"), *ENGINE]))
    return statuses


@pytest.fixture
def toy(monkeypatch):
    """The working directory is the root of the checkout; the import path, the toy module, and the
    history are as before afterwards."""
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.delitem(sys.modules, "toy_engine", raising=False)
    monkeypatch.delenv(ENGINE_VARIABLE, raising=False)
    monkeypatch.delenv(ENGINE_PATH_VARIABLE, raising=False)
    before = folder_hashes(TOY / "history")
    yield
    sys.modules.pop("toy_engine", None)
    assert folder_hashes(TOY / "history") == before


def expected_rows(revision: str, stage: str, points_of: str | None = None) -> list[list[str]]:
    """The export rows the formulas of DOMAIN.md give for the files of ``revision``, as text; the model points are
    those of the revision ``points_of`` when it is given."""
    history = TOY / "history" / revision
    q = float((history / "parameters.csv").read_text("utf-8").splitlines()[1].split(",")[1])
    f = {"plain": 1.0, "loaded": 1.05}[json.loads((history / "rules.json").read_text("utf-8"))["claims"]]
    with open(TOY / "history" / (points_of or revision) / "points.csv", newline="", encoding="utf-8") as stream:
        points = sorted(csv.DictReader(stream), key=lambda point: point["id"])
    rows = []
    for point in points:
        for t in range(int(point["term"])):
            values = {"policies": (1 - q) ** t, "premium": float(point["premium"]) * (1 - q) ** t,
                      "expected_claims": float(point["sum_insured"]) * q * (1 - q) ** t * f}
            rows.append([point["id"], str(t), *(repr(values[quantity["name"]]) for quantity in QUANTITIES[stage])])
    return rows


def export_rows(path: Path) -> list[list[str]]:
    with open(path, newline="", encoding="utf-8") as stream:
        rows = list(csv.reader(stream))[1:]
    return [[point, period, *(repr(float(value)) for value in values)] for point, period, *values in rows]


@pytest.mark.parametrize("stage", list(TARGETS))
def test_each_stage_runs_through_the_five_commands(toy, tmp_path, capsys, stage):
    folder = tmp_path / stage
    assert walkthrough(folder, stage) == STATUSES
    printed = capsys.readouterr().out
    assert "regression: " in printed and "deviating coordinates" in printed
    for revision in ("r1", "r5"):
        request = stored(folder / revision / "request.json")
        assert request["stage"] == stage
        assert request["release"]["references"] == [
            {"kind": "code_state", "value": f"toy:{revision}"}, {"kind": "parameter_set", "value": f"toy:{revision}"},
            {"kind": "input_data", "value": f"toy:{revision}"}, {"kind": "engine_version", "value": "toy-engine 1"}]
        response = stored(folder / revision / "response.json")
        assert response["outcome"] == "succeeded"
        assert response["domain_reference"] == {"id": f"deltarecon-examples/{stage}", "version": "1"}
        assert response["time_basis"] == {"id": "projection_year"}
        assert response["quantities"] == QUANTITIES[stage]
        assert export_rows(folder / revision / "results.csv") == expected_rows(revision, stage)
    # The regression runs r5 on the input data of the recorded run, r1.
    regressed = stored(folder / "regression" / "run" / "request.json")
    assert [r["value"] for r in regressed["release"]["references"]] == ["toy:r5", "toy:r5", "toy:r1", "toy-engine 1"]
    for result in (folder / "regression" / "compare.result.json", folder / "compare.result.json"):
        compared = stored(result)
        assert compared["outcome"] == "compared" and compared["deviations"]
    search = stored(folder / "search" / "search.result.json")
    assert search["ends"]["zero"]["outcome"] == search["ends"]["n"]["outcome"] == "reproduced"
    assert search["target"]["quantities"] == [TARGETS[stage][0]]
    contributing = {revision for entry in search["contributions"] for revision in entry["revisions"]
                    if any(c["contributes"] for c in entry["contributions"])}
    assert contributing == TARGETS[stage][1]
    # The classes of each revision are those of the files it changes; r3 changes code without effect.
    manifest = stored(folder / "search" / search["manifest"]["path"])
    assert [(change["id"], change["class"]) for change in manifest["changes"]] == [
        ("r2", ["parameter"]), ("r3", ["code"]), ("r4", ["data"]), ("r5", ["code"])]


def test_the_toy_engine_loads_no_reference_model(tmp_path):
    """In a fresh process, the walkthrough of each stage loads neither modelx nor the reference model."""
    script = textwrap.dedent(f"""\
        import json, sys
        from pathlib import Path
        sys.path.insert(0, {str(ROOT / "tests")!r})
        from test_toy_engine import TARGETS, walkthrough
        statuses = [walkthrough(Path({str(tmp_path)!r}) / stage, stage) for stage in TARGETS]
        print(json.dumps([statuses, "modelx" in sys.modules, {REFERENCE_MODULE!r} in sys.modules]))
        """)
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, cwd=ROOT, check=True)
    assert json.loads(done.stdout.strip().splitlines()[-1]) == [[STATUSES, STATUSES], False, False]


@pytest.mark.parametrize("stage", list(TARGETS))
@pytest.mark.parametrize("options, status, printed", [
    (("--revision", "r9"), 1, "request: rejected\ndiagnostic: unknown_reference: "),
    (("--revision", "r1", "--engine-option", "x=y"), 2, "error: the toy engine takes no engine option"),
], ids=["unknown-revision", "engine-option"])
def test_a_request_the_toy_engine_refuses_writes_nothing(toy, tmp_path, capsys, stage, options, status, printed):
    output = tmp_path / "refused" / "request.json"
    assert main(["request", *options, "--stage", stage, "--label", "N", "--run-id", "run-x",
                 "--output", str(output), *ENGINE]) == status
    captured = capsys.readouterr()
    assert (captured.out if status == 1 else captured.err).startswith(printed)
    assert not output.parent.exists()


def test_an_enabled_revision_the_history_does_not_hold_does_not_apply(toy):
    """Every enabled revision change is checked, not only the last: the first one that names no
    revision of the history is rejected with ``invalid_manifest``."""
    from degelmann.deltarecon.__main__ import engine_class
    from degelmann.deltarecon.protocol import Rejection

    engine = engine_class("toy_engine:ToyEngine", "examples/toy_engine")()
    repositories = engine.repositories_folder(None)
    release = engine.describe("toy_premium", "N", "r1", {}, repositories)
    enabled = [{"id": change_id, "realisation": {"type": "revision", "source": "toy_folders", "revision": revision}}
               for change_id, revision in (("c1", "r2"), ("c2", "r9"), ("c3", "r4"))]
    with pytest.raises(Rejection) as raised:
        with engine.open("toy_premium", release, enabled, None, repositories):
            pass
    assert (raised.value.code, raised.value.change_ids) == ("invalid_manifest", ["c2"])


def recorded_ends(folder: Path, stage: str) -> tuple[Path, Path]:
    """The run records of r1 and r5 of ``stage``, run through ``main``."""
    for revision in ("r1", "r5"):
        request = folder / revision / "request.json"
        assert main(["request", "--revision", revision, "--stage", stage, "--label", revision,
                     "--run-id", f"run-{revision}", "--output", str(request), *ENGINE]) == 0
        assert main(["run", str(request), *ENGINE]) == 0
    return folder / "r1" / "run-record.json", folder / "r5" / "run-record.json"


@pytest.mark.parametrize("stage", list(TARGETS))
def test_a_request_takes_the_input_data_of_a_recorded_run_and_all_else_from_its_revision(toy, tmp_path, stage):
    """The request for r5 on the input data of the run of r1 is the one without ``--input-data-from`` but for the
    reference ``input_data``. Its run computes the three points of r1, not the four of r5, with the rate and the rule
    of r5. The record of that run serves in turn, with the input data it was run on, which is not that of its state."""
    recorded, _ = recorded_ends(tmp_path, stage)
    output = tmp_path / "mixed" / "request.json"
    assert main(["request", "--revision", "r5", "--stage", stage, "--label", "r5", "--run-id", "run-r5",
                 "--input-data-from", str(recorded), "--output", str(output), *ENGINE]) == 0
    expected = stored(tmp_path / "r5" / "request.json")
    assert expected["release"]["references"][2] == {"kind": "input_data", "value": "toy:r5"}
    expected["release"]["references"][2] = {"kind": "input_data", "value": "toy:r1"}
    assert stored(output) == expected
    assert main(["run", str(output), *ENGINE]) == 0
    rows = expected_rows("r5", stage, points_of="r1")
    assert export_rows(output.parent / "results.csv") == rows
    assert {row[0] for row in rows} == {"TOY-001", "TOY-002", "TOY-003"}
    assert rows not in (expected_rows("r1", stage), expected_rows("r5", stage))
    again = tmp_path / "again" / "request.json"
    assert main(["request", "--revision", "r4", "--stage", stage, "--label", "r4", "--run-id", "run-r4",
                 "--input-data-from", str(output.parent / "run-record.json"), "--output", str(again), *ENGINE]) == 0
    assert [reference["value"] for reference in stored(again)["release"]["references"]] == [
        "toy:r4", "toy:r4", "toy:r1", "toy-engine 1"]


@pytest.mark.parametrize("stage", list(TARGETS))
def test_derive_walk_and_search_name_the_history_source_toy_folders(toy, tmp_path, stage):
    """Contract 3.3: the toy history is of the source ``toy_folders``, whose main line is the order of
    ``history/log.json``; the derived manifest, the manifests of the walk folder, and the manifest of the
    search name it in ``history`` and in every realisation."""
    folder = tmp_path / stage
    older, newer = recorded_ends(folder, stage)
    assert main(["derive", str(older), str(newer), "--output", str(folder / "changes.json"), *ENGINE]) == 0
    assert main(["walk", str(older), str(newer), "--output", str(folder / "walk"), *ENGINE]) == 0
    assert main(["search", str(older), str(newer), "--quantity", TARGETS[stage][0], "--output",
                 str(folder / "search"), *ENGINE]) == 0
    search = stored(folder / "search" / "search.result.json")
    manifests = [folder / "changes.json", folder / "walk" / "changes.json",
                 *(folder / "walk").glob("state-*/changes.json"), folder / "search" / search["manifest"]["path"]]
    assert len(manifests) > 4
    # The main line of the source is the order of the log, oldest first: the changes after r1 up to r5.
    line = [entry["id"] for entry in json.loads((TOY / "history" / "log.json").read_text("utf-8"))]
    for path in manifests:
        manifest = stored(path)
        assert manifest["contract_version"] == "3.7", path
        assert manifest["history"]["source"] == "toy_folders", path
        assert {change["realisation"]["source"] for change in manifest["changes"]} == {"toy_folders"}, path
        assert [change["id"] for change in manifest["changes"]] == line[line.index("r1") + 1:line.index("r5") + 1]
    assert (folder / "changes.json").read_bytes() == (folder / "walk" / "changes.json").read_bytes()


# What the code before the operation ``stage_classes`` (1436400b5238a229af599ca85739d2b22658d4d3) wrote and
# printed for a walk and a search between the records of r1 and r5, which hold no kind: per command and stage the
# SHA-256 of the result and that of the printed lines without the last one, which names the result by its path
# (``text_digest``). Recorded on that revision in a detached worktree, the search without ``--quantity``.
BEFORE_THE_OPERATION = {
    ("walk", "toy_premium"): ("b61ae003f3018eaf0214d6a5b7b80e516ad876265400789dc514963075150d8b",
                              "be1db1ec4c77aa3817bdfd7fa54bd39b36c3df82930f069302e787b81e5a58d4"),
    ("walk", "toy_claims"): ("e9ba8e195acdd5646bf12055e70da23973439dcacfb374ee1d7fb6486b6f8eac",
                             "e5dadc54b21ee5eecb00456774f7f7801b3082d4342cfa964e51ef3294f7089e"),
    ("search", "toy_premium"): ("f81bb83d9d65cb812adde881ed2b55e6f841fb856ea45e3a4675ab6815cb9534",
                                "e3b44f927fac2d67a86c974dc788140d222674de34ffbbd6b50ff6600a36e05d"),
    ("search", "toy_claims"): ("4ced4124d2d215be052b61efae856b0ce0e0b601ca9e9367e82e3be1ec4415c6",
                               "d92d3eb0cfd27a203a5ae749cd500e7e3300321b3160ea12888b85708655198c"),
}


def asked_of_the_toy_engine(monkeypatch) -> list[tuple]:
    """The arguments of every call of ``stage_classes`` of the toy engine from here on, as they come in."""
    from degelmann.deltarecon.__main__ import engine_class

    cls = engine_class("toy_engine:ToyEngine", "examples/toy_engine")
    offered, asked = cls.stage_classes, []

    def recording(self, *arguments):
        asked.append(arguments)
        return offered(self, *arguments)

    monkeypatch.setattr(cls, "stage_classes", recording)
    return asked


@pytest.mark.parametrize("stage", list(TARGETS))
def test_a_walk_and_a_search_that_hold_the_input_data_name_the_revisions_the_stage_uses(toy, tmp_path, capsys,
                                                                                         monkeypatch, stage):
    """A regression of r5 on the input data of the run of r1: the walk and the search between the two records
    hold ``input_data``, and r4 alone changes ``points.csv`` between them. Both stages read every file, so the
    engine names r4 for either stage and the member equals ``not_shown``; it is asked once per command."""
    folder = tmp_path / stage
    older, _ = recorded_ends(folder, stage)
    assert main(["regression", str(older), "--revision", "r5", "--output", str(folder / "regression"), *ENGINE]) == 1
    newer = folder / "regression" / "run" / "run-record.json"
    asked = asked_of_the_toy_engine(monkeypatch)
    held = [{"kind": "input_data", "classes": ["data"], "not_shown": ["r4"], "not_shown_for_stage": ["r4"]}]
    line = "held: input_data; the effect on it of 1 revision is not shown; 1 of them changes a path the stage uses"
    capsys.readouterr()
    assert main(["walk", str(older), str(newer), "--output", str(folder / "walk"), *ENGINE]) == 0
    assert line in capsys.readouterr().out.splitlines()
    assert read_document(folder / "walk" / "walk.result.json", "localise.schema.json")["held"] == held
    assert main(["search", str(older), str(newer), "--quantity", TARGETS[stage][0], "--output",
                 str(folder / "search"), *ENGINE]) == 0
    assert line in capsys.readouterr().out.splitlines()
    assert read_document(folder / "search" / "search.result.json", "localise.schema.json")["held"] == held
    releases = [stored(path)["releases"][0] for path in (older, newer)]
    assert [(asked_stage, *asked_releases) for asked_stage, *asked_releases, _ in asked] == [(stage, *releases)] * 2


@pytest.mark.parametrize("stage", list(TARGETS))
@written_under("3.5")  # the baseline was recorded under 3.5
def test_a_walk_and_a_search_that_hold_no_kind_write_what_they_wrote_before_the_operation(toy, tmp_path, capsys,
                                                                                           monkeypatch, stage):
    """The records of r1 and r5 name their own input data, so nothing is held: the engine is not asked, and
    the result and the printout of each command are those of the code before the operation."""
    folder = tmp_path / stage
    older, newer = recorded_ends(folder, stage)
    asked = asked_of_the_toy_engine(monkeypatch)
    for command in ("walk", "search"):
        capsys.readouterr()
        assert main([command, str(older), str(newer), "--output", str(folder / command), *ENGINE]) == 0
        lines = capsys.readouterr().out.splitlines()[:-1]
        result = folder / command / f"{command}.result.json"
        assert stored(result)["held"] == []
        assert (sha256_file(result), text_digest(lines)) == BEFORE_THE_OPERATION[command, stage]
    assert asked == []


def test_the_toy_engine_names_for_each_stage_the_classes_its_history_gives(toy):
    """``stage_classes`` gives per revision the classes of ``history``, for either stage: both read all three
    files, and the history names a class only for a file whose bytes differ."""
    from degelmann.deltarecon.__main__ import engine_class

    engine = engine_class("toy_engine:ToyEngine", "examples/toy_engine")()
    repositories = engine.repositories_folder(None)
    older, newer = (engine.describe("toy_premium", revision, revision, {}, repositories) for revision in ("r1", "r5"))
    classes = {revision.id: revision.classes for revision in engine.history(older, newer, repositories).revisions}
    assert classes == {"r2": frozenset({"parameter"}), "r3": frozenset({"code"}), "r4": frozenset({"data"}),
                       "r5": frozenset({"code"})}
    for stage in TARGETS:
        assert engine.stage_classes(stage, older, newer, repositories) == classes


def test_a_revision_of_another_history_source_is_rejected_and_nothing_runs(toy, tmp_path, capsys):
    """The toy engine realises revisions of ``toy_folders`` only: a manifest of ``git`` revisions is rejected
    with ``unsupported_realisation``, naming every enabled change of that source in manifest order."""
    folder = tmp_path / "foreign"
    folder.mkdir()
    ids = ["r2", "r3"]
    manifest = {
        "document": "change_manifest", "contract_version": "3.7", "stage": "toy_premium",
        "manifest_id": "history-r1-r3", "base_release": "r1",
        "history": {"source": "git", "from": "r1", "to": "r3",
                    "determines": ["code_state", "input_data", "parameter_set"], "remainder": []},
        "changes": [{"id": revision, "class": ["code"], "description": revision, "prerequisites": ids[:index],
                     "conflicts": [], "realisation": {"type": "revision", "source": "git", "revision": revision}}
                    for index, revision in enumerate(ids)]}
    assert not schema_errors(manifest, CHANGES_SCHEMA)
    (folder / "changes.json").write_bytes(document_bytes(manifest))
    request = folder / "request.json"
    assert main(["request", "--revision", "r1", "--stage", "toy_premium", "--label", "r1", "--run-id", "run-foreign",
                 "--output", str(request), "--enable", *ids, "--manifest", str(folder / "changes.json"),
                 *ENGINE]) == 0
    capsys.readouterr()
    assert main(["run", str(request), *ENGINE]) == 1
    assert "unsupported_realisation" in capsys.readouterr().out
    response = stored(folder / "response.json")
    (diagnostic,) = response["diagnostics"]
    assert response["outcome"] == "rejected"
    assert (diagnostic["code"], diagnostic["change_ids"]) == ("unsupported_realisation", ids)
    assert_documents_valid(folder)
    assert not (folder / "results.csv").exists()
    assert stored(folder / "run-record.json")["parameters"] == []


def test_the_toy_engine_imports_the_protocol_module_alone():
    """Of DeltaRecon it imports only ``degelmann.deltarecon.protocol``, else the standard library,
    and never ``conftest``."""
    imported = []
    for node in ast.walk(ast.parse((TOY / "toy_engine.py").read_text("utf-8"))):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, ast.unparse(node)
            imported.append(node.module)
    ours = {name for name in imported if name == "degelmann" or name.startswith("degelmann.")}
    assert ours == {"degelmann.deltarecon.protocol"}
    others = {name.split(".")[0] for name in imported} - {"degelmann"}
    assert "conftest" not in others
    assert others <= set(sys.stdlib_module_names) | {"__future__"}, others - set(sys.stdlib_module_names)
