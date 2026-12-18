"""Model point tables and the breakdown of a comparison by attribute (``degelmann/deltarecon/attributes.py``).

Both commands run here on a stub engine shaped like OasisLMF: the first table holds locations under a
composite id, and a table of accounts links to it by two keys, with several rows per key. The reference
model's operation is checked on the start commit of the reference chain, on a state with an enabled
revision and a held kind, with text patches, and on a release of another engine version; an element
manifest written under contract 3.3 is checked in ``test_elements.py``. The breakdown of the comparisons
of the search of 2026-10-23 is checked by hand on that local folder, which the repository does not hold.

The reading of a compare record is checked as that of a run record: reader rule 16 on every document
the record lists, rule 17 on its two release identities, in order, and a request or result outside the
record's folder; and under reader rules 14 to 16 of the compare contract, each with its code: a compare
result or deviation file the request does not name, a response that is not the succeeded run of its side,
and a deviating model point that not both responses name, found before the engine is asked for a table.
Further tests cover every fault ``check_tables`` refuses in the tables an engine gives, also a table name,
a column, columns, rows, or links of another type; how the CSV file writes a row of one missing value; the
decimal comparison and the order of the attributes that differ between the sides, and a column whose kind
differs, which is two attributes under contract 3.5; the least text of one decimal value as a range end and
a detail value; the state of an enabled revision with a held kind through ``model-points``; the elements of
a revision in the reference model; the rejection of ``model-points``; an attribute two tables share; and
that the examples of the pack, the element manifest included, are what the tool writes.
"""
from __future__ import annotations

import csv
import dataclasses
import io
import json
import shutil
import tempfile
from pathlib import Path

import pytest

from degelmann.deltarecon import changes as changes_contract
from degelmann.deltarecon.attributes import (BREAKDOWN_RESULT, MODEL_POINT_TABLES, breakdown, model_points, render,
                                             table_bytes)
from degelmann.deltarecon.compare import compare
from degelmann.deltarecon.documents import (CONTRACT_VERSION, Rejection, document_bytes, schema_errors,
                                            sha256_file)
from degelmann.deltarecon.protocol import (LIABILITY_CASHFLOW, ModelPointTable, StageDeclaration, TableColumn,
                                           UsageError)

from conftest import (EXAMPLES, LAPSE_TABLE, POINT_TABLE, REPOSITORIES, START, StubEngine, change, cli, committed,
                      folder_hashes, patch_text, revision_manifest, run_stub, stored, stub_request, text,
                      with_manifest, written_under)

ANZAHL, CASH = "Anzahl Verträge", "Netto-Cashflow"

# The locations: the model point id is composed of the three keys, as an OasisLMF adapter would compose it.
LOCATION = """\
location_id,PortNumber,AccNumber,LocNumber,CountryCode,OccupancyCode,ConstructionCode,BuildingTIV,LocInceptionDate,LocCurrency
1-1-1,1,1,1,US,1050,5000,1000,2020-01-01,USD
1-1-2,1,1,2,US,1050,5000,5500,2020-01-01,USD
1-2-3,1,2,3,US,1100,5050,,2021-06-01,USD
1-2-4,1,2,4,DE,1100,5050,4000,2018-01-01,USD
2-3-5,2,3,5,DE,1050,5000,5000,2019-03-15,USD
2-3-6,2,3,6,DE,1200,5100,6000,2023-09-30,USD
2-4-7,2,4,7,US,1200,5100,7000,2022-02-02,USD
2-5-8,2,5,8,FR,1050,5000,2e3,2022-02-02,USD
"""
# The accounts: several policies per account, and none for the account of 2-5-8.
ACCOUNT = """\
PortNumber,AccNumber,PolNumber,AccPeril,LayerLimit
1,1,P1,WTC,100000
1,1,P2,WW1,200000
1,2,P3,WTC,50000
2,3,P4,WW1,
2,4,P5,QQ1,300000
2,4,P6,WW1,300000
"""
IDS = [line.split(",")[0] for line in LOCATION.splitlines()[1:]]
KINDS = {
    "location": {"location_id": "key", "PortNumber": "key", "AccNumber": "key", "LocNumber": "key",
                 "CountryCode": "category", "OccupancyCode": "category", "ConstructionCode": "category",
                 "BuildingTIV": "number", "LocInceptionDate": "date", "LocCurrency": "category",
                 "YearBuilt": "number"},
    "account": {"PortNumber": "key", "AccNumber": "key", "PolNumber": "key", "AccPeril": "category",
                "LayerLimit": "number"},
}
LINKS = {"account": ("PortNumber", "AccNumber")}
DE = ["1-2-4", "2-3-5", "2-3-6"]


class TableEngine(StubEngine):
    """The stub engine with the operation ``model_point_tables``: the tables ``location.csv`` and
    ``account.csv`` of the state it opens, with the kinds of :data:`KINDS`; a column it declares no kind
    for has the kind ``None``. ``edit`` changes the tables before they are given, to give a faulty one."""

    edit = None

    def __init__(self, workers=None):
        super().__init__()

    def model_point_tables(self, stage, release, enabled, manifest_dir, repositories, hold=frozenset()):
        with self.open(stage, release, enabled, manifest_dir, repositories, hold) as session:
            tables = []
            for name in ("location", "account"):
                path = session.folder / f"{name}.csv"
                if path.is_file():
                    rows = list(csv.reader(io.StringIO(path.read_text("utf-8"), newline="")))
                    tables.append(ModelPointTable(name, tuple(TableColumn(c, KINDS[name].get(c)) for c in rows[0]),
                                                  tuple(tuple(row) for row in rows[1:]), LINKS.get(name, ())))
        return tuple(tables) if self.edit is None else type(self).edit(tuple(tables))


class PlainEngine(StubEngine):
    """The stub engine without the operation, callable with the worker count."""

    def __init__(self, workers=None):
        super().__init__()


def points(bases: dict[str, float] | None = None, ids=IDS) -> str:
    """The ``points.csv`` of the stub: every id with the periods 0 and 1 and base 1, or the base given."""
    return "id,first,last,base\n" + "".join(f"{i},0,1,{(bases or {}).get(i, 1)}\n" for i in ids)


def side(world: Path, name: str, bases=None, ids=IDS, location: str = LOCATION, account: str | None = ACCOUNT,
         engine=None, version: str = CONTRACT_VERSION) -> Path:
    """Run the stub release ``rel-<name>`` with the given tables in the folder ``name``; return the record."""
    folder = world / f"rel-{name}"
    folder.mkdir()
    (folder / "points.csv").write_text(points(bases, ids), "utf-8")
    (folder / "params.csv").write_text((world / "rel" / "params.csv").read_text("utf-8"), "utf-8")
    (folder / "location.csv").write_text(location, "utf-8")
    if account is not None:
        (folder / "account.csv").write_text(account, "utf-8")
    release = {"label": "N", "references": StubEngine.references(folder, f"rel-{name}")}
    result, _ = run_stub(world, stub_request(world, run_id=f"run-{name}", release=release, contract_version=version),
                         engine or TableEngine(), folder=name)
    assert result.outcome == "succeeded", result.response
    return result.record_path


def comparison(world: Path, right_bases=None, per_quantity=None, version: str = CONTRACT_VERSION, **right) -> Path:
    """Compare the base release ``left`` with a release ``right``; return the record of the comparison."""
    side(world, "left", version=version)
    side(world, "right", right_bases, version=version, **right)
    request = {"document": "compare_request", "contract_version": version, "stage": "liability_cashflow",
               "compare_id": "compare-tables"}
    for name in ("left", "right"):
        request[name] = {member: {"path": f"{name}/{file}", "sha256": sha256_file(world / name / file)}
                         for member, file in (("response", "response.json"), ("run_record", "run-record.json"))}
    request["tolerance"] = {"per_quantity": per_quantity or {}}
    path = world / "compare.request.json"
    path.write_bytes(document_bytes(request))
    compared = compare(path)
    assert compared.record_path is not None
    return compared.record_path


def broken_down(world: Path, record: Path, attribute: str | None = None, name: str = "breakdown.json") -> dict:
    result = breakdown(record, world / name, TableEngine(), repositories=world, attribute=attribute)
    document = stored(result.path)
    assert not schema_errors(document, BREAKDOWN_RESULT)
    assert document["contract_version"] == CONTRACT_VERSION == "3.5"
    return document


def lines(entries: list[dict]) -> list[tuple]:
    """The lines as tuples: attribute, points, and the values, the range, and the missing flag."""
    return [(line["attribute"], line["points"], tuple(line.get("values", ())),
             tuple(line["range"].values()) if "range" in line else None, line["missing"]) for line in entries]


