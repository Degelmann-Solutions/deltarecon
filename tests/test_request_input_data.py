"""The option ``--input-data-from`` of ``request``: what it refuses, that nothing is written then, and that the
engine is asked as before without it.

The recorded runs are those of the stub engines of ``conftest.py``, so no calculation engine is needed. What a request
takes from a record that serves is tested where such a request runs: on the toy engine (``test_toy_engine.py``), on a
history whose later states hold no input file, beside the subset runs of ``isolate`` (``test_isolate.py``), and on the
reference model, beside ``regression`` (``test_run_contract.py``); the records of earlier contract versions are in
``test_versions.py``.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from degelmann.deltarecon.__main__ import main
from degelmann.deltarecon.compare import compare
from degelmann.deltarecon.protocol import UsageError
from degelmann.deltarecon.run import write_request

from conftest import (PARAMS, PARAMS_RATE, POINTS, POINTS_B, TwoStages, change, compare_request, folder_hashes,
                      patch_text, revision_manifest, run_side, run_stub, stored, stub_request, with_manifest)


FIRST_STAGE = ("--stage", "liability_cashflow")


def request(monkeypatch, capsys, world: Path, record, *options: str, stage=FIRST_STAGE,
            engine=TwoStages) -> tuple[int, str, str]:
    """``request`` for the release ``rel`` of the first stage of the stub with two, written into the folder ``new``,
    on the input data of ``record`` (``None``: without the option). Its exit status, its output, and its errors."""
    monkeypatch.setattr("degelmann.deltarecon.__main__.engine", lambda *workers: engine())
    capsys.readouterr()
    status = main(["request", "--revision", "rel", *stage, "--label", "N", "--run-id", "run-new", "--output",
                   str(world / "new" / "request.json"), "--repositories", str(world),
                   *(() if record is None else ("--input-data-from", str(record))), *options])
    return status, *capsys.readouterr()


# --- records that do not serve --------------------------------------------------------------


def ending(outcome: str, base: str):
    """A run that ends with ``outcome``, since a model point has the base ``base``."""
    def make(world: Path) -> Path:
        (world / "rel" / "points.csv").write_text(POINTS.replace("MP-C,0,0,1e-05", f"MP-C,0,0,{base}"), "utf-8")
        result, _ = run_stub(world)
        assert result.outcome == outcome
        return result.record_path
    return make


def with_an_enabled_change(world: Path) -> Path:
    entry = change("chg-rate", patch_text("params.csv", PARAMS, PARAMS_RATE), world / "run")
    result, _ = run_stub(world, stub_request(world, changes=with_manifest(world, [entry], ["chg-rate"])))
    assert result.outcome == "succeeded"
    return result.record_path


def of_a_comparison(world: Path) -> Path:
    run_side(world, "left")
    run_side(world, "right")
    assert compare(compare_request(world)).result["outcome"] == "compared"
    return world / "compare.run-record.json"


def with_an_altered_response(world: Path) -> Path:
    result, _ = run_stub(world)
    result.response_path.write_bytes(result.response_path.read_bytes() + b"\n")
    return result.record_path


def no_run_record(world: Path) -> Path:
    run_stub(world)
    return world / "run" / "request.json"


def of_the_other_stage(world: Path) -> Path:
    result, _ = run_stub(world, stub_request(world, stage="other_stage"), TwoStages())
    assert result.outcome == "succeeded"
    return result.record_path


def on_input_data_that_is_gone(world: Path) -> Path:
    result, _ = run_stub(world)
    (world / "rel" / "points.csv").write_text(POINTS_B, "utf-8")
    return result.record_path


USAGE, REJECTED = "error: ", "request: rejected\ndiagnostic: "


@pytest.mark.parametrize("make, printed", [
    (ending("failed", "raise"), USAGE + "only the record of a succeeded run can be used, not one of the procedure run "
                                        "with the outcome failed\n"),
    (ending("error", "crash"), USAGE + "only the record of a succeeded run can be used, not one of the procedure run "
                                       "with the outcome error\n"),
    (of_a_comparison, USAGE + "only the record of a succeeded run can be used, not one of the procedure compare with "
                              "the outcome compared\n"),
    (with_an_enabled_change, USAGE + "the recorded run has enabled changes; a request takes the input data of a run "
                                     "without enabled changes\n"),
    (lambda world: world / "absent.json", USAGE + "no run record at "),
    (lambda world: "", USAGE + "no run record at "),  # an empty value is no absent option
    (with_an_altered_response, REJECTED + "artifact_hash_mismatch: The file response.json has another hash "),
    (no_run_record, REJECTED + "schema_violation: "),
    (of_the_other_stage, REJECTED + "stage_mismatch: The request is of the stage liability_cashflow, the recorded run "
                                    "of the stage other_stage.\n"),
    (on_input_data_that_is_gone, REJECTED + "unknown_reference: "),
], ids=["failed", "error", "comparison", "enabled-change", "no-file", "empty", "altered-response", "no-run-record",
        "other-stage", "input-data-gone"])
def test_a_record_that_does_not_serve_is_refused_and_nothing_is_written(world, monkeypatch, capsys, make, printed):
    record = make(world)
    before = folder_hashes(world)
    status, out, err = request(monkeypatch, capsys, world, record)
    if printed.startswith(USAGE):
        assert (status, out) == (2, "") and err.startswith(printed)
    else:
        assert (status, err) == (1, "") and out.startswith(printed)
    assert folder_hashes(world) == before and not (world / "new").exists()


# --- a record that serves -------------------------------------------------------------------


@pytest.fixture
def recorded(world) -> Path:
    """The record of a run that serves, and the folder ``new`` for a request beside its manifest."""
    (world / "new").mkdir()
    return run_stub(world)[0].record_path


def test_an_output_that_exists_is_refused_before_the_record_is_read(world, monkeypatch, capsys):
    """As by the other commands that read a record: that takes its time, since the results are read as well. A caller
    of ``write_request`` gets the same refusal."""
    output = world / "new" / "request.json"
    output.parent.mkdir()
    output.write_text("kept", "utf-8")
    refusal = f"{output} exists already; no file is overwritten"
    assert request(monkeypatch, capsys, world, world / "absent.json") == (2, "", f"error: {refusal}\n")
    with pytest.raises(UsageError) as raised:
        write_request(TwoStages(), output, stage="liability_cashflow", label="N", revision="rel", options={},
                      run_id="run-new", subset=(), enable=(), manifest=None, repositories=world)
    assert str(raised.value) == refusal and output.read_text("utf-8") == "kept"


def test_the_stage_is_not_taken_from_the_record(world, monkeypatch, capsys, recorded):
    """An engine with two stages needs ``--stage`` beside the option as well as without it."""
    refused = request(monkeypatch, capsys, world, None, stage=())
    assert refused[0] == 2 and "--stage" in refused[2]
    assert request(monkeypatch, capsys, world, recorded, stage=()) == refused
    assert list((world / "new").iterdir()) == []


class TakesNoInputRevision(TwoStages):
    """An engine whose ``describe`` leaves out the parameter that ``request`` had no use for before the option."""

    def describe(self, stage, label, revision, options, repositories):
        return super().describe(stage, label, revision, options, repositories)


def test_without_the_option_an_engine_that_takes_no_input_revision_still_serves(world, monkeypatch, capsys):
    status, _, err = request(monkeypatch, capsys, world, None, engine=TakesNoInputRevision)
    assert (status, err) == (0, "")
    assert stored(world / "new" / "request.json")["release"]["references"] == TwoStages.references(world / "rel", "rel")


# --- enabled changes beside the option ------------------------------------------------------


@pytest.mark.parametrize("enabled, last", [(["w1"], "w1"), (["w2", "w1"], "w2")], ids=["one", "two"])
def test_an_enabled_revision_is_refused_beside_the_option(world, monkeypatch, capsys, recorded, enabled, last):
    """The run of such a request takes its input data from the last enabled revision, in the order of the manifest, so
    the option would be without effect. Without the option the same request is written."""
    revision_manifest(world, ["w1", "w2", "w3"], "new")
    options = ["--manifest", str(world / "new" / "changes.json"), "--enable", *enabled]
    before = folder_hashes(world)
    assert request(monkeypatch, capsys, world, recorded, *options) == (
        2, "", f"error: the enabled change {last} is of the type revision: the run would take its input data from that "
               "revision, not from the recorded run; name the revision with --revision instead of enabling it\n")
    assert folder_hashes(world) == before
    assert request(monkeypatch, capsys, world, None, *options)[0] == 0


def test_an_enabled_change_of_a_type_of_the_engine_is_taken_beside_the_option(world, monkeypatch, capsys, recorded):
    """A text patch and an element of a revision are enabled beside the option where they run, in
    ``test_run_contract.py`` and ``test_isolate.py``."""
    entry = change("chg-file", None, world / "new", realisation={"type": "file_replace"})
    with_manifest(world, [entry], [], "new")
    options = ["--manifest", str(world / "new" / "changes.json"), "--enable", "chg-file"]
    assert request(monkeypatch, capsys, world, recorded, *options)[0] == 0
    assert stored(world / "new" / "request.json")["changes"]["enabled"] == ["chg-file"]


def test_an_enabled_change_without_a_manifest_is_refused_as_without_the_option(world, monkeypatch, capsys, recorded):
    refused = request(monkeypatch, capsys, world, None, "--enable", "chg-rate")
    assert refused[0] == 2 and refused[2].startswith("error: the request would violate its schema at ")
    assert request(monkeypatch, capsys, world, recorded, "--enable", "chg-rate") == refused
    assert list((world / "new").iterdir()) == []


def test_a_manifest_is_read_beside_the_option_with_an_enabled_change_alone(world, monkeypatch, capsys, recorded):
    """Whether an enabled change is a revision stands in the manifest, so beside the option one that breaks its schema
    is rejected with its diagnostic. Without the option ``request`` leaves the manifest to ``run``, as it does an id the
    manifest does not hold, with the option or without it. Without an enabled change neither of the two looks into
    it."""
    manifest = world / "new" / "changes.json"
    manifest.write_bytes(b"{}")
    options = ["--manifest", str(manifest), "--enable", "chg-rate"]
    before = folder_hashes(world)
    status, out, err = request(monkeypatch, capsys, world, recorded, *options)
    assert (status, err) == (1, "") and out.startswith(REJECTED + "schema_violation: ")
    assert folder_hashes(world) == before
    for record, given in ((None, options), (recorded, options[:2])):
        assert request(monkeypatch, capsys, world, record, *given)[0] == 0
        (world / "new" / "request.json").unlink()
    revision_manifest(world, ["w1"], "new")
    assert request(monkeypatch, capsys, world, recorded, *options)[0] == 0
