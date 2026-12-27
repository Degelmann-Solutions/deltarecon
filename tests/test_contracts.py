"""Stage contracts version 3: schemas, examples, hashes, number format and neutrality.

The tests check the published pack under ``contracts/v3``. They validate the examples
against the schemas and check the stored bytes. They do not implement a contract reader:
the semantic reader rules are normative text, shown by indexed examples. The packs of
versions 1.0 and 2.0 under ``contracts/v1`` and ``contracts/v2`` stay published; their
examples still validate under their own schemas, which the tool uses to read 1.0 and 2.0
documents.
"""
from __future__ import annotations

import ast
import csv
import dataclasses
import hashlib
import io
import itertools
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from dulwich.repo import Repo
from hatchling.builders.wheel import WheelBuilder
from jsonschema import Draft202012Validator

from degelmann.deltarecon import documents
from degelmann.deltarecon.attributes import check_tables
from degelmann.deltarecon.documents import RUN_REQUEST, load_schemas, strict_json_text, validator
from degelmann.deltarecon.export import (INTEGER, READER_INTEGER, export_errors, export_rows,
                               is_profile_number, is_readable_number)
from degelmann.deltarecon.protocol import ModelPointTable, TableColumn, UsageError

from conftest import EXACT, EXAMPLES, artifacts, broken_table_rules, deviates, rounded

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "contracts" / "v3"
PACKAGE = ROOT / "degelmann" / "deltarecon"
# The published packs of the earlier versions the tool reads, by version.
EARLIER_PACKS = {"1.0": ROOT / "contracts" / "v1", "2.0": ROOT / "contracts" / "v2"}
SCHEMAS = PACK / "schemas"
TEXT_FILES = ["README.md", "run.md", "changes.md", "compare.md", "localise.md", "domain/liability_cashflow.md"]

# The rows of the behaviour matrix in contracts/v3/README.md.
MATRIX_ROWS = {
    "complete-run", "malformed-input", "opaque-release-identity", "inconsistent-result",
    "model-point-failure", "incompatible-compare", "coverage-difference",
    "tolerance-boundary", "parameter-diff", "change-combination", "signature-table",
    "derived-manifest", "engine-error", "non-finite-difference", "deviation-file", "walk", "search",
    "model-point-tables", "revision-elements", "breakdown", "isolate",
}
# Rows whose behaviour is a rejection, and the outcome an example of the row must have.
EXPECTED_BY_ROW = {
    "malformed-input": "reject", "inconsistent-result": "reject",
    "change-combination": "reject", "model-point-failure": "failed",
    "incompatible-compare": "incompatible", "engine-error": "error",
    "non-finite-difference": "reject", "deviation-file": "reject",
}
# Levels of a rejected case whose named file is itself malformed.
FILE_LEVELS = {"schema", "parse", "export_format"}

ENGINE_NAMES = re.compile(r"modelx|python|pandas", re.IGNORECASE)


def cases() -> list[dict]:
    return json.loads((EXAMPLES / "index.json").read_text("utf-8"))["cases"]


def case_ids() -> list[str]:
    return [case["id"] for case in cases()]


def case(case_id: str) -> dict:
    return next(c for c in cases() if c["id"] == case_id)


def strict_json(path: Path):
    """Parse a file under the JSON profile, which also fixes UTF-8."""
    return strict_json_text(path.read_bytes().decode("utf-8"))


def artifact_states(example: dict) -> list[tuple[str, str]]:
    """(path, state) for every artifact of a case; state is ok, missing or mismatch."""
    states = []
    for document in example["documents"]:
        path = EXAMPLES / document["path"]
        for reference in artifacts(json.loads(path.read_text("utf-8"))):
            target = path.parent / reference["path"]
            if not target.is_file():
                state = "missing"
            elif hashlib.sha256(target.read_bytes()).hexdigest() != reference["sha256"]:
                state = "mismatch"
            else:
                state = "ok"
            states.append((f"{document['path']} -> {reference['path']}", state))
    return states


def anchors(text: str) -> set[str]:
    """Anchors of the headings of a Markdown text, as common renderers derive them."""
    result = set()
    for heading in re.findall(r"^#+ (.+)$", text, re.MULTILINE):
        slug = re.sub(r"[^a-z0-9 _-]", "", heading.lower()).replace(" ", "-")
        result.add(slug)
    return result


# --- JSON profile -------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    '{"a": NaN}', '{"a": Infinity}', '{"a": -Infinity}', '{"a": 1e999}', '{"a": -1e999}',
    '{"a": 1' + "0" * 400 + "}", '{"a": 1, "a": 2}'])
def test_json_profile_rejects(text):
    with pytest.raises(ValueError):
        strict_json_text(text)


@pytest.mark.parametrize("text", ['{"a": 1e308}', '{"a": 9007199254740993}', '{"a": -0.0}'])
def test_json_profile_accepts(text):
    strict_json_text(text)


@pytest.mark.parametrize("data", [b'{"a": "\\ude00\\ud83d"}', b'{"a\\ud83d": 1}', b'{"a": "\xed\xa0\xbd"}'],
                         ids=["the-pair-turned-round", "in-a-member-name", "as-bytes"])
def test_a_reader_rejects_a_surrogate_code_point_without_its_pair(data):
    with pytest.raises(documents.Rejection) as caught:
        documents.parse_document(data)
    assert caught.value.code == "invalid_json"


def test_a_reader_takes_a_surrogate_pair_of_two_escapes_as_one_character():
    assert documents.parse_document(b'{"a": "\\ud83d\\ude00"}') == {"a": "\U0001f600"}


# --- schemas ------------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(load_schemas()))
def test_schema_is_a_valid_2020_12_schema(name):
    schema = load_schemas()[name]
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["$id"] == name
    Draft202012Validator.check_schema(schema)


def test_schema_folder_holds_exactly_the_six_schemas():
    assert len(load_schemas()) == 6
    assert sorted(p.name for p in SCHEMAS.iterdir()) == sorted(load_schemas())