# --- CAP-1: the model point tables of a recorded run ------------------------------------------------


def test_model_points_writes_every_table_with_its_kinds_and_links(world):
    record = side(world, "run-tables")
    result = model_points(record, world / "points", TableEngine(), repositories=world)
    folder = world / "points"
    assert sorted(p.name for p in folder.iterdir()) == ["account.csv", "location.csv", "model-points.json",
                                                        "response.json"]
    document = stored(folder / "model-points.json")
    assert not schema_errors(document, MODEL_POINT_TABLES)
    response = stored(record.parent / "response.json")
    assert document["document"] == "model_point_tables" and document["contract_version"] == "3.5"
    for member in ("stage", "run_id", "release", "changes"):
        assert document[member] == response[member]
    # C3: the response is copied under its recorded name and referenced with the hash of its bytes, so a reader
    # finds it from the document; set back to 3.4 without it, the document passes the schema of 3.4.
    assert list(document)[:6] == ["document", "contract_version", "stage", "run_id", "response", "release"]
    assert document["response"] == {"path": "response.json", "sha256": sha256_file(record.parent / "response.json")}
    assert (folder / document["response"]["path"]).read_bytes() == (record.parent / "response.json").read_bytes()
    # Reader rule 23 of run.md: the response it names is the succeeded run whose members the document repeats.
    assert response["outcome"] == "succeeded"
    earlier = {name: value for name, value in document.items() if name != "response"}
    assert not schema_errors({**earlier, "contract_version": "3.4"}, MODEL_POINT_TABLES)
    location, account = document["tables"]
    assert location["name"] == "location" and location["links"] == []
    assert account["links"] == ["PortNumber", "AccNumber"]
    assert [c["kind"] for c in location["columns"]][:5] == ["key", "key", "key", "key", "category"]
    for table, source in ((location, LOCATION), (account, ACCOUNT)):
        assert (folder / table["data"]["path"]).read_text("utf-8") == source  # values as they stand, empty kept
        assert sha256_file(folder / table["data"]["path"]) == table["data"]["sha256"]
    assert result.rows == {"location": 8, "account": 6}


@pytest.mark.parametrize("name", ["model-points.json", "location.csv"])
def test_a_response_named_as_a_file_model_points_writes_is_a_usage_error(world, monkeypatch, capsys, name):
    """The copy of the response keeps its recorded name; a response named as the document or as the file of a table
    ends with ``error:``, exit status 2, and nothing is written."""
    record = side(world, "renamed")
    (record.parent / "response.json").rename(record.parent / name)
    document = stored(record)
    (entry,) = [entry for entry in document["outputs"] if entry["role"] == "response"]
    entry["artifact"]["path"] = name
    record.write_bytes(document_bytes(document))
    capsys.readouterr()
    assert cli(monkeypatch, "model-points", record, "--output", world / "points", "--repositories", world,
               "--engine", "test_attributes:TableEngine") == 2
    assert f"error: the response of the run is named {name}" in capsys.readouterr().err
    assert not (world / "points").exists()


def test_model_points_names_a_text_patch_of_a_table(world):
    """The tables are those of the state the run read: with an enabled text patch, the patched table."""
    rel = world / "rel-patched"
    rel.mkdir()
    (rel / "points.csv").write_text(points(), "utf-8")
    (rel / "params.csv").write_text((world / "rel" / "params.csv").read_text("utf-8"), "utf-8")
    (rel / "location.csv").write_text(LOCATION, "utf-8")
    patched = LOCATION.replace("2-5-8,2,5,8,FR", "2-5-8,2,5,8,IT")
    entry = change("chg-country", patch_text("location.csv", LOCATION, patched), world / "run")
    changes = with_manifest(world, [entry], ["chg-country"])
    release = {"label": "N", "references": StubEngine.references(rel, "rel-patched")}
    result, _ = run_stub(world, stub_request(world, release=release, changes=changes), TableEngine())
    assert result.outcome == "succeeded"
    model_points(result.record_path, world / "points", TableEngine(), repositories=world)
    assert (world / "points" / "location.csv").read_text("utf-8") == patched


def test_model_points_asks_for_the_state_of_an_enabled_revision_with_a_held_kind(world):
    """The state of a run reaches the engine through ``model-points``: the enabled revision ``w1`` and the held
    kind ``input_data``. The tables are those of ``w1``; the held points those of the release, which ``w1``
    would leave without 2-5-8."""
    release = world / "rel-base"
    release.mkdir()
    (release / "points.csv").write_text(points(), "utf-8")
    (release / "params.csv").write_text((world / "rel" / "params.csv").read_text("utf-8"), "utf-8")
    (release / "location.csv").write_text(LOCATION, "utf-8")
    revision = world / "w1"
    revision.mkdir()
    (revision / "points.csv").write_text(points(ids=IDS[:-1]), "utf-8")
    (revision / "params.csv").write_text((world / "rel" / "params.csv").read_text("utf-8"), "utf-8")
    moved = LOCATION.replace("2-5-8,2,5,8,FR", "2-5-8,2,5,8,IT")
    (revision / "location.csv").write_text(moved, "utf-8")
    changes = {**revision_manifest(world, ["w1"]), "enabled": ["w1"], "hold": ["input_data"]}
    identity = {"label": "N", "references": StubEngine.references(release, "rel-base")}
    result, _ = run_stub(world, stub_request(world, release=identity, changes=changes), TableEngine())
    assert result.outcome == "succeeded", result.response
    assert [point["model_point_id"] for point in result.response["model_points"]] == IDS
    engine = TableEngine()
    model_points(result.record_path, world / "points", engine, repositories=world)
    assert [entry["id"] for entry in engine.received] == ["w1"] and engine.held == {"input_data"}
    assert (world / "points" / "location.csv").read_text("utf-8") == moved


@pytest.mark.parametrize("fault, message", [
    ("missing-id", "lacks the model point 2-5-8 of the run"),
    ("repeated-id", "holds the model point 1-1-1 twice"),
    ("no-kind", "the column LocCurrency of the table location"),
    ("unknown-kind", "unknown one, 'text'"),
    ("bad-name", "named 'Accounts', which is no lower-case identifier"),
    ("absent-link", "links by the column 'AccGroup', which is not a key column"),
    ("first-not-key", "is a key column, not a column of the kind category"),
    ("not-a-number", "holds '1,5' in the column BuildingTIV for the model point 1-2-3, which is not a number"),
    ("not-a-date", "holds '2020-02-30' in the column LocInceptionDate for the model point 2-4-7, which is not a date"),
    ("linked-not-a-number", "holds 'many' in the column LayerLimit for the model point 2-4-7, which is not a number"),
    ("repeated-table", "hold the table account twice"),
    ("repeated-column", "the table location of the model point tables the engine gives for the run run-faulty holds "
                        "the column CountryCode twice"),
    ("short-row", "the row 4 of the table location of the model point tables the engine gives for the run run-faulty "
                  "does not hold one text per column"),
    ("first-links", "the first table location of the model point tables the engine gives for the run run-faulty names "
                    "links"),
    ("no-link", "the table account of the model point tables the engine gives for the run run-faulty names no link"),
    ("link-of-further-only", "links by the column 'PolNumber', which is not a key column of it and of the first table "
                             "location"),
    ("empty-id", "the first table location of the model point tables the engine gives for the run run-faulty holds a "
                 "row without a model point id"),
    ("columns-not-a-sequence", "the table location of the model point tables the engine gives for the run run-faulty "
                               "gives its columns as NoneType, not as a tuple or a list"),
    ("rows-not-a-sequence", "the table location of the model point tables the engine gives for the run run-faulty "
                            "gives its rows as NoneType, not as a tuple or a list"),
    ("links-not-a-sequence", "the table account of the model point tables the engine gives for the run run-faulty "
                             "gives its links as NoneType, not as a tuple or a list"),
    ("link-not-a-text", "the table account of the model point tables the engine gives for the run run-faulty names a "
                        "link that is no text: ['PortNumber']"),
    ("row-not-a-tuple", "the table location of the model point tables the engine gives for the run run-faulty gives "
                        "its row 1 as list, not as a tuple"),
    ("value-not-a-text", "the row 2 of the table location of the model point tables the engine gives for the run "
                         "run-faulty does not hold one text per column"),
    ("no-table", "the model point tables the engine gives for the run run-faulty hold no table"),
    ("not-a-table", "the model point tables the engine gives for the run run-faulty hold str, which is no model "
                    "point table"),
    ("no-column", "the table location of the model point tables the engine gives for the run run-faulty has no "
                  "column"),
    ("bad-column-name", "the table location of the model point tables the engine gives for the run run-faulty holds "
                        "a column that has no name a column can have: TableColumn(name='', kind='category')"),
    ("column-not-a-column", "the table location of the model point tables the engine gives for the run run-faulty "
                            "holds a column that has no name a column can have: ('CountryCode', 'category')"),
    ("table-name-not-a-text", "the model point tables the engine gives for the run run-faulty hold a table named "
                              "None, which is no lower-case identifier"),
    ("link-twice", "the table account of the model point tables the engine gives for the run run-faulty names no "
                   "link to the first table, or one twice"),
    ("unlinked-not-a-number", "holds 'many' in the column LayerLimit for a row that belongs to no model point, "
                              "which is not a number"),
])
def test_a_faulty_table_of_the_engine_ends_the_command_and_nothing_is_written(world, monkeypatch, capsys, fault,
                                                                               message):
    """CAP-1, engine faults: the command ends with ``error:``, exit status 2, and writes nothing."""
    record = side(world, "faulty")

    def edit(tables):
        location, account = tables
        columns, rows = list(location.columns), [list(row) for row in location.rows]
        whole, further = {}, ()  # members of the location table given as they are; tables after the account
        if fault == "missing-id":
            rows = rows[:-1]
        elif fault == "repeated-id":
            rows.append(rows[0])
        elif fault == "no-kind":
            columns[-1] = TableColumn("LocCurrency", None)
        elif fault == "unknown-kind":
            columns[-1] = TableColumn("LocCurrency", "text")
        elif fault == "bad-name":
            account = dataclasses.replace(account, name="Accounts")
        elif fault == "absent-link":
            account = dataclasses.replace(account, links=("PortNumber", "AccGroup"))
        elif fault == "first-not-key":
            columns[0] = TableColumn("location_id", "category")
        elif fault == "not-a-number":
            rows[2][7] = "1,5"
        elif fault == "not-a-date":
            rows[6][8] = "2020-02-30"
        elif fault == "linked-not-a-number":
            account = dataclasses.replace(account, rows=account.rows[:4] + (("2", "4", "P5", "QQ1", "many"),)
                                          + account.rows[5:])
        elif fault == "repeated-table":
            further = (account,)
        elif fault == "repeated-column":
            columns[5] = TableColumn("CountryCode", "category")  # OccupancyCode named as the column before it
        elif fault == "short-row":
            rows[3] = rows[3][:-1]
        elif fault == "first-links":
            whole["links"] = ("PortNumber",)
        elif fault == "no-link":
            account = dataclasses.replace(account, links=())
        elif fault == "link-of-further-only":  # a key of the accounts, but no column of the locations
            account = dataclasses.replace(account, links=("PortNumber", "PolNumber"))
        elif fault == "empty-id":
            rows[0][0] = ""
        elif fault == "columns-not-a-sequence":
            whole["columns"] = None
        elif fault == "rows-not-a-sequence":
            whole["rows"] = None
        elif fault == "links-not-a-sequence":
            account = dataclasses.replace(account, links=None)
        elif fault == "link-not-a-text":
            account = dataclasses.replace(account, links=(["PortNumber"], "AccNumber"))
        elif fault == "row-not-a-tuple":
            whole["rows"] = (list(location.rows[0]),) + location.rows[1:]
        elif fault == "value-not-a-text":
            rows[1][7] = None
        elif fault == "no-table":
            return ()
        elif fault == "not-a-table":
            further = ("account.csv",)
        elif fault == "no-column":
            whole["columns"] = ()
        elif fault == "bad-column-name":
            columns[4] = TableColumn("", "category")
        elif fault == "column-not-a-column":
            columns[4] = ("CountryCode", "category")
        elif fault == "table-name-not-a-text":
            account = dataclasses.replace(account, name=None)
        elif fault == "link-twice":
            account = dataclasses.replace(account, links=("PortNumber", "PortNumber"))
        elif fault == "unlinked-not-a-number":  # an account that no location has
            account = dataclasses.replace(account, rows=account.rows + (("9", "9", "P9", "QQ1", "many"),))
        location = dataclasses.replace(location, **{"columns": tuple(columns), "rows": tuple(tuple(r) for r in rows),
                                                    **whole})
        return (location, account, *further)

    monkeypatch.setattr(TableEngine, "edit", staticmethod(edit))
    capsys.readouterr()
    assert cli(monkeypatch, "model-points", record, "--output", world / "points", "--repositories", world,
               "--engine", "test_attributes:TableEngine") == 2
    error = capsys.readouterr().err
    assert error.startswith("error: ") and message in error, error
    assert not (world / "points").exists()
    if fault == "missing-id":  # a breakdown checks the tables of both sides in the same way
        record = comparison(world)
        assert cli(monkeypatch, "breakdown", record, "--output", world / "breakdown.json", "--repositories", world,
                   "--engine", "test_attributes:TableEngine") == 2
        assert message in capsys.readouterr().err and not (world / "breakdown.json").exists()


def test_a_row_of_one_missing_value_is_written_as_an_empty_text():
    """A row of a one-column table whose value is missing is written ``""``, since an empty line is no row of the
    CSV profile; a missing value among others is an empty field."""
    notes = ModelPointTable("note", (TableColumn("note", "category"),), (("",), ("a",)))
    assert table_bytes(notes) == b'note\n""\na\n'
    pair = ModelPointTable("pair", (TableColumn("a", "category"), TableColumn("b", "category")), (("", ""),))
    assert table_bytes(pair) == b"a,b\n,\n"


def test_an_engine_without_the_operation_ends_both_commands_with_an_error(world, monkeypatch, capsys):
    """INV-3: the stub engine without ``model_point_tables`` runs and compares; both new commands end with
    ``error:`` naming the operation, exit status 2, and write nothing."""
    plain = side(world, "plain", engine=PlainEngine())
    with pytest.raises(UsageError, match="model_point_tables"):
        model_points(plain, world / "points", PlainEngine(), repositories=world)
    record = comparison(world)
    with pytest.raises(UsageError, match="does not offer the operation model_point_tables"):
        breakdown(record, world / "breakdown.json", PlainEngine(), repositories=world)
    capsys.readouterr()
    for command, source, target in (("model-points", plain, world / "points"),
                                    ("breakdown", record, world / "breakdown.json")):
        assert cli(monkeypatch, command, source, "--output", target, "--repositories", world,
                   "--engine", "test_attributes:PlainEngine") == 2
        error = capsys.readouterr().err
        assert error.startswith("error: the engine does not give the model point tables") and \
            "model_point_tables" in error
    assert not (world / "points").exists() and not (world / "breakdown.json").exists()


def test_both_commands_give_the_same_bytes_twice(world):
    """INV-2: the same input gives the same files and the same output, byte for byte."""
    record = comparison(world, {point: 2 for point in DE})
    for name in ("one", "two"):
        model_points(world / "left" / "run-record.json", world / name, TableEngine(), repositories=world)
    assert folder_hashes(world / "one") == folder_hashes(world / "two")
    first, second = (breakdown(record, world / f"{name}.json", TableEngine(), repositories=world,
                               attribute="AccPeril") for name in ("one", "two"))
    assert (world / "one.json").read_bytes() == (world / "two.json").read_bytes()
    assert render(first.document, first.name) == render(second.document, second.name)
    text_of_document = (world / "one.json").read_text("utf-8")
    assert "recorded_at" not in text_of_document and "record-" not in text_of_document


# --- CAP-2: the breakdown of a comparison -------------------------------------------------------


def test_one_value_confines_exactly_and_the_lines_stand_by_their_counts(world):
    """CAP-2, one value confines: the three DE locations deviate, the country names them alone."""
    document = broken_down(world, comparison(world, {point: 2 for point in DE}))
    assert document["compared"] == 8 and document["left"] == "run-left" and document["right"] == "run-right"
    (group,) = document["groups"]
    assert group["quantities"] == [ANZAHL, CASH] and group["deviating"] == 3
    assert lines(group["lines"]) == [
        ("CountryCode", 3, ("DE",), None, False),
        ("BuildingTIV", 4, (), ("4000", "6000"), False),  # 1-1-2 with 5500 lies in the range
        ("LayerLimit", 5, (), ("50000", "50000"), True),  # P4 has no limit
        ("AccPeril", 7, ("WTC", "WW1"), None, False),     # 2-5-8 has no account row
    ]
    assert document["differing"] == [] and document["added"] == {"count": 0, "lines": []}
    assert document["sha256"] == {"result": sha256_file(world / "compare.result.json"),
                                  "deviations": sha256_file(world / "compare.deviations.csv")}


def test_two_attributes_that_go_together_stand_on_adjacent_lines(world):
    """CAP-2: occupancy and construction have the same partition: both on adjacent lines with one count."""
    document = broken_down(world, comparison(world, {"1-2-3": 3, "1-2-4": 3}))
    found = lines(document["groups"][0]["lines"])
    assert found[:2] == [("OccupancyCode", 2, ("1100",), None, False), ("ConstructionCode", 2, ("5050",), None, False)]