def test_schema_references_resolve_locally():
    schemas = load_schemas()

    def refs(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "$ref":
                    yield value
                else:
                    yield from refs(value)
        elif isinstance(node, list):
            for value in node:
                yield from refs(value)

    for name, schema in schemas.items():
        for ref in refs(schema):
            file_name, _, pointer = ref.partition("#")
            target = schemas[file_name] if file_name else schema  # KeyError: not a local file
            for part in pointer.strip("/").split("/"):
                target = target[part]
            assert isinstance(target, dict), f"{name}: {ref}"


def test_schema_objects_are_closed():
    """Every object shape forbids unknown members, except the extensible realisation: its types
    ``text_patch`` and ``revision``, and in a document since 3.4 ``revision_element``, have closed shapes
    of their own, and every other type an engine declares stays open. The two document types of 3.4 are
    closed throughout.

    A map from name to a closed shape, such as per_quantity, counts as closed.
    """
    open_shapes = []

    def walk(node, where):
        if isinstance(node, dict):
            if node.get("type") == "object" and not (
                    node.get("additionalProperties") is False
                    or "$ref" in (node.get("additionalProperties") or {})):
                open_shapes.append(where)
            for key, value in node.items():
                walk(value, f"{where}/{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{where}/{index}")

    for name, schema in load_schemas().items():
        walk(schema, name)
    assert open_shapes == ["changes.schema.json/$defs/realisation"]


# --- the check for equal entries ----------------------------------------------------


# Lists as JSON texts in which JSON Schema counts two entries as equal: numbers by their value, objects whatever the
# order of their members, arrays by position. In the last one the check of ``jsonschema`` 4.26 overlooks them.
WITH_EQUAL_ENTRIES = [
    '["a", "b", "a"]', '["a", "\\u0061"]', "[3, 3.0]", "[100, 1e2]", "[0, -0.0]", "[null, null]", "[true, true]",
    "[[], []]", "[{}, {}]", "[[1, 2], [1.0, 2]]", '[{"a": 1, "b": [2]}, {"b": [2.0], "a": 1.0}]',
    '[{"a": {"b": 1, "c": 2}}, 7, {"a": {"c": 2, "b": 1}}]', "[[true], [1.0], [true]]",
]
# JSON texts of values of which no two are equal.
UNEQUAL_VALUES = [
    "null", '"null"', "true", '"true"', "false", "1", '"1"', "0", '""', "[]", "{}", "[null]", "[true]", "[1]", "[1, 1]",
    "[1, 2]", "[2, 1]", "[[1], 2]", "[1, [2]]", "[[1, 2]]", "[[]]", "[{}]", '["a", 1]', '{"a": 1}', '{"a": true}',
    '{"a": "1"}', '{"a": null}', '{"a": [1]}', '{"b": 1}', '{"a": 1, "b": 1}', '{"a": 1, "b": 2}', '{"a": 2, "b": 1}',
    '{"a": {"b": 1}}', '{"a": {}, "b": 1}', '{"b": {"a": 1}}', '{"b": {}, "a": 1}',
    "9007199254740992", "9007199254740993", '"\\u00e9"', '"e\\u0301"',
]


def broken_by_enabled(entries: str, version: str = "3.7") -> set[str]:
    """The keywords of the schemas of ``version`` that a request breaks whose list ``enabled`` is the JSON text
    ``entries``. An entry that is no text breaks ``type`` too, and ``manifest`` is missing."""
    request = {**strict_json(EXAMPLES / "reference" / "full-run.request.json"), "contract_version": version,
               "changes": {"enabled": strict_json_text(entries)}}
    return {fault.validator for fault in validator(RUN_REQUEST, version).iter_errors(request)}


@pytest.mark.parametrize("version", ["1.0", "2.0", "3.7"])
@pytest.mark.parametrize("entries", WITH_EQUAL_ENTRIES)
def test_the_schemas_of_every_pack_find_two_entries_that_json_schema_counts_as_equal(entries, version):
    assert "uniqueItems" in broken_by_enabled(entries, version)


def test_no_schema_takes_unequal_entries_for_equal():
    for one, two in itertools.combinations(UNEQUAL_VALUES, 2):
        assert "uniqueItems" not in broken_by_enabled(f"[{one}, {two}]"), (one, two)
    assert "uniqueItems" not in broken_by_enabled(f"[{', '.join(UNEQUAL_VALUES)}]")


@pytest.mark.parametrize("unique, value, faults", [
    (True, [1, {"a": 2}, 1], 1), (True, [1, 2], 0), (True, [], 0), (False, [1, 1], 0),
    (True, "aa", 0), (True, 5, 0), (True, None, 0), (True, {"a": 1, "b": 1}, 0)])
def test_the_check_for_equal_entries_gives_the_error_of_the_library(unique, value, faults):
    """It checks a list alone, and only where the schema asks for it; its message and its paths are those of
    ``jsonschema``."""
    def errors(kind):
        return [(fault.validator, fault.validator_value, fault.message, fault.instance, fault.schema,
                 list(fault.absolute_path), list(fault.absolute_schema_path))
                for fault in kind({"properties": {"list": {"uniqueItems": unique}}}).iter_errors({"list": value})]

    own = errors(type(validator(RUN_REQUEST)))
    assert own == errors(Draft202012Validator) and len(own) == faults


# --- change manifests: authored and derived -----------------------------------------


def authored_manifest() -> dict:
    return json.loads((EXAMPLES / "reference" / "changes.json").read_text("utf-8"))


def derived_manifest() -> dict:
    return json.loads((EXAMPLES / "reference" / "changes.derived.json").read_text("utf-8"))


def first_change(manifest: dict, **members) -> dict:
    manifest["changes"][0].update(members)
    return manifest


def realised(manifest: dict, index: int = 0, **members) -> dict:
    realisation = manifest["changes"][index]["realisation"]
    for name, value in members.items():
        if value is None:
            del realisation[name]
        else:
            realisation[name] = value
    return manifest


def with_history(manifest: dict, **members) -> dict:
    for name, value in members.items():
        if value is None:
            del manifest["history"][name]
        else:
            manifest["history"][name] = value
    return manifest


REVISION = {"type": "revision", "source": "git", "revision": "0123456789abcdef0123456789abcdef01234567"}
REFERENCE = {"kind": "engine_version", "value": "engine build 2026.09"}

MANIFEST_SHAPES = {
    # An authored manifest: one class or a list of distinct classes, never the empty list.
    "authored": (lambda: authored_manifest(), True),
    "authored-class-list": (lambda: first_change(authored_manifest(), **{"class": ["parameter", "code"]}), True),
    "authored-class-list-of-one": (lambda: first_change(authored_manifest(), **{"class": ["code"]}), True),
    "authored-class-twice": (lambda: first_change(authored_manifest(), **{"class": ["code", "code"]}), False),
    "authored-unknown-class": (lambda: first_change(authored_manifest(), **{"class": ["code", "model"]}), False),
    "authored-empty-class": (lambda: first_change(authored_manifest(), **{"class": []}), False),
    "authored-without-a-change": (lambda: {**authored_manifest(), "changes": []}, False),
    # A revision stands only in a derived manifest, so a set of revisions that is no prefix
    # breaks rule 8; another type stays open.
    "authored-revision": (lambda: realised(first_change(authored_manifest(), realisation=dict(REVISION))), False),
    "authored-type-named-like-revision": (
        lambda: realised(first_change(authored_manifest(), realisation={"type": "revisions", "x": 1})), True),
    # The type ``revision`` is closed.
    "revision-with-a-further-member": (lambda: realised(derived_manifest(), note="x"), False),
    "revision-without-source": (lambda: realised(derived_manifest(), source=None), False),
    "revision-without-revision": (lambda: realised(derived_manifest(), revision=None), False),
    # Since 3.3 the source is a lower-case identifier: git, or a source an engine names.
    "revision-of-another-source": (lambda: realised(derived_manifest(), source="tape"), True),
    "revision-of-the-toy-source": (lambda: realised(derived_manifest(), source="toy_folders"), True),
    "revision-source-capitalised": (lambda: realised(derived_manifest(), source="Tape"), False),
    "revision-source-with-a-hyphen": (lambda: realised(derived_manifest(), source="toy-folders"), False),
    "revision-source-empty": (lambda: realised(derived_manifest(), source=""), False),
    "revision-source-with-a-leading-digit": (lambda: realised(derived_manifest(), source="1git"), False),
    "engine-declared-type": (
        lambda: first_change(authored_manifest(), realisation={"type": "engine_switch", "switch": "RC-1"}), True),
    # A derived manifest.
    "derived": (lambda: derived_manifest(), True),
    "derived-without-a-change": (lambda: {**derived_manifest(), "changes": []}, True),
    "derived-without-a-remainder": (lambda: with_history(derived_manifest(), remainder=[]), True),
    "derived-class-as-one-value": (lambda: first_change(derived_manifest(), **{"class": "parameter"}), False),
    "derived-class-twice": (lambda: first_change(derived_manifest(), **{"class": ["code", "code"]}), False),
    "derived-with-a-conflict": (
        lambda: first_change(derived_manifest(), conflicts=[derived_manifest()["changes"][1]["id"]]), False),
    "derived-with-two-prerequisites": (
        lambda: first_change(derived_manifest(), prerequisites=[c["id"] for c in derived_manifest()["changes"][1:3]]),
        False),
    "derived-with-a-text-patch": (
        lambda: first_change(derived_manifest(), realisation=authored_manifest()["changes"][0]["realisation"]),
        False),
    "derived-with-an-engine-declared-type": (
        lambda: first_change(derived_manifest(), realisation={"type": "engine_switch", "switch": "RC-1"}), False),
    "history-without-determines": (lambda: with_history(derived_manifest(), determines=None), False),
    "history-without-remainder": (lambda: with_history(derived_manifest(), remainder=None), False),
    "history-without-from": (lambda: with_history(derived_manifest(), **{"from": None}), False),
    "history-with-a-further-member": (lambda: with_history(derived_manifest(), derived_at="2026-10-13"), False),
    "history-of-another-source": (lambda: with_history(derived_manifest(), source="tape"), True),
    "history-of-the-toy-source": (lambda: with_history(derived_manifest(), source="toy_folders"), True),
    "history-source-capitalised": (lambda: with_history(derived_manifest(), source="Tape"), False),
    "history-source-with-a-hyphen": (lambda: with_history(derived_manifest(), source="toy-folders"), False),
    "history-source-empty": (lambda: with_history(derived_manifest(), source=""), False),
    "history-source-with-a-leading-digit": (lambda: with_history(derived_manifest(), source="1git"), False),
    "history-determines-a-kind-twice": (
        lambda: with_history(derived_manifest(), determines=["code_state", "code_state"]), False),
    "history-determines-nothing": (lambda: with_history(derived_manifest(), determines=[]), True),
    "remainder-with-an-empty-side": (
        lambda: with_history(derived_manifest(), remainder=[{"kind": "engine_version", "from": [], "to": [REFERENCE]}]),
        True),
    "remainder-with-an-artifact": (
        lambda: with_history(derived_manifest(), remainder=[{"kind": "tables", "from": [], "to": [
            {"kind": "tables", "value": "t", "artifact": {"path": "t.csv", "sha256": "0" * 64}}]}]), True),
    "remainder-without-a-side": (
        lambda: with_history(derived_manifest(), remainder=[{"kind": "engine_version", "from": [REFERENCE]}]), False),
    "remainder-of-values-alone": (
        lambda: with_history(derived_manifest(), remainder=[{"kind": "engine_version", "from": ["a"], "to": ["b"]}]),
        False),
    "remainder-with-a-further-member": (
        lambda: with_history(derived_manifest(), remainder=[{"kind": "engine_version", "from": [], "to": [REFERENCE],
                                                             "note": "x"}]), False),
}


@pytest.mark.parametrize("name", sorted(MANIFEST_SHAPES))
def test_change_manifest_schema(name):
    build, valid = MANIFEST_SHAPES[name]
    errors = list(validator("changes.schema.json").iter_errors(build()))
    assert (not errors) == valid, errors[:1]


def test_derived_example_follows_the_rules_and_orders_of_a_derived_manifest():
    manifest = derived_manifest()
    history, changes = manifest["history"], manifest["changes"]
    ids = [change["id"] for change in changes]
    assert len(ids) == len(set(ids)) >= 3 and history["from"] not in ids and history["to"] == ids[-1]
    assert manifest["manifest_id"] == f"history-{history['from']}-{history['to']}"
    assert manifest["base_release"] == authored_manifest()["base_release"]
    # One chain: each change names the change before it, the first none.
    assert [change["prerequisites"] for change in changes] == [[]] + [[previous] for previous in ids[:-1]]
    assert all(change["conflicts"] == [] for change in changes)
    assert [change["realisation"] for change in changes] == [
        {"type": "revision", "source": history["source"], "revision": change_id} for change_id in ids]
    order = ["data", "parameter", "code"]
    classes = [change["class"] for change in changes]
    assert all(listed == [name for name in order if name in listed] for listed in classes)
    assert any(len(listed) == 2 for listed in classes) and [] in classes
    assert all(change["description"] == change["description"].rstrip("\r\n") for change in changes)
    assert any("\n" in change["description"] for change in changes)
    # The stated orders of the history member.
    assert history["determines"] == sorted(history["determines"])
    kinds = [entry["kind"] for entry in history["remainder"]]
    assert kinds == sorted(kinds) and kinds and not set(kinds) & set(history["determines"])
    for entry in history["remainder"]:
        assert entry["from"] != entry["to"]
        for side in (entry["from"], entry["to"]):
            assert all(reference["kind"] == entry["kind"] for reference in side)
            assert [r["value"] for r in side] == sorted(r["value"] for r in side)


def test_changes_contract_states_the_revision_profile_and_the_derived_manifest():
    text = (PACK / "changes.md").read_text("utf-8")
    assert {"revision-profile", "derived-manifest", "text-patch-reference-profile",
            "revision-element-profile"} <= anchors(text)
    # The text-patch profile keeps one class per change; a revision is never split.
    assert "One change has one class" in text and "A revision is never split" in text
    assert "Version 1 defines one type" not in text and "Only the type `text_patch` has a closed shape" not in text
    assert "`unrelated_revisions`" in text and "byte for byte" in text
    readme = (PACK / "README.md").read_text("utf-8")
    assert "| `unrelated_revisions` |" in readme and "A reader accepts exactly the versions it implements" in readme


# --- the localise contract ----------------------------------------------------------


@pytest.mark.parametrize("changes, valid", [
    ({"enabled": ["a"], "manifest": {"path": "changes.json", "sha256": "0" * 64}, "hold": ["input_data"]}, True),
    ({"enabled": [], "hold": ["input_data"]}, True),  # the engine rejects it with invalid_hold
    ({"enabled": ["a"], "manifest": {"path": "changes.json", "sha256": "0" * 64}, "hold": []}, False),
    ({"enabled": ["a"], "manifest": {"path": "changes.json", "sha256": "0" * 64}, "hold": ["x", "x"]}, False),
    ({"enabled": ["a"], "manifest": {"path": "changes.json", "sha256": "0" * 64}, "hold": ["Input data"]}, False),
])
def test_a_request_may_name_held_kinds(changes, valid):
    request = json.loads((EXAMPLES / "reference" / "full-run.request.json").read_text("utf-8"))
    request["changes"] = changes
    assert (not list(validator("run.schema.json").iter_errors(request))) == valid


@pytest.mark.parametrize("target, valid", [
    ({"quantities": ["Bruttobeitrag"], "periods": {"first": 0, "last": 59}}, True),
    ({"quantities": ["Bruttobeitrag"]}, True),
    ({"quantities": []}, False),
    ({"quantities": ["Bruttobeitrag", "Bruttobeitrag"]}, False),
    ({"quantities": ["Bruttobeitrag"], "periods": {"first": -1, "last": 59}}, False),
    ({"quantities": ["Bruttobeitrag"], "periods": {"first": 0}}, False),
    ({"quantities": ["Bruttobeitrag"], "offset": 0}, False),
])
def test_a_request_may_name_a_target(target, valid):
    request = json.loads((EXAMPLES / "reference" / "full-run.request.json").read_text("utf-8"))
    request["target"] = target
    assert (not list(validator("run.schema.json").iter_errors(request))) == valid


def test_a_response_without_a_model_point_is_valid_under_a_target_only():
    response = json.loads((EXAMPLES / "reference" / "full-run.response.json").read_text("utf-8"))
    empty = {**response, "model_points": [], "export": {**response["export"], "data_rows": 0}}
    assert list(validator("run.schema.json").iter_errors(empty))
    assert not list(validator("run.schema.json").iter_errors({**empty, "target": {"quantities": ["Bruttobeitrag"]}}))
    for switches, valid in ((["reuse_walk", "target_only"], True), (["target_only"], True), (["walk_only"], False)):
        record = json.loads((EXAMPLES / "reference" / "full-run.run-record.json").read_text("utf-8"))
        assert (not list(validator("run-record.schema.json").iter_errors({**record, "switches": switches}))) == valid


def walk_example() -> dict:
    return json.loads((EXAMPLES / "walk" / "walk.result.json").read_text("utf-8"))


def test_the_walk_example_derives_the_manifest_of_the_reference_and_its_sums_add_up():
    from fractions import Fraction
    folder = EXAMPLES / "walk"
    result = walk_example()
    assert (folder / "changes.json").read_bytes() == (EXAMPLES / "reference" / "changes.derived.json").read_bytes()
    ids = [change["id"] for change in derived_manifest()["changes"]]
    assert [state["state"] for state in result["states"]] == list(range(len(ids) + 1))
    assert [state.get("revision") for state in result["states"]] == [None] + ids
    assert [step["revisions"] for step in result["steps"]] == [[i] for i in ids]
    assert result["remainder"] == derived_manifest()["history"]["remainder"]
    assert result["ends"]["zero"]["outcome"] == result["ends"]["n"]["outcome"] == "reproduced"
    names = [total["quantity"] for total in result["totals"]]

    def values(path: str) -> dict:
        rows = export_rows(folder / path)
        return {(row[0], int(row[1]), name): Fraction(float(value))
                for row in rows[1:] for name, value in zip(rows[0][2:], row[2:])}

    exports = [values(state["export"]["path"]) for state in result["states"]]
    for step in result["steps"]:
        left, right = exports[step["from_state"]], exports[step["to_state"]]
        assert [c["quantity"] for c in step["contributions"]] == names
        for contribution in step["contributions"]:
            name = contribution["quantity"]
            exact = sum((right.get(key, 0) - left.get(key, 0) for key in set(left) | set(right) if key[2] == name),
                        Fraction(0))
            assert contribution["sum"] == float(exact)
            assert ("compare" in step) == any(c["contributes"] for c in step["contributions"])
    for total in result["totals"]:
        name = total["quantity"]
        exact = sum((exports[-1].get(key, 0) - exports[0].get(key, 0)
                     for key in set(exports[0]) | set(exports[-1]) if key[2] == name), Fraction(0))
        assert total["sum"] == float(exact)
    # The walk result references no run record and holds no timestamp.
    text = (folder / "walk.result.json").read_text("utf-8")
    assert "run-record" not in text and "recorded_at" not in text


@pytest.mark.parametrize("edit", ["export-of-a-failed-state", "compare-of-a-reproduced-end", "empty-step",
                                  "revision-of-state-zero", "state-without-revision",
                                  "contributing-step-without-compare", "compare-of-a-step-without-contribution",
                                  "unknown-finding", "unknown-member"])
def test_the_walk_result_schema_states_its_assertions(edit):
    result = walk_example()
    if edit == "export-of-a-failed-state":
        result["states"][2]["outcome"] = "failed"
    elif edit == "compare-of-a-reproduced-end":
        result["ends"]["zero"]["compare"] = result["steps"][0]["compare"]
    elif edit == "empty-step":
        result["steps"][0]["revisions"] = []
    elif edit == "revision-of-state-zero":
        result["states"][0]["revision"] = result["states"][1]["revision"]
    elif edit == "state-without-revision":
        del result["states"][1]["revision"]
    elif edit == "contributing-step-without-compare":
        del next(step for step in result["steps"] if "compare" in step)["compare"]
    elif edit == "compare-of-a-step-without-contribution":
        quiet = next(step for step in result["steps"] if "compare" not in step)
        quiet["compare"] = result["steps"][0]["compare"]
    elif edit == "unknown-finding":
        result["findings"] = [{"code": "something_else", "message": "x"}]
    else:
        result["searched"] = True
    assert list(validator("localise.schema.json").iter_errors(result))


def walk_held_example() -> dict:
    return json.loads((EXAMPLES / "walk-held" / "walk.result.json").read_text("utf-8"))


def test_the_example_of_a_walk_that_holds_a_kind_names_the_revisions_of_the_stage():
    """The example ``walk-held``: a walk result of 3.5 whose one held kind names more revisions in ``not_shown``
    than in ``not_shown_for_stage``, both in history order; every state after state 0 holds the kind; the steps of
    the revisions not shown contribute nothing, and a later step contributes. Its documents name no engine and no
    language (``tests/test_walk.py`` writes the folder again and compares it byte for byte)."""
    folder = EXAMPLES / "walk-held"
    result = walk_held_example()
    assert result["contract_version"] == "3.5" and not list(validator("localise.schema.json").iter_errors(result))
    ids = [change["id"] for change in strict_json(folder / "changes.json")["changes"]]
    classes = {change["id"]: change["class"] for change in strict_json(folder / "changes.json")["changes"]}
    (held,) = result["held"]
    assert list(held) == ["kind", "classes", "not_shown", "not_shown_for_stage"]
    assert held["not_shown"] == [i for i in ids if set(classes[i]) & set(held["classes"])]
    named = held["not_shown_for_stage"]
    assert named and len(named) < len(held["not_shown"]) and named == [i for i in held["not_shown"] if i in named]
    for state in result["states"]:
        response = strict_json(folder / state["response"]["path"])
        assert response["changes"].get("hold", []) == ([held["kind"]] if state["state"] else [])
    quiet = [step for step in result["steps"] if set(step["revisions"]) & set(held["not_shown"])]
    assert quiet and not any(c["contributes"] for step in quiet for c in step["contributions"])
    assert any(c["contributes"] for step in result["steps"] for c in step["contributions"])
    assert result["ends"]["zero"]["outcome"] == result["ends"]["n"]["outcome"] == "reproduced"
    for path in folder.rglob("*"):
        if path.is_file():
            assert not re.search("modelx|python|pandas|stub|engine", path.read_text("utf-8"), re.IGNORECASE), path


HELD_FOR_STAGE = {"kind": "input_data", "classes": ["data"], "not_shown": ["a", "b"], "not_shown_for_stage": ["a"]}


@pytest.mark.parametrize("build", [walk_example, lambda: search_example()], ids=["walk", "search"])
@pytest.mark.parametrize("version", ["3.0", "3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "3.7"])
def test_a_held_kind_names_the_revisions_of_the_stage_in_a_document_since_3_5(build, version):
    """``not_shown_for_stage`` is an optional member of a held entry of a walk result and of a search result
    since 3.5, also when it is empty; a result of an earlier version does not hold it, and reads without it."""
    result = {**build(), "contract_version": version}
    plain = {name: value for name, value in HELD_FOR_STAGE.items() if name != "not_shown_for_stage"}
    assert not list(validator("localise.schema.json").iter_errors({**result, "held": [plain]}))
    for named in (["a"], [], ["a", "b"]):
        errors = list(validator("localise.schema.json").iter_errors(
            {**result, "held": [{**plain, "not_shown_for_stage": named}]}))
        assert (not errors) == (version in ("3.5", "3.6", "3.7")), (named, errors[:1])


@pytest.mark.parametrize("build", [walk_example, lambda: search_example()], ids=["walk", "search"])
@pytest.mark.parametrize("member", [["a", "a"], "a", [1], None, [""]],
                         ids=["twice", "no-list", "no-identifier", "null", "empty-identifier"])
def test_the_revisions_of_the_stage_are_a_list_of_identifiers_each_once(build, member):
    result = {**build(), "contract_version": "3.5", "held": [{**HELD_FOR_STAGE, "not_shown_for_stage": member}]}
    assert list(validator("localise.schema.json").iter_errors(result))


def test_an_isolation_result_holds_no_revisions_of_a_stage():
    """The held entries of an isolation result name elements; the member of the walk and the search result is
    none of theirs."""
    result = isolation_example()
    assert not list(validator("localise.schema.json").iter_errors(result))
    result["held"] = [{"kind": "input_data", "classes": ["data"], "elements": [], "not_shown_for_stage": []}]
    assert list(validator("localise.schema.json").iter_errors(result))


def test_the_pack_states_the_revisions_a_held_kind_hides_for_the_stage():
    """REQ-20 to 24, 27, 28: localise.md states that ``not_shown`` is read from the history alone, describes the
    member in the member table of the walk result with its presence and its order, when the engine is asked and
    that a faulty answer is a fault of the call, that a search compares the member only where both sides carry it,
    and that an isolation compares neither; README.md lists each of these under "Changes from 3.4" and names the
    member in the matrix rows, the ordering, the row of ``walk_mismatch``, the capability map, and the examples."""
    localise = (PACK / "localise.md").read_text("utf-8")
    flat = " ".join(localise.split())
    kinds = " ".join(localise.split("\n### Held and moving kinds\n")[1].split("\n### ")[0].split())
    assert ("These revisions are read from the history alone: every revision that touches a path of these classes, "
            "whether or not the stage uses that path.") in kinds
    assert ("The walk result names every held kind with the revisions of the classes that carry it, see [Walk "
            "result](#walk-result).") in kinds
    assert ("see [Before the first run](#before-the-first-run). Between two results of one revision no revision "
            "lies, and the walk result then names no held kind.") in kinds
    before = " ".join(localise.split("\n### Before the first run\n")[1].split("\n### ")[0].split())
    for named in ("Since 3.5: a walk that holds a kind, on an engine that names per revision the classes of the "
                  "changed paths it uses for the stage, asks the engine for them once, for the two recorded release "
                  "identities, after these checks and before a state runs or anything is written.",
                  "A search asks in the same way, before it reads its target or a walk folder.",
                  "A walk and a search that hold no kind do not ask.",
                  "A walk and a search between two results of one revision do not ask either: no revision lies "
                  "between the two, so the result names no held kind, also where both results name the same "
                  "references of a kind the engine can hold.",
                  "The answer names revisions of the manifest only, and for each of them classes of its `class` in the "
                  "manifest only.",
                  "a path whose bytes stay the same, as after a change of its mode alone, counts as unchanged",
                  "are faults of the call, not diagnostics: nothing runs and nothing is written"):
        assert named in before, named
    result = localise.split("\n## Walk result\n")[1].split("\n## ")[0]
    (held,) = [line for line in result.splitlines() if line.startswith("| `held` |")]
    assert "whether or not the stage uses that path" in held
    (member,) = [line for line in result.splitlines() if line.startswith("| `not_shown_for_stage` |")]
    for named in ("Since 3.5, in an entry of `held`, after `not_shown`", "the revisions of `not_shown` that change a "
                  "path of the entry's `classes` the engine uses for the stage", "The member is present exactly when "
                  "the engine names them, also when it is empty, and absent on every other engine.",
                  "A document of an earlier version does not hold it."):
        assert named in member, named
    assert "`not_shown`, `not_shown_for_stage`, and `unattributed` in history order" in " ".join(result.split())
    assert ("apart from `not_shown_for_stage`, which an entry of `held` may hold in a document of `3.5`, `3.6`, or "
            "`3.7` only"
            ) in " ".join(result.split())
    check = " ".join(localise.split("\n### Check against a walk\n")[1].split("\n### ")[0].split())
    for named in ("The walk holds the same kinds as the search when the entries of `held` agree, one by one, in "
                  "`kind`, `classes`, and `not_shown`.",
                  "`not_shown_for_stage` is compared as well, but only for an entry that carries it on both sides",
                  "otherwise `walk_mismatch`",
                  "The search result carries the member as the present engine gives it, or not at all, whatever the "
                  "walk result holds"):
        assert named in check, named
    subset = " ".join(localise.split("\n### Before the first subset run\n")[1].split("\n### ")[0].split())
    assert ("The isolation does not ask the engine which revisions change a path the stage uses: of a held kind it "
            "compares `kind`, `classes`, and `not_shown` alone") in subset.split(" 2. ")[1].split(" 3. ")[0]
    reader = " ".join(localise.split("\n### Reader rules of a search folder\n")[1].split("\n### ")[0].split())
    assert "the held kinds of the two records, compared in `kind`, `classes`, and `not_shown` alone" in reader
    assert "`held` with `not_shown_for_stage` where the engine of the search names" in flat
    search_result = " ".join(localise.split("\n## Search result\n")[1].split("\n## ")[0].split())
    assert ("`switches` optional; an entry of `held` may hold `not_shown_for_stage` in a document of `3.5`, "
            "`3.6`, or `3.7` only; under `reuse_walk`") in search_result

    text = (PACK / "README.md").read_text("utf-8")
    section = " ".join(text.split("### Changes from 3.4")[1].split("### Changes from 3.3")[0].split())
    for named in ("adds the optional member `not_shown_for_stage` of a held kind of a walk result and of a search "
                  "result", "are read from the history alone", "`not_shown` keeps its content",
                  "Between two results of one revision a walk result and a search result name no held kind, see "
                  "[localise.md](localise.md#held-and-moving-kinds): no revision lies between the two. 3.4 said "
                  "\"the walk result names every held kind\" without a condition, which a walk between two results "
                  "of one revision contradicts where the references of a kind the engine can hold are present and "
                  "equal in both. The tool of 3.4 already wrote `held` empty there, so every result it wrote keeps "
                  "its content.",
                  "The optional member `not_shown_for_stage` of an entry of `held` of a walk result and of a search "
                  "result, after `not_shown`", "The member is present exactly when the engine names them, also when "
                  "it is empty", "Neither do those of a walk and a search between two results of one revision, "
                  "which name no held kind.", "When the engine is asked for these classes",
                  "A walk and a search between two results of one revision do not ask: no revision lies between the "
                  "two, and the result names no held kind.", "No diagnostic code is added",
                  "The held kinds of a search checked against a walk", "An isolation does not ask the engine for "
                  "these classes", "An example of the member, [walk-held/](examples/walk-held/)",
                  "The order of `not_shown` and `not_shown_for_stage`: in history order",
                  "the optional member `not_shown_for_stage` of the definition `held`, which a `walk_result` and a "
                  "`search_result` admit in a document of `3.5` alone",
                  "and the example of a walk that holds a kind, which carry `3.5`"):
        assert named in section, named
    row = text.split("| `walk` |")[1].split("\n")[0]
    assert ("the walk result names it with the revisions whose effect on it is not shown and, where the engine names "
            "per revision the classes of the changed paths it uses for the stage, with those among them that change "
            "such a path of the kind's classes. Between two results of one revision the walk result names no held "
            "kind. Different selections give") in row
    assert "names the held kinds as a walk result does" in text.split("| `search` |")[1].split("\n")[0]
    ordering = " ".join(text.split("## Deterministic ordering")[1].split("Order carries meaning")[0].split())
    assert ("the held kinds by name, the revisions of `not_shown` and of `not_shown_for_stage` of each in history "
            "order") in ordering
    assert ("for a held kind other revisions in `not_shown_for_stage` than the search where both name them"
            ) in text.split("| `walk_mismatch` |")[1].split("\n")[0]
    assert "`walk-held`" in text.split("| Walk |")[1].split("\n")[0]
    assert "| [examples/walk-held/](examples/walk-held/) |" in text
    held_case = case("walk-held")
    assert held_case["expected"] == "accept" and held_case["matrix_rows"] == ["walk"]
    assert "localise.md#before-the-first-run" in held_case["rules"]
    # The schema: the member is optional in the closed definition, and each result admits it since 3.5.
    definitions = load_schemas()["localise.schema.json"]["$defs"]
    assert definitions["held"]["additionalProperties"] is False
    assert "not_shown_for_stage" in definitions["held"]["properties"]
    assert "not_shown_for_stage" not in definitions["held"]["required"]
    assert "not_shown_for_stage" not in json.dumps(definitions["isolation_result"])


def search_example() -> dict:
    return json.loads((EXAMPLES / "search" / "search.result.json").read_text("utf-8"))


def test_the_search_example_is_checked_against_the_walk_example_and_its_sums_are_exact():
    from fractions import Fraction
    folder = EXAMPLES / "search"
    result = search_example()
    # The copied walk is the walk example, byte for byte, and so is the manifest derived again.
    for path in (EXAMPLES / "walk").rglob("*"):
        if path.is_file():
            relative = path.relative_to(EXAMPLES / "walk")
            assert (folder / "walk" / relative).read_bytes() == path.read_bytes(), relative
    assert (folder / "changes.json").read_bytes() == (EXAMPLES / "walk" / "changes.json").read_bytes()
    walk = walk_example()
    assert result["walk"]["walk_id"] == walk["walk_id"]
    ids = [change["id"] for change in derived_manifest()["changes"]]
    assert result["runs"] == {"walk": len(walk["states"]), "search": len(result["states"]),
                              "saved": len(walk["states"]) - len(result["states"])}
    assert result["runs"]["saved"] > 0
    assert [state["state"] for state in result["states"]] == sorted(state["state"] for state in result["states"])
    # Pre-order, the earlier half first: every interval after the first is a half of an earlier one.
    intervals = [(i["from_state"], i["to_state"]) for i in result["intervals"]]
    assert intervals[0] == (0, len(ids))
    for interval in result["intervals"]:
        assert interval["revisions"] == ids[interval["from_state"]:interval["to_state"]]
    target = result["target"]
    first, last = target["periods"]["first"], target["periods"]["last"]

    def values(path: str) -> dict:
        rows = export_rows(folder / path)
        return {(row[0], int(row[1]), name): Fraction(float(value))
                for row in rows[1:] for name, value in zip(rows[0][2:], row[2:])
                if name in target["quantities"] and first <= int(row[1]) <= last}

    exports = {state["state"]: values(state["export"]["path"]) for state in result["states"]}
    for entry in result["contributions"]:
        left, right = exports[entry["from_state"]], exports[entry["to_state"]]
        for contribution in entry["contributions"]:
            name = contribution["quantity"]
            exact = sum((right.get(key, 0) - left.get(key, 0) for key in set(left) | set(right) if key[2] == name),
                        Fraction(0))
            assert contribution["sum"] == float(exact) and "signature" not in contribution
    # Every revision whose walk step changes the target is found: nothing is missed.
    assert result["missed"] == []
    text = (folder / "search.result.json").read_text("utf-8")
    assert "run-record" not in text and "recorded_at" not in text


@pytest.mark.parametrize("edit", ["unknown-member", "walk-without-missed", "missed-without-walk",
                                  "contribution-without-compare", "contribution-that-contributes-nothing",
                                  "empty-target", "walk-finding-code", "negative-saved"])
def test_the_search_result_schema_states_its_assertions(edit):
    result = search_example()
    contribution = result["contributions"][0]
    if edit == "unknown-member":
        result["walked"] = True
    elif edit == "walk-without-missed":
        del result["missed"]
    elif edit == "missed-without-walk":
        del result["walk"]
    elif edit == "contribution-without-compare":
        del contribution["compare"]
    elif edit == "contribution-that-contributes-nothing":
        for entry in contribution["contributions"]:
            entry["contributes"] = False
    elif edit == "empty-target":
        result["target"]["quantities"] = []
    elif edit == "walk-finding-code":
        result["findings"] = [{"code": "something_else", "message": "x"}]
    else:
        result["runs"]["saved"] = -1
    assert list(validator("localise.schema.json").iter_errors(result))
    # A walk result may not carry the finding of a search.
    walk = walk_example()
    walk["findings"] = [{"code": "interval_not_resolved", "message": "x"}]
    assert list(validator("localise.schema.json").iter_errors(walk))


def isolation_example() -> dict:
    return json.loads((EXAMPLES / "isolate" / "isolate.result.json").read_text("utf-8"))


def test_the_isolation_example_names_every_run_and_a_1_minimal_set():
    """The example of an isolation: its walk copy carries the revision in one step that contributes; every run is a
    subset of the elements other than the empty and the full one, each once, enabled by its response from a byte
    copy of the manifest of the elements; a run has a comparison exactly when it succeeded; and the selected set
    without each of its elements is a subset that ran and does not reproduce, as without its one group."""
    folder = EXAMPLES / "isolate"
    result = isolation_example()
    walk = json.loads((folder / result["walk"]["result"]["path"]).read_text("utf-8"))
    assert result["walk"]["walk_id"] == walk["walk_id"] and result["isolation_id"] == f"isolate-{walk['walk_id']}-1"
    [step] = [step for step in walk["steps"] if result["step"]["revision"] in step["revisions"]]
    assert step["revisions"] == [result["step"]["revision"]] and any(c["contributes"] for c in step["contributions"])
    assert result["step"]["compare"]["result"]["path"] == f"walk/{step['compare']['result']['path']}"
    manifest = json.loads((folder / result["manifest"]["path"]).read_text("utf-8"))
    assert "history" not in manifest and manifest["base_release"] == walk["older"]["release_label"]
    assert result["elements"] == [change["id"] for change in manifest["changes"]] and result["held"] == []
    sets = [frozenset(run["elements"]) for run in result["runs"]]
    assert len(set(sets)) == len(sets) and frozenset() not in sets and frozenset(result["elements"]) not in sets
    for number, run in enumerate(result["runs"], start=1):
        assert run["run"] == number and run["run_id"] == f"{result['isolation_id']}-run-{number}"
        response = json.loads((folder / run["response"]["path"]).read_text("utf-8"))
        assert response["outcome"] == run["outcome"] and response["changes"]["enabled"] == run["elements"]
        copy = folder / Path(run["response"]["path"]).parent / response["changes"]["manifest"]["path"]
        assert copy.read_bytes() == (folder / result["manifest"]["path"]).read_bytes()
        assert ("compare" in run) == (run["outcome"] == "succeeded")
    assert [run["outcome"] for run in result["runs"]] == ["failed", "succeeded"]
    assert result["counts"] == {"succeeded": 1, "does_not_apply": 0, "fails_in_core": 1}
    assert result["selected"] == result["elements"]
    # The two elements of one file change one token: one file, one group, then the elements.
    assert result["levels"] == [{"units": [result["elements"]]}] * 2 + [{"units": [[e] for e in result["elements"]]}]
    by_set = {frozenset(run["elements"]): run for run in result["runs"]}
    for entry in result["without"]:
        rest = by_set[frozenset(result["selected"]) - {entry["element"]}]
        assert entry["run"] == rest["run"] and entry["reproduces"] is rest["reproduces"] is False
    # They are one group over all files as well: no level follows, and without it the empty set is left, no run.
    assert result["without_groups"] == [{"elements": result["selected"], "reproduces": False}]
    text = (folder / "isolate.result.json").read_text("utf-8")
    assert "run-record" not in text and "recorded_at" not in text and "seconds" not in text


@pytest.mark.parametrize("edit", ["another-version", "compare-of-a-failed-run", "succeeded-without-compare",
                                  "failed-run-that-reproduces", "empty-selection", "element-twice", "empty-unit",
                                  "no-walk", "walk-and-search", "unknown-member", "groups-under-3.5", "no-group",
                                  "empty-group", "group-without-outcome", "nothing-without"])
def test_the_isolation_result_schema_states_its_assertions(edit):
    result = isolation_example()
    failed, succeeded = result["runs"]
    if edit == "another-version":
        result["contract_version"] = "3.4"
    elif edit == "groups-under-3.5":
        result["contract_version"] = "3.5"
    elif edit == "nothing-without":
        result["without"] = []
    elif edit == "no-group":
        result["without_groups"] = []
    elif edit == "empty-group":
        result["without_groups"][0]["elements"] = []
    elif edit == "group-without-outcome":
        del result["without_groups"][0]["reproduces"]
    elif edit == "compare-of-a-failed-run":
        failed["compare"] = succeeded["compare"]
    elif edit == "succeeded-without-compare":
        del succeeded["compare"]
    elif edit == "failed-run-that-reproduces":
        failed["reproduces"] = True
    elif edit == "empty-selection":
        result["selected"] = []
    elif edit == "element-twice":
        result["elements"].append(result["elements"][0])
    elif edit == "empty-unit":
        result["levels"][0]["units"].append([])
    elif edit == "no-walk":
        del result["walk"]
    elif edit == "walk-and-search":  # a result names the walk or the search it started from, and not both
        result["search"] = {"search_id": "search-run-n-run-n1", "result": result["walk"]["result"]}
    else:
        result["seconds"] = 1.5
    assert list(validator("localise.schema.json").iter_errors(result))


def test_the_groups_are_an_optional_member_of_an_isolation_result_since_3_6():
    """``without_groups`` is an optional member, as a minor version adds them: a document since 3.6 is valid with it,
    as an isolation always writes it, and without it, and one of 3.5 without it, as the tool of 3.5 wrote it."""
    result = isolation_example()
    assert result["contract_version"] == "3.6" and not list(validator("localise.schema.json").iter_errors(result))
    del result["without_groups"]
    for version in ("3.5", "3.6"):
        assert not list(validator("localise.schema.json").iter_errors({**result, "contract_version": version})), version


@pytest.mark.parametrize("member, versions", [("without", ("3.5", "3.6")), ("without_groups", ("3.6",))])
def test_a_reader_refuses_a_set_that_reproduces_without_an_entry_in_a_document_of_3_7_alone(tmp_path, member, versions):
    """An entry of ``without`` or of ``without_groups`` that reproduces gives ``schema_violation`` in a document of 3.7.
    A document of 3.5 or of 3.6 that holds one is read as before, as far as its version has the member."""
    path = tmp_path / "isolate.result.json"

    def written(version: str, reproduces: bool) -> dict:
        result = {**isolation_example(), "contract_version": version}
        if version == "3.5":
            del result["without_groups"]
        result[member][-1]["reproduces"] = reproduces
        path.write_text(json.dumps(result), "utf-8")
        return result

    for version in versions:
        result = written(version, True)
        assert documents.read_document(path, "localise.schema.json", "isolation_result") == result, version
    result = written("3.7", False)
    assert documents.read_document(path, "localise.schema.json", "isolation_result") == result
    result = written("3.7", True)
    with pytest.raises(documents.Rejection) as rejected:
        documents.read_document(path, "localise.schema.json", "isolation_result")
    assert rejected.value.code == "schema_violation"
    (fault,) = validator("localise.schema.json#/$defs/isolation_result").iter_errors(result)
    assert (list(fault.absolute_path), fault.validator) == (
        [member, len(result[member]) - 1, "reproduces"], "const")


def test_the_order_example_names_each_element_of_the_isolation_example_once():
    order = json.loads((EXAMPLES / "isolate" / "order.json").read_text("utf-8"))
    named = [element for group in order["groups"] for element in group]
    assert sorted(named) == sorted(isolation_example()["elements"]) and len(named) == len(set(named))
    assert named == isolation_example()["elements"][::-1]


@pytest.mark.parametrize("edit", ["no-group", "empty-group", "another-version", "unknown-member", "not-a-list"])
def test_the_element_order_schema_states_its_assertions(edit):
    order = json.loads((EXAMPLES / "isolate" / "order.json").read_text("utf-8"))
    assert not list(validator("localise.schema.json").iter_errors(order))
    if edit == "no-group":
        order["groups"] = []
    elif edit == "empty-group":
        order["groups"].append([])
    elif edit == "another-version":
        order["contract_version"] = "3.4"
    elif edit == "unknown-member":
        order["weights"] = [1, 2]
    else:
        order["groups"] = order["groups"][0][0]
    assert list(validator("localise.schema.json").iter_errors(order))
    # An id twice is no fault of the schema: an isolation refuses it with invalid_order.
    for version in ("3.5", "3.6", "3.7"):
        twice = {**order, "groups": [["a", "a"]], "contract_version": version}
        twice.pop("weights", None)
        assert not list(validator("localise.schema.json").iter_errors(twice))


def test_the_contract_states_the_levels_over_the_groups_of_all_files_and_what_they_promise():
    """Contract 3.6: which levels follow those of 3.5 and when, what the selected set then promises and what it does
    not, the member ``without_groups`` and its order, and the same in the overview, the matrix, and the ordering."""
    localise = (PACK / "localise.md").read_text("utf-8")
    levels = " ".join(localise.split("\n### Delta debugging\n")[1].split("\n## ")[0].split())
    for named in ("The second level forms the groups of each file on its own, so none of them joins elements of two "
                  "files.",
                  "Since 3.6 the search goes on from there, with an order file and without one.",
                  "The elements selected so far are therefore grouped once more by the token rule, now over all files",
                  "When they form at least two groups, at least one of which holds two elements or more, two levels "
                  "take turns",
                  "each group a unit with its elements in manifest order, the units ordered by their first element",
                  "The elements this level returns are grouped anew",
                  "The search ends with the first of these levels that leaves nothing out, or when the selected "
                  "elements form one group or each stand alone.",
                  "The selected set reproduces, and without any one of its elements or any one of its groups it no "
                  "longer does.",
                  "Of a selected set of up to three elements the levels have judged every combination, and none but "
                  "the whole set reproduces",
                  "Known limit: of more than three selected elements the isolation promises nothing on any other "
                  "combination."):
        assert named in levels, named
    result = localise.split("\n## Isolation result\n")[1].split("\n## ")[0]
    (member,) = [line for line in result.splitlines() if line.startswith("| `without_groups` |")]
    assert "Optional, since 3.6: per group of the selected elements over all files" in member
    assert "An isolation always writes it; a document of 3.5 does not hold it." in member
    flat = " ".join(result.split())
    assert ("`without_groups` by the first element of each group, and the `elements` of a group, in manifest order"
            ) in flat
    assert "`without_groups`, which a document of 3.6 or 3.7 may hold and one of 3.5 does not" in flat
    assert "`without` and `without_groups` at least one entry" in flat
    assert ("In a document of 3.7 `reproduces` is `false` in every entry of `without` and in every entry of "
            "`without_groups`, since the selected set no longer reproduces without any one of its elements or any one "
            "of its groups; in a document of 3.5 or of 3.6 the schema admits `true` there.") in flat
    order = " ".join(localise.split("\n## Element order\n")[1].split("\n## ")[0].split())
    assert "since 3.6 the levels over the groups of the selected elements" in order
    assert "`contract_version` is `3.5`, `3.6`, or `3.7`, and no other version" in order

    readme = (PACK / "README.md").read_text("utf-8")
    section = " ".join(readme.split("### Changes from 3.5")[1].split("### Changes from 3.4")[0].split())
    for named in ("The levels of an isolation, see [localise.md](localise.md#delta-debugging).",
                  "The selected set of 3.6 no longer reproduces without any one of these groups either. Where the "
                  "further levels leave nothing out, the selected elements are those of 3.5.",
                  "Known limit: of more than three the isolation promises nothing on any other combination.",
                  "The optional member `without_groups` of an [isolation result](localise.md#isolation-result), which "
                  "a document of 3.5 does not hold",
                  "An isolation reads an order file of 3.5 as before", "The example [isolate/](examples/isolate/)",
                  "an `isolation_result` admits the optional member `without_groups` in a document of `3.6` alone"):
        assert named in section, named
    row = readme.split("| `isolate` |")[1].split("\n")[0]
    for named in ("over the groups of the selected elements over all files and over the elements in turn",
                  "does not without any one of its elements or any one of its groups over all files",
                  "Of up to three selected elements every combination has been judged; of more, nothing is promised "
                  "on any other combination."):
        assert named in row, named
    ordering = " ".join(readme.split("## Deterministic ordering")[1].split("Order carries meaning")[0].split())
    assert ("`without_groups` by the first element of each group, and the elements of a group, in manifest order"
            ) in ordering
    definition = load_schemas()["localise.schema.json"]["$defs"]["isolation_result"]
    assert "without_groups" in definition["properties"] and "without_groups" not in definition["required"]


def test_the_contract_states_the_isolation_and_its_codes():
    text = " ".join((PACK / "localise.md").read_text("utf-8").split())
    for named in ("## Isolation", "## Isolation result", "## Run record of an isolation", "### Delta debugging",
                  "`revision_not_carried`", "`several_revisions`", "`no_deviation`", "**does not apply**",
                  "**fails in the core**", "1-minimal", "names nothing in `changes.hold`", "`run_id,seconds`"):
        assert named in text, named
    readme = (PACK / "README.md").read_text("utf-8")
    section = " ".join(readme.split("### Changes from 3.4")[1].split("### Changes from 3.3")[0].split())
    for code in ("revision_not_carried", "several_revisions", "no_deviation"):
        assert f"| `{code}` |" in readme and f"`{code}`" in section, code
    for named in ("The [isolation](localise.md#isolation)", "The document type `isolation_result`",
                  "The procedure type `isolate`", "`wall_times`", "The example [isolate/](examples/isolate/)"):
        assert named in section, named
    for named in ("### Reader rules of a search folder", "`search_mismatch`", "`run-<n>.target/`", "## Element order",
                  "`invalid_order`", "With an order file the search starts with two levels instead",
                  "names the target of the search as `target`, and no other request names a target"):
        assert " ".join(named.split()) in text, named
    assert "| `search_mismatch` |" in readme and "`search_mismatch`" in section
    assert "| `invalid_order` |" in readme and "The document type `element_order`" in section
    run_text = (PACK / "run.md").read_text("utf-8")
    assert ("| `isolate` | `walk_result`, the copied walk result, or `search_result`, the copied search result, and "
            "`element_order`, the copied order file, when one is given |") in run_text
    assert "since 3.5 `isolate`, see [localise.md](localise.md#run-record-of-an-isolation)" in run_text
    # What the result references, the files that hold a time, and the faults of the call when the revision is split.
    for named in ("The isolation result references the copied walk or search result, the manifest of the elements, "
                  "with an order file its copy `order.json`, the comparison of the step or the contribution in the "
                  "copy, the response of every subset run, and the comparison of every subset run that succeeded.",
                  "It is the only file of the isolation that holds a time, apart from the run records of the folder "
                  "with their `recorded_at`; the isolation result holds none.",
                  "An engine that does not split a revision is a fault of the call, and so are a revision that "
                  "yields no element under the profile and an isolation in which every element of the revision is "
                  "of the classes of held kinds",
                  "Known limit: a state before or after that is an inner state the search ran itself under the "
                  "switch `target_only` is a target-only run."):
        assert named in text, named
    # The overview: the folders of earlier versions, the diagnostics of earlier versions, and the known limit.
    flat_readme = " ".join(readme.split())
    for named in ("A walk folder written under 1.0, 2.0, 3.0, 3.1, 3.2, 3.3, 3.4, 3.5, or 3.6 is a reference for a "
                  "search, and is read by an isolation, when it passes the reader rules of a walk folder",
                  "A search folder written under 1.0, 2.0, 3.0, 3.1, 3.2, 3.3, 3.4, 3.5, or 3.6 is read by an "
                  "isolation in the same way when it passes the reader rules of a search folder",
                  "a comparison, a replay, a walk, a search, a regression, and an isolation refuse it with "
                  "`unsupported_stage`, before a state runs"):
        assert named in flat_readme.split("### Changes from 3.4")[0], named
    for named in ("The diagnostics of earlier versions that an isolation gives as well: it applies the checks "
                  "[before the first run](localise.md#before-the-first-run) to the copies of the two recorded runs "
                  "in the folder, with their diagnostics, see rule 1 of "
                  "[localise.md](localise.md#before-the-first-subset-run).",
                  "The rows of `target_only_record` and `domain_reference_mismatch` under "
                  "[Diagnostics](#diagnostics) name the isolation, and so does the [reader rule for documents of "
                  "earlier versions](#version-compatibility) for `unsupported_stage`.",
                  "An isolation is so refused with `target_only_record` when a copy is the record of a target-only "
                  "run, with `domain_reference_mismatch` when a copy names another domain reference than the engine "
                  "declares for its stage, with `unsupported_stage` when the response of a copy names no domain "
                  "reference, and with the diagnostics of the walk for selections, references, and the derivation.",
                  "An isolation reads a walk folder and a search folder written under 1.0, 2.0, 3.0, 3.1, 3.2, 3.3, "
                  "or 3.4", "The order of an isolation result: the searched elements in the order of the units of "
                  "the first level, then those left out in manifest order; the levels in the order of the search; "
                  "the held kinds by name; the runs in the order they ran; the elements of a run, the selected "
                  "set, and `without` in manifest order, see [Deterministic ordering](#deterministic-ordering).",
                  "Known limit, see [localise.md](localise.md#judgement-of-a-subset)",
                  "with the two values of `document` that name them and the definitions `element_ids` and "
                  "`isolation_run`, which an `isolation_result` uses"):
        assert named in section, named
    limit = ("Where the state before or after the revision is a target-only run of the search, a subset may fail "
             "where that state computed nothing; such a failure of the full subset, which does not run, is not "
             "seen, and the isolation may then select every element.")
    assert limit in readme.split("| `isolate` |")[1].split("\n")[0] and limit[0].lower() + limit[1:] in section
    for code in ("target_only_record", "domain_reference_mismatch"):
        assert "an isolation reads a folder whose copy of a record is such a record" in readme.split(
            f"| `{code}` |")[1].split("\n")[0], code
    schema = load_schemas()["localise.schema.json"]
    assert schema["properties"]["document"]["enum"][2:] == ["isolation_result", "element_order"]
    assert {"element_ids", "isolation_run"} <= set(schema["$defs"])
    assert "#/$defs/element_ids" not in json.dumps(schema["$defs"]["element_order"])


def test_localise_contract_is_no_stage_contract_and_names_its_findings():
    text = (PACK / "localise.md").read_text("utf-8")
    assert "It is no stage contract. No engine implements it" in text
    for code in ("state_zero_not_reproduced", "state_n_not_reproduced", "state_did_not_run", "step_not_compared",
                 "non_finite_difference", "selection_mismatch", "reference_mismatch", "interval_not_resolved",
                 "walk_not_attributed", "walk_mismatch", "target_only_record", "domain_reference_mismatch"):
        assert f"`{code}`" in text, code
    assert "does not see contributions that cancel within one\ninterval" in text  # known limit 6
    readme = (PACK / "README.md").read_text("utf-8")
    for code in ("invalid_hold", "selection_mismatch", "reference_mismatch", "walk_not_attributed", "walk_mismatch",
                 "target_only_record", "domain_reference_mismatch"):
        assert f"| `{code}` |" in readme, code
    assert "sums of\ndifferences" not in (PACK / "compare.md").read_text("utf-8")
    assert "localise.md#contribution" in (PACK / "compare.md").read_text("utf-8")


def test_readme_states_the_changes_from_3_1():
    """Contract 3.2: the member, the absent-member rule, the code, rule 4, and rule 7."""
    readme = (PACK / "README.md").read_text("utf-8")
    section = readme.split("### Changes from 3.1")[1].split("### Changes from 3.0")[0]
    for named in ("`domain_reference`", "`{ \"id\": \"liability_cashflow\", \"version\": \"3\" }`",
                  "A response without the member", "`unsupported_stage`", "`domain_reference_mismatch`",
                  "Rule 4 of [compare.md]", "same quantity names in the same order", "Rule 7 of [run.md]",
                  "is no longer rejected by a comparison", "carry no domain reference"):
        assert named in section, named
    # The stage table is open, the pair is reserved, and the domain text states its pair.
    assert "| any other identifier an engine declares | the domain reference the engine names for it |" in readme
    assert "The pair `liability_cashflow`, `3` is reserved" in readme
    assert '`{ "id": "liability_cashflow", "version": "3" }`' in (PACK / "domain" / "liability_cashflow.md").read_text(
        "utf-8")
    compare_text = (PACK / "compare.md").read_text("utf-8")
    assert "4. Both responses declare the same quantity names in the same order." in compare_text
    assert "`incompatible` with\n   `domain_reference_mismatch`." in compare_text


def test_readme_states_the_changes_from_3_2():
    """Contract 3.3: the source rule, git and its main line, the engine's main line, nothing else."""
    readme = (PACK / "README.md").read_text("utf-8")
    assert readme.index("### Changes from 3.2") < readme.index("### Changes from 3.1")
    section = readme.split("### Changes from 3.2")[1].split("### Changes from 3.1")[0]
    for named in ("is a lower-case identifier", "The pack defines `git`", "the chain of first parents",
                  "An engine that names another source defines that\n  source and the main line of its history",
                  "descriptive statement", "`unsupported_realisation`", "No diagnostic\n  code is added",
                  "Nothing else changes", "`contract_version` only"):
        assert named in section, named
    assert "an enabled revision whose source is not the engine's" in readme  # the matrix row change-combination
    changes_text = (PACK / "changes.md").read_text("utf-8")
    assert "The pack defines\n  `git`, whose main line is the chain of first parents" in changes_text
    assert "A writer of 3.0, 3.1,\n  or 3.2 writes only `git`." in changes_text


def test_readme_states_the_changes_from_3_3():
    """Contract 3.4: the two document types, the realisation type revision_element, its closed shape in 3.4
    documents only, the diagnostic, the CSV exception, and nothing else."""
    readme = (PACK / "README.md").read_text("utf-8")
    assert readme.index("### Changes from 3.3") < readme.index("### Changes from 3.2")
    section = readme.split("### Changes from 3.3")[1].split("### Changes from 3.2")[0]
    for named in ("`model_point_tables`", "`breakdown_result`", "`revision_element`", "carry `3.4` only",
                  "names no cause", "a minor version narrows nothing", "`invalid_model_point_table`",
                  "an empty field", "Nothing else changes", "`contract_version` only"):
        assert named in section, named
    assert "| `invalid_model_point_table` |" in readme
    for row in ("model-point-tables", "breakdown"):
        assert f"| `{row}` |" in readme
    assert "{ \"type\": \"revision_element\"" in (PACK / "changes.md").read_text("utf-8")
    assert "\n## Model point tables\n" in (PACK / "run.md").read_text("utf-8")
    assert "\n## Breakdown result\n" in (PACK / "compare.md").read_text("utf-8")


def test_the_pack_states_the_outcome_of_a_state_that_cannot_be_calculated():
    """REQ-27 to 29 of entry 1 of the initiative contract-3-7: the outcome ``error`` also covers an error raised
    while a state is calculated; the new code stands in both tables and its message follows the rule of
    ``state_not_readable``, whose definition stays as 3.6 published it."""
    run_text, readme = (PACK / "run.md").read_text("utf-8"), (PACK / "README.md").read_text("utf-8")
    assert ("| `error` | The engine accepted the request, but it could not restore, read, or calculate the state the "
            "request names. | Diagnostics. No export. |") in run_text
    section = " ".join(run_text.split("\n## Error outcome\n")[1].split("\n## ")[0].split())
    for named in ("If the engine has accepted the request but cannot restore, read, or calculate the state the request "
                  "names, the run ends with the outcome `error`",
                  "`diagnostics` holds one entry with one of four codes",
                  "| `state_not_readable` | Anything else goes wrong while the engine restores the state, applies the "
                  "enabled changes, or reads the model points, the parameters, the quantities, or the time basis. |",
                  "| `state_not_calculated` | Since 3.7: the engine has read the state, and an error ends the "
                  "calculation of the selected model points, other than the engine's report that it cannot calculate "
                  "one of them",
                  "An error while the engine closes the state after the calculation gives `state_not_readable`, as "
                  "before 3.7: for example, the folder the state was restored to cannot be removed. Such an error decides "
                  "the outcome also when a model point has failed. When an error or a rejection has ended the run "
                  "already, that one decides, and an error while the state is closed changes nothing.",
                  "The message of `state_not_readable` and of `state_not_calculated` is the kind of error and the last "
                  "line of its own message",
                  "Where this message names one of two folders by its absolute path, as given or with every link in it "
                  "resolved, the folder the state was restored to is written as `<scratch>`, and the folder that holds "
                  "what the engine restores a release from as `<repositories>`, also where a file error on Windows "
                  "doubles every backslash of the path. So a repeated run that ends with the same error writes the same "
                  "message, also with other folders, as long as such a path names them. Any other path, a relative one "
                  "included, may stand in it as the error words it; so may one of the two folders when the error writes "
                  "its name with escapes of its own, such as `\\xa0` for a no-break space.",
                  "A character that UTF-8 cannot encode is written in this message as the six characters of its escape, "
                  "such as `\\udce9`: the backslash belongs to the message, so JSON writes it as `\\\\udce9`.",
                  "A model point the engine reports as one it cannot calculate still gives `failed`, and a request the "
                  "engine does not accept still gives `rejected`.",
                  "or whose calculation breaks off with any other error, also one that arises at a single model point",
                  "That error decides the outcome also when a model point has failed before it",
                  "An error can pass", "A walk, a search, and an isolation repeat no run."):
        assert named in section, named
    failed = " ".join(run_text.split("\n## Failure outcome\n")[1].split("\n## ")[0].split())
    assert "When it goes on and an error ends the calculation, the outcome is `error`" in failed
    # An error can pass, and an engine may not repeat its results exactly, so equal inputs give an equal result only
    # when the runs give the same responses. Each sentence names every input on which its result depends.
    localise = " ".join((PACK / "localise.md").read_text("utf-8").split())
    for named in ("so the same two records, the same tolerance profile or none, and the same history give the same walk "
                  "result, byte for byte, for a writer that writes the same value in the same way and when every run "
                  "gives the same response again: an error can pass, see [run.md](run.md#error-outcome), and an engine "
                  "may not repeat its results exactly, see [compare.md](compare.md#replay-criterion).",
                  "so the same two records, the same target, the same tolerance profile or none, the same walk folder or "
                  "none, the same switches, and the same history give the same search result, byte for byte, when every "
                  "run gives the same response again.",
                  "so the same folder, the same order file or none, the same revision, and the same history give the same "
                  "isolation result, byte for byte, when every run gives the same response again.",
                  "Without `target_only` the switch changes no value when every run of the walk would give the same "
                  "response again."):
        assert named in localise, named
    assert ("An error can pass, see [run.md](run.md#error-outcome): a state that ended with `error` in the walk is taken "
            "as it ended, also when a run of the search would succeed. With [`target_only`](#target-only-inner-states) the "
            "search would run an inner state on the target alone: one that did not succeed in the walk for a reason outside "
            "the target, such as a model check that is false, is still taken as it ended, although a run on the target "
            "would succeed.") in localise
    assert set(re.findall(r"^\| `(\w+)` \|", run_text.split("\n## Error outcome\n")[1].split("\n## ")[0], re.MULTILINE)
               ) == {"no_model_point", "invalid_model_point_id", "state_not_readable", "state_not_calculated"}
    for row in ("| `state_not_readable` | The engine has accepted the request and cannot restore or read the state. "
                "Outcome `error`. |",
                "| `state_not_calculated` | The engine has accepted the request and read the state, and an error ends "
                "the calculation of the selected model points, other than the engine's report that it cannot calculate "
                "one of them. Outcome `error`. |",
                "| `engine-error` | The engine has accepted the request and cannot restore, read, or calculate the "
                "state, or the state holds no model point or a forbidden id |"):
        assert row in readme, row


def test_the_pack_and_the_readme_say_of_a_rejected_run_that_it_returns_no_result():
    """Not that it has calculated nothing: an engine may reject the request while it calculates
    (``tests/test_run_contract.py``)."""
    run_text = (PACK / "run.md").read_text("utf-8")
    assert ("| `rejected` | The engine did not accept the request. It returns no result. | Diagnostics. No export. |"
            ) in run_text
    section = " ".join(run_text.split("\n## Rejection\n")[1].split("\n## ")[0].split())
    for named in ("A rejected run returns no result and exports nothing. The engine checks a request by the reader rules "
                  "above before it calculates anything.",
                  "When it finds only later, for example while it calculates the selected model points, that it does not "
                  "accept the request, it still answers with a rejection, and what it has calculated by then is not "
                  "returned."):
        assert named in section, named
    assert ("or `rejected` (the request broke a rule, the release identity names no commit of the local clone, or a "
            "parameter of the release state is not a finite number; there is no export)."
            ) in (ROOT / "README.md").read_text("utf-8")


def test_the_pack_states_what_an_engine_and_a_writer_give_in_a_model_point_table():
    """The numbers that an engine may give otherwise than its source since 3.7, the model point id that it may build in
    every version since 3.4, the second column with the values of a key and its place, which no command checks, the
    calendar and the years of a date, the entries of ``left_out`` in a document of 3.7, a carriage return in a value; and
    beside them what they leave as it was: the reader grammar, every other value, and a key column."""
    run_text, readme = (PACK / "run.md").read_text("utf-8"), (PACK / "README.md").read_text("utf-8")
    section = " ".join(run_text.split("\n## Model point tables\n")[1].split("\n## ")[0].split())
    for named in ("| `number` | A decimal number under the reader grammar of the [number "
                  "format](README.md#number-format). Two values are compared by their decimal values, so `30` and "
                  "`30.0` are the same value; the text stands as the engine gives it. |",
                  "| `date` | A date of the Gregorian calendar, which holds here for all years from 0001 to 9999, "
                  "written `YYYY-MM-DD`. |",
                  "| `key` | Text that names a row or links rows. A key column is never an attribute. |",
                  "Since a key column is no attribute, a comparison is not broken down by it. The way to break one "
                  "down by the values of a key is a second column that the engine gives: a `category` that holds these "
                  "values once more. It has a name of its own, and every row holds the same text in both columns. "
                  "Since 3.7 it stands directly behind its key column. A document does not mark such a column, so no "
                  "command of the tool checks its place or its texts.",
                  "The header is the column names, in the order of `columns`; each further row has one field per "
                  "column.",
                  "Every value is text as it stands in the source the engine reads, with three exceptions. Where the "
                  "source holds a placeholder of an absent value, the engine gives the missing value. Since 3.7 an "
                  "engine may give a number of a `number` column in the reader grammar of the [number "
                  "format](README.md#number-format) instead of its text in the source, when the decimal value stays the "
                  "same: `0.50` for `.50`, or `0` for a zero with a space behind it. The reader grammar is unchanged, so "
                  "reader rule 22 does not admit `.50` itself. The model point id is the one under which the run names "
                  "the model point. An engine may build it from several values of its source, such as a folder, a "
                  "location, and a factor. This holds for every version since 3.4. Every other value stays the text of "
                  "its source. No command of the tool reads the source itself, so none compares with it a value, the "
                  "order of the columns, or the order of the rows that an engine gives.",
                  "The columns stand in the order of the source, but in the first table the model point id column "
                  "stands first, and a second column with the values of a key stands directly behind its key column. "
                  "The rows stand in the order of the source, without those the writer leaves out.",
                  "whose `rules` are one of the three lists above, and which has no further member; two equal entries "
                  "of `left_out` are refused in a document of 3.7 and admitted in one of 3.5 or of 3.6. Where an "
                  "implementation of JSON Schema compares the entries in pairs, its time grows with the square of their "
                  "number; a reader may compare them by a key instead, under the equality of JSON Schema.",
                  "every value of a `date` column is the missing value or a calendar date `YYYY-MM-DD` of the years "
                  "0001 to 9999."):
        assert named in section, named
    assert ("The model point id is the one under which the run names the model point; an engine may build it from several "
            "values of its source, under every contract version since 3.4.") in (ROOT / "README.md").read_text("utf-8")
    left_out = strict_json(SCHEMAS / "run.schema.json")["$defs"]["model_point_tables"]["properties"]["left_out"]
    assert left_out["description"].endswith(" Since 3.7 the schema refuses two equal entries; in a document of 3.5 or "
                                            "of 3.6 it admits them. A document of 3.4 does not hold the member.")
    profile = " ".join(readme.split("\n### CSV profile\n")[1].split("\n### ")[0].split())
    for named in ("A field is quoted only when it contains a comma, a double quote, or a line break, which is a line "
                  "feed or a carriage return. A double quote inside a quoted field is doubled.",
                  "A quoted field of a model point table may hold a carriage return, which belongs to the value. An "
                  "export and a deviation file hold none: a reader rejects one that does with `export_format`."):
        assert named in profile, named
    ordering = " ".join(readme.split("\n## Deterministic ordering\n")[1].split("\n## ")[0].split())
    assert ("the columns of a further table, and the rows of every table, in the order of its source; in every table, "
            "since 3.7, a second column with the values of a key directly behind its key column; the entries of "
            "`left_out` in the order of the tables, then by `row`") in ordering


def test_the_pack_states_which_rows_a_breakdown_takes_its_values_from():
    """Also a row that a further model point shares with one of the response, whose values are read for the latter."""
    compare_text = (PACK / "compare.md").read_text("utf-8")
    section = " ".join(compare_text.split("\n## Breakdown result\n")[1].split("\n## ")[0].split())
    assert ("- A breakdown takes values only from rows that belong to a model point of the response of their side. A "
            "table may hold further model points, such as those a subset run left out: a row that belongs to such "
            "points alone gives no value. A row of a further table that one of them shares with a model point of the "
            "response gives its values to the latter alone. - ") in section
    assert "their rows are not read" not in section


def test_readme_states_the_changes_from_3_6():
    """Contract 3.7: the elements of several revisions with their member, their code, and what stays as it was; the
    wider outcome ``error`` with its code and what it leaves as it was; the rules of the model point tables and of the
    breakdown, each with what the contract said or the tool did before; the version, the document types, the closed
    element shape, and the members of 3.4 to 3.6 under 3.7, the replay of a 3.6 record, and the examples, which keep
    their version."""
    readme = (PACK / "README.md").read_text("utf-8")
    assert "The contract version is the string `3.7`" in readme
    assert readme.index("### Changes from 3.6") < readme.index("### Changes from 3.5")
    section = " ".join(readme.split("### Changes from 3.6")[1].split("### Changes from 3.5")[0].split())
    for named in ("Version 3.7 is a minor version", "`model_point_tables` and `breakdown_result` accept `3.4`, `3.5`, "
                  "`3.6`, and `3.7`", "`revision_element` applies to a change manifest of 3.4, of 3.5, of 3.6, and of "
                  "3.7", "`isolation_result` and `element_order` accept `3.5`, `3.6`, and `3.7`",
                  "the optional member `without_groups` in a document of `3.6` and of `3.7`",
                  "the member `not_shown_for_stage` of a held kind in a document of `3.5`, of `3.6`, and of `3.7`",
                  "A 3.7 reader reads every document written under 3.6 as before, except one with a path that its "
                  "operating system takes for one with a drive. It also reads a walk folder and a search folder that a "
                  "3.6 reader refuses only because of the manifest of a change set that enables no change, of a file "
                  "that this manifest references, or of the artifact of a release reference in a release identity or "
                  "in `remainder`.",
                  "`contract_version` only",
                  "A reader of 3.6 rejects a 3.7 document with `unsupported_version`",
                  "The outcome `error`, see [run.md](run.md#error-outcome), also covers an error the engine raises "
                  "while it calculates the selected model points, other than its report that it cannot calculate one "
                  "of them, which gives `failed` as before.",
                  "Such an error decides the outcome also when a model point has failed before it",
                  "The diagnostic `state_not_calculated` of such a run",
                  "Its message follows the rule of the message of `state_not_readable`, whose definition is unchanged; "
                  "an error while the engine closes the state after the calculation gives `state_not_readable`, as "
                  "before, unless an error or a rejection has ended the run already.",
                  "The rule of that message says what it promises, see [run.md](run.md#error-outcome): the two folders are "
                  "written as `<scratch>` and `<repositories>` where their absolute path names them, as given or with "
                  "every link resolved, any other path may stand in it as the error words it, and a character that UTF-8 "
                  "cannot encode is written as the six characters of its escape. Up to 3.6 it promised a message without "
                  "a path of one machine.",
                  "A folder whose name begins with that of the repositories and goes on with a letter, a digit, or an "
                  "underscore, also after hyphens or a full stop, keeps its name in such a message: `repos-old` or "
                  "`repos.bak` beside `repos`. On Windows the two folders are also found where a file error doubles every "
                  "backslash. Up to 3.6 neither held, so a run recorded under 3.6 with the outcome `error` and such a "
                  "message is not reproduced.",
                  "A rejected run returns no result, see [run.md](run.md#rejection). An engine may find only while it "
                  "calculates the selected model points that it does not accept the request; what it has calculated by "
                  "then is not returned. Up to 3.6 `run.md` said that a rejected run has calculated nothing.",
                  "The rules of the walk, the search, and the isolation are unchanged",
                  "An error can pass, and an engine may not repeat its results exactly. So the same inputs give the same "
                  "walk, search, or isolation result, byte for byte, when every run gives the same response again, and "
                  "the switch `reuse_walk`, without `target_only`, changes no value when every run of the walk would give "
                  "the same response again. Up to 3.6 `localise.md` named no such condition, and among the inputs it left "
                  "out the tolerance profile of a walk and of a search and the target of a search. It now also names "
                  "what the two switches do together, which is unchanged: a state that did not succeed in the walk for "
                  "a reason outside the target is taken as it ended, although a run on the target would succeed.",
                  "a succeeded run whose repetition ends so is not reproduced",
                  "[negative/state-not-calculated/](examples/negative/state-not-calculated/)",
                  "The row `engine-error` of the [behaviour matrix](#behaviour-matrix) names the calculation",
                  "The replay of a run recorded under 3.6 with the outcome `error` writes its repeated response under "
                  "3.7; for the run to be reproduced the two responses may differ in `contract_version` only.",
                  "The examples of this pack keep the version they carry, `3.0`, `3.5`, or `3.6`, and stay valid; the "
                  "new ones carry `3.7`.",
                  "It lets a run apply any selection of the elements of several revisions, as long as each element of the "
                  "selection fits, and it gives a run whose calculation breaks off with an error the outcome `error`.",
                  "A run can enable any selection of them. The new section of `changes.md` states what such a manifest "
                  "holds, how the place of a hunk follows from the history of its file when earlier changes are left "
                  "out, when an element fits, the order of the checks, and what a selection says.",
                  "Up to 3.6 a run applied elements of one revision alone.",
                  "The member `span` of a `revision_element`: the source of the history and its older and newer "
                  "revision, in every element of such a manifest. An element without it belongs to a manifest of one "
                  "revision, to which rule 13 applies unchanged; elements of two revisions without `span` are refused "
                  "as before. The rule now also says when it applies, namely when an element is enabled, that a run "
                  "that enables no change is the run of the release itself, and that two enabled elements of a file "
                  "that is one element are refused; all this held before.",
                  "The diagnostic `elements_not_applicable`, see [Diagnostics](#diagnostics)",
                  "admits the optional member `span` in a document of `3.7` alone",
                  "An isolation still searches the elements of one revision.",
                  "[reference/changes.elements.span.json](examples/reference/changes.elements.span.json). The "
                  "capability \"Elements of a revision\" of the [capability map](#capability-map) names the new "
                  "section and this example.",
                  "It also settles open rules of the model point tables and of the breakdown.",
                  "The [model point tables](run.md#model-point-tables) and the "
                  "[breakdown](compare.md#breakdown-result):",
                  "An engine may give a number of a `number` column in the reader grammar of the [number "
                  "format](#number-format) instead of its text in the source, when the decimal value stays the same: "
                  "`0.50` for `.50`. Up to 3.6 it gave the text of the source, which reader rule 22 does not admit "
                  "when the source writes a number in another form. That grammar and the rule for every other value "
                  "are unchanged. - The model point id is the one under which the run names the model point, and an "
                  "engine may build it from several values of its source. This is no new rule: `run.md` now says what "
                  "holds for every version since 3.4, because reader rule 21 asks the first table for every model point "
                  "id of the response. Up to 3.6 it called every value the text of its source and did not name the id "
                  "as an exception.",
                  "`run.md` names the way to break a comparison down by the values of a key: a second column, a "
                  "`category` that holds these values once more, directly behind its key column, see also "
                  "[Deterministic ordering](#deterministic-ordering). A key column is no attribute, as before. Up to "
                  "3.6 the contract named neither the way nor the place of such a column.",
                  "The schema refuses two equal entries of `left_out` in a document of 3.7. In a document of 3.5 or of "
                  "3.6 it admits them, as before, although `run.md` has asked for one entry per row since 3.5. A reader "
                  "may compare the entries by a key instead of in pairs, as `run.md` now says.",
                  "A quoted field of a model point table may hold a carriage return, which belongs to the value, see "
                  "[CSV profile](#csv-profile). Up to 3.6 the profile did not say so; the tool has written such a "
                  "field in this way since 3.4. Since a value may hold a line break, `run.md` now says that each further "
                  "row of such a table, and not each further line, has one field per column.",
                  "An export and a deviation file hold no carriage return, and a reader rejects one that does with "
                  "`export_format`. Up to 3.6 the profile did not say so either; the tool has rejected such a file since "
                  "1.0.",
                  "A date of a model point table lies in the years 0001 to 9999, and the Gregorian calendar holds for "
                  "all of them. Up to 3.6 `run.md` named neither; the tool has read dates in this way since 3.4.",
                  "A breakdown takes values only from rows that belong to a model point of the response of their side. "
                  "Up to 3.6 `compare.md` said that the rows of further model points are not read, which does not hold "
                  "for a row of a further table that one of them shares with a model point of the response. The "
                  "breakdown is unchanged.",
                  "A breakdown takes every number that the reader grammar admits by its decimal value. The tool of "
                  "3.4, 3.5, and 3.6 ended the breakdown of a table with a number such as `1e-99999999999999999999` "
                  "with an error that is no diagnostic.",
                  "`run.schema.json` refuses two equal entries of `left_out` in a document of `3.7` alone.",
                  "Further changes concern the manifest beside a target view, the manifest of a change set that "
                  "enables no change, the artifact of a release reference, the entries of an isolation result, and an "
                  "artifact path that names a drive.",
                  "The manifest beside a [target view](localise.md#target-only-inner-states) is a copy of the one "
                  "beside the response of the state, so it has the hash that the view names. Up to 3.6 `localise.md` "
                  "spoke of a copy of `changes.json`, and the tool wrote the manifest that the search derives. Beside "
                  "the view of a state taken from a walk folder of an earlier version it had another hash than the "
                  "view names, since the two manifests differ in `contract_version`. No other file of a search folder "
                  "changes. An isolation copied the right manifest before.",
                  "A reader of a [walk folder](localise.md#reader-rules-of-a-walk-folder) or of a [search "
                  "folder](localise.md#reader-rules-of-a-search-folder) does not ask for the manifest of a change set "
                  "that enables no change, nor for a file because this manifest references it, also in a folder of an "
                  "earlier version. Such a set needs no manifest, but a recorded run may name one, and a walk and a "
                  "search copy the run without it. Up to 3.6 the rules named no exception, and the tool refused a "
                  "folder without one of these files with `walk_mismatch` or `search_mismatch`, also one that it had "
                  "written itself. The manifest of a change set that enables a change is asked for as before. A copy "
                  "of a folder holds a manifest that is not asked for, as up to 3.6, where "
                  "the folder holds it with every file it references in turn, each with its hash, and a target view "
                  "holds it only where it stands beside the response of the state with its hash. Otherwise both leave "
                  "it out. - A reader of a walk folder or of a search folder passes over every [release reference]"
                  "(#release-identity) in a release identity or in `remainder` as well and does not ask for its "
                  "artifact, also in a folder of an earlier version. A walk and a search copy a recorded run without "
                  "this file. Up to 3.6 the rules named no exception. The tool passed over the references of a release "
                  "identity, but asked for the artifacts of those that a `remainder` repeats, and refused such a "
                  "folder with `walk_mismatch` or `search_mismatch`, although it had written the folder itself. A copy "
                  "of a folder holds such a file only where something other than such a reference names it as well, "
                  "and a manifest that is not asked for is copied without it; up to 3.6 a copy also held a file that a "
                  "`remainder` names. [Artifact references and byte hashes](#artifact-references-and-byte-hashes) now "
                  "names this exception and that of the manifest, and tells which members hold such references, also "
                  "in a realisation of a type that an engine declares. There the tool of 3.6 passed over `release` and "
                  "`releases` as well, and it asked for every file that a `remainder` names. - The rule on the "
                  "artifacts of a [walk folder](localise.md#reader-rules-of-a-walk-folder) now also covers those that "
                  "the run record of the walk and the request and the run record of every state list, directly or "
                  "through a referenced document, as the rule of a search folder does. Up to 3.6 it covered only those "
                  "of the walk result and of the documents it references, so no rule of the list asked for the "
                  "request, the response, or the export of the two recorded runs, for the hash of a state's request, "
                  "or for the manifest of a rejected state. The tool has asked for all of this since 1.0, so nothing "
                  "that it reads or refuses changes. - ",
                  "The schema refuses an [isolation result](localise.md#isolation-result) of 3.7 with an entry of "
                  "`without` or of `without_groups` whose `reproduces` is `true`: the selected set would still "
                  "reproduce without that element or without that group. An isolation writes no such entry, so its "
                  "result is unchanged. In a document of 3.5 or of 3.6 the schema admits one, as before.",
                  "The [artifact references](#artifact-references-and-byte-hashes): - A path that the operating system "
                  "of the reader takes for one with a drive, as Windows takes `D:x.json`, counts as the path of a "
                  "missing file and is rejected with `artifact_missing`, in a document of every version. A path has "
                  "been relative to the directory of its document since 1.0. Up to 3.6 the contract did not name this "
                  "case, and the tool looked for the file on that drive. On a system that takes `D:x.json` for the "
                  "name of a file the file is read as before.",
                  "The [stage identifier](#stage-identifier), the [JSON profile](#json-profile), and the "
                  "[deterministic ordering](#deterministic-ordering): - These sections now name the following facts, "
                  "which they left out up to 3.6: an element order has no member `stage`; no string holds a surrogate "
                  "code point without its pair; order carries meaning also in the `diagnostics` of a run response, in "
                  "`key`, `old`, and `new` of a row entry of a parameter diff, in the `releases` of the run record of "
                  "a walk, a search, and an isolation, in the `groups` of an element order and the ids of a group, and "
                  "in the `levels` of an isolation result; and a reader rule may ask for the order in which the tool "
                  "writes a list. All this held before, so neither a document nor the tool changes.",
                  "and refuses an entry of `without` and one of `without_groups` whose `reproduces` is `true` in a "
                  "document of `3.7` alone"):
        assert named in section, named


def test_readme_states_the_changes_from_3_5():
    """Contract 3.6: the version, the document types and the closed element shape of 3.4 and 3.5 under 3.6, the
    replay of a 3.5 record, and the examples, which keep their version."""
    readme = (PACK / "README.md").read_text("utf-8")
    assert readme.index("### Changes from 3.5") < readme.index("### Changes from 3.4")
    section = " ".join(readme.split("### Changes from 3.5")[1].split("### Changes from 3.4")[0].split())
    for named in ("Version 3.6 is a minor version", "`model_point_tables` and `breakdown_result` accept `3.4`, `3.5`, "
                  "and `3.6`", "`revision_element` applies to a change manifest of 3.4, of 3.5, and of 3.6",
                  "`isolation_result` and `element_order` accept `3.5` and `3.6`",
                  "keep the version they carry, `3.0` or `3.5`, and stay valid, apart from the example of an isolation "
                  "with its order file, which carries `3.6`",
                  "A 3.6 reader reads every document written under 3.5 as before.", "`contract_version` only",
                  "A reader of 3.5 rejects a 3.6 document with `unsupported_version`"):
        assert named in section, named


def test_readme_states_the_changes_from_3_4():
    """Contract 3.5: the version, the two types of 3.4 and the closed element shape under 3.4 and 3.5, the
    replay of a 3.4 record, and the examples."""
    readme = (PACK / "README.md").read_text("utf-8")
    assert readme.index("### Changes from 3.4") < readme.index("### Changes from 3.3")
    section = readme.split("### Changes from 3.4")[1].split("### Changes from 3.3")[0]
    for named in ("Version 3.5 is a minor version", "`3.5`", "`model_point_tables` and `breakdown_result` accept "
                  "`3.4` and `3.5`", "`revision_element`", "change manifest of 3.4 and of 3.5",
                  "`contract_version` only", "`unsupported_version`"):
        assert " ".join(named.split()) in " ".join(section.split()), named
    # The reader rules of a breakdown, each with a code of its own.
    breakdown_text = (PACK / "compare.md").read_text("utf-8").split("\n## Breakdown result\n")[1].split("\n## ")[0]
    for number, code in ((14, "result_mismatch"), (15, "response_mismatch"), (16, "uncompared_model_point")):
        assert f"`{code}`" in section and f"| `{code}` |" in readme, code
        rule = breakdown_text.split(f"\n{number}. ")[1].split(f"\n{number + 1}. ")[0]
        assert f"`{code}`" in rule, code
    assert "`stage_mismatch`" in breakdown_text.split("\n15. ")[1].split("\n16. ")[0]
    # An attribute of differing by its kind (C13), and the detail and the added and removed lines (C10).
    flat = " ".join(breakdown_text.split())
    for named in ("In a breakdown result of 3.5, 3.6, or 3.7 an attribute is its table, its column name, and its kind",
                  "a column that is an attribute of two kinds gives two entries, one with the `side` `left` and one "
                  "with the `side` `right`, and a column that is a key column on one run gives one entry, with the "
                  "`side` of the other run", "A breakdown result of 3.4 names an attribute by its table and column name alone",
                  "of several texts of one decimal value of a `number` among the compared points, the least by code "
                  "point", "The entries of a `number` stand by decimal value, of a `date` by date, and of a "
                  "`category` by code point", "with all model points of that response in the place of the compared "
                  "points"):
        assert named in flat, named
    assert "`differing` of a [breakdown result]" in section and "which 3.4 left open" in " ".join(section.split())
    # The member response (C3), the order of the columns (C4), and the exception listed under 3.3 (C5).
    flat_section, flat_readme = " ".join(section.split()), " ".join(readme.split())
    run_text = " ".join((PACK / "run.md").read_text("utf-8").split())
    for named in ("The optional member `response` of a document of model point tables",
                  "in the first table the model point id column first", "lists the exception of `release` and "
                  "`changes` of a document of model point tables"):
        assert named in flat_section, named
    # The order of the reader rules, which two contracts state since 3.5, and the version of a target view: each
    # sentence as a whole, in the section that states it.
    assert ("A reader checks in this order: the JSON profile, the contract version, the schema, and then the reader "
            "rules in the numbered order of the contract, unless the contract states another order for them, as "
            "[run.md](run.md#model-point-tables) does for rule 23 and [compare.md](compare.md#breakdown-result) for "
            "the rules of a breakdown."
            ) in " ".join(readme.split("\n## Diagnostics\n")[1].split("\n## ")[0].split())
    assert "A reader applies rule 23 after rule 18 and before rules 19 to 22" in run_text
    assert ("The reader applies them in this order: rules 15 and 16 of [run.md](run.md#run-record), rule 14, rules 8 "
            "to 13, rule 15, rule 17 of [run.md](run.md#run-record), and rule 16") in flat
    assert ("Every document a 3.7 writer produces in answer, and every other document it writes, carries `3.7`, but "
            "for a [target view](localise.md#target-only-inner-states): it repeats the members of the response of its "
            "state, `contract_version` among them, so the view of a state whose response carries 3.0, 3.1, 3.2, 3.3, "
            "3.4, 3.5, or 3.6, one that a search reuses from a walk folder or that an isolation takes from a search "
            "folder, carries that version."
            ) in " ".join(readme.split("\n## Version compatibility\n")[1].split("\n### ")[0].split())
    for named in ("The order of the reader rules, see [Diagnostics](#diagnostics): the numbered order of the "
                  "contract, unless the contract states another order for them. 3.4 said the numbered order alone, "
                  "and none of its contracts stated another one. Since 3.5 two do: "
                  "[run.md](run.md#model-point-tables) applies rule 23 after rule 18 and before rules 19 to 22, "
                  "and [compare.md](compare.md#breakdown-result) states the order of the rules of a breakdown, "
                  "rule 14 before rules 8 to 13.",
                  "The contract version of a target view, see [Version compatibility](#version-compatibility): a "
                  "view repeats the `contract_version` of the response of its state, so the view of a state whose "
                  "response carries 3.0, 3.1, 3.2, 3.3, or 3.4 carries that version and not `3.5`. 3.4 said that "
                  "every document its writer writes carries `3.4`, which the view of a state that a search reuses "
                  "from a walk folder written under 3.0, 3.1, 3.2, or 3.3 contradicts. The tool of 3.4 already "
                  "wrote that view under the version of the response; the view an isolation writes of a state it "
                  "takes from a search folder is the same case, new with 3.5."):
        assert named in flat_section, named
    earlier = " ".join(readme.split("### Changes from 3.3")[1].split("### Changes from 3.2")[0].split())
    assert "an exception to the rule that a path is relative to the folder of the document that carries it" in earlier
    assert ("In a model point tables document: the tables, the first one first; in the first table the model point "
            "id column first, then its other columns in the order of its source") in flat_readme
    assert "the one `response` names when the document holds it, it holds every model point id" in run_text
    assert "| `response` | Optional, since 3.5: the run response" in run_text
    # The member left_out and the rows the writer leaves out (CAP-4 of entry 3, see LEFT_OUT_EXAMPLE below).
    for named in ("The optional member `left_out` of a document of model point tables, and the rows its writer leaves "
                  "out", "a row that belongs to no model point of the run's response is not written when it breaks "
                  "reader rule 21 or 22", "An example of the member `left_out`", "The order of the entries of "
                  "`left_out`", "the optional members `response` and `left_out` of `model_point_tables`, which a "
                  "document of 3.4 does not hold", "the breakdown result has no member for them"):
        assert named in flat_section, named


def test_the_order_of_the_elements_compares_paths_by_code_point():
    """Contract 3.5: the elements of a revision stand by the path of their file, the whole paths compared by Unicode
    code point without normalization or case folding, a deleted file that blocks an added one and comes after it
    directly before the added file, which 3.4 left open; Deterministic ordering names a manifest of elements, the
    behaviour matrix row states the order, and the case and the capability of the elements cite it
    (``tests/test_elements.py`` pins the order the tool writes)."""
    text = (PACK / "README.md").read_text("utf-8")
    readme = " ".join(text.split())
    changes = " ".join((PACK / "changes.md").read_text("utf-8").split())
    assert ("The elements stand in the order of their files by path, the whole paths, `/` included, compared by "
            "Unicode code point as the engine gives them, without normalization or case folding, and the elements of "
            "one file in the order of their lines. A deleted file whose path blocks an added one, the file `x` and the "
            "file `x/y`, stands before it: when its path comes after that of the added file, it stands directly before "
            "the added file, several such by path.") in changes
    ordering = readme.split("## Deterministic ordering")[1].split("Order carries meaning")[0]
    assert ("In a manifest of the elements of a revision, whose order is its application order: the elements by the "
            "path of their file, the whole paths compared by Unicode code point, without normalization or case "
            "folding; a deleted file whose path blocks an added one and comes after it stands directly before the "
            "added file, several such by path; the elements of one file by their lines.") in ordering
    section = readme.split("### Changes from 3.4")[1].split("### Changes from 3.3")[0]
    for named in ("The order of the elements of a revision", "3.4 left both open", "The tool of 3.4 already wrote "
                  "this order", "No reader rule checks the order beyond rule 4"):
        assert named in section, named
    row = text.split("| `revision-elements` |")[1].split("\n")[0]
    assert ("the elements stand in the order of their paths, compared by Unicode code point, a deleted file that "
            "blocks an added one before it, then of their lines") in row
    assert "README.md#deterministic-ordering" in case("element-manifest")["rules"]
    capability = text.split("| Elements of a revision |")[1].split("\n")[0]
    assert "[Deterministic ordering](#deterministic-ordering)" in capability
    # Since 3.7 a manifest may hold the elements of several revisions, those of the older one first.
    assert ("In a manifest of the elements of several revisions, whose order is its application order as well: the "
            "revisions in the order of the history, the older one first, and the elements of each revision as in a "
            "manifest of that revision alone.") in ordering
    assert ("The elements stand in the order of their revisions in the history, those of one revision in the order "
            "stated above.") in changes
    assert ("Over several revisions they stand in the order of the revisions first, and each names the span. An older "
            "revision that does not lie on the main line of the newer one gives `unrelated_revisions` and no manifest."
            ) in row
    assert "README.md#deterministic-ordering" in case("element-manifest-span")["rules"]


def test_the_pack_states_what_a_run_does_with_a_selection_of_the_elements_of_several_revisions():
    """One that does not fit is refused, and what a refused run says; the release that the elements apply to, and what
    rule 13 asks of two elements of a file; what each element of the example names."""
    rules, section = (" ".join(part.split()) for part in (PACK / "changes.md").read_text("utf-8").split(
        "\n### Elements of several revisions\n"))
    assert ("an element that names lines of a file that is one element, or none of a file cut into hunks; two enabled "
            "elements of a file that is one element; a range outside its file") in rules
    for named in ("A run can enable any selection of them on the older state; one that holds an element that does not fit "
                  "is refused. Each element names the span in its realisation:",
                  "The release of the request holds the file of the older state on every path that an element of the "
                  "span touches, enabled or not. Where an earlier revision of the span leaves the path out, the file "
                  "before the first revision that splits it stands for that one, since the engine does not say what "
                  "became of the file. A path whose elements are all of the class `data` is not compared when none of "
                  "them is enabled.",
                  "**Not reproduced.** No command of the tool searches selections of the elements of several revisions: "
                  "an isolation searches those of one revision. For a program that does, a selection whose run ends "
                  "`rejected` counts as not reproducing the state it is asked to reproduce."):
        assert named in section, named
    assert ("each names the span in its realisation, the source of the history and the older and the newer revision of "
            "the span, with the same values in each.") in case("element-manifest-span")["shows"]


def test_the_examples_carry_3_0_apart_from_the_two_of_the_types_of_3_4_and_the_element_manifest():
    """The examples are 3.0 documents and stay valid; the documents of the two types of 3.4 carry 3.5, as the
    tool of 3.5 writes them, and so does the manifest of elements, whose shape a document of 3.0 leaves open, and
    every document of the example of a walk that holds a kind, which the tool wrote under 3.5 on a test engine; every
    document of the example of an isolation carries 3.6, under which the tool computed it with its reference model, the
    engine version set to a neutral value while it ran (contracts/v3/README.md, Examples); the request and the response
    of a state that cannot be calculated carry 3.7, whose code the response holds, and so does the manifest of the
    elements of several revisions, whose member ``span`` is one of 3.7."""
    for path in EXAMPLES.rglob("*.json"):
        if path.name == "index.json" or "unsupported-version" in path.parts or "duplicate-member" in path.parts:
            continue
        document = strict_json(path)
        if path.relative_to(EXAMPLES).parts[0] == "isolate":
            assert document["contract_version"] == "3.6", path
        elif "state-not-calculated" in path.parts or path == EXAMPLES / "reference" / "changes.elements.span.json":
            assert document["contract_version"] == "3.7", path
        elif document.get("document") in ("model_point_tables", "breakdown_result") \
                or path == EXAMPLES / "reference" / "changes.elements.json" \
                or path.relative_to(EXAMPLES).parts[0] == "walk-held":
            assert document["contract_version"] == "3.5", path
        elif "contract_version" in document:
            assert document["contract_version"] == "3.0", path


def tables_example() -> dict:
    return json.loads((EXAMPLES / "reference" / "full-run.model-points.json").read_text("utf-8"))


def breakdown_example() -> dict:
    return json.loads((EXAMPLES / "reference" / "compare.breakdown.json").read_text("utf-8"))


# The tests of the member ``left_out`` cite the capability (CAP) and the requirements (REQ) of entry 3 of the
# initiative search-within-a-revision, "Read the model point tables of the run's points only".
LEFT_OUT_EXAMPLE = EXAMPLES / "model-points-left-out" / "model-points.json"


def left_out_example(**members) -> dict:
    """The example of the member ``left_out``, with the members of its first entry set, or removed for ``None``."""
    document = json.loads(LEFT_OUT_EXAMPLE.read_text("utf-8"))
    entry = document["left_out"][0]
    entry.update(members)
    document["left_out"][0] = {name: value for name, value in entry.items() if value is not None}
    return document


def left_out_twice(version: str, **members) -> dict:
    """The example of the member ``left_out`` under ``version`` with its first entry once more at the end, the members
    in the opposite order, which makes no difference to JSON; ``members`` are set in the second one."""
    document = {**left_out_example(), "contract_version": version}
    document["left_out"].append({**dict(reversed(document["left_out"][0].items())), **members})
    return document


def first_table(document: dict, **members) -> dict:
    for name, value in members.items():
        if value is None:
            del document["tables"][0][name]
        else:
            document["tables"][0][name] = value
    return document


TABLES_SHAPES = {
    "example": (lambda: tables_example(), True),
    "without-response": (lambda: {k: v for k, v in tables_example().items() if k != "response"}, True),
    # C3: only a document since 3.5 may name the response.
    "under-3.4": (lambda: {**{k: v for k, v in tables_example().items() if k != "response"},
                           "contract_version": "3.4"}, True),
    "under-3.4-with-response": (lambda: {**tables_example(), "contract_version": "3.4"}, False),
    "a-response-without-hash": (lambda: {**tables_example(), "response": {"path": "full-run.response.json"}}, False),
    "under-3.3": (lambda: {**tables_example(), "contract_version": "3.3"}, False),
    "under-3.6": (lambda: {**tables_example(), "contract_version": "3.6"}, True),
    "under-3.7": (lambda: {**tables_example(), "contract_version": "3.7"}, True),
    "under-3.8": (lambda: {**tables_example(), "contract_version": "3.8"}, False),
    "without-tables": (lambda: {**tables_example(), "tables": []}, False),
    "without-links": (lambda: first_table(tables_example(), links=None), False),
    "a-link-twice": (lambda: first_table(tables_example(), links=["model_point_id", "model_point_id"]), False),
    "a-capital-name": (lambda: first_table(tables_example(), name="Model_points"), False),
    "an-unknown-kind": (lambda: first_table(tables_example(), columns=[{"name": "model_point_id", "kind": "text"}]),
                        False),
    "without-columns": (lambda: first_table(tables_example(), columns=[]), False),
    "a-further-member": (lambda: first_table(tables_example(), rows=3), False),
    "a-domain-reference": (lambda: {**tables_example(), "domain_reference": {"id": "x", "version": "1"}}, False),
    # CAP-4: only a document since 3.5 may name the rows left out; the example holds no response, which 3.4 bars by
    # itself.
    "left-out": (lambda: left_out_example(), True),
    "left-out-and-response": (lambda: {**tables_example(), "left_out": left_out_example()["left_out"]}, True),
    "left-out-under-3.4": (lambda: {**left_out_example(), "contract_version": "3.4"}, False),
    "left-out-removed-under-3.4": (lambda: {**{k: v for k, v in left_out_example().items() if k != "left_out"},
                                            "contract_version": "3.4"}, True),
    "left-out-without-a-row": (lambda: {**left_out_example(), "left_out": []}, False),
    "left-out-without-table": (lambda: left_out_example(table=None), False),
    "left-out-of-no-table-name": (lambda: left_out_example(table="Model_points"), False),
    "left-out-without-number": (lambda: left_out_example(row=None), False),
    "left-out-row-0": (lambda: left_out_example(row=0), False),
    "left-out-row-as-text": (lambda: left_out_example(row="3"), False),
    "left-out-without-rules": (lambda: left_out_example(rules=None), False),
    "left-out-for-no-rule": (lambda: left_out_example(rules=[]), False),
    "left-out-for-rule-22": (lambda: left_out_example(rules=[22]), True),
    "left-out-for-both-rules": (lambda: left_out_example(rules=[21, 22]), True),
    "left-out-for-both-rules-backwards": (lambda: left_out_example(rules=[22, 21]), False),
    "left-out-for-a-rule-twice": (lambda: left_out_example(rules=[21, 21]), False),
    "left-out-for-rule-20": (lambda: left_out_example(rules=[20]), False),
    "left-out-without-id": (lambda: left_out_example(model_point_id=None), True),
    "left-out-with-an-empty-id": (lambda: left_out_example(model_point_id=""), False),
    "left-out-with-a-control-character": (lambda: left_out_example(model_point_id="9\x079"), True),
    "left-out-with-a-further-member": (lambda: left_out_example(value="1,5"), False),
    # Since 3.7 the schema refuses two equal entries; two that differ in one member are not equal, also when they name
    # one row.
    "left-out-twice-under-3.5": (lambda: left_out_twice("3.5"), True),
    "left-out-twice-under-3.6": (lambda: left_out_twice("3.6"), True),
    "left-out-twice-under-3.7": (lambda: left_out_twice("3.7"), False),
    "left-out-under-3.7": (lambda: {**left_out_example(), "contract_version": "3.7"}, True),
    "left-out-twice-for-other-rules-under-3.7": (lambda: left_out_twice("3.7", rules=[22]), True),
    # The first entry has the row 3, which JSON may write as 3.0 as well.
    "left-out-twice-with-row-3.0-under-3.7": (lambda: left_out_twice("3.7", row=3.0), False),
}


@pytest.mark.parametrize("name", sorted(TABLES_SHAPES))
def test_model_point_tables_schema(name):
    build, valid = TABLES_SHAPES[name]
    errors = list(validator("run.schema.json").iter_errors(build()))
    assert (not errors) == valid, errors[:1]


def test_a_document_of_3_4_with_rows_left_out_is_rejected_as_a_schema_violation(tmp_path):
    """REQ-16: a reader gives ``schema_violation`` for a document of 3.4 that holds ``left_out`` and no ``response``,
    which 3.4 bars by itself, and reads the same document without the member."""
    document = {**left_out_example(), "contract_version": "3.4"}
    assert "response" not in document
    path = tmp_path / "model-points.json"
    path.write_text(json.dumps(document), "utf-8")
    with pytest.raises(documents.Rejection) as rejected:
        documents.read_document(path, "run.schema.json", "model_point_tables")
    assert rejected.value.code == "schema_violation"
    del document["left_out"]
    path.write_text(json.dumps(document), "utf-8")
    assert documents.read_document(path, "run.schema.json", "model_point_tables") == document


def test_a_reader_refuses_a_row_left_out_twice_in_a_document_of_3_7_alone(tmp_path):
    """The same entry twice in ``left_out`` gives ``schema_violation`` in a document of 3.7; a document of 3.5 or of 3.6
    that holds it is read as before."""
    path = tmp_path / "model-points.json"
    for version in ("3.5", "3.6"):
        document = left_out_twice(version)
        path.write_text(json.dumps(document), "utf-8")
        assert documents.read_document(path, "run.schema.json", "model_point_tables") == document, version
    path.write_text(json.dumps(left_out_twice("3.7")), "utf-8")
    with pytest.raises(documents.Rejection) as rejected:
        documents.read_document(path, "run.schema.json", "model_point_tables")
    assert rejected.value.code == "schema_violation"
    (fault,) = validator("run.schema.json#/$defs/model_point_tables").iter_errors(left_out_twice("3.7"))
    assert (list(fault.absolute_path), fault.validator) == (["left_out"], "uniqueItems")


def test_the_entries_of_a_long_left_out_are_not_compared_in_pairs():
    """The time of the check grows with the number of the entries, not with its square: the test counts how often the
    names of their tables, which are equal, are compared. In pairs it would be 79,800 times."""
    compared = []

    class Counted(str):
        __hash__ = str.__hash__

        def __eq__(self, other):
            compared.append(other)
            return str.__eq__(self, other)

    document = {**left_out_example(), "contract_version": "3.7",
                "left_out": [{"table": Counted("location"), "row": row, "rules": [22]} for row in range(1, 401)]}
    documents.check_schema(document, "run.schema.json", "model_point_tables")
    assert len(compared) < 4000


def first_line(document: dict, **members) -> dict:
    line = document["groups"][0]["lines"][0]
    for name, value in members.items():
        if value is None:
            del line[name]
        else:
            line[name] = value
    return document


def without_attribute(document: dict) -> dict:
    del document["attribute"]
    for group in document["groups"]:
        del group["detail"]
    return document


BREAKDOWN_SHAPES = {
    "example": (lambda: breakdown_example(), True),
    "without-attribute": (lambda: without_attribute(breakdown_example()), True),
    "under-3.4": (lambda: {**breakdown_example(), "contract_version": "3.4"}, True),
    "under-3.3": (lambda: {**breakdown_example(), "contract_version": "3.3"}, False),
    "under-3.6": (lambda: {**breakdown_example(), "contract_version": "3.6"}, True),
    "under-3.7": (lambda: {**breakdown_example(), "contract_version": "3.7"}, True),
    "under-3.8": (lambda: {**breakdown_example(), "contract_version": "3.8"}, False),
    "attribute-without-detail": (lambda: {**without_attribute(breakdown_example()),
                                          "attribute": breakdown_example()["attribute"]}, False),
    "detail-without-attribute": (lambda: {k: v for k, v in breakdown_example().items() if k != "attribute"}, False),
    "a-number-with-values": (lambda: first_line(breakdown_example(), values=["35"]), False),
    "a-number-without-a-range": (lambda: first_line(breakdown_example(), range=None), False),
    "a-number-of-missing-values": (lambda: first_line(breakdown_example(), range=None, missing=True), True),
    "a-category-with-a-range": (lambda: first_line(breakdown_example(), kind="category", values=["35"]), False),
    "a-key": (lambda: first_line(breakdown_example(), kind="key"), False),
    "no-point": (lambda: first_line(breakdown_example(), points=0), False),
    "a-cause": (lambda: first_line(breakdown_example(), cause="the instalment loading"), False),
    "a-sum-not-in-writer-form": (lambda: _with_sum(breakdown_example(), "1.0"), False),
    "a-sum-as-a-number": (lambda: _with_sum(breakdown_example(), 1), False),
    "a-difference-of-both-kinds": (lambda: {**breakdown_example(), "differing": [
        {"table": "model_points", "attribute": "sex", "points": 1, "side": "left"}]}, False),
    "a-difference-of-one-side": (lambda: {**breakdown_example(), "differing": [
        {"table": "model_points", "attribute": "sex", "side": "right"}]}, True),
    "lines-of-no-added-point": (lambda: {**breakdown_example(), "added": {
        "count": 0, "lines": breakdown_example()["removed"]["lines"]}}, False),
}


def _with_sum(document: dict, value) -> dict:
    document["groups"][0]["detail"][0]["sums"][0]["sum"] = value
    return document


@pytest.mark.parametrize("name", sorted(BREAKDOWN_SHAPES))
def test_breakdown_result_schema(name):
    build, valid = BREAKDOWN_SHAPES[name]
    errors = list(validator("compare.schema.json").iter_errors(build()))
    assert (not errors) == valid, errors[:1]


ELEMENT = {"type": "revision_element", "source": "git", "revision": "0123456789abcdef0123456789abcdef01234567",
           "path": "pack/rules.txt", "old": {"start": 10, "count": 7}, "new": {"start": 10, "count": 8}}


@pytest.mark.parametrize("realisation, closed_valid", [
    (ELEMENT, True),
    ({k: v for k, v in ELEMENT.items() if k not in ("old", "new")}, True),  # the whole file
    ({**ELEMENT, "new": {"start": 1, "count": 0}}, True),
    ({k: v for k, v in ELEMENT.items() if k != "new"}, False),
    ({k: v for k, v in ELEMENT.items() if k != "path"}, False),
    ({**ELEMENT, "note": "x"}, False),
    ({**ELEMENT, "old": {"start": 0, "count": 7}}, False),
    ({**ELEMENT, "old": {"start": 1, "count": -1}}, False),
    ({**ELEMENT, "old": {"start": 1}}, False),
    ({**ELEMENT, "source": "Git"}, False),
])
def test_the_element_is_closed_in_a_manifest_since_3_4_and_open_before(realisation, closed_valid):
    """Contract 3.4 closes the type revision_element, and 3.5 to 3.7 keep it closed; a manifest of 3.0 to 3.3 keeps the
    open form of a type the engine declares, so a minor version narrows nothing."""
    manifest = first_change(authored_manifest(), realisation=dict(realisation), **{"class": "code"})
    for version in ("3.0", "3.3"):
        assert not list(validator("changes.schema.json").iter_errors({**manifest, "contract_version": version}))
    for version in ("3.4", "3.5", "3.6", "3.7"):
        errors = list(validator("changes.schema.json").iter_errors({**manifest, "contract_version": version}))
        assert (not errors) == closed_valid, (version, errors[:1])


def test_the_examples_name_no_domain_reference():
    """The examples are 3.0 documents: none carries the member of 3.2, apart from the responses of the example of
    an isolation, which the tool computed under 3.6 with its reference model, of the example of a walk that holds
    a kind, which the tool wrote under 3.5 on a test engine, and of a state that cannot be calculated, written under
    3.7: every one of these responses names it."""
    for path in EXAMPLES.rglob("*.json"):
        named = "domain_reference" in path.read_text("utf-8")
        if path.relative_to(EXAMPLES).parts[0] in ("isolate", "walk-held") or "state-not-calculated" in path.parts:
            assert named == (strict_json(path)["document"] == "run_response"), path
        else:
            assert not named, path


def tables_of(path: Path) -> tuple[ModelPointTable, ...]:
    """The model point tables a document of the pack names, read from their files as an engine gives them."""
    document = strict_json(path)
    tables = []
    for table in document["tables"]:
        rows = list(csv.reader(io.StringIO((path.parent / table["data"]["path"]).read_text("utf-8"), newline="")))
        assert rows[0] == [column["name"] for column in table["columns"]], table["name"]
        tables.append(ModelPointTable(table["name"],
                                      tuple(TableColumn(column["name"], column["kind"]) for column in table["columns"]),
                                      tuple(tuple(row) for row in rows[1:]), tuple(table["links"])))
    return tuple(tables)


def test_the_rejected_model_point_tables_break_the_rule_their_case_names():
    """C2: the rejected example of ``invalid_model_point_table`` breaks reader rule 19, a further table without a
    link; the tool's check of the tables an engine gives refuses it for that reason, and the same tables with the
    link pass. The document itself passes its schema, which allows an empty list of links."""
    example = case("invalid-model-point-table")
    assert (example["expected"], example["level"], example["diagnostic"]) == (
        "reject", "semantic", "invalid_model_point_table")
    assert example["rules"] == ["run.md#model-point-tables"] and "rule 19" in example["shows"]
    (document,) = example["documents"]
    path = EXAMPLES / document["path"]
    first, further = tables_of(path)
    ids = [row[0] for row in first.rows]
    with pytest.raises(UsageError, match="names no link to the first table"):
        check_tables((first, further), ids, strict_json(path)["run_id"])
    check_tables((first, dataclasses.replace(further, links=("model_point_id",))), ids, strict_json(path)["run_id"])
    text = " ".join((PACK / "run.md").read_text("utf-8").split())
    assert ("No command of the tool reads a document of model point tables, so none applies rules 18 to 23 to one "
            "or gives `invalid_model_point_table`") in text


def test_the_example_of_rows_left_out_names_each_and_holds_none_of_them():
    """REQ-24: the accepted example of ``left_out``, written by hand. Its tables pass reader rules 18 to 22 with the
    two model points of its run; the entries stand by table and number and show rule 21, rule 22, both, a row of the
    first table without an id, and a row of a further table; no id they name is an id of the file."""
    example = case("model-points-left-out")
    assert example["expected"] == "accept" and example["matrix_rows"] == ["model-point-tables"]
    assert "run.md#model-point-tables" in example["rules"] and "A document of version 3.5." in example["shows"]
    assert [entry["path"] for entry in example["documents"]] == ["model-points-left-out/model-points.json"]
    document = strict_json(LEFT_OUT_EXAMPLE)
    assert broken_table_rules(LEFT_OUT_EXAMPLE, ["MP-0001", "MP-0002"]) == set()
    entries = document["left_out"]
    names = [table["name"] for table in document["tables"]]
    places = [(names.index(entry["table"]), entry["row"]) for entry in entries]
    assert places == sorted(set(places))
    assert {tuple(entry["rules"]) for entry in entries} == {(21,), (22,), (21, 22)}
    assert all("model_point_id" not in entry for entry in entries if entry["table"] != names[0])
    assert any("model_point_id" not in entry for entry in entries if entry["table"] == names[0])
    first, further = tables_of(LEFT_OUT_EXAMPLE)
    held = {row[0] for row in first.rows}
    assert not held & {entry.get("model_point_id") for entry in entries}
    # A point the run does not hold whose row breaks no rule is written, and so is a rider of a point left out.
    assert "MP-0005" in held and {row[0] for row in further.rows} - held == {"MP-0003"}


def test_the_pack_states_the_refusal_of_both_switches_on_a_walk_folder_of_1_0_or_2_0():
    """A search under reuse_walk and target_only keeps a state of the walk by its target view, and a run response
    of 1.0 or 2.0 admits no member target: the pack names the refusal in the section of the switch, under
    the compatibility of versions, in the list of changes, and in the row of the code."""
    localise, readme = (PACK / "localise.md").read_text("utf-8"), (PACK / "README.md").read_text("utf-8")
    switch = " ".join(localise.split("\n### Target-only inner states\n")[1].split("\n### ")[0].split())
    assert ("The switch may be combined with `reuse_walk`. Under both switches a walk folder that holds a state that "
            "succeeded with a response of 1.0 or 2.0 is refused with `unsupported_version`, once the "
            "[check against a walk](#check-against-a-walk) has accepted the folder and before a state is taken "
            "from it; a refused search writes nothing. The search would take every state it needs from the walk "
            "and keep a state of a "
            "contribution by its target view, see below, which carries `target`; a run response of 1.0 or 2.0 has "
            "no such member, so no view of it is a document of its version. The refusal does not depend on whether "
            "the search would keep a comparison. With one of the two switches alone such a walk folder is read as "
            "any other.") in switch
    compatibility = " ".join(readme.split("\n## Version compatibility\n")[1].split("### Changes from 3.4")[0].split())
    assert ("A search under both switches, `reuse_walk` and `target_only`, refuses a walk folder with a state that "
            "succeeded under 1.0 or 2.0 with `unsupported_version`, see "
            "[localise.md](localise.md#target-only-inner-states); with one of the two switches alone it reads the "
            "folder.") in compatibility
    changes = " ".join(readme.split("### Changes from 3.4")[1].split("### Changes from 3.3")[0].split())
    assert ("- A search under both switches, `reuse_walk` and `target_only`, refuses a walk folder with a state that "
            "succeeded under 1.0 or 2.0 with `unsupported_version`, see "
            "[localise.md](localise.md#target-only-inner-states) and the row of the code under "
            "[Diagnostics](#diagnostics): the target view of such a state would be a run response of 1.0 or 2.0 with "
            "the member `target`, which these versions do not admit. 3.4 named no such case. The tool of 3.4 ended "
            "such a search with an error that is no diagnostic when it kept the comparison of a contribution, and "
            "wrote a search result when it kept none; a search of 3.5 is refused in both cases. - ") in changes
    assert readme.split("| `unsupported_version` |")[1].split("\n")[0] == (
        " The contract version is not one the reader implements, or a replay is asked for a run record of version "
        "1.0, or a search under both switches, `reuse_walk` and `target_only`, is given a walk folder with a state "
        "that succeeded under 1.0 or 2.0. |")
    # The fact the refusal rests on: the closed run response of 1.0 and of 2.0 has no member target, that of 3.x has.
    for folder, admits in (("v1", False), ("v2", False), ("v3", True)):
        schema = json.loads((ROOT / "contracts" / folder / "schemas" / "run.schema.json").read_text("utf-8"))
        succeeded = schema["$defs"]["run_response_succeeded"]
        assert succeeded["additionalProperties"] is False and ("target" in succeeded["properties"]) is admits, folder


def test_the_pack_states_which_manifest_stands_beside_a_target_view():
    """A view repeats the change set of the response of its state, and so the hash of the manifest beside that
    response: the section of the switch and the compatibility of versions name this manifest. A set that enables no
    change may name one that does not stand there."""
    localise, readme = (PACK / "localise.md").read_text("utf-8"), (PACK / "README.md").read_text("utf-8")
    switch = " ".join(localise.split("\n### Target-only inner states\n")[1].split("\n### ")[0].split())
    assert ("with `response.json`, `results.csv`, and a copy of the manifest its change set names, the one that stands "
            "beside the response of the state. A change set that enables no change needs no manifest; when it names "
            "one, the view holds a copy only where that manifest stands beside the response of the state with its "
            "hash. The manifest of a state taken from a walk folder of an earlier version carries that version; the "
            "view repeats its hash, so it is this manifest that stands beside the view, and not the `changes.json` "
            "that the search writes at the root of its folder.") in switch
    compatibility = " ".join(readme.split("\n## Version compatibility\n")[1].split("### Changes from 3.6")[0].split())
    assert "The manifest beside a view is a copy of the one that response names and keeps its version as well." in (
        compatibility)


def test_the_pack_asks_for_no_manifest_of_a_change_set_that_enables_no_change():
    """Such a set needs no manifest and may name one: the reader rules of a walk folder and of a search folder leave
    this one out, and a search copies it from a walk folder, and an isolation from either, where all of it is there.
    The rules of both folders also pass over the files that such a manifest references and over the release references
    of a release identity and of a remainder, whose artifacts no copy holds because of them."""
    localise = (PACK / "localise.md").read_text("utf-8")

    def section(heading: str) -> str:
        return " ".join(localise.split(f"\n{heading}\n")[1].split("\n#")[0].split())

    exceptions = ("except the manifest of a change set that enables no change. No rule of this list asks for a file "
                  "because such a manifest references it, directly or through a referenced document, or because a "
                  "release reference names it, be it in a release identity or in `remainder`")
    for procedure, end in (("walk", "; [README.md](README.md#artifact-references-and-byte-hashes) tells which release "
                            "references these are. - "), ("search", ". - ")):
        assert (f"- Every artifact the {procedure} result, its run record, and the request and the run record of every "
                "state list exists with its hash, also through a referenced document, "
                + exceptions + end) in section(f"### Reader rules of a {procedure} folder")
    assert ("With a walk, the folder `walk/` holds byte copies of `walk.result.json`, `walk.run-record.json`, the "
            "request and the run record of every state, and every file any of them references, directly or through a "
            "referenced document, in their relative layout, so that every reference of the copied walk resolves inside "
            "the search folder, with two exceptions. The artifact of a release reference in a release identity or in "
            "`remainder` is not copied: `walk/` holds the file only where something other than such a reference names "
            "it as well. The manifest of a change set that enables no change, which a walk folder need not hold, is "
            "copied with every file it references in turn, such an artifact again excepted, where the walk folder "
            "holds them all, each with its hash, and is left out otherwise.") in section("## Search result")
    assert ("the request and the run record of every state, also of a state it took from the walk, and every file any of "
            "them references, directly or through a referenced document, in their relative layout, so that every "
            "reference of the copy resolves inside the folder, with the same two exceptions.") in section(
                "## Run record of an isolation")
    row = (PACK / "README.md").read_text("utf-8").split("| `search_mismatch` |")[1].split("\n")[0]
    assert ("fails the reader rules of a search folder or the environment rule: an artifact they ask for missing or "
            "altered, ") in row
    # The facts the exception rests on: the rule on the empty set, and a schema that lets it name a manifest.
    assert "\nThe empty set is always valid and needs no manifest.\n" in (PACK / "changes.md").read_text("utf-8")
    named = {"path": "named.json", "sha256": "0" * 64}
    for folder in ("v1", "v2", "v3"):
        common = json.loads((ROOT / "contracts" / folder / "schemas" / "common.schema.json").read_text("utf-8"))
        change_set = Draft202012Validator({"$defs": common["$defs"], "$ref": "#/$defs/change_set"})
        assert [change_set.is_valid(changes) for changes in (
            {"enabled": []}, {"enabled": [], "manifest": named}, {"enabled": ["r1"], "manifest": named},
            {"enabled": ["r1"]})] == [True, True, True, False], folder


def test_the_pack_states_which_paths_need_not_lead_to_a_file_from_their_document():
    """The tests of the walk, the search, and the isolation hold which files a folder and its copies contain."""
    readme = (PACK / "README.md").read_text("utf-8")
    references = readme.split("\n## Artifact references and byte hashes\n")[1].split("\n## ")[0]
    assert ("so that each path resolves to the same file from each of them. - An exception, since 3.4: a document of "
            "model point tables repeats `release` and `changes` of the run response unchanged, and their paths stay "
            "relative to the folder in which the run stored its response, which need not be the folder of the "
            "document; they are no artifacts of that document. Since 3.5 its member `response` names the response, or "
            "a copy of it beside the document, as an artifact of its own. See [run.md](run.md#model-point-tables). - "
            "Another exception: in the folders of a walk, a search, and an isolation, these paths need not lead to "
            "their file, and there may be none, or another one: that of the artifact of a release reference in a "
            "release identity or in `remainder`, that of the manifest of a change set that enables no change, and "
            "those of the files that such a manifest references, directly or through a referenced document. The "
            "documents and copies there repeat these references unchanged, as a recorded result, the engine, the "
            "request of a state, or such a manifest names them. A reader of a walk folder or of a search folder does "
            "not ask for a file because of such a reference, see "
            "[localise.md](localise.md#reader-rules-of-a-walk-folder). Which release references are meant is told by "
            "the member that holds them, also in a [realisation](changes.md#realisation) of a type that an engine "
            "declares: everything in a member `release` or `releases`, and in a member `remainder` that is a list of "
            "objects with exactly the members `kind`, `from`, and `to`, counts as such, and nothing else does. - A "
            "byte hash is required only where ") in " ".join(references.split())


def test_the_pack_states_that_a_path_with_a_drive_counts_as_the_path_of_a_missing_file():
    """The system of the reader decides whether a path names a drive, the drive of the directory does not matter."""
    readme = (PACK / "README.md").read_text("utf-8")
    references = readme.split("\n## Artifact references and byte hashes\n")[1].split("\n## ")[0]
    assert ("A path that the operating system of the reader takes for one with a drive, as Windows takes `D:x.json`, "
            "names no file of the directory, also when the directory lies on that drive. It counts as the path of a "
            "missing file: the reader rejects it with `artifact_missing` and asks for no file under it. On a system "
            "that takes `D:x.json` for the name of a file it names that file.") in " ".join(references.split())
    assert ("| `artifact_missing` | A referenced file does not exist, or the operating system of the reader takes its "
            "path for one with a drive. |") in readme


def test_the_pack_names_the_two_documents_that_may_have_no_stage():
    readme = " ".join((PACK / "README.md").read_text("utf-8").split())
    assert ("Every document carries the members `stage` and `contract_version`, with two exceptions: a rejected run "
            "response omits `stage` when the request it answers exposes none, see [run.md](run.md#rejection), and an "
            "[element order](localise.md#element-order), since 3.5, has no member `stage`. An export file has no place "
            "for them; it is read only together with the run response that references it, and that response carries "
            "both.") in readme
    shapes = {name: shape for schema in load_schemas().values() for name, shape in schema.get("$defs", {}).items()
              if "document" in shape.get("properties", {})}
    assert all("contract_version" in shape["required"] for shape in shapes.values())
    assert {name: "stage" in shape["properties"] for name, shape in shapes.items() if "stage" not in shape["required"]
            } == {"run_response_rejected": True, "element_order": False}


def test_the_pack_states_which_strings_a_document_holds_and_where_order_carries_meaning():
    """The tests of the comparison, the walk, the search, and the isolation hold the orders, and those of the JSON
    profile the strings."""
    readme = (PACK / "README.md").read_text("utf-8")
    profile = " ".join(readme.split("\n### JSON profile\n")[1].split("\n### ")[0].split())
    assert ("such as `1e999`. - No string holds a surrogate code point without its pair, not as an escape either; a "
            "reader rejects one with `invalid_json`. - ") in profile
    places = readme.split("\nOrder carries meaning in these places only:\n")[1].split("\n## ")[0]
    assert " ".join(places.split()) == (
        "- `changes` of a manifest: the application order. "
        "- `quantities` of a response or a compare result: the order of the export columns. "
        "- `diagnostics` of a run response: a comparison takes its code from the first entry, and a finding of a walk "
        "or a search its diagnostic. "
        "- `key_columns` and `value_columns` of a keyed table, `key` and `values` of its rows, and `key`, `old`, and "
        "`new` of a row entry of a parameter diff: each element belongs to the column at the same position. "
        "- `releases` of the run record of a comparison: the left release, then the right one; of a walk, a search, "
        "and an isolation: the older release, then the newer one. "
        "- `groups` of an element order, and the ids of a group: the order in which an isolation searches them. "
        "- `levels` of an isolation result: the order of the search. An entry has no name, so its place alone tells "
        "which level it is. "
        "- `tables` of a model point tables document: the first entry is the table whose first column holds the model "
        "point ids. "
        "- `columns` of a table of a model point tables document: each entry belongs to the column of the CSV file at "
        "the same position. "
        "A reader relies on no other order: not on the order of export rows, of references, of enabled change ids, or "
        "of any other list. A reader rule may still ask for the order in which the tool writes a list and refuse a "
        "document with another one: for example rule 12 of the [deviation file](compare.md#deviation-file), the [check "
        "against a walk](localise.md#check-against-a-walk), the reader rules of a [walk "
        "folder](localise.md#reader-rules-of-a-walk-folder) and of a [search "
        "folder](localise.md#reader-rules-of-a-search-folder), and the [environment "
        "rule](localise.md#same-environment).")


def test_the_pack_states_the_rows_the_writer_leaves_out():
    """REQ-21 to 23, 25: run.md states which rows the writer leaves out, that it names them, and each part of the
    member; the behaviour matrix, the ordering, and the capability map name it; no reader rule does."""
    section = (PACK / "run.md").read_text("utf-8").split("\n## Model point tables\n")[1]
    flat = " ".join(section.split())
    for named in ("The rows of the run's points are the rows of the first table whose id is a model point of the run's "
                  "response, and the rows of a further table that belong to such a model point.",
                  "Since 3.5 a writer leaves out the rows outside the run's points that break reader rule 21 or 22 "
                  "below: - every row of a model point id that the first table holds more than once; - a row of the "
                  "first table without a model point id; - a row of any table with a value of a `number` or a `date` "
                  "column that rule 22 does not admit. It names each of them in `left_out` and writes every other row "
                  "as the engine gives it.",
                  "A row of a further table that breaks neither rule is written also when the row of the first table "
                  "it belongs to is left out; it then belongs to no model point of the document, unless another row "
                  "of the first table, one that is written, holds the same values in the columns of `links`.",
                  "A row of the run's points is never left out",
                  "a document of 3.4 holds neither `response` nor `left_out`",
                  "rules 21 and 22 to the rows of the run's points, and it leaves out the other rows that break rule "
                  "21 or 22", "its result does not name these rows", "No reader rule checks `left_out` beyond its "
                  "schema"):
        assert named in flat, named
    rows = [line for line in section.splitlines() if line.startswith("| `")]
    definition = load_schemas()["run.schema.json"]["$defs"]["left_out_row"]
    for member in ("left_out", *definition["properties"]):
        (row,) = [line for line in rows if line.startswith(f"| `{member}` |")]
        assert member == "left_out" or "In an entry of `left_out`" in row, member
    rules = flat.split("Reader rules: 18. ")[1].split(" A reader applies rule 23 ")[0]
    assert "left_out" not in rules
    readme = (PACK / "README.md").read_text("utf-8")
    matrix = readme.split("| `model-point-tables` |")[1].split("\n")[0]
    for named in ("The writer leaves out every row that belongs to no model point of the run and breaks reader rule 21 "
                  "or 22: each row of an id that the first table repeats, a row of the first table without an id, and "
                  "a row with a number or a date that is none.", "names each row left out in `left_out`"):
        assert named in matrix, named
    ordering = " ".join(readme.split("## Deterministic ordering")[1].split("Order carries meaning")[0].split())
    assert "the entries of `left_out` in the order of the tables, then by `row`" in ordering
    capability = readme.split("| Model point tables |")[1].split("\n")[0]
    assert "`model-points-left-out`" in capability


@pytest.mark.parametrize("rule, name, old, new", [
    (18, "riders.csv", "R-1", "R-9"),
    (20, "riders.csv", "MP-0001,R-1,2026-01-01\n", "MP-0001,R-1\n"),
    (20, "riders.csv", "rider,", "cover,"),
    (21, "model_points.csv", "MP-0005,29,F\n", "MP-0005,29,F\nMP-0005,30,F\n"),
    (21, "model_points.csv", "MP-0005,29,F\n", ",29,F\n"),
    (21, "model_points.csv", "MP-0002,42,F\n", ""),
    (22, "model_points.csv", "MP-0005,29,F\n", 'MP-0005,"1,5",F\n'),
    (22, "riders.csv", "2025-07-01", "2025-02-30"),
])
def test_the_reader_of_the_tests_finds_each_broken_rule(tmp_path, rule, name, old, new):
    """``conftest.broken_table_rules`` finds each of rules 18 to 22 on a copy of an example with that rule broken: the
    tests that read the tool's documents with it would see a row that should have been left out."""
    folder = tmp_path / "copy"
    shutil.copytree(LEFT_OUT_EXAMPLE.parent, folder)
    path, table = folder / "model-points.json", folder / name
    content = table.read_text("utf-8")
    assert content.count(old) == 1
    table.write_text(content.replace(old, new), "utf-8")
    if rule != 18:  # the document names the changed file
        document = json.loads(path.read_text("utf-8"))
        (entry,) = [entry for entry in document["tables"] if entry["data"]["path"] == name]
        entry["data"]["sha256"] = hashlib.sha256(table.read_bytes()).hexdigest()
        path.write_text(json.dumps(document), "utf-8")
    assert broken_table_rules(path, ["MP-0001", "MP-0002"]) == {rule}
    negative = EXAMPLES / "negative" / "invalid-model-point-table" / "model-points.json"
    assert broken_table_rules(negative, ["MP-0001", "MP-0002", "MP-0003"]) == {19}


def test_the_response_of_the_model_point_tables_is_the_run_they_repeat():
    """Reader rule 23 of run.md, since 3.5: the response that ``response`` names has the ``stage`` of the document,
    otherwise ``stage_mismatch``, checked first, and the outcome ``succeeded`` and the ``run_id``, ``release``, and
    ``changes`` of the document, otherwise ``response_mismatch``; a reader applies it after rule 18 and before rules
    19 to 22. No command of the tool applies it. Every example that holds ``response`` keeps it."""
    run_text = " ".join((PACK / "run.md").read_text("utf-8").split())
    rule = run_text.split(" 23. ")[1].split(" A reader applies rule 23 ")[0]
    for named in ("`response`", "of the `stage` of the document with the outcome `succeeded`",
                  "its `run_id`, `release`, and `changes` are those of the document"):
        assert named in rule, named
    assert ("A reader applies rule 23 after rule 18 and before rules 19 to 22, since rule 21 reads the response. "
            "It rejects a document that breaks rule 18 with `artifact_missing` or `artifact_hash_mismatch`; one that "
            "breaks rule 23 with `stage_mismatch` when the response names another stage, which it checks first, and "
            "otherwise with `response_mismatch`") in run_text
    readme = (PACK / "README.md").read_text("utf-8")
    row = readme.split("| `response_mismatch` |")[1].split("\n")[0]
    assert ("by rule 23 of [run.md](run.md#model-point-tables), which no command of the tool applies, a document of "
            "model point tables names in `response` a response") in row
    assert "`stage`" not in row.split("rule 23")[1]
    matrix = readme.split("| `model-point-tables` |")[1].split("\n")[0]
    assert "another stage than the document gives `stage_mismatch`" in matrix and "`response_mismatch`" in matrix
    held = []
    for example in cases():
        for listed in example["documents"]:
            path = EXAMPLES / listed["path"]
            try:
                document = json.loads(path.read_text("utf-8"))
            except ValueError:  # a case whose file is no JSON holds no model point tables
                continue
            if not isinstance(document, dict) or document.get("document") != "model_point_tables" \
                    or "response" not in document:
                continue
            document = strict_json(path)
            response = strict_json(path.parent / document["response"]["path"])
            assert response["document"] == "run_response" and response["outcome"] == "succeeded", path
            for member in ("stage", "run_id", "release", "changes"):
                assert response[member] == document[member], (path, member)
            held.append(listed["path"])
    assert set(held) == {"reference/full-run.model-points.json"}


def test_the_element_example_is_a_manifest_of_the_elements_of_one_revision():
    """C8: the example of the revision-element profile splits the second revision of the derived example into one
    element per hunk, in the order of their paths, each with the class of its path, an id of the revision, the
    path, and its number, and a description that names the path and the lines and quotes no line."""
    manifest = strict_json(EXAMPLES / "reference" / "changes.elements.json")
    revision = derived_manifest()["changes"][1]
    before = derived_manifest()["changes"][0]["id"]
    assert manifest["contract_version"] == "3.5" and "history" not in manifest
    assert manifest["manifest_id"] == f"elements-{before}-{revision['id']}"
    changes = manifest["changes"]
    assert [change["realisation"]["path"] for change in changes] == sorted(change["realisation"]["path"]
                                                                          for change in changes)
    assert sorted(change["class"] for change in changes) == sorted(revision["class"])
    for change in changes:
        realisation = change["realisation"]
        assert realisation["type"] == "revision_element" and realisation["revision"] == revision["id"]
        assert change["id"] == f"{revision['id']}:{realisation['path']}:1"
        assert change["description"].startswith(f"{realisation['path']}: lines ")
        assert change["prerequisites"] == change["conflicts"] == []
    assert not list(validator("changes.schema.json").iter_errors(manifest))
    # The closed shape of 3.5 refuses a further member of an element.
    changes[0]["realisation"]["note"] = "x"
    assert list(validator("changes.schema.json").iter_errors(manifest))


def span_example() -> dict:
    return strict_json(EXAMPLES / "reference" / "changes.elements.span.json")


def test_the_element_example_of_several_revisions_holds_those_of_each_in_the_order_of_the_history():
    """The example splits the first three revisions of the derived example, the third of which changes no file of the
    stage. Every element names the same span, whose ends are those of the history, and no other revision than its own
    as a prerequisite; a file that two revisions change would have elements of both."""
    manifest, derived = span_example(), derived_manifest()
    line = [derived["history"]["from"], *(change["id"] for change in derived["changes"][:3])]
    assert manifest["contract_version"] == "3.7" and "history" not in manifest
    assert manifest["manifest_id"] == f"elements-{line[0]}-{line[3]}"
    assert manifest["base_release"] == derived["base_release"]
    assert [(change["realisation"]["revision"], change["realisation"]["path"], change["class"])
            for change in manifest["changes"]] == [
        (line[1], "lapse_table.csv", "parameter"), (line[2], "parameters.csv", "parameter"),
        (line[2], "projection.rules", "code")]
    for change in manifest["changes"]:
        realisation = change["realisation"]
        assert realisation["span"] == {"source": "git", "from": line[0], "to": line[3]}
        assert change["id"] == f"{realisation['revision']}:{realisation['path']}:1"
        assert change["prerequisites"] == change["conflicts"] == []


SPAN_SHAPES = {
    "example": (lambda span: span, True),
    "another-source": (lambda span: {**span, "source": "toy_folders"}, True),
    "without-source": (lambda span: {name: value for name, value in span.items() if name != "source"}, False),
    "without-from": (lambda span: {name: value for name, value in span.items() if name != "from"}, False),
    "without-to": (lambda span: {name: value for name, value in span.items() if name != "to"}, False),
    "another-member": (lambda span: {**span, "count": 3}, False),
    "a-source-that-is-no-identifier": (lambda span: {**span, "source": "Git"}, False),
    "an-empty-end": (lambda span: {**span, "from": ""}, False),
    "an-end-that-is-no-text": (lambda span: {**span, "to": 3}, False),
    "no-object": (lambda span: [span["source"], span["from"], span["to"]], False),
    "null": (lambda span: None, False),
}


@pytest.mark.parametrize("name", SPAN_SHAPES)
def test_the_schema_closes_the_span_of_an_element(name):
    """Since 3.7: ``span`` holds the source and the two ends and nothing else. The faults stand at the span."""
    alter, accepted = SPAN_SHAPES[name]
    manifest = span_example()
    realisation = manifest["changes"][0]["realisation"]
    realisation["span"] = alter(realisation["span"])
    errors = list(validator("changes.schema.json").iter_errors(manifest))
    assert (not errors) == accepted
    assert all(list(error.absolute_path)[:4] == ["changes", 0, "realisation", "span"] for error in errors)


def test_a_manifest_of_3_7_alone_may_hold_a_span():
    """A manifest of 3.4 to 3.6 closes the element without ``span``, so the member is refused at its place. One of 3.0
    to 3.3 leaves the shape open; there the reader refuses the member (``tests/test_elements.py``). A type that the
    engine declares may have a member of that name in every version."""
    switch = first_change(authored_manifest(), realisation={"type": "engine_switch", "switch": "RC-1", "span": "x"})
    for version, refused in (*((version, False) for version in ("3.0", "3.1", "3.2", "3.3", "3.7")),
                             *((version, True) for version in ("3.4", "3.5", "3.6"))):
        manifest = {**span_example(), "contract_version": version}
        places = [list(error.absolute_path) for error in validator("changes.schema.json").iter_errors(manifest)]
        assert places == [["changes", number, "realisation", "span"] for number in range(3) if refused], version
        for change in manifest["changes"]:
            del change["realisation"]["span"]
        assert not list(validator("changes.schema.json").iter_errors(manifest)), version
        assert not list(validator("changes.schema.json").iter_errors({**switch, "contract_version": version})), version


# --- the consistency of the pack ----------------------------------------------------
#
# Each check is a function of a pack folder and, for the codes, the folder of the package, so that it runs on the
# published pack, where it finds nothing, and on a copy with one item injected, where it finds that item.


def index_cases(pack: Path) -> list[dict]:
    return json.loads((pack / "examples" / "index.json").read_text("utf-8"))["cases"]


def diagnostic_codes(pack: Path) -> list[str]:
    """The codes of the table of the section Diagnostics of the pack's README."""
    table = (pack / "README.md").read_text("utf-8").split("\n## Diagnostics\n")[1].split("\n## ")[0]
    return re.findall(r"^\| `([a-z][a-z0-9_]*)` \|", table, re.MULTILINE)


def given_codes(package: Path) -> set[str]:
    """Every text constant of every module below ``package``, the engines included."""
    found = set()
    for path in sorted(package.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text("utf-8"), filename=str(path))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.add(node.value)
    return found


def unbacked_codes(pack: Path, package: Path) -> list[str]:
    """The diagnostic codes that no module of the package gives and no case that is not accepted names."""
    shown = {example.get("diagnostic") for example in index_cases(pack) if example["expected"] != "accept"}
    given = given_codes(package)
    return [code for code in diagnostic_codes(pack) if code not in given and code not in shown]


def document_types(pack: Path) -> list[str]:
    """The ``const`` and ``enum`` values of every member ``document`` of the schemas of the pack."""
    found = []

    def walk(node):
        if isinstance(node, dict):
            member = (node.get("properties") or {}).get("document") if isinstance(node.get("properties"), dict) \
                else None
            if isinstance(member, dict):
                found.extend([member["const"]] if "const" in member else member.get("enum", []))
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for path in sorted((pack / "schemas").glob("*.schema.json")):
        walk(json.loads(path.read_text("utf-8")))
    return list(dict.fromkeys(found))


def types_without_example(pack: Path) -> list[str]:
    """The document types of the schemas of which no case lists a document."""
    shown = set()
    for example in index_cases(pack):
        for document in example["documents"]:
            try:
                value = json.loads((pack / "examples" / document["path"]).read_text("utf-8"))
            except ValueError:  # a case whose file is no JSON shows no type
                continue
            if isinstance(value, dict):
                shown.add(value.get("document"))
    return [name for name in document_types(pack) if name not in shown]


def profiles_without_example(pack: Path) -> list[str]:
    """The realisation profiles of the changes contract, its headings ``## ... profile``, whose section no case
    cites in its rules."""
    text = (pack / "changes.md").read_text("utf-8")
    cited = {rule.partition("#")[2] for example in index_cases(pack) for rule in example["rules"]
             if rule.startswith("changes.md#")}
    return [heading for heading in re.findall(r"^## (.+ profile)$", text, re.MULTILINE)
            if not anchors(f"## {heading}") <= cited]


def test_every_code_type_and_profile_of_the_pack_is_backed():
    """Every diagnostic code has a module of the package that gives it or a case that is not accepted, every
    document type of the schemas a listed document, and every realisation profile a case that cites it."""
    assert len(diagnostic_codes(PACK)) >= 40 and "invalid_model_point_table" in diagnostic_codes(PACK)
    assert unbacked_codes(PACK, PACKAGE) == []
    assert set(document_types(PACK)) == {
        "run_request", "run_response", "model_point_tables", "change_manifest", "compare_request", "compare_result",
        "signature_table", "breakdown_result", "walk_result", "search_result", "isolation_result", "element_order",
        "run_record"}
    assert types_without_example(PACK) == []
    assert len(re.findall(r"^## (.+ profile)$", (PACK / "changes.md").read_text("utf-8"), re.MULTILINE)) == 3
    assert profiles_without_example(PACK) == []


def pack_copy(tmp_path: Path) -> Path:
    copy = tmp_path / "v3"
    shutil.copytree(PACK, copy)
    return copy


def test_the_pack_test_finds_a_code_without_reader_or_example(tmp_path):
    pack = pack_copy(tmp_path)
    readme = pack / "README.md"
    row = "| `walk_mismatch` |"
    text = readme.read_text("utf-8")
    end = text.index("\n", text.index(row))
    readme.write_text(text[:end] + "\n| `invented_code` | No module gives it and no case names it. |" + text[end:],
                      "utf-8")
    assert unbacked_codes(pack, PACKAGE) == ["invented_code"]
    # The rejected example is what backs invalid_model_point_table: without its case the code is found.
    index = pack / "examples" / "index.json"
    data = json.loads(index.read_text("utf-8"))
    data["cases"] = [example for example in data["cases"] if example["id"] != "invalid-model-point-table"]
    index.write_text(json.dumps(data), "utf-8")
    assert unbacked_codes(pack, PACKAGE) == ["invalid_model_point_table", "invented_code"]


def test_the_pack_test_finds_a_document_type_without_example(tmp_path):
    pack = pack_copy(tmp_path)
    schema = pack / "schemas" / "compare.schema.json"
    data = json.loads(schema.read_text("utf-8"))
    data["$defs"]["invented_result"] = {"type": "object", "additionalProperties": False,
                                        "properties": {"document": {"const": "invented_result"}}}
    schema.write_text(json.dumps(data), "utf-8")
    assert types_without_example(pack) == ["invented_result"]


def test_the_pack_test_finds_a_profile_without_example(tmp_path):
    pack = pack_copy(tmp_path)
    changes = pack / "changes.md"
    changes.write_text(changes.read_text("utf-8") + "\n## Invented profile\n\nA profile no case shows.\n", "utf-8")
    assert profiles_without_example(pack) == ["Invented profile"]
    # The element example is what shows the revision-element profile: without its case the profile is found.
    index = pack / "examples" / "index.json"
    data = json.loads(index.read_text("utf-8"))
    data["cases"] = [example for example in data["cases"] if example["id"] != "element-manifest"]
    index.write_text(json.dumps(data), "utf-8")
    assert profiles_without_example(pack) == ["Revision-element profile", "Invented profile"]


# --- index --------------------------------------------------------------------------


def test_index_names_every_case_once_and_completely():
    index = json.loads((EXAMPLES / "index.json").read_text("utf-8"))
    assert index["contract_version"] == "3.0"
    assert len(case_ids()) == len(set(case_ids()))
    for example in cases():
        assert example["expected"] in {"accept", "reject", "failed", "error", "incompatible"}, example["id"]
        assert example["shows"] and example["rules"] and example["matrix_rows"], example["id"]
        assert example["documents"] or example["exports"], example["id"]
        if example["expected"] == "reject":
            assert example["level"] in FILE_LEVELS | {"semantic"}, example["id"]
            assert ("failing" in example) == (example["level"] in FILE_LEVELS), example["id"]
        else:
            assert "level" not in example and "failing" not in example, example["id"]
        if example["expected"] != "accept":
            assert re.fullmatch(r"[a-z][a-z0-9_]*", example["diagnostic"]), example["id"]
            assert f"`{example['diagnostic']}`" in (PACK / "README.md").read_text("utf-8")
        for path in [d["path"] for d in example["documents"]] + example["exports"] + example.get("tables", []):
            assert path.startswith("negative/" + example["id"] + "/") == (
                example["expected"] != "accept"), path


def test_index_covers_every_matrix_row():
    readme = (PACK / "README.md").read_text("utf-8")
    covered: dict[str, set[str]] = {}
    for example in cases():
        assert set(example["matrix_rows"]) <= MATRIX_ROWS, example["id"]
        for row in example["matrix_rows"]:
            covered.setdefault(row, set()).add(example["expected"])
    assert set(covered) == MATRIX_ROWS
    for row in MATRIX_ROWS:
        assert f"| `{row}` |" in readme, row
        assert EXPECTED_BY_ROW.get(row, "accept") in covered[row], row


def test_index_lists_every_example_folder_and_file():
    listed = {path for example in cases()
              for path in [d["path"] for d in example["documents"]] + example["exports"] + example.get("tables", [])}
    for path in listed:
        assert (EXAMPLES / path).is_file(), path
    negative = {p.name for p in (EXAMPLES / "negative").iterdir()}
    assert negative == {c["id"] for c in cases() if c["expected"] != "accept"}
    # Every JSON and CSV file belongs to a case, except the release inputs that
    # artifact references point to.
    for path in EXAMPLES.rglob("*"):
        relative = path.relative_to(EXAMPLES).as_posix()
        if (path.is_file() and path.suffix in {".json", ".csv"} and relative != "index.json"
                and "/release/" not in relative):
            assert relative in listed, relative


def test_index_rules_point_to_existing_sections():
    sections = {name: anchors((PACK / name).read_text("utf-8")) for name in TEXT_FILES}
    for example in cases():
        for rule in example["rules"]:
            name, _, anchor = rule.partition("#")
            assert anchor in sections[name], f"{example['id']}: {rule}"


def test_readme_capability_map_names_existing_cases_and_sections():
    readme = (PACK / "README.md").read_text("utf-8")
    table = readme.split("## Capability map")[1].split("## Examples")[0]
    rows = [line for line in table.splitlines() if line.startswith("| ") and "---" not in line][1:]
    assert [row.split("|")[1].strip() for row in rows] == [
        "Stage identity", "Subset runs", "Per-model-point export", "Parameter diff", "Signature table",
        "Derived manifest", "Walk", "Search", "Model point tables", "Breakdown", "Elements of a revision", "Isolation"]
    numbers = ['Zero', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven',
               'Twelve']
    assert f"{numbers[len(rows)]} capabilities must be" in readme
    sections = {name: anchors((PACK / name).read_text("utf-8")) for name in TEXT_FILES}
    for row in rows:
        _, _, specified, examples, _ = row.split("|")
        links = re.findall(r"\]\(([^)#]*)#([^)]+)\)", specified)
        assert links, row
        for name, anchor in links:
            assert anchor in sections[name or "README.md"], f"{name}#{anchor}"
        named = re.findall(r"`([^`]+)`", examples)
        assert named and set(named) <= set(case_ids()), row


# --- examples against the schemas ---------------------------------------------------


@pytest.mark.parametrize("case_id", case_ids())
def test_example_documents_match_their_expected_outcome(case_id):
    example = case(case_id)
    level, failing = example.get("level"), example.get("failing")
    for document in example["documents"]:
        path = EXAMPLES / document["path"]
        if level == "parse" and document["path"] == failing:
            with pytest.raises(ValueError):
                strict_json(path)
            continue
        errors = list(validator(document["schema"]).iter_errors(strict_json(path)))
        if level == "schema" and document["path"] == failing:
            assert errors, f"{document['path']} must violate {document['schema']}"
        else:
            assert not errors, f"{document['path']}: {errors[0].message}"
    if level in {"schema", "parse"}:
        assert failing in [d["path"] for d in example["documents"]]


@pytest.mark.parametrize("version,case_id", [(version, c["id"]) for version, pack in EARLIER_PACKS.items()
                                             for c in json.loads((pack / "examples" / "index.json")
                                                                 .read_text("utf-8"))["cases"]])
def test_the_earlier_examples_still_match_their_outcome_under_their_own_schemas(version, case_id):
    """The 1.0 and 2.0 packs stay as published: their documents validate, or fail, under the
    schemas of their own version, the schemas the tool reads a 1.0 or 2.0 document with."""
    pack = EARLIER_PACKS[version]
    examples = pack / "examples"
    example = next(c for c in json.loads((examples / "index.json").read_text("utf-8"))["cases"]
                   if c["id"] == case_id)
    assert load_schemas(version) == {path.name: json.loads(path.read_text("utf-8"))
                                     for path in (pack / "schemas").iterdir()}
    level, failing = example.get("level"), example.get("failing")
    for document in example["documents"]:
        path = examples / document["path"]
        if level == "parse" and document["path"] == failing:
            continue
        value = strict_json(path)
        errors = list(validator(document["schema"], version).iter_errors(value))
        if level == "schema" and document["path"] == failing:
            assert errors, document["path"]
        else:
            assert not errors, f"{document['path']}: {errors[0].message}"
            assert value.get("contract_version", version) == version


def test_each_version_has_its_own_schemas():
    """A document of 1.0, 2.0, or 3.0 passes the schemas of its own version and fails those of
    the two others; a document of 3.1 passes the schemas of 3.0, which are its own."""
    versions = ("1.0", "2.0", "3.0")
    for version in versions:
        pack = ROOT / "contracts" / f"v{version[0]}"
        request = strict_json(pack / "examples" / "reference" / "full-run.request.json")
        assert request["contract_version"] == version
        assert not list(validator("run.schema.json", version).iter_errors(request))
        for other in versions:
            if other != version:
                assert list(validator("run.schema.json", other).iter_errors(request)), (version, other)
    # Versions 3.1 to 3.7 are minor versions of the pack of 3.0: its schemas read all eight, the earlier
    # packs none.
    for minor in ("3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "3.7"):
        request = {**strict_json(ROOT / "contracts" / "v3" / "examples" / "reference" / "full-run.request.json"),
                   "contract_version": minor}
        for reader in ("3.0", "3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "3.7"):
            assert not list(validator("run.schema.json", reader).iter_errors(request)), (minor, reader)
        for other in ("1.0", "2.0"):
            assert list(validator("run.schema.json", other).iter_errors(request)), (minor, other)


# What a document of 3.7 may hold and one of 3.6 may not: per schema and place of the member (``*`` is any entry of a
# list) the versions that the schema names to refuse it.
MEMBERS_OF_3_7 = {
    ("changes.schema.json", ("changes", "*", "realisation", "span")): ["3.4", "3.5", "3.6"],
}
# What a document of 3.6 may hold and one of 3.7 may not: per schema, place, and keyword of the rule that refuses it the
# versions that the schema names for the rule, and whether a value at the place breaks it. Apart from these two lists
# 3.7 is 3.6 to every schema, which the next two tests check; a further member or rule of 3.7 joins them.
RULES_OF_3_7 = {
    ("run.schema.json", ("left_out",), "uniqueItems"): (
        ["3.7"], lambda entries: any(entries.count(entry) > 1 for entry in entries)),
    ("localise.schema.json", ("without", "*", "reproduces"), "const"): (["3.7"], bool),
    ("localise.schema.json", ("without_groups", "*", "reproduces"), "const"): (["3.7"], bool),
}


def test_every_schema_that_compares_the_version_treats_3_7_as_3_6():
    """Contract 3.7 changes what ends a run and what a run may select, and no document type: wherever a schema names
    versions, one or several, it names both or neither, but for the members of ``MEMBERS_OF_3_7`` and the rules of
    ``RULES_OF_3_7``."""
    def compared(node):
        if isinstance(node, dict):
            for name, value in node.items():
                if name == "contract_version" and {"enum", "const"} & set(value):
                    yield value.get("enum", [value.get("const")])
                else:
                    yield from compared(value)
        elif isinstance(node, list):
            for value in node:
                yield from compared(value)

    known = [(schema_name, versions) for (schema_name, _), versions in MEMBERS_OF_3_7.items()]
    known += [(schema_name, versions) for (schema_name, *_), (versions, _) in RULES_OF_3_7.items()]
    for name, schema in load_schemas().items():
        lists = list(compared(schema))
        # No version stands in the schema outside the lists found.
        assert (SCHEMAS / name).read_text("utf-8").count('"3.') == sum(map(len, lists)), name
        apart = [versions for versions in lists if ("3.6" in versions) != ("3.7" in versions)]
        assert sorted(apart) == sorted(versions for schema_name, versions in known if schema_name == name), name


def test_a_document_of_3_7_is_refused_exactly_when_the_same_one_of_3_6_is():
    """Every example of the pack, as it is and with each alteration of ``altered`` at each of its places, has the same
    faults under 3.6 and under 3.7, but for the members of ``MEMBERS_OF_3_7`` and the rules of ``RULES_OF_3_7``: 3.6
    refuses each member at its place, and 3.7 never does; 3.7 finds each broken rule, and 3.6 never does. The entries of
    a list count as one place, so each alteration is tried once per document type, place, and type of realisation."""
    def values(value, place=()):
        """Every value of a document with its place, an object or a list before what it holds."""
        yield place, value
        if isinstance(value, dict):
            for name, held in value.items():
                yield from values(held, (*place, name))
        elif isinstance(value, list):
            for entry in value:
                yield from values(entry, (*place, "*"))

    def altered(value):
        """What is tried at a place: a list with its first entry twice; an object without each of its members, with each
        of its truth values turned, and with a member that no schema names."""
        if isinstance(value, list) and value:
            yield "twice", [*value, value[0]]
        elif isinstance(value, dict):
            for name, held in value.items():
                yield f"without {name}", {other: value[other] for other in value if other != name}
                if isinstance(held, bool):
                    yield f"{name} turned", {**value, name: not held}
            yield "further", {**value, "named_by_no_schema": 1}

    def put(value, content):
        value.clear()
        value.extend(content) if isinstance(value, list) else value.update(content)

    def faults(document, schema, version):
        """The faults of a document but for two sorts: the places of those that forbid a member as such, whatever its
        value, and the rules of ``RULES_OF_3_7`` that it breaks."""
        def place(error):
            return tuple("*" if isinstance(step, int) else step for step in error.absolute_path)

        found, forbidden, broken = [], set(), set()
        for error in validator(schema).iter_errors({**document, "contract_version": version}):
            # A schema of several types says of a document that it is of none of them, and why in the context.
            rules = {(schema, place(reason), reason.validator) for reason in (error, *error.context)}
            rules &= set(RULES_OF_3_7)
            if error.schema == {"not": {}}:
                forbidden.add(place(error))
            elif rules:
                broken |= rules
            else:
                found.append((str(error.absolute_path), error.message.replace("3.7", "3.6")))
        return sorted(found), forbidden, broken

    def compared(document, schema):
        """The faults under 3.6, which are those under 3.7 but for the members of 3.7 that the document holds and the
        rules of 3.7 that it breaks."""
        (under_3_6, forbidden, kept), under_3_7 = (faults(document, schema, version) for version in ("3.6", "3.7"))
        held = list(values(document))
        new = {place for name, place in MEMBERS_OF_3_7 if name == schema} & {place for place, _ in held}
        broken = {(name, at, keyword) for (name, at, keyword), (_, breaks) in RULES_OF_3_7.items()
                  if name == schema and any(breaks(value) for place, value in held if place == at)}
        shown.update((schema, place) for place in new)
        shown.update(broken)
        assert (under_3_6, forbidden - new, broken) == under_3_7 and new <= forbidden and not kept, (path, new, broken)
        return under_3_6

    schemas = {document["path"]: document["schema"] for example in cases() if example.get("level") != "parse"
               for document in example["documents"]}
    seen, shown, refused = set(), set(), 0
    for path, schema in schemas.items():
        document = strict_json(EXAMPLES / path)
        compared(document, schema)
        for place, value in values(document):
            realisation = str(value.get("type")) if isinstance(value, dict) else None
            for what, content in list(altered(value)):
                alteration = (document.get("document"), place, realisation, what)
                if alteration in seen:
                    continue
                seen.add(alteration)
                before = value.copy()
                put(value, content)
                refused += bool(compared(document, schema))
                put(value, before)
    assert refused > 500 and shown == set(MEMBERS_OF_3_7) | set(RULES_OF_3_7)


def test_schema_level_cases_exist():
    levels = [c.get("level") for c in cases()]
    assert levels.count("schema") >= 3 and levels.count("parse") >= 1
    assert levels.count("export_format") >= 1 and levels.count("semantic") >= 5


# A case that fails to parse names no artifact whose bytes could be checked.
@pytest.mark.parametrize("case_id", [c["id"] for c in cases() if c.get("level") != "parse"])
def test_artifact_hashes_match_the_stored_bytes(case_id):
    example = case(case_id)
    states = artifact_states(example)
    wrong = {"artifact_missing": "missing", "artifact_hash_mismatch": "mismatch"}.get(
        example.get("diagnostic"))
    if wrong:
        assert [state for _, state in states].count(wrong) == 1, states
        states = [s for s in states if s[1] != wrong]
    assert all(state == "ok" for _, state in states), states


def test_examples_reference_at_least_one_artifact_of_each_kind():
    reference = [name for name, _ in artifact_states(case("compare-result"))
                 + artifact_states(case("change-manifest"))]
    assert any(name.endswith(".patch") for name in reference)
    assert any(name.endswith(".results.csv") for name in reference)
    assert any("release/" in name for name in reference)
    assert artifact_states(case("opaque-identity"))  # the record and the export still hash


# --- exports ------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "0", "1", "-380", "0.995", "26.0228", "1e-7", "0.0000001", "1.5e300", "120000", "-0.5"])
def test_number_format_accepts(text):
    assert is_profile_number(text)


@pytest.mark.parametrize("text", [
    "", "NaN", "nan", "inf", "-Infinity", "+1", "01", "1.", ".5", "1.0", "0.50", "1,5",
    "1 000", "1e+7", "1E7", "1e07", "0.10000000000000001", "1e999", "0x10", "-0", "0e5", "-0e5"])
def test_number_format_rejects(text):
    assert not is_profile_number(text)


@pytest.mark.parametrize("text", [
    "0", "-0", "007", "1.50", "1.0", "0.50", "1e+7", "1E7", "1e07", "1E-07", "0e5",
    "0.10000000000000001", "-380", "0.995", "1e-7", "1.5e300"])
def test_reader_grammar_accepts(text):
    assert is_readable_number(text)


@pytest.mark.parametrize("text", [
    "", "NaN", "nan", "inf", "-Infinity", "+1", "1,5", "1 000", "1.000,5", "1'000", "0x10",
    "1.", ".5", "1e", "1e999", "-1e999", " 1", "1e1.5"])
def test_reader_grammar_rejects(text):
    assert not is_readable_number(text)


@pytest.mark.parametrize("text", [
    "0", "1", "-380", "0.995", "26.0228", "1e-7", "0.0000001", "1.5e300", "120000", "-0.5"])
def test_writer_form_is_readable(text):
    assert is_profile_number(text) and is_readable_number(text)


def test_reader_grammar_for_periods():
    assert all(READER_INTEGER.fullmatch(t) for t in ("0", "-0", "007", "-3", "144"))
    assert not any(READER_INTEGER.fullmatch(t) for t in ("", "+1", "1.0", "1e2", "0x10"))


@pytest.mark.parametrize("text, valid", [
    ("0", True), ("144", True), ("-3", True), ("-0", False), ("01", False), ("1.0", False)])
def test_period_format(text, valid):
    assert bool(INTEGER.fullmatch(text)) == valid


def test_parameter_inventories_are_ordered_by_name():
    records = [EXAMPLES / d["path"] for c in cases() for d in c["documents"]
               if d["schema"] == "run-record.schema.json"]
    assert len(set(records)) >= 4
    for path in set(records):
        names = [p["name"] for p in json.loads(path.read_text("utf-8"))["parameters"]]
        assert names == sorted(names) and len(names) == len(set(names)), path


@pytest.mark.parametrize("case_id", [c["id"] for c in cases() if c["exports"]])
def test_export_numbers_follow_the_csv_profile(case_id):
    example = case(case_id)
    for export in example["exports"]:
        if example.get("level") == "export_format" and export == example["failing"]:
            # A rejection must hold for a reader, so the tolerant grammar decides.
            errors = export_errors(EXAMPLES / export, is_readable_number, READER_INTEGER)
            assert errors, f"{export} must be unreadable under the reader grammar"
        else:
            errors = export_errors(EXAMPLES / export)  # the pack's own exports: writer form
            assert not errors, f"{export}: {errors}"


@pytest.mark.parametrize("case_id", [c["id"] for c in cases() if c["expected"] == "accept"])
def test_accepted_exports_agree_with_their_responses(case_id):
    """The valid bundles are internally consistent; this is a check of the examples only. A response of a run that
    did not succeed, such as a subset run of the example of an isolation, holds no export."""
    for document in case(case_id)["documents"]:
        response = json.loads((EXAMPLES / document["path"]).read_text("utf-8"))
        if response.get("document") != "run_response" or response["outcome"] != "succeeded":
            continue
        path = (EXAMPLES / document["path"]).parent / response["export"]["artifact"]["path"]
        rows = export_rows(path)
        assert rows[0] == ["model_point_id", "period"] + [q["name"] for q in response["quantities"]]
        expected = [(point["model_point_id"], str(period)) for point in response["model_points"]
                    for period in range(point["first_period"], point["last_period"] + 1)]
        assert [(row[0], row[1]) for row in rows[1:]] == expected
        assert response["export"]["data_rows"] == len(expected)


def test_domain_reference_declares_the_eleven_quantities_in_export_order():
    text = (PACK / "domain" / "liability_cashflow.md").read_text("utf-8")
    declared = re.findall(r"^\| \d+ \| `([^`]+)` \| `([A-Za-z]+)` \|", text, re.MULTILINE)
    response = json.loads((EXAMPLES / "reference" / "full-run.response.json").read_text("utf-8"))
    assert len(declared) == 11
    # The reference full run exports every quantity but the calculatory costs.
    exported = [d for d in declared if d[0] != "kalkulatorische Kosten"]
    assert exported == [(q["name"], q["unit"]) for q in response["quantities"]]
    assert f"`{response['time_basis']['id']}`" in text


def domain_quantities() -> list[str]:
    text = (PACK / "domain" / "liability_cashflow.md").read_text("utf-8")
    return re.findall(r"^\| \d+ \| `([^`]+)` \|", text, re.MULTILINE)


def test_every_response_declares_domain_quantities_in_domain_order():
    """A run may export a subset; the opaque-identity example shows a proper one."""
    domain = domain_quantities()
    sizes = {}
    for example in cases():
        if example["expected"] != "accept":
            continue
        for document in example["documents"]:
            response = json.loads((EXAMPLES / document["path"]).read_text("utf-8"))
            if response.get("document") != "run_response" or response["outcome"] != "succeeded":
                continue
            names = [q["name"] for q in response["quantities"]]
            assert names and set(names) <= set(domain), document["path"]
            assert names == [n for n in domain if n in names], document["path"]
            sizes[document["path"]] = len(names)
    assert sizes["opaque-identity/response.json"] < len(domain)
    # The reference model does not export the calculatory costs yet.
    assert sizes["reference/full-run.response.json"] == len(domain) - 1


def test_domain_reference_declares_selection_independence():
    text = (PACK / "domain" / "liability_cashflow.md").read_text("utf-8")
    assert "selection-independence" in anchors(text)
    assert "is declared by the domain reference of the stage" in (PACK / "run.md").read_text("utf-8")


# --- tolerance ----------------------------------------------------------------------


def test_reference_comparison_uses_a_derived_profile_per_quantity():
    request = json.loads((EXAMPLES / "reference" / "compare.request.json").read_text("utf-8"))
    result = json.loads((EXAMPLES / "reference" / "compare.result.json").read_text("utf-8"))
    profile = request["tolerance"]["per_quantity"]
    assert set(request["tolerance"]) == {"per_quantity"}
    assert result["tolerance"] == request["tolerance"]
    assert set(profile) <= {q["name"] for q in result["quantities"]}
    assert all(entry["derivation"] for entry in profile.values())
    # Upper and lower bounds are set separately, and at least one entry is asymmetric.
    assert any(entry["upper"] != entry["lower"] for entry in profile.values())
    # A quantity without an entry is compared exactly and shows up as a deviation.
    assert "Anzahl Verträge" not in profile
    assert "Anzahl Verträge" in {d["quantity"] for d in deviation_file(folder_of("reference"), result)}


def folder_of(name: str) -> Path:
    return EXAMPLES / name


def deviation_file(folder: Path, result: dict) -> list[dict]:
    """The rows of the deviation file a compare result of the pack references, read as text."""
    rows = export_rows(folder / result["deviations"]["path"])
    assert rows[0] == ["model_point_id", "period", "quantity", "left", "right"]
    return [{"model_point_id": row[0], "period": int(row[1]), "quantity": row[2], "left": float(row[3]),
             "right": float(row[4])} for row in rows[1:]]


def test_reference_deviation_list_follows_the_tolerance_rule():
    """Recompute the deviation list of the reference example from its two exports."""
    folder = EXAMPLES / "reference"
    request = json.loads((folder / "compare.request.json").read_text("utf-8"))
    result = json.loads((folder / "compare.result.json").read_text("utf-8"))
    profile = request["tolerance"]["per_quantity"]

    def coordinates(name):
        rows = export_rows(folder / name)
        return {(row[0], int(row[1]), quantity): float(value)
                for row in rows[1:] for quantity, value in zip(rows[0][2:], row[2:])}

    left, right = coordinates("full-run.results.csv"), coordinates("subset-run.results.csv")
    common = sorted(set(left) & set(right))
    expected = [key for key in common
                if deviates(left[key], right[key], profile.get(key[2], {"upper": EXACT, "lower": EXACT}))]
    deviations = deviation_file(folder, result)
    listed = [(d["model_point_id"], d["period"], d["quantity"]) for d in deviations]
    assert sorted(listed) == expected
    assert result["compared_coordinates"] == len(common)
    for d in deviations:
        key = (d["model_point_id"], d["period"], d["quantity"])
        assert (d["left"], d["right"]) == (left[key], right[key])
    # The two boundary cases of the example lie exactly on their bounds.
    cost = ("MP-0001", 0, "Kosten 2. Ordnung ohne Provisionen")
    assert right[cost] - left[cost] == profile[cost[2]]["upper"]["abs_tol"] and cost not in expected
    # Exchanging the sides exchanges the bounds: the same pair then deviates.
    assert deviates(right[cost], left[cost], profile[cost[2]])
    # Rounding to the defined places removes a difference beyond the cent.
    commission = ("MP-0002", 145, "Provisionen")
    assert left[commission] != right[commission] and commission not in expected
    assert profile["Provisionen"]["decimals"] == 2


@pytest.mark.parametrize("value, decimals, expected", [
    (0.125, 2, 0.13), (-0.125, 2, -0.13), (2.675, 2, 2.68), (0.6972, 2, 0.7), (0.6949, 2, 0.69),
    (0.6951, 2, 0.7), (1234.5, 0, 1235.0), (0.1 + 0.2, 15, 0.3)])
def test_rounding_is_commercial_on_the_written_decimal(value, decimals, expected):
    assert rounded(value, decimals) == expected


@pytest.mark.parametrize("per_quantity, valid", [
    ({}, True),
    ({"Anzahl Verträge": {"upper": EXACT, "lower": EXACT}}, True),
    ({"Anzahl Verträge": {"upper": {"abs_tol": 0.1, "rel_tol": 0}, "lower": EXACT, "derivation": "x"}}, True),
    ({"Anzahl Verträge": {"upper": {"abs_tol": 0.1, "rel_tol": 0}, "lower": EXACT}}, False),
    ({"Anzahl Verträge": {"upper": EXACT, "lower": {"abs_tol": 0, "rel_tol": 1e-9}}}, False),
    ({"Anzahl Verträge": {"upper": {"abs_tol": 0.1, "rel_tol": 0}, "lower": EXACT, "derivation": ""}}, False),
    ({"Anzahl Verträge": {"decimals": 2, "upper": EXACT, "lower": EXACT, "derivation": "x"}}, True),
    ({"Anzahl Verträge": {"decimals": 2, "upper": EXACT, "lower": EXACT}}, False),
    ({"Anzahl Verträge": {"decimals": -1, "upper": EXACT, "lower": EXACT, "derivation": "x"}}, False),
    ({"Anzahl Verträge": {"decimals": 2.5, "upper": EXACT, "lower": EXACT, "derivation": "x"}}, False),
    ({"Anzahl Verträge": {"upper": EXACT}}, False),
    ({"Anzahl Verträge": {"upper": {"abs_tol": 0.1}, "lower": EXACT, "derivation": "x"}}, False),
    ({"Anzahl Verträge": {"upper": {"abs_tol": -0.1, "rel_tol": 0}, "lower": EXACT, "derivation": "x"}}, False),
    ({"Anzahl Verträge": {"upper": EXACT, "lower": EXACT, "extra": 1}}, False),
    ({"Anzahl Verträge": {"abs_tol": 0.1, "rel_tol": 0}}, False),
    ({"": {"upper": EXACT, "lower": EXACT}}, False),
])
def test_tolerance_profile_schema(per_quantity, valid):
    request = json.loads((EXAMPLES / "reference" / "compare.request.json").read_text("utf-8"))
    request["tolerance"] = {"per_quantity": per_quantity}
    errors = list(validator("compare.schema.json").iter_errors(request))
    assert (not errors) == valid, errors[:1]


@pytest.mark.parametrize("tolerance", [
    {}, {"abs_tol": 0, "rel_tol": 0}, {"abs_tol": 0.5, "rel_tol": 0.001, "per_quantity": {}}])
def test_there_is_no_general_tolerance(tolerance):
    request = json.loads((EXAMPLES / "reference" / "compare.request.json").read_text("utf-8"))
    request["tolerance"] = tolerance
    assert list(validator("compare.schema.json").iter_errors(request))

# --- neutrality ---------------------------------------------------------------------


def test_contract_pack_names_no_engine_or_language():
    """No file of the pack names the engine of the tool or its language by these names. The example of an isolation,
    computed by the reference model, keeps the paths of the model's files, the log message of its revision, and the
    message of a failed model point, and names its engine version by a neutral value (contracts/v3/README.md)."""
    files = [p for p in (ROOT / "contracts").rglob("*") if p.is_file()]
    assert len(files) > 50
    for path in files:
        name = path.relative_to(ROOT).as_posix()
        assert not ENGINE_NAMES.search(name), name
        match = ENGINE_NAMES.search(path.read_bytes().decode("utf-8"))
        assert not match, f"{name}: {match.group(0)}"

# --- packaging ----------------------------------------------------------------------


def test_the_checkout_reads_its_own_pack():
    assert documents.CONTRACTS == ROOT / "contracts"


def test_the_wheel_carries_the_pack_and_reads_its_schemas_outside_a_checkout(tmp_path):
    """The wheel holds every tracked file of ``contracts/`` as ``degelmann/deltarecon/contracts``, byte
    for byte, and nothing else there; unpacked outside the checkout, the module reads its schemas from that copy."""
    wheel = Path(next(WheelBuilder(str(ROOT)).build(directory=str(tmp_path / "dist"), versions=["standard"])))
    packaged = "degelmann/deltarecon/contracts/"
    with zipfile.ZipFile(wheel) as archive:
        carried = {name[len(packaged):]: archive.read(name) for name in archive.namelist()
                   if name.startswith(packaged)}
        archive.extractall(tmp_path / "unpacked")
    # The published pack is the tracked files, so a stray file in the working tree is found, not shipped.
    with Repo(str(ROOT)) as repo:
        tracked = [path.decode("utf-8") for path in repo.open_index() if path.startswith(b"contracts/")]
    published = {path.removeprefix("contracts/"): (ROOT / path).read_bytes() for path in tracked}
    assert carried == published
    probe = (
        "import json, sys; sys.path.insert(0, sys.argv[1]);"
        "from degelmann.deltarecon import documents as d;"
        "print(d.CONTRACTS);"
        "print(json.dumps(d.schema_errors(json.loads(open(sys.argv[2], encoding='utf-8').read()), d.RUN_REQUEST)))")
    example = EXAMPLES / "reference" / "full-run.request.json"
    result = subprocess.run([sys.executable, "-I", "-c", probe, str(tmp_path / "unpacked"), str(example)],
                            cwd=tmp_path, capture_output=True, text=True, check=True)
    folder, errors = result.stdout.splitlines()
    assert Path(folder) == (tmp_path / "unpacked" / "degelmann" / "deltarecon" / "contracts").resolve()
    assert json.loads(errors) == []


def test_the_wheel_carries_the_tolerance_profile_and_the_demo_reads_it_outside_a_checkout(tmp_path):
    """The wheel holds ``profiles/tolerance-bruttobeitrag.json`` as ``degelmann/deltarecon/profiles``, byte for
    byte; unpacked outside the checkout, the guided quick start reads that copy."""
    wheel = Path(next(WheelBuilder(str(ROOT)).build(directory=str(tmp_path / "dist"), versions=["standard"])))
    name = "tolerance-bruttobeitrag.json"
    with zipfile.ZipFile(wheel) as archive:
        carried = archive.read(f"degelmann/deltarecon/profiles/{name}")
        archive.extractall(tmp_path / "unpacked")
    assert carried == (ROOT / "profiles" / name).read_bytes()
    probe = ("import sys; sys.path.insert(0, sys.argv[1]);"
             "from degelmann.deltarecon import quickstart as q; print(q.profile_path())")
    result = subprocess.run([sys.executable, "-I", "-c", probe, str(tmp_path / "unpacked")],
                            cwd=tmp_path, capture_output=True, text=True, check=True)
    assert Path(result.stdout.strip()) == (tmp_path / "unpacked" / "degelmann" / "deltarecon" / "profiles" / name).resolve()