def test_a_deviation_of_every_point_is_confined_by_no_attribute(world, capsys):
    record = comparison(world, {point: 3 for point in IDS})
    document = broken_down(world, record)
    assert [group["lines"] for group in document["groups"]] == [[]]
    printed = render(document, "compare")
    assert printed[2] == "  no attribute confines the deviation"


def test_one_deviating_point_names_its_values_and_leaves_out_a_value_every_point_has(world):
    """CAP-2, one point: each attribute that confines it, with its value; the currency, which every point
    has, is left out. A point with two account rows counts with either of its values."""
    document = broken_down(world, comparison(world, {"2-4-7": 5}))
    assert lines(document["groups"][0]["lines"]) == [
        ("BuildingTIV", 1, (), ("7000", "7000"), False),
        ("LayerLimit", 1, (), ("300000", "300000"), False),
        ("OccupancyCode", 2, ("1200",), None, False),
        ("ConstructionCode", 2, ("5100",), None, False),
        ("LocInceptionDate", 2, (), ("2022-02-02", "2022-02-02"), False),
        ("CountryCode", 4, ("US",), None, False),
        ("AccPeril", 5, ("QQ1", "WW1"), None, False),
    ]
    assert "LocCurrency" not in json.dumps(document)


def test_a_number_range_with_a_missing_value_counts_the_points_in_it_and_those_without_one(world):
    """CAP-2, number attribute: the deviating values 1000 to 5000 and one missing; a number is compared by its
    decimal value (2e3 lies in the range) and shown as its source text."""
    document = broken_down(world, comparison(world, {"1-1-1": 2, "1-2-3": 2, "2-3-5": 2}))
    line = next(line for line in document["groups"][0]["lines"] if line["attribute"] == "BuildingTIV")
    assert line["range"] == {"from": "1000", "to": "5000"} and line["missing"] is True
    assert line["points"] == 5  # 1-1-1, 1-2-3 (no value), 1-2-4, 2-3-5, 2-5-8 (2e3)
    printed = render(document, "compare")
    assert any("location.BuildingTIV" in row and row.endswith("  from 1000 to 5000, (missing)")
               for row in printed), printed
    assert "A range counts every model point whose value lies in it, its ends included." in printed
    assert "(missing) counts every model point without a value." in printed


def test_a_point_without_a_linked_row_has_the_missing_value(world):
    """CAP-2, linked table: 2-5-8 has no account row, so it has no peril and no limit."""
    document = broken_down(world, comparison(world, {"2-5-8": 2}))
    found = {line["attribute"]: line for line in document["groups"][0]["lines"]}
    assert (found["AccPeril"]["values"], found["AccPeril"]["missing"], found["AccPeril"]["points"]) == ([], True, 1)
    assert (found["LayerLimit"]["missing"], found["LayerLimit"]["points"]) == (True, 3)
    assert "range" not in found["LayerLimit"]
    printed = render(document, "compare")
    assert any("account.AccPeril" in row and row.endswith("  (missing)") for row in printed), printed
    assert printed[-1].startswith("A model point with several rows in a linked table counts when one of its rows")


def test_a_range_end_and_a_detail_value_are_the_least_text_of_their_decimal_value(world, monkeypatch):
    """Of several texts of one decimal value, a range end and a detail value hold the least by code point: on the
    older side 1-1-2 has ``5e3``, seen first, and 2-3-5 ``5000``; both read ``5000``."""
    def edit(tables):
        location, account = tables
        rows = tuple(row[:7] + ("5e3",) + row[8:] if row[0] == "1-1-2" else row for row in location.rows)
        return dataclasses.replace(location, rows=rows), account

    monkeypatch.setattr(TableEngine, "edit", staticmethod(edit))
    document = broken_down(world, comparison(world, {"1-1-2": 2, "2-3-5": 2}), attribute="BuildingTIV")
    (group,) = document["groups"]
    line = next(line for line in group["lines"] if line["attribute"] == "BuildingTIV")
    assert line["range"] == {"from": "5000", "to": "5000"} and line["points"] == 2
    assert [(entry["value"], entry["points"], entry["deviating"]) for entry in group["detail"]] == [
        ("1000", 1, 0), ("2e3", 1, 0), ("4000", 1, 0), ("5000", 2, 2), ("6000", 1, 0), ("7000", 1, 0), (None, 1, 0)]


def test_input_data_that_differ_between_the_sides_are_named(world):
    """CAP-2: the occupancy of one location and the limit of one account differ, and a column stands on the
    newer side only: a line each, with the number of points or with the side."""
    location = (LOCATION.replace("2-3-6,2,3,6,DE,1200", "2-3-6,2,3,6,DE,1050")
                .replace("LocCurrency\n", "LocCurrency,YearBuilt\n").replace(",USD\n", ",USD,1990\n"))
    account = ACCOUNT.replace("1,1,P1,WTC,100000", "1,1,P1,WTC,150000")
    document = broken_down(world, comparison(world, {"2-3-6": 2}, location=location, account=account))
    assert document["differing"] == [
        {"table": "location", "attribute": "OccupancyCode", "points": 1},
        {"table": "account", "attribute": "LayerLimit", "points": 2},
        {"table": "location", "attribute": "YearBuilt", "side": "right"},
    ]
    # The lines are those of the older side: 2-3-6 has the occupancy 1200 there.
    found = {line["attribute"]: line for line in document["groups"][0]["lines"]}
    assert found["OccupancyCode"]["values"] == ["1200"] and "YearBuilt" not in found
    printed = render(document, "compare")
    assert "input data that differ between the two sides, for the compared model points:" in printed
    assert any("location.YearBuilt" in row and row.endswith("  only on the right side") for row in printed), \
        printed


def test_differing_compares_numbers_by_value_and_keeps_the_column_order_of_the_older_side(world):
    """On the newer side the limit of 2-4-7 is written ``300000.0``, the same decimal value, and not named; the
    currency stands on the older side alone, and the peril of the account 1-2 differs. The currency, the last
    column of the first table, stands before the peril of the linked table: the column order of the older
    side, also for an attribute that side has alone."""
    location = LOCATION.replace(",LocCurrency\n", "\n").replace(",USD\n", "\n")
    account = ACCOUNT.replace(",300000\n", ",300000.0\n").replace("1,2,P3,WTC", "1,2,P3,QQ1")
    assert account.count("300000.0") == 2 and "LocCurrency" not in location
    document = broken_down(world, comparison(world, {"2-4-7": 2}, location=location, account=account))
    assert document["differing"] == [
        {"table": "location", "attribute": "LocCurrency", "side": "left"},
        {"table": "account", "attribute": "AccPeril", "points": 2},  # 1-2-3 and 1-2-4
    ]


class KindEngine(TableEngine):
    """The table engine, whose newer release declares the column ``column`` of the locations of the kind ``kind``:
    ``BuildingTIV`` a category, so the column changes its kind."""

    column, kind = "BuildingTIV", "category"

    def model_point_tables(self, stage, release, enabled, manifest_dir, repositories, hold=frozenset()):
        tables = super().model_point_tables(stage, release, enabled, manifest_dir, repositories, hold)
        if {"kind": "release_folder", "value": "rel-right"} not in release["references"]:
            return tables
        location, account = tables
        columns = tuple(TableColumn(column.name, self.kind) if column.name == self.column else column
                        for column in location.columns)
        return dataclasses.replace(location, columns=columns), account


class KeyEngine(KindEngine):
    """The table engine, whose newer release declares ``LocCurrency`` a key column, which is no attribute."""

    column, kind = "LocCurrency", "key"


def test_a_column_whose_kind_differs_is_two_attributes_one_on_each_side(world):
    """C13, contract 3.5: an attribute of ``differing`` is its table, its column name, and its kind. The value of
    ``BuildingTIV`` is a number on the older side and a category on the newer side: an entry with the side ``left``
    stands in the column order of the older side, between the occupancy and the limit, and one with the side
    ``right`` among the attributes the newer side has alone, in its column order, before ``YearBuilt``. Under 3.4
    the column counted every compared point with a value, since a number is never equal to a text."""
    location = (LOCATION.replace("2-3-6,2,3,6,DE,1200", "2-3-6,2,3,6,DE,1050")
                .replace("LocCurrency\n", "LocCurrency,YearBuilt\n").replace(",USD\n", ",USD,1990\n"))
    account = ACCOUNT.replace("1,1,P1,WTC,100000", "1,1,P1,WTC,150000")
    record = comparison(world, {"2-3-6": 2}, location=location, account=account)
    result = breakdown(record, world / "kinds.json", KindEngine(), repositories=world)
    document = stored(result.path)
    assert not schema_errors(document, BREAKDOWN_RESULT) and document["contract_version"] == "3.5"
    assert document["differing"] == [
        {"table": "location", "attribute": "OccupancyCode", "points": 1},
        {"table": "location", "attribute": "BuildingTIV", "side": "left"},
        {"table": "account", "attribute": "LayerLimit", "points": 2},
        {"table": "location", "attribute": "BuildingTIV", "side": "right"},
        {"table": "location", "attribute": "YearBuilt", "side": "right"},
    ]
    # The lines are those of the older side, where the column is a number.
    found = {line["attribute"]: line for line in document["groups"][0]["lines"]}
    assert found["BuildingTIV"] == {"table": "location", "attribute": "BuildingTIV", "kind": "number", "points": 1,
                                    "range": {"from": "6000", "to": "6000"}, "missing": False}
    # The printout names the column once as only on the left side and once as only on the right side.
    named = [" ".join(row.split()) for row in render(document, "compare") if "location.BuildingTIV" in row]
    assert named == ["1 location.BuildingTIV 6000", "location.BuildingTIV only on the left side",
                     "location.BuildingTIV only on the right side"]


def test_a_column_that_is_a_key_on_one_side_is_an_attribute_of_the_other_side_alone(world):
    """C13, contract 3.5: a key column is no attribute. ``LocCurrency``, a category on the older side and a key
    column on the newer side, is an attribute of the older side alone: one entry with the side ``left``, none with
    the side ``right``."""
    record = comparison(world, {"2-3-6": 2})
    document = stored(breakdown(record, world / "keys.json", KeyEngine(), repositories=world).path)
    assert not schema_errors(document, BREAKDOWN_RESULT)
    assert document["differing"] == [{"table": "location", "attribute": "LocCurrency", "side": "left"}]


def test_added_and_removed_points_are_a_group_each(world):
    """CAP-2: 2-5-9 is added and 1-1-2 removed; each is broken down over the points of its side."""
    ids = [point for point in IDS if point != "1-1-2"] + ["2-5-9"]
    location = LOCATION + "2-5-9,2,5,9,IT,1050,5000,9000,2024-01-01,USD\n"
    document = broken_down(world, comparison(world, ids=ids, location=location))
    assert document["groups"] == [] and document["compared"] == 7
    assert document["added"]["count"] == 1 and document["removed"]["count"] == 1
    added = {line["attribute"]: line["points"] for line in document["added"]["lines"]}
    assert added["CountryCode"] == 1 and added["BuildingTIV"] == 1
    removed = {line["attribute"]: line["points"] for line in document["removed"]["lines"]}
    assert removed["BuildingTIV"] == 1 and removed["CountryCode"] == 4  # the US locations of the older side
    printed = render(document, "compare")
    assert printed[:2] == ["compare: liability_cashflow, 7 compared, 1 added, 1 removed", "no model point deviates"]
    assert "added: 1 model point, among the model points of the newer side" in printed


@pytest.mark.parametrize("version", ["1.0", "2.0", "3.0", "3.3", "3.4"])
def test_records_of_an_earlier_version_are_read_and_both_documents_carry_3_5(world, version):
    """The runs and the comparison of 2026-10-23 were recorded under 2.0: a record of every version the tool reads
    is read as one of 3.5, and the documents written for it carry 3.5."""
    with written_under(version):
        record = comparison(world, {point: 2 for point in DE}, version=version)
    assert stored(record)["contract_version"] == stored(world / "left" / "response.json")["contract_version"] == version
    document = broken_down(world, record)
    assert lines(document["groups"][0]["lines"])[0] == ("CountryCode", 3, ("DE",), None, False)
    model_points(world / "left" / "run-record.json", world / "points", TableEngine(), repositories=world)
    assert stored(world / "points" / "model-points.json")["contract_version"] == "3.5"


def test_the_groups_stand_by_their_number_of_deviating_points(world):
    """Quantities that deviate for the same points form one group; the largest group stands first. Under a
    tolerance of 1 on the count, 1-1-1, moved by 0.5, deviates in the cash flow alone."""
    tolerance = {ANZAHL: {"upper": {"abs_tol": 1, "rel_tol": 0}, "lower": {"abs_tol": 1, "rel_tol": 0},
                          "derivation": "A test bound."}}
    document = broken_down(world, comparison(world, {"1-1-1": 1.5, **{point: 6 for point in DE}}, tolerance))
    assert [(group["quantities"], group["deviating"]) for group in document["groups"]] == [([CASH], 4), ([ANZAHL], 3)]


def test_a_breakdown_by_one_attribute_sums_the_differences_per_value(world, monkeypatch, capsys):
    """``--attribute``: per value the compared points, the deviating ones, and per quantity the sum of right
    minus left over every row and period; a point with several account rows counts under each value."""
    record = comparison(world, {point: 2 for point in DE})
    document = broken_down(world, record, attribute="AccPeril")
    assert document["attribute"] == {"table": "account", "name": "AccPeril", "kind": "category"}
    (group,) = document["groups"]
    # Each DE point adds 1 to the count in both periods and 1 and 2 to the cash flow.
    assert group["detail"] == [
        {"value": "QQ1", "points": 1, "deviating": 0, "sums": [{"quantity": ANZAHL, "sum": "0"},
                                                                {"quantity": CASH, "sum": "0"}]},
        {"value": "WTC", "points": 4, "deviating": 1, "sums": [{"quantity": ANZAHL, "sum": "2"},
                                                                {"quantity": CASH, "sum": "3"}]},
        {"value": "WW1", "points": 5, "deviating": 2, "sums": [{"quantity": ANZAHL, "sum": "4"},
                                                                {"quantity": CASH, "sum": "6"}]},
        {"value": None, "points": 1, "deviating": 0, "sums": [{"quantity": ANZAHL, "sum": "0"},
                                                               {"quantity": CASH, "sum": "0"}]},
    ]
    capsys.readouterr()
    assert cli(monkeypatch, "breakdown", record, "--output", world / "by-number.json", "--attribute",
               "location.BuildingTIV", "--repositories", world, "--engine", "test_attributes:TableEngine") == 0
    out = capsys.readouterr().out
    assert "  by location.BuildingTIV, every compared model point" in out
    detail = stored(world / "by-number.json")["groups"][0]["detail"]
    assert [entry["value"] for entry in detail] == ["1000", "2e3", "4000", "5000", "5500", "6000", "7000", None]
    for name, message in (("LocNumber", "is a key column"), ("Nothing", "has no attribute Nothing")):
        assert cli(monkeypatch, "breakdown", record, "--output", world / f"{name}.json", "--attribute", name,
                   "--repositories", world, "--engine", "test_attributes:TableEngine") == 2
        assert message in capsys.readouterr().err and not (world / f"{name}.json").exists()


def test_an_attribute_two_tables_share_is_named_with_its_table(world, monkeypatch, capsys):
    """The peril of the accounts named ``CountryCode``, as the country of the locations: ``--attribute
    CountryCode`` names both tables and writes nothing; ``location.CountryCode`` breaks down by the country."""
    def edit(tables):
        location, account = tables
        columns = tuple(TableColumn("CountryCode", column.kind) if column.name == "AccPeril" else column
                        for column in account.columns)
        return location, dataclasses.replace(account, columns=columns)

    monkeypatch.setattr(TableEngine, "edit", staticmethod(edit))
    record = comparison(world, {point: 2 for point in DE})
    capsys.readouterr()
    assert cli(monkeypatch, "breakdown", record, "--output", world / "shared.json", "--attribute", "CountryCode",
               "--repositories", world, "--engine", "test_attributes:TableEngine") == 2
    assert ("error: the attribute CountryCode stands in the tables location, account; name it as "
            "<table>.CountryCode") in capsys.readouterr().err
    assert not (world / "shared.json").exists()
    assert cli(monkeypatch, "breakdown", record, "--output", world / "country.json", "--attribute",
               "location.CountryCode", "--repositories", world, "--engine", "test_attributes:TableEngine") == 0
    document = stored(world / "country.json")
    assert document["attribute"] == {"table": "location", "name": "CountryCode", "kind": "category"}
    assert [entry["value"] for entry in document["groups"][0]["detail"]] == ["DE", "FR", "US"]


def test_the_sum_of_a_value_is_the_exact_sum_rounded_once():
    """The sum of right minus left over the rows of a value is the exact sum of the exported values, rounded
    once, as the walk sums: rounding each difference first would give 0 for these two rows."""
    from degelmann.deltarecon.attributes import PointTables, detail
    tables = PointTables((ModelPointTable("points", (TableColumn("id", "key"), TableColumn("sex", "category")),
                                          (("A", "M"), ("B", "M"))),))
    rows = [{"model_point_id": "A", "period": 0, "quantity": CASH, "left": 1.0, "right": 1e-20},
            {"model_point_id": "B", "period": 0, "quantity": CASH, "left": 0.0, "right": 1.0}]
    assert (1e-20 - 1.0) + (1.0 - 0.0) == 0  # the differences, each rounded, cancel
    assert detail(tables, 0, ["A", "B"], ["A", "B"], rows, [CASH]) == [
        {"value": "M", "points": 2, "deviating": 2, "sums": [{"quantity": CASH, "sum": "1e-20"}]}]


def test_the_printout_names_the_counts_and_the_values(world, monkeypatch, capsys):
    record = comparison(world, {point: 2 for point in DE})
    capsys.readouterr()
    assert cli(monkeypatch, "breakdown", record, "--output", world / "out.json", "--repositories", world,
               "--engine", "test_attributes:TableEngine") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[:4] == [
        "compare: liability_cashflow, 8 compared, 0 added, 0 removed",
        f"{ANZAHL}, {CASH}: 3 model points deviate",
        "  points  attribute             values of the deviating model points",
        "       3  location.CountryCode  DE",
    ]
    assert out[-1].startswith("breakdown: ") and out[-1].endswith("out.json")
    assert not any("because" in line or "cause" in line for line in out)  # INV-4: no cause is named


def test_a_comparison_without_a_deviation_file_is_not_broken_down(world, monkeypatch, capsys):
    """CAP-2: a compare record with another outcome than compared, and a record of another procedure, end
    with ``error:``, exit status 2; nothing is written."""
    side(world, "left")
    side(world, "right")
    request = {"document": "compare_request", "contract_version": CONTRACT_VERSION, "stage": "liability_cashflow",
               "compare_id": "compare-unknown", "tolerance": {"per_quantity": {"Bruttobeitrag": {
                   "upper": {"abs_tol": 0, "rel_tol": 0}, "lower": {"abs_tol": 0, "rel_tol": 0}}}}}
    for name in ("left", "right"):
        request[name] = {"response": {"path": f"{name}/response.json",
                                      "sha256": sha256_file(world / name / "response.json")},
                         "run_record": {"path": f"{name}/run-record.json",
                                        "sha256": sha256_file(world / name / "run-record.json")}}
    (world / "compare.request.json").write_bytes(document_bytes(request))
    compared = compare(world / "compare.request.json")
    assert compared.outcome == "rejected" and compared.record_path is not None
    capsys.readouterr()
    for record in (compared.record_path, world / "left" / "run-record.json"):
        assert cli(monkeypatch, "breakdown", record, "--output", world / "out.json", "--repositories", world,
                   "--engine", "test_attributes:TableEngine") == 2
        assert "error: only the record of a comparison with the outcome compared" in capsys.readouterr().err
    assert not (world / "out.json").exists()


def test_an_existing_output_is_never_overwritten(world, monkeypatch, capsys):
    record = comparison(world, {"2-4-7": 2})
    (world / "points").mkdir()
    (world / "out.json").write_text("kept", "utf-8")
    capsys.readouterr()
    assert cli(monkeypatch, "model-points", world / "left" / "run-record.json", "--output", world / "points",
               "--repositories", world, "--engine", "test_attributes:TableEngine") == 2
    assert cli(monkeypatch, "breakdown", record, "--output", world / "out.json", "--repositories", world,
               "--engine", "test_attributes:TableEngine") == 2
    assert cli(monkeypatch, "breakdown", record, "--output", world / "absent" / "out.json", "--repositories", world,
               "--engine", "test_attributes:TableEngine") == 2
    assert "does not exist; the breakdown is written into an existing folder" in capsys.readouterr().err
    assert (world / "out.json").read_text("utf-8") == "kept" and list((world / "points").iterdir()) == []


def test_a_broken_record_is_rejected_and_nothing_is_written(world, monkeypatch, capsys):
    record = comparison(world, {"2-4-7": 2})
    deviations = world / "compare.deviations.csv"
    deviations.write_bytes(deviations.read_bytes() + b"2-4-7,9,Netto-Cashflow,1,2\n")
    capsys.readouterr()
    assert cli(monkeypatch, "breakdown", record, "--output", world / "out.json", "--repositories", world,
               "--engine", "test_attributes:TableEngine") == 1
    assert capsys.readouterr().out.splitlines()[:2] == [
        "breakdown: rejected", f"diagnostic: artifact_hash_mismatch: The file compare.deviations.csv has another "
        "hash than stated."]
    assert not (world / "out.json").exists()


def test_model_points_rejects_a_broken_record_and_writes_nothing(world, monkeypatch, capsys):
    record = side(world, "tampered")
    export = record.parent / "results.csv"
    export.write_bytes(export.read_bytes() + b"1-1-1,9,Netto-Cashflow,1\n")
    capsys.readouterr()
    assert cli(monkeypatch, "model-points", record, "--output", world / "points", "--repositories", world,
               "--engine", "test_attributes:TableEngine") == 1
    assert capsys.readouterr().out.splitlines()[:2] == [
        "model-points: rejected", "diagnostic: artifact_hash_mismatch: The file results.csv has another hash than "
        "stated."]
    assert not (world / "points").exists()


@pytest.mark.parametrize("edit", ["label", "reference", "left-out", "swapped", "added"])
def test_a_record_with_other_release_identities_is_rejected(world, monkeypatch, capsys, edit):
    """Reader rule 17: the record of a comparison holds the release identities of the two compared runs, the left
    one first. No document hashes the record, so an edited record passes rule 15."""
    record = comparison(world, {"2-4-7": 2})
    document = stored(record)
    releases = document["releases"]
    assert [release["references"][0]["value"] for release in releases] == ["rel-left", "rel-right"]
    if edit == "label":
        releases[1]["label"] = "N+1"
    elif edit == "reference":
        releases[0]["references"][0]["value"] = "rel-right"
    elif edit == "left-out":
        document["releases"] = releases[:1]
    elif edit == "swapped":
        document["releases"] = releases[::-1]
    elif edit == "added":
        document["releases"] = releases + releases[:1]
    record.write_bytes(document_bytes(document))
    capsys.readouterr()
    assert cli(monkeypatch, "breakdown", record, "--output", world / "out.json", "--repositories", world,
               "--engine", "test_attributes:TableEngine") == 1
    assert capsys.readouterr().out.splitlines()[:2] == [
        "breakdown: rejected", "diagnostic: request_mismatch: The record does not hold the release identities of the "
        "two compared runs, the left one first."]
    assert not (world / "out.json").exists()


@pytest.mark.parametrize("role, listed", [("request", "inputs"), ("result", "outputs")])
def test_a_request_or_result_in_a_subfolder_of_the_record_is_a_usage_error(world, monkeypatch, capsys, role, listed):
    """The request and the result sit beside the record, as for the record of a run: one in a subfolder, which the
    record lists with its hash, ends with ``error:``, exit status 2, and nothing is written."""
    record = comparison(world, {"2-4-7": 2})
    document = stored(record)
    (artifact,) = [entry["artifact"] for entry in document[listed] if entry["role"] == role]
    (world / "sub").mkdir()
    (world / artifact["path"]).rename(world / "sub" / artifact["path"])
    artifact["path"] = f"sub/{artifact['path']}"
    record.write_bytes(document_bytes(document))
    capsys.readouterr()
    assert cli(monkeypatch, "breakdown", record, "--output", world / "out.json", "--repositories", world,
               "--engine", "test_attributes:TableEngine") == 2
    assert capsys.readouterr().err.startswith(
        "error: the request and the result of the comparison must sit beside its record")
    assert not (world / "out.json").exists()


@pytest.mark.parametrize("role, listed", [("request", "inputs"), ("result", "outputs"),
                                         ("signature_table", "outputs")])
def test_a_listed_document_of_another_stage_is_rejected(world, monkeypatch, capsys, role, listed):
    """Reader rule 16 covers every document the record lists: the request, the result, and the signature
    table; the hash of the edited document in the record is renewed, so rule 15 passes."""
    record = comparison(world, {"2-4-7": 2})
    document = stored(record)
    (artifact,) = [entry["artifact"] for entry in document[listed] if entry["role"] == role]
    path = world / artifact["path"]
    path.write_bytes(document_bytes({**stored(path), "stage": "other_stage"}))
    artifact["sha256"] = sha256_file(path)
    record.write_bytes(document_bytes(document))
    capsys.readouterr()
    assert cli(monkeypatch, "breakdown", record, "--output", world / "out.json", "--repositories", world,
               "--engine", "test_attributes:TableEngine") == 1
    assert capsys.readouterr().out.splitlines()[:2] == [
        "breakdown: rejected", "diagnostic: stage_mismatch: The record and a document it lists name different "
        "stages."]
    assert not (world / "out.json").exists()


def listed_reference(record: Path, role: str, **members) -> None:
    """Set ``members`` in the artifact reference of ``role`` in the compare record ``record``."""
    document = stored(record)
    (entry,) = [entry for entry in document["inputs"] + document["outputs"] if entry["role"] == role]
    entry["artifact"].update(members)
    record.write_bytes(document_bytes(document))


# The edits of the responses of a fault of rule 15, by side: another stage, another run id, or the outcome failed.
RESPONSE_FAULTS = {
    "failed-response": {"left": ("failed",)}, "run-id": {"left": ("run_id",)},
    "response-stage": {"left": ("stage",)}, "response-stage-and-run-id": {"left": ("stage", "run_id")},
    "response-stage-and-failed": {"left": ("stage", "failed")},
    "left-failed-right-stage": {"left": ("failed",), "right": ("stage",)},
}


@pytest.mark.parametrize("fault, code", [
    ("result-outcome", "result_mismatch"), ("compare-id", "result_mismatch"), ("deviation-file", "result_mismatch"),
    ("failed-response", "response_mismatch"), ("run-id", "response_mismatch"), ("response-stage", "stage_mismatch"),
    ("response-stage-and-run-id", "stage_mismatch"), ("response-stage-and-failed", "stage_mismatch"),
    ("left-failed-right-stage", "response_mismatch"), ("uncompared-point", "uncompared_model_point")])
def test_a_comparison_that_breaks_a_reader_rule_of_the_breakdown_is_rejected(world, monkeypatch, capsys, fault, code):
    """Reader rules 14 to 16 of the compare contract: a compare result that is not compared or of another compare
    id, a deviation file the result does not name, a failed response, a response of another run id or of another
    stage, and a deviating model point only the left response names are rejected with their code, exit status 1,
    before the engine is asked for a table; nothing is written. Rule 15 checks the left response before the right
    one, and of each the stage before the outcome and the run id. Every edited document has its hash renewed, so
    the artifact rules pass."""
    record = comparison(world, {"2-4-7": 2}, ids=[point for point in IDS if point != "2-5-8"])
    result, request, deviations = (world / name for name in ("compare.result.json", "compare.request.json",
                                                             "compare.deviations.csv"))
    if fault == "result-outcome":  # a result of the request that is not compared, and so names no deviation file
        result.write_bytes(document_bytes({
            "document": "compare_result", "contract_version": CONTRACT_VERSION, "stage": "liability_cashflow",
            "compare_id": stored(request)["compare_id"], "outcome": "incompatible",
            "diagnostics": [{"code": "unit_mismatch", "message": "The two runs declare different units."}]}))
        assert not schema_errors(stored(result), "compare.schema.json")
        listed_reference(record, "result", sha256=sha256_file(result))
    elif fault == "compare-id":
        result.write_bytes(document_bytes({**stored(result), "compare_id": "compare-other"}))
        listed_reference(record, "result", sha256=sha256_file(result))
    elif fault == "deviation-file":  # the same bytes under a name the result does not name
        (world / "other.deviations.csv").write_bytes(deviations.read_bytes())
        listed_reference(record, "deviations", path="other.deviations.csv")
    elif fault == "uncompared-point":  # 2-5-8, which the right response does not name, deviates
        deviations.write_bytes(deviations.read_bytes() + f"2-5-8,0,{ANZAHL},1,2\n".encode("utf-8"))
        listed_reference(record, "deviations", sha256=sha256_file(deviations))
        result.write_bytes(document_bytes({**stored(result), "deviations": {"path": deviations.name,
                                                                            "sha256": sha256_file(deviations)}}))
        listed_reference(record, "result", sha256=sha256_file(result))
    else:
        document = stored(request)
        for name, edits in RESPONSE_FAULTS[fault].items():
            path = world / name / "response.json"
            response = stored(path)
            if "failed" in edits:
                response = {member: value for member, value in response.items()
                            if member not in ("time_basis", "quantities", "model_points", "export")}
                response.update(outcome="failed", failed_model_points=[{"model_point_id": "2-4-7", "message": "x"}])
            if "run_id" in edits:
                response["run_id"] = "run-other"
            if "stage" in edits:
                response["stage"] = "other_stage"
            path.write_bytes(document_bytes(response))
            assert not schema_errors(stored(path), "run.schema.json")
            document[name]["response"]["sha256"] = sha256_file(path)
        request.write_bytes(document_bytes(document))
        listed_reference(record, "request", sha256=sha256_file(request))

    def asked(*arguments, **members):
        raise AssertionError("the engine is asked for a table")

    monkeypatch.setattr(TableEngine, "model_point_tables", asked)
    capsys.readouterr()
    assert cli(monkeypatch, "breakdown", record, "--output", world / "out.json", "--repositories", world,
               "--engine", "test_attributes:TableEngine") == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "breakdown: rejected" and out[1].startswith(f"diagnostic: {code}: "), out[:2]
    assert (out[2:3] == ["  model points: 2-5-8"]) == (fault == "uncompared-point"), out
    assert not (world / "out.json").exists()


# --- the reference model ------------------------------------------------------------------------


def reference_release(revision: str = START, engine_version: str | None = None) -> dict:
    from degelmann.deltarecon.engines.reference_model import release_references
    references = release_references(revision)
    if engine_version is not None:
        references[-1] = {"kind": "engine_version", "value": engine_version}
    return {"label": "N", "references": references}


def source_table(revision: str = START) -> list[list[str]]:
    return list(csv.reader(io.StringIO(committed(POINT_TABLE, revision).decode("utf-8"), newline="")))


def reference_tables(release: dict, enabled=(), manifest_dir=None, hold=frozenset()):
    from degelmann.deltarecon.engines.reference_model import ReferenceModel
    return ReferenceModel(1).model_point_tables("liability_cashflow", release, list(enabled), manifest_dir,
                                                REPOSITORIES, hold)


# The confirmed kinds of the reference model's table (owner, 2026-12-17).
REFERENCE_KINDS = {
    "policy_id": "key", "point_id": "key",
    **dict.fromkeys(("sex", "smoker", "smoker2", "premium_form", "prem_freq", "benefit_schedule_id", "nvg_schedule_id",
                     "surplus_form", "mort_table_id", "lives"), "category"),
    **dict.fromkeys(("issue_age", "issue_age2", "sum_assured", "policy_term", "prem_term", "rating_factor",
                     "duration_y"), "number"),
    "issue_date": "date",
}


def expected_rows(source: list[list[str]]) -> tuple:
    """The rows of the source table with ``policy_id`` first and the placeholders of an absent second life
    as missing values."""
    header = source[0]
    order = [header.index("policy_id")] + [i for i, name in enumerate(header) if name != "policy_id"]
    placeholder = {header.index("smoker2"): "-", header.index("issue_age2"): "0"}
    return tuple(tuple("" if placeholder.get(i) == row[i] else row[i] for i in order) for row in source[1:])


def test_the_reference_model_gives_its_table_with_the_confirmed_kinds():
    (table,) = reference_tables(reference_release())
    source = source_table()
    assert table.name == "model_point_table" and table.links == ()
    assert [column.name for column in table.columns][:2] == ["policy_id", "point_id"]
    assert {column.name: column.kind for column in table.columns} == REFERENCE_KINDS
    assert len(table.columns) == 20 and table.rows == expected_rows(source)
    names = [column.name for column in table.columns]
    lives, smoker2, age2 = (names.index(name) for name in ("lives", "smoker2", "issue_age2"))
    # The placeholders of an absent second life are missing values, and only those.
    assert all((row[smoker2] == "" and row[age2] == "") == (row[lives] == "1") for row in table.rows)
    assert sum(1 for row in table.rows if row[lives] == "1") == 325


def test_the_reference_model_reads_a_release_of_another_engine_version():
    """CAP-1: the identity of a record of 2026-10-23 names Python 3.12.13; the table is read as of the present
    engine, while ``open`` stays strict."""
    from degelmann.deltarecon.engines.reference_model import ReferenceModel
    other = reference_release(engine_version="modelx 0.33.0, pandas 3.0.6, numpy 2.5.3, Python 3.12.13")
    assert reference_tables(other) == reference_tables(reference_release())
    with pytest.raises(Rejection, match="unknown_reference"):
        with ReferenceModel(1).open("liability_cashflow", other, [], None, REPOSITORIES):
            pass


def test_the_reference_model_gives_the_table_of_a_walk_state():
    """CAP-1, walk state: with a revision enabled the table is that of the revision; with ``input_data`` held,
    the one of the release."""
    revision = "2d05ecfae6aeb0100eeecbf860debb2ce42e79b2"  # raises the sum assured of generated points
    enabled = [{"id": revision, "realisation": {"type": "revision", "source": "git", "revision": revision}}]
    (moved,) = reference_tables(reference_release(), enabled)
    (held,) = reference_tables(reference_release(), enabled, hold=frozenset({"input_data"}))
    assert moved.rows == expected_rows(source_table(revision)) != held.rows
    assert held.rows == expected_rows(source_table())


def test_the_reference_model_gives_the_table_with_the_elements_of_a_revision_enabled():
    """CAP-1, elements: every element of ``2d05ecf`` on the table enabled on the start commit, whose table is that
    of the revision's parent ``54b4bca``, gives the table of ``2d05ecf``; its first element alone gives the table
    of the parent with the lines of that element taken from the revision, which is neither of the two."""
    from degelmann.deltarecon.elements import split
    from degelmann.deltarecon.engines.reference_model import ReferenceModel
    revision, parent = "2d05ecfae6aeb0100eeecbf860debb2ce42e79b2", "54b4bcac9cb6d2966da6860f485fbd05df6200cd"
    assert committed(POINT_TABLE, parent) == committed(POINT_TABLE)
    entries = split(ReferenceModel(1).revision_files("liability_cashflow", revision, REPOSITORIES))
    elements = [entry for entry in entries if entry["realisation"]["path"] == POINT_TABLE]
    assert len(elements) > 1  # one per hunk of the table
    (table,) = reference_tables(reference_release(), elements)
    assert table.rows == expected_rows(source_table(revision)) != expected_rows(source_table())
    (first,) = reference_tables(reference_release(), elements[:1])
    old, new = (elements[0]["realisation"][side] for side in ("old", "new"))
    before, after = (io.BytesIO(committed(POINT_TABLE, name)).readlines() for name in (parent, revision))
    spliced = (before[:old["start"] - 1] + after[new["start"] - 1:new["start"] - 1 + new["count"]]
               + before[old["start"] - 1 + old["count"]:])
    assert first.rows == expected_rows(list(csv.reader(io.StringIO(b"".join(spliced).decode("utf-8"), newline=""))))
    assert first.rows not in (expected_rows(source_table()), expected_rows(source_table(revision)))


def test_the_reference_model_reads_the_table_from_a_patched_tree(tmp_path):
    """CAP-1, text patch: a patch of another file leaves the table as committed; a patch of the table is read."""
    lapse, table = text(LAPSE_TABLE), text(POINT_TABLE)
    first = table.splitlines()[1]
    entries = [change("chg-lapse", patch_text(LAPSE_TABLE, lapse, lapse.replace("0.", "0.0", 1)), tmp_path,
                      **{"class": "parameter"}),
               change("chg-table", patch_text(POINT_TABLE, table, table.replace(first, first.replace(",35,", ",36,", 1))),
                      tmp_path)]
    (other,) = reference_tables(reference_release(), entries[:1], tmp_path)
    assert other.rows == expected_rows(source_table())
    (patched,) = reference_tables(reference_release(), entries, tmp_path)
    issue_age = [column.name for column in patched.columns].index("issue_age")
    assert patched.rows[0][issue_age] == "36" and patched.rows[1:] == other.rows[1:]


def test_model_points_holds_every_id_of_a_run_of_the_reference_model_once(full_chain, tmp_path, monkeypatch,
                                                                           capsys):
    """CAP-1 acceptance and INV-2: the first table holds every model point id of the response once, and two
    commands write the same bytes."""
    record = full_chain["folder"] / "run-record.json"
    capsys.readouterr()
    for name in ("one", "two"):
        assert cli(monkeypatch, "model-points", record, "--output", tmp_path / name, "--repositories",
                   REPOSITORIES) == 0
    assert folder_hashes(tmp_path / "one") == folder_hashes(tmp_path / "two")
    out = capsys.readouterr().out.splitlines()
    assert out[:2] == ["model-points: 1 table of the run run-n-full", "  model_point_table: 350 rows, 20 columns"]
    document = stored(tmp_path / "one" / "model-points.json")
    assert not schema_errors(document, MODEL_POINT_TABLES)
    rows = list(csv.reader(io.StringIO((tmp_path / "one" / "model_point_table.csv").read_text("utf-8"), newline="")))
    ids = [row[0] for row in rows[1:]]
    response = stored(full_chain["folder"] / "response.json")
    assert rows[0][0] == "policy_id" and len(ids) == len(set(ids))
    assert sorted(ids) == sorted(point["model_point_id"] for point in response["model_points"])


# --- the examples of the pack -------------------------------------------------------------------

EXAMPLE = EXAMPLES / "reference"
EXAMPLE_KINDS = {"model_point_id": "key", "issue_age": "number", "sex": "category", "sum_assured": "number",
                 "policy_term_years": "number", "completed_years": "number"}


class ExampleEngine:
    """The engine of the reference example of the pack: the release is the folder ``release/`` of the
    repositories folder, the enabled text patches apply to a copy of it, and its one table is
    ``model_points.csv`` with the kinds of :data:`EXAMPLE_KINDS`."""

    stages = {"liability_cashflow": StageDeclaration(LIABILITY_CASHFLOW, ("Anzahl Verträge",))}
    realisations = frozenset({"text_patch"})
    determines = frozenset()
    holdable: dict = {}

    def repositories_folder(self, given):
        return Path(given)

    def model_point_tables(self, stage, release, enabled, manifest_dir, repositories, hold=frozenset()):
        with tempfile.TemporaryDirectory() as scratch:
            state = Path(scratch) / "release"
            shutil.copytree(Path(repositories) / "release", state)
            changes_contract.apply_changes(state, enabled, manifest_dir)
            rows = list(csv.reader(io.StringIO((state / "model_points.csv").read_text("utf-8"), newline="")))
        return (ModelPointTable("model_points", tuple(TableColumn(name, EXAMPLE_KINDS[name]) for name in rows[0]),
                                tuple(tuple(row) for row in rows[1:])),)


def test_the_examples_of_the_pack_are_what_the_tool_writes(tmp_path):
    """The model point tables of the reference full run and the breakdown of the reference comparison by
    ``sex``, as the pack shows them, are the files the tool writes for them; the tool names the file of a
    table ``<table>.csv``, the example ``full-run.model_points.csv``."""
    model_points(EXAMPLE / "full-run.run-record.json", tmp_path / "points", ExampleEngine(), repositories=EXAMPLE)
    example = stored(EXAMPLE / "full-run.model-points.json")
    written = stored(tmp_path / "points" / "model-points.json")
    (table,) = example["tables"]
    assert (EXAMPLE / table["data"]["path"]).read_bytes() == (tmp_path / "points" / "model_points.csv").read_bytes()
    written["tables"][0]["data"]["path"] = table["data"]["path"]
    assert written == example
    breakdown(EXAMPLE / "compare.run-record.json", tmp_path / "breakdown.json", ExampleEngine(), repositories=EXAMPLE,
              attribute="sex")
    assert (tmp_path / "breakdown.json").read_bytes() == (EXAMPLE / "compare.breakdown.json").read_bytes()


def test_the_element_example_of_the_pack_is_what_the_tool_writes(tmp_path):
    """C8: the manifest of elements of the pack is the split the tool makes of the second revision of
    ``changes.derived.json``: the files before it are those of the release, the files after it those of the release
    with the two text patches of the claim expense of ``changes.json`` applied, as :class:`ExampleEngine` applies
    them."""
    from degelmann.deltarecon.derive import build_element_manifest
    from degelmann.deltarecon.elements import split
    from degelmann.deltarecon.protocol import ChangedFile, RevisionFiles
    example = stored(EXAMPLE / "changes.elements.json")
    before, revision = (change["id"] for change in stored(EXAMPLE / "changes.derived.json")["changes"][:2])
    enabled = [change for change in stored(EXAMPLE / "changes.json")["changes"]
               if change["id"] in ("chg-claim-expense-parameter", "chg-claim-expense-rule")]
    state = tmp_path / "release"
    shutil.copytree(EXAMPLE / "release", state)
    changes_contract.apply_changes(state, enabled, EXAMPLE)
    files = RevisionFiles("git", before, revision, tuple(
        ChangedFile(path, change_class, (EXAMPLE / "release" / path).read_bytes(), (state / path).read_bytes())
        for path, change_class in (("parameters.csv", "parameter"), ("projection.rules", "code"))), ())
    assert split(files) == example["changes"]
    assert build_element_manifest(files, "liability_cashflow", example["base_release"]) == example
