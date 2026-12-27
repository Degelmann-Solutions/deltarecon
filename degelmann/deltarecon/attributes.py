"""The model point tables of a run state, and the breakdown of a comparison by attribute.

Contract 3.4 defines two documents for them: the model point tables of ``contracts/v3/run.md``,
``model_point_tables``, and the breakdown result of ``contracts/v3/compare.md``,
``breakdown_result``. Both come from the optional engine operation ``model_point_tables``
(:class:`~degelmann.deltarecon.protocol.Engine`): the tables of the state a run read, each column
with the kind the engine declares. An engine without the operation works with every other command;
both procedures here then end with a usage error that names the operation.

The state of a run is that of its response: the release, the enabled changes of every type, checked
against the manifest beside the response as a run checks them, and the held kinds
(:func:`response_state`). Neither procedure runs a state.

The tables an engine gives are checked before anything is written (:func:`check_tables`): table names
are lower-case identifiers and unique; the columns, the rows, and the links of a table are each a tuple
or a list, and each link is a text; every column has a name, once per table, and one of the kinds
``category``, ``number``, ``date``, and ``key``; every row is a tuple of one text per column; the first
table names no link, and its first column is a key that holds the model point id, and every model point
id of the response; a further table names one or more links, each once, and each a key column of it and
of the first table. These rules hold for every row. Two more hold for the rows of the run's points only,
which are the rows of the first table whose id the response names and the rows of a further table that
belong to such a point: each id stands once (reader rule 21 of the run contract), and a number is decimal
text under the reader grammar of the number format and a date ``YYYY-MM-DD`` of the Gregorian calendar in the
years 0001 to 9999 (reader rule 22). An engine may give a number in that grammar instead of its text in the
source (contract 3.7); nothing here compares the two. A fault is the engine's and a usage error that names the
table, the column, and the model point; nothing is written.
Every other row that breaks one of these two rules is left out: each row of an id that the first table
repeats, a row of the first table without an id, and a row with an unreadable number or date. So a fault
under reader rule 21 or 22 stops neither procedure in a row that belongs only to points a subset run leaves
out, or to no model point.

``model-points`` (:func:`model_points`) reads the record of a succeeded run and writes, into a new
folder, one CSV file per table, ``<name>.csv``, a copy of the run's response under the name the record
gives it, and the document ``model-points.json``, whose member ``response`` references that copy with its
byte hash (contract 3.5), so that reader rule 21 applies from the document. When rows are left out, its
member ``left_out`` (contract 3.5) names each by its table, its number among the rows the engine gives,
counted from 1, the reader rules it breaks, and, for a row of the first table that has one, its model point
id; when no row is left out the document has no such member. ``release`` and ``changes`` are those of the
response, unchanged: their paths stay relative to the folder of the recorded response. A response named
``model-points.json`` or as the file of a table is a usage error; nothing is written.

``breakdown`` (:func:`breakdown`) reads the record of a comparison with the outcome ``compared`` under
reader rules 15 to 17 of the run contract and reader rules 14 to 16 of the compare contract
(:func:`read_comparison`), its request and its compare result, which sit beside the record, its deviation
file, and the two responses its request names; only then it asks the engine for the model point tables of
the states of both compared responses, and writes the breakdown result into a new file of an existing
folder:

- The model points both responses hold are compared; a point the newer (right) response holds alone
  is added, one the older (left) response holds alone removed. Values are taken only from rows that belong
  to a model point of the response of their side. A table may hold more points, such as the points a subset
  run left out: a row that belongs to such points alone gives no value, and a row of a further table that one
  of them shares with a point of the response gives its values to the latter alone. The rows the check leaves
  out are counted per side in :class:`BreakdownResult`, which the command prints; the breakdown result does
  not name them.
- Per quantity the model points of its rows in the deviation file; quantities with the same points
  form one group, its quantities in domain order. Groups stand by their number of deviating points,
  the largest first, then by the domain order of their first quantity.
- A line per attribute of the older side: for a category the values of the deviating points, for a
  number or a date the range from their least to their greatest value, and whether a deviating point
  has no value; and the number of compared points that have such a value, a value in the range, or
  no value when a deviating point has none. A point with several rows in a linked table counts when
  one of them has such a value; a point without a row has no value. Lines stand by that number, the
  smallest first, then in column order; an attribute that every compared point has is left out.
- A line per attribute whose value differs between the two sides for a compared point, with the
  number of such points, or with the side that alone has the attribute. An attribute is its table, its
  column name, and its kind, and a key column is none: a column that is an attribute of two kinds on the
  two sides is two attributes, one the older side has alone and one the newer side has alone, and a
  column that is a key column on one side only is an attribute of the other side alone.
- The added and the removed points form a group each, broken down in the same way over the points of
  the newer or the older side.
- With an attribute named, per group and per value of that attribute: the compared points with the
  value, the deviating ones, and per quantity of the group the sum of right minus left over its rows
  in the deviation file, every period, undiscounted, rounded once (``walk.exact_sum``) and written in the
  writer form of the number format. A point with several linked rows counts under each of its values. The
  name is the column name of an attribute, or its ``<table>.<column>``; one that is the column name of one
  attribute and the ``<table>.<column>`` of another is read as the column name, and the printout says so. A key
  column is refused under either name, but a name that an attribute has too, in either way, is read as that of
  the attribute (:func:`resolve_attribute`).

The breakdown states counts, values, and ranges; it names no cause. Neither document holds a time or
a generated id, so the same input gives the same bytes. :func:`render` prints a breakdown result from the
document, and with it the second reading of the attribute's name, which the document does not hold.
"""
from __future__ import annotations

import re
import shutil
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from . import changes as changes_contract
from .compare import COMPARE_REQUEST, COMPARE_SCHEMA, read_result_deviations
from .derive import new_file
from .documents import (CONTRACT_VERSION, RECORD_SCHEMA, RUN_SCHEMA, Rejection, artifact_path, check_artifact,
                        check_document, is_file, read_document, same_release, sha256_bytes, validator, write_new)
from .export import csv_field, format_number, is_readable_number
from .protocol import Engine, ModelPointTable, TableColumn, UsageError
from .replay import listed_artifact, read_recorded_run
from .run import check_supported_stage, load_change_set
from .walk import exact_sum

OPERATION = "model_point_tables"
TABLES_NAME = "model-points.json"
MODEL_POINT_TABLES = f"{RUN_SCHEMA}#/$defs/model_point_tables"
BREAKDOWN_RESULT = f"{COMPARE_SCHEMA}#/$defs/breakdown_result"
KINDS = ("category", "number", "date", "key")
KEY = "key"
TABLE_NAME = re.compile(r"[a-z][a-z0-9_]*")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
RECORD_SUFFIX = ".run-record.json"
MISSING = "(missing)"


# --- the state of a run and its tables ------------------------------------------------------


@dataclass(frozen=True)
class State:
    """The state a run read, as the arguments of ``Engine.open`` name it."""

    stage: str
    release: dict
    enabled: list[dict]
    manifest_dir: Path | None
    hold: frozenset[str]


def response_state(document: dict, folder: Path, engine: Engine) -> State:
    """The state of a run request or response stored in ``folder``: its stage and release, the enabled
    changes checked against the manifest its change set references, as a run checks them, and the held
    kinds. A broken rule raises a :class:`Rejection`."""
    enabled, manifest_dir = [], None
    if document["changes"]["enabled"]:
        manifest_path = check_artifact(folder, document["changes"]["manifest"])
        enabled = load_change_set(document, manifest_path, engine.realisations, engine.holdable)
        manifest_dir = manifest_path.parent
    hold = changes_contract.check_hold(document, enabled, engine.holdable)
    return State(document["stage"], document["release"], enabled, manifest_dir, hold)


def offered(engine: Engine):
    """The operation ``model_point_tables`` of the engine; a usage error when it does not offer it."""
    operation = getattr(engine, OPERATION, None)
    if not callable(operation):
        raise UsageError(f"the engine does not give the model point tables of a state: it does not offer the "
                         f"operation {OPERATION}")
    return operation


def engine_tables(engine: Engine, state: State, repositories: Path, run_id: str) -> tuple:
    """The tables the engine gives for ``state``. A rejection and a usage error pass; any other exception is a
    fault of the engine and a usage error."""
    operation = offered(engine)
    try:
        tables = operation(state.stage, state.release, state.enabled, state.manifest_dir, repositories, state.hold)
        return tuple(tables)
    except (Rejection, UsageError):
        raise
    except Exception as error:  # noqa: BLE001  (the engine's fault ends the command)
        lines = str(error).strip().splitlines()
        raise UsageError(f"the engine cannot give the model point tables of the run {run_id}: "
                         f"{type(error).__name__}" + (f": {lines[-1].strip()}" if lines else "")) from None


def _key(kind: str, text: str):
    """The value of a text under its kind: a number by its decimal value, every other kind as text.

    A number is its sign, the power of ten its digits start at, and its digits as a fraction. Together they have
    the order, the equality, and the hash of the decimal value. The ``Decimal`` of the text does not do: it holds
    an exponent of about 18 digits at most, and the reader grammar sets no limit to one."""
    if kind != "number":
        return text
    mantissa, _, exponent = text.lower().partition("e")
    whole, _, fraction = mantissa.lstrip("-").partition(".")
    digits = (whole + fraction).lstrip("0")
    if not digits:
        return 0, 0, Decimal(0)
    # The number is 0.<digits> times ten to this power. ``int`` alone refuses a text of more than 4,300 digits.
    # Nothing is calculated with a ``Decimal``: a result would be rounded to 28 digits.
    power = int(Decimal(exponent or 0)) + len(digits) - len(fraction)
    if mantissa.startswith("-"):  # of two negative numbers the one with the greater power is the lesser one
        return -1, -power, Decimal(f"-0.{digits}")
    return 1, power, Decimal(f"0.{digits}")


class PointTables:
    """The checked model point tables of one side, with the values of each attribute by model point.

    An attribute is a column that is not a key, in column order: the columns of the first table, then
    those of each further table. The values of a model point are those of its row of the first table, or
    of each of its rows of a linked table; a point without a linked row has the missing value, the empty
    text. A row whose link columns hold a missing value belongs to no model point.
    """

    def __init__(self, tables: tuple[ModelPointTable, ...]):
        self.tables = tables
        first = tables[0]
        self.points = {row[0]: row for row in first.rows}
        first_names = [column.name for column in first.columns]
        # For each further table: the positions of its link columns in the first table, and the numbers of
        # its rows by the values of its link columns.
        self._links: list[tuple[list[int], dict[tuple, list[int]]]] = []
        for table in tables[1:]:
            names = [column.name for column in table.columns]
            own = [names.index(link) for link in table.links]
            index: dict[tuple, list[int]] = {}
            for number, row in enumerate(table.rows):
                key = tuple(row[i] for i in own)
                if all(key):
                    index.setdefault(key, []).append(number)
            self._links.append(([first_names.index(link) for link in table.links], index))
        self.attributes: list[tuple[str, str, str]] = []  # table, column, kind
        self._places: list[tuple[int, int]] = []
        for t, table in enumerate(tables):
            for c, column in enumerate(table.columns):
                if column.kind != KEY:
                    self.attributes.append((table.name, column.name, column.kind))
                    self._places.append((t, c))
        self._cache: dict[int, dict[str, tuple[str, ...]]] = {}

    def linked_numbers(self, t: int, point: str) -> list[int]:
        """The numbers of the rows of the further table ``t`` (counted from 1) that belong to ``point``."""
        links, index = self._links[t - 1]
        key = tuple(self.points[point][i] for i in links)
        return index.get(key, []) if all(key) else []

    def values(self, position: int, point: str) -> tuple[str, ...]:
        """The values of the attribute at ``position`` for ``point``, the empty text for a missing one."""
        cached = self._cache.setdefault(position, {})
        if point not in cached:
            t, c = self._places[position]
            if t == 0:
                cached[point] = (self.points[point][c],)
            else:
                rows = self.tables[t].rows
                cached[point] = tuple(rows[number][c] for number in self.linked_numbers(t, point)) or ("",)
        return cached[point]

    def position(self, table: str, name: str, kind: str | None = None) -> int | None:
        """The position of the attribute ``name`` of ``table``; with ``kind``, only when it has that kind."""
        for position, (owner, column, own) in enumerate(self.attributes):
            if (owner, column) == (table, name) and kind in (None, own):
                return position
        return None


def check_tables(tables: tuple, ids, run_id: str) -> tuple[PointTables, list[dict]]:
    """The tables an engine gives for the state of the run ``run_id`` without the rows to leave out, and the
    list that names these rows, once the tables pass the rules of a model point table and the first table holds
    every id of ``ids``, the model points of the run's response.

    Reader rules 21 and 22 of the run contract, an id that stands once and readable numbers and dates, hold for
    the rows of the run's points: a row of the first table whose id is one of ``ids``, and a row of a further
    table that belongs to such a point. A fault there, and a fault under any other rule in any row, is a usage
    error that names the table, the column, and the model point. Every other row that breaks rule 21 or 22 is
    left out. The list has one entry per row left out, as the member ``left_out`` of a document of model point
    tables holds it, by table and then by number; it is empty when no row is left out."""
    where = f"the model point tables the engine gives for the run {run_id}"
    if not tables:
        raise UsageError(f"{where} hold no table")
    id_schema = validator("common.schema.json#/$defs/id")
    names = []
    for table in tables:
        if not isinstance(table, ModelPointTable):
            raise UsageError(f"{where} hold {type(table).__name__}, which is no model point table")
        if not isinstance(table.name, str) or not TABLE_NAME.fullmatch(table.name):
            raise UsageError(f"{where} hold a table named {table.name!r}, which is no lower-case identifier")
        if table.name in names:
            raise UsageError(f"{where} hold the table {table.name} twice")
        names.append(table.name)
        for member in ("columns", "rows", "links"):
            value = getattr(table, member)
            if not isinstance(value, (tuple, list)):
                raise UsageError(f"the table {table.name} of {where} gives its {member} as {type(value).__name__}, "
                                 "not as a tuple or a list")
        for link in table.links:
            if not isinstance(link, str):
                raise UsageError(f"the table {table.name} of {where} names a link that is no text: {link!r}")
        columns = list(table.columns)
        if not columns:
            raise UsageError(f"the table {table.name} of {where} has no column")
        seen = set()
        for column in columns:
            if not isinstance(column, TableColumn) or not isinstance(column.name, str) \
                    or not id_schema.is_valid(column.name):
                raise UsageError(f"the table {table.name} of {where} holds a column that has no name a column can "
                                 f"have: {column!r}")
            if column.name in seen:
                raise UsageError(f"the table {table.name} of {where} holds the column {column.name} twice")
            seen.add(column.name)
            if column.kind not in KINDS:
                raise UsageError(f"the column {column.name} of the table {table.name} of {where} has no declared kind "
                                 f"or an unknown one, {column.kind!r}; a kind is one of {', '.join(KINDS)}")
        for number, row in enumerate(table.rows, start=1):
            if not isinstance(row, tuple):  # table_bytes finds a row of one missing value by comparing tuples
                raise UsageError(f"the table {table.name} of {where} gives its row {number} as {type(row).__name__}, "
                                 "not as a tuple")
            if len(row) != len(columns) or not all(isinstance(value, str) for value in row):
                raise UsageError(f"the row {number} of the table {table.name} of {where} does not hold one text per "
                                 "column")
    first = tables[0]
    kinds = {column.name: column.kind for column in first.columns}
    if first.links:
        raise UsageError(f"the first table {first.name} of {where} names links; only a further table links to it")
    if first.columns[0].kind != KEY:
        raise UsageError(f"the first column {first.columns[0].name} of the first table {first.name} of {where} holds "
                         f"the model point id and is a key column, not a column of the kind {first.columns[0].kind}")
    for table in tables[1:]:
        own = {column.name: column.kind for column in table.columns}
        if not table.links or len(set(table.links)) != len(table.links):
            raise UsageError(f"the table {table.name} of {where} names no link to the first table, or one twice")
        for link in table.links:
            if own.get(link) != KEY or kinds.get(link) != KEY:
                raise UsageError(f"the table {table.name} of {where} links by the column {link!r}, which is not a key "
                                 f"column of it and of the first table {first.name}")
    wanted, seen_ids = set(ids), set()
    for row in first.rows:
        if row[0] in wanted and row[0] in seen_ids:
            raise UsageError(f"the first table {first.name} of {where} holds the model point {row[0]} twice")
        seen_ids.add(row[0])
    absent = sorted(wanted - seen_ids)
    if absent:
        raise UsageError(f"the first table {first.name} of {where} lacks the model point {absent[0]} of the run")
    # For each table, the rows of the run's points: the number of a row, from 0, and the point it belongs to, of
    # several points that share a row of a further table the one that stands first in the first table.
    owners: list[dict[int, str]] = [{r: row[0] for r, row in enumerate(first.rows) if row[0] in wanted}]
    given = PointTables(tables)
    for t in range(1, len(tables)):
        owned: dict[int, str] = {}
        for point in owners[0].values():
            for r in given.linked_numbers(t, point):
                owned.setdefault(r, point)
        owners.append(owned)
    # The rows to leave out, by table and number, both from 0, each with the reader rules it breaks.
    times = Counter(row[0] for row in first.rows)
    broken: dict[tuple[int, int], set[int]] = {
        (0, r): {21} for r, row in enumerate(first.rows) if not row[0] or times[row[0]] > 1}
    for t, table in enumerate(tables):
        for c, column in enumerate(table.columns):
            if column.kind not in ("number", "date"):
                continue
            for r, row in enumerate(table.rows):
                text = row[c]
                if not text or (is_readable_number(text) if column.kind == "number" else _is_date(text)):
                    continue
                if r not in owners[t]:
                    broken.setdefault((t, r), set()).add(22)
                    continue
                what = "a number" if column.kind == "number" else "a date YYYY-MM-DD"
                raise UsageError(f"the table {table.name} of {where} holds {text[:40]!r} in the column {column.name} "
                                 f"for the model point {owners[t][r]}, which is not {what}")
    left_out = []
    for t, r in sorted(broken):
        entry = {"table": tables[t].name, "row": r + 1, "rules": sorted(broken[t, r])}
        if t == 0 and first.rows[r][0]:
            entry["model_point_id"] = first.rows[r][0]
        left_out.append(entry)
    kept = tuple(replace(table, rows=tuple(row for r, row in enumerate(table.rows) if (t, r) not in broken))
                 for t, table in enumerate(tables))
    return PointTables(kept), left_out


def _is_date(text: str) -> bool:
    if not DATE.fullmatch(text):
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def table_bytes(table: ModelPointTable) -> bytes:
    """The CSV file of a table: the column names, then the rows, in the given order. A missing value is an empty
    field; a row of one empty field is written ``""``, so that it is no empty line. A line feed or a carriage
    return belongs to its value, whose field is then quoted."""
    lines = [",".join(csv_field(column.name) for column in table.columns)]
    for row in table.rows:
        lines.append('""' if row == ("",) else ",".join(csv_field(value) for value in row))
    return ("\n".join(lines) + "\n").encode("utf-8")


# --- model-points --------------------------------------------------------------------------


@dataclass
class ModelPointsResult:
    document_path: Path
    document: dict = field(repr=False)
    rows: dict[str, int] = field(default_factory=dict)  # the number of rows written by table


def model_points(record_path: Path | str, output: Path | str, engine: Engine,
                 repositories: Path | str | None = None) -> ModelPointsResult:
    """Write the model point tables of the state of a recorded succeeded run into the new folder ``output``,
    with a copy of the run's response under its recorded name, which the document references. A row outside the
    run's points that breaks reader rule 21 or 22 is not written; the document names it in ``left_out``."""
    output = Path(output).resolve()
    if output.exists():
        raise UsageError(f"{output} exists already; model-points writes a new folder")
    offered(engine)
    repositories = engine.repositories_folder(repositories)
    recorded = read_recorded_run(Path(record_path), engine.stages)
    response = recorded.response
    state = response_state(response, recorded.folder, engine)
    ids = [point["model_point_id"] for point in response["model_points"]]
    checked, left_out = check_tables(engine_tables(engine, state, repositories, response["run_id"]), ids,
                                     response["run_id"])
    tables = checked.tables
    files = {f"{table.name}.csv": table_bytes(table) for table in tables}
    response_name = recorded.response_ref["path"]  # a name without a folder: the response sits beside its record
    if response_name == TABLES_NAME or response_name in files:
        raise UsageError(f"the response of the run is named {response_name}, as a file that model-points writes "
                         "for the tables; nothing is written")
    response_bytes = artifact_path(recorded.folder, recorded.response_ref).read_bytes()
    document = {
        "document": "model_point_tables", "contract_version": CONTRACT_VERSION, "stage": response["stage"],
        "run_id": response["run_id"], "response": {"path": response_name, "sha256": sha256_bytes(response_bytes)},
        "release": response["release"], "changes": response["changes"],
        "tables": [{"name": table.name,
                    "data": {"path": f"{table.name}.csv", "sha256": sha256_bytes(files[f"{table.name}.csv"])},
                    "columns": [{"name": column.name, "kind": column.kind} for column in table.columns],
                    "links": list(table.links)} for table in tables],
    }
    if left_out:
        document["left_out"] = left_out
    data = check_document(document, MODEL_POINT_TABLES, TABLES_NAME)
    output.mkdir(parents=True)
    try:
        for name, content in files.items():
            write_new(output / name, content)
        write_new(artifact_path(output, recorded.response_ref), response_bytes)
        write_new(output / TABLES_NAME, data)
    except BaseException:  # also an interruption: leave no part of the folder behind
        shutil.rmtree(output, ignore_errors=True)
        raise
    return ModelPointsResult(output / TABLES_NAME, document, {table.name: len(table.rows) for table in tables})


# --- breakdown -----------------------------------------------------------------------------


@dataclass
class Comparison:
    """A comparison with the outcome ``compared`` as its record lists it, after the reader rules."""

    record_path: Path
    request: dict = field(repr=False)
    result: dict = field(repr=False)
    rows: list[dict] = field(repr=False)  # the rows of the deviation file, in file order
    hashes: dict[str, str] = field(repr=False)  # the SHA-256 of the result and of the deviation file
    sides: dict[str, tuple[dict, Path]] = field(repr=False)  # the response of each side and its folder


def read_comparison(record_path: Path | str, stages) -> Comparison:
    """Read the record of a comparison with the outcome ``compared`` under rules 15 to 17 of the run contract,
    as :func:`~degelmann.deltarecon.replay.read_recorded_run` reads the record of a run, and under rules 14 to
    16 of the compare contract, the reader rules of a breakdown, in this order: every listed artifact exists
    with its hash (run rule 15), and the record and every document it lists (the request, the result, and the
    signature table when it lists one) name one stage (run rule 16); the listed result has the outcome
    ``compared`` and the compare id of the request, and the listed deviation file is the one the result names
    (compare rule 14, ``result_mismatch``); the deviation file passes rules 8 to 13 of the compare contract;
    each response the request names is of the stage of the record (``stage_mismatch``) and is the succeeded
    run the result names for its side (compare rule 15, ``response_mismatch``); the record holds the release
    identities of the two compared responses, left and right (run rule 17, ``request_mismatch``); every model
    point of the deviation file is one both responses name (compare rule 16, ``uncompared_model_point``). The
    record of another procedure or outcome, a request or result that does not sit beside the record, and a file
    that cannot be read are usage errors; a broken rule raises a :class:`Rejection`."""
    record_path = Path(record_path).resolve()
    folder = record_path.parent
    if not is_file(record_path):
        raise UsageError(f"no compare record at {record_path}")
    record = read_document(record_path, RECORD_SCHEMA)
    if record["procedure"]["type"] != "compare" or record["outcome"] != "compared":
        raise UsageError(f"only the record of a comparison with the outcome compared has a deviation file to break "
                         f"down, not one of the procedure {record['procedure']['type']} with the outcome "
                         f"{record['outcome']}")
    check_supported_stage(record["stage"], stages)
    for entry in record["inputs"] + record["outputs"]:  # rule 15
        check_artifact(folder, entry["artifact"])
    request_ref = listed_artifact(record["inputs"], "request", what="a comparison")
    result_ref = listed_artifact(record["outputs"], "result", what="a comparison")
    deviations_ref = listed_artifact(record["outputs"], "deviations", what="a comparison")
    table_ref = listed_artifact(record["outputs"], "signature_table", required=False, what="a comparison")
    if "/" in request_ref["path"] or "/" in result_ref["path"]:
        raise UsageError("the request and the result of the comparison must sit beside its record")
    request = read_document(artifact_path(folder, request_ref), COMPARE_REQUEST)
    result = read_document(artifact_path(folder, result_ref), COMPARE_SCHEMA, "compare_result")
    table = read_document(artifact_path(folder, table_ref), COMPARE_SCHEMA, "signature_table") if table_ref else None
    if any(document is not None and document["stage"] != record["stage"]
           for document in (request, result, table)):  # rule 16
        raise Rejection("stage_mismatch", "The record and a document it lists name different stages.")
    if result["outcome"] != "compared" or result["compare_id"] != request["compare_id"] \
            or result["deviations"] != deviations_ref:  # rule 14 of the compare contract
        raise Rejection("result_mismatch", "The record lists a compare result that is not the compared result of "
                        "its request, or another deviation file than that result names.")
    rows = read_result_deviations(result, folder)  # rules 8 to 13 of the compare contract
    sides = {}
    for side in ("left", "right"):  # rule 15 of the compare contract
        path = check_artifact(folder, request[side]["response"])
        response = read_document(path, RUN_SCHEMA, "run_response")
        if response.get("stage", record["stage"]) != record["stage"]:
            raise Rejection("stage_mismatch", f"The {side} response names another stage than the record.")
        if response["outcome"] != "succeeded" or response["run_id"] != result[side]["run_id"]:
            raise Rejection("response_mismatch", f"The {side} response is not the succeeded run the compare result "
                            "names for its side.")
        sides[side] = (response, path.parent)
    releases = record["releases"]  # rule 17 of the run contract
    if len(releases) != 2 or not all(same_release(release, sides[side][0]["release"])
                                     for release, side in zip(releases, ("left", "right"))):
        raise Rejection("request_mismatch", "The record does not hold the release identities of the two compared "
                        "runs, the left one first.")
    named = [{point["model_point_id"] for point in sides[side][0]["model_points"]} for side in ("left", "right")]
    outside = sorted({row["model_point_id"] for row in rows} - (named[0] & named[1]))
    if outside:  # rule 16 of the compare contract, before the engine is asked for a table
        raise Rejection("uncompared_model_point", "The deviation file names a model point that the two responses "
                        "do not both name.", model_point_ids=outside)
    return Comparison(record_path, request, result, rows,
                      {"result": result_ref["sha256"], "deviations": deviations_ref["sha256"]}, sides)


@dataclass
class BreakdownResult:
    path: Path
    document: dict = field(repr=False)
    name: str = ""  # the name of the comparison: its record file without ``.run-record.json``
    # The number of rows :func:`check_tables` leaves out of the tables of each side, ``left`` and ``right``.
    left_out: dict[str, int] = field(default_factory=dict)
    # The table and the column of another attribute that the name of the attribute broken down by can also be
    # read as; ``None`` without one.
    other_reading: tuple[str, str] | None = None


def comparison_name(record_path: Path) -> str:
    name = Path(record_path).name
    return name[:-len(RECORD_SUFFIX)] if name.endswith(RECORD_SUFFIX) and name != RECORD_SUFFIX else Path(name).stem


def _line(tables: PointTables, position: int, deviating: list[str], universe: list[str]) -> dict | None:
    """The line of one attribute for the points ``deviating`` among the points ``universe``; ``None`` when
    every point of the universe has such a value."""
    table, name, kind = tables.attributes[position]
    keys: dict = {}  # value -> its least source text among the deviating points
    missing = False
    for point in deviating:
        for text in tables.values(position, point):
            if not text:
                missing = True
                continue
            key = _key(kind, text)
            keys[key] = min(keys.get(key, text), text)
    if kind == "category":
        def selects(text: str) -> bool:
            return (not text and missing) or (bool(text) and text in keys)
    else:
        low, high = (min(keys), max(keys)) if keys else (None, None)

        def selects(text: str) -> bool:
            return (not text and missing) or (bool(text) and low is not None and low <= _key(kind, text) <= high)
    count = sum(1 for point in universe if any(selects(text) for text in tables.values(position, point)))
    if count == len(universe):
        return None
    line = {"table": table, "attribute": name, "kind": kind, "points": count}
    if kind == "category":
        line["values"] = sorted(keys)
    elif keys:
        line["range"] = {"from": keys[min(keys)], "to": keys[max(keys)]}
    line["missing"] = missing
    return line


def lines_of(tables: PointTables, deviating: list[str], universe: list[str]) -> list[dict]:
    """The lines of every attribute that confines ``deviating`` within ``universe``: by the number of points,
    the smallest first, then in column order."""
    found = []
    for position in range(len(tables.attributes)):
        line = _line(tables, position, deviating, universe)
        if line is not None:
            found.append((line["points"], position, line))
    return [line for _, _, line in sorted(found, key=lambda entry: entry[:2])]


def differing(left: PointTables, right: PointTables, compared: list[str]) -> list[dict]:
    """In the column order of the older side: each attribute both sides have whose value differs between them
    for a compared point, with the number of such points, and each attribute the older side has alone, with
    its side ``left``; then each attribute the newer side has alone, with its side ``right``, in the column
    order of the newer side (``contracts/v3/compare.md``, ``differing``). An attribute is its table, its column
    name, and its kind, as in a breakdown result since 3.5, and a key column is none: a column that is an attribute
    of two kinds on the two sides gives an entry with the side ``left`` and one with the side ``right``, and a
    column that is a key column on one side only gives one entry, with the side of the other."""
    lines = []
    for position, (table, name, kind) in enumerate(left.attributes):
        other = right.position(table, name, kind)
        if other is None:
            lines.append({"table": table, "attribute": name, "side": "left"})
            continue
        count = sum(1 for point in compared
                    if {_key(kind, text) if text else None for text in left.values(position, point)}
                    != {_key(kind, text) if text else None for text in right.values(other, point)})
        if count:
            lines.append({"table": table, "attribute": name, "points": count})
    lines += [{"table": table, "attribute": name, "side": "right"} for table, name, kind in right.attributes
              if left.position(table, name, kind) is None]
    return lines


def resolve_attribute(tables: PointTables, name: str) -> tuple[int, int | None]:
    """The position of the attribute ``name`` of the older side: the column name of one attribute, or its
    ``<table>.<column>``. A name that no attribute has, such as that of a key column alone, is a usage error, and
    so is a column name that attributes of two tables have.

    An attribute whose column name holds a dot is taken by that name. When the name is also the
    ``<table>.<column>`` of another attribute, the position of that one, which is not taken, comes second; else
    ``None`` does."""
    table, _, column = name.partition(".")  # the name of a table holds no dot
    qualified = tables.position(table, column)
    named = [p for p, (_, own, _) in enumerate(tables.attributes) if own == name]
    if len(named) > 1:
        owners = ", ".join(tables.attributes[p][0] for p in named)
        raise UsageError(f"the attribute {name} stands in the tables {owners}; name it as <table>.{name}")
    if named:
        return named[0], qualified
    if qualified is not None:
        return qualified, None
    if any(name in (c.name, f"{t.name}.{c.name}") for t in tables.tables for c in t.columns if c.kind == KEY):
        raise UsageError(f"{name} is a key column, which is no attribute")
    raise UsageError(f"the older side has no attribute {name}")


def detail(tables: PointTables, position: int, deviating: list[str], universe: list[str], rows: list[dict],
           quantities: list[str]) -> list[dict]:
    """Per value of the attribute at ``position``: the points of ``universe`` that have it, the deviating
    ones, and per quantity the exact sum of right minus left over the rows of a point that has it; a point
    with several linked rows counts under each of its values. Values by their order, the missing one last."""
    kind = tables.attributes[position][2]
    entries: dict = {}

    def keys_of(point: str) -> set:
        return {_key(kind, text) if text else None for text in tables.values(position, point)}

    for point in universe:
        for text in tables.values(position, point):
            key = _key(kind, text) if text else None
            entry = entries.setdefault(key, {"text": text or None, "points": set(), "deviating": set()})
            if text and text < entry["text"]:
                entry["text"] = text
            entry["points"].add(point)
    for point in deviating:
        for key in keys_of(point):
            entries[key]["deviating"].add(point)
    wanted = set(quantities)
    terms = {key: {q: ([], []) for q in quantities} for key in entries}
    point_keys: dict[str, set] = {}
    for row in rows:
        if row["quantity"] not in wanted:
            continue
        point = row["model_point_id"]
        if point not in point_keys:
            point_keys[point] = keys_of(point)
        for key in point_keys[point]:  # the raw values as terms, so the sum is rounded once, as in the walk
            values, pairs = terms[key][row["quantity"]]
            values += (row["right"], -row["left"])
            pairs.append((row["left"], row["right"]))
    ordered = sorted((key for key in entries if key is not None)) + ([None] if None in entries else [])
    values = []
    for key in ordered:
        entry = entries[key]
        sums = []
        for quantity in quantities:
            total = exact_sum(*terms[key][quantity], absolute=False)
            sums.append({"quantity": quantity, **({"sum": format_number(total)} if total is not None else {})})
        values.append({"value": entry["text"], "points": len(entry["points"]), "deviating": len(entry["deviating"]),
                       "sums": sums})
    return values


def breakdown(record_path: Path | str, output: Path | str, engine: Engine, repositories: Path | str | None = None,
              attribute: str | None = None) -> BreakdownResult:
    """Break the comparison of a compare record down by the attributes of its model points and write the
    breakdown result to the new file ``output``, in an existing folder. The rows of the tables outside the points
    of a side's run that break reader rule 21 or 22 are left out and counted in the result returned; the document
    does not name them."""
    output = new_file(output, "the breakdown")
    offered(engine)
    repositories = engine.repositories_folder(repositories)
    comparison = read_comparison(record_path, engine.stages)
    responses = {side: comparison.sides[side][0] for side in ("left", "right")}
    ids = {side: [point["model_point_id"] for point in responses[side]["model_points"]] for side in responses}
    tables, left_out = {}, {}
    for side, (response, folder) in comparison.sides.items():
        state = response_state(response, folder, engine)
        tables[side], rows_left_out = check_tables(engine_tables(engine, state, repositories, response["run_id"]),
                                                   ids[side], response["run_id"])
        left_out[side] = len(rows_left_out)
    compared = sorted(set(ids["left"]) & set(ids["right"]))
    added, removed = sorted(set(ids["right"]) - set(ids["left"])), sorted(set(ids["left"]) - set(ids["right"]))
    result, rows = comparison.result, comparison.rows
    order = [quantity["name"] for quantity in result["quantities"]]
    by_quantity: dict[str, set[str]] = {}
    for row in rows:
        by_quantity.setdefault(row["quantity"], set()).add(row["model_point_id"])
    grouped: dict[frozenset, list[str]] = {}
    for name in order:
        if name in by_quantity:
            grouped.setdefault(frozenset(by_quantity[name]), []).append(name)
    groups = sorted(grouped.items(), key=lambda item: (-len(item[0]), order.index(item[1][0])))
    position, other = resolve_attribute(tables["left"], attribute) if attribute is not None else (None, None)
    document = {
        "document": "breakdown_result", "contract_version": CONTRACT_VERSION, "stage": result["stage"],
        "compare_id": result["compare_id"], "sha256": comparison.hashes,
        "left": result["left"]["run_id"], "right": result["right"]["run_id"], "compared": len(compared),
    }
    if position is not None:
        table, name, kind = tables["left"].attributes[position]
        document["attribute"] = {"table": table, "name": name, "kind": kind}
    document["groups"] = []
    for points, quantities in groups:
        deviating = sorted(points)
        group = {"quantities": quantities, "deviating": len(deviating),
                 "lines": lines_of(tables["left"], deviating, compared)}
        if position is not None:
            group["detail"] = detail(tables["left"], position, deviating, compared, rows, quantities)
        document["groups"].append(group)
    document["differing"] = differing(tables["left"], tables["right"], compared)
    for member, points, side in (("added", added, "right"), ("removed", removed, "left")):
        document[member] = {"count": len(points),
                            "lines": lines_of(tables[side], points, ids[side]) if points else []}
    write_new(output, check_document(document, BREAKDOWN_RESULT, output.name))
    return BreakdownResult(output, document, comparison_name(comparison.record_path), left_out,
                           tables["left"].attributes[other][:2] if other is not None else None)


# --- the printout --------------------------------------------------------------------------


def printable(text: str) -> str:
    """A text as one printed line: a text with a control character in its escaped form."""
    return text if text.isprintable() else ascii(text)


def _points(count: int) -> str:
    return f"{count} model point{'' if count == 1 else 's'}"


def _values(line: dict) -> str:
    if "values" in line:
        shown = [printable(value) for value in line["values"]]
    elif "range" in line:
        low, high = line["range"]["from"], line["range"]["to"]
        shown = [printable(low) if low == high else f"from {printable(low)} to {printable(high)}"]
    else:
        shown = []
    return ", ".join(shown + ([MISSING] if line["missing"] else []))


def render(document: dict, name: str, other_reading: tuple[str, str] | None = None) -> list[str]:
    """The printout of a breakdown result, from the document alone. ``name`` names the comparison. With
    ``other_reading`` of the :class:`BreakdownResult`, which the document does not hold, a last line names the column
    that the breakdown is by and the other one that its name can be read as."""
    tables = {line["table"] for group in document["groups"] for line in group["lines"]}
    tables |= {line["table"] for line in document["differing"]}
    tables |= {line["table"] for side in ("added", "removed") for line in document[side]["lines"]}
    if "attribute" in document:
        tables.add(document["attribute"]["table"])
    qualified = len(tables) > 1

    def attribute(line: dict) -> str:
        return printable(f"{line['table']}.{line['attribute']}" if qualified else line["attribute"])

    shown: dict[str, bool] = {"range": False, "missing": False}

    def table(lines: list[dict], of: str, none: str) -> list[str]:
        if not lines:
            return [f"  {none}"]
        width = max([len("attribute")] + [len(attribute(line)) for line in lines])
        printed = [f"  {'points':>6}  {'attribute':<{width}}  values of {of}"]
        for line in lines:
            shown["range"] |= "range" in line and line["range"]["from"] != line["range"]["to"]
            shown["missing"] |= line["missing"]
            printed.append(f"  {line['points']:>6}  {attribute(line):<{width}}  {_values(line)}".rstrip())
        return printed

    printed = [f"{name}: {document['stage']}, {document['compared']} compared, {document['added']['count']} added, "
               f"{document['removed']['count']} removed"]
    if not document["groups"]:
        printed.append("no model point deviates")
    for group in document["groups"]:
        printed.append(f"{', '.join(group['quantities'])}: {_points(group['deviating'])} "
                       f"{'deviates' if group['deviating'] == 1 else 'deviate'}")
        printed += table(group["lines"], "the deviating model points", "no attribute confines the deviation")
        if "detail" in group:
            printed += _detail(document["attribute"], group, qualified)
    for member, label, of in (("added", "added", "newer"), ("removed", "removed", "older")):
        entry = document[member]
        if entry["count"]:
            printed.append(f"{label}: {_points(entry['count'])}, among the model points of the {of} side")
            printed += table(entry["lines"], f"the {label} model points",
                             f"no attribute confines the {label} model points")
    if document["differing"]:
        width = max([len("attribute")] + [len(attribute(line)) for line in document["differing"]])
        printed.append("input data that differ between the two sides, for the compared model points:")
        printed.append(f"  {'points':>6}  attribute")
        for line in document["differing"]:
            count = line["points"] if "points" in line else ""
            where = f"  only on the {line['side']} side" if "side" in line else ""
            printed.append(f"  {count:>6}  {attribute(line):<{width}}{where}".rstrip())
    if shown["range"]:
        printed.append("A range counts every model point whose value lies in it, its ends included.")
    if shown["missing"]:
        printed.append(f"{MISSING} counts every model point without a value.")
    if qualified:
        printed.append("A model point with several rows in a linked table counts when one of its rows has such a "
                       "value" + (", and under each of its values in a breakdown by one attribute." if "attribute"
                                  in document else "."))
    if other_reading is not None:
        taken, (table_name, column) = printable(document["attribute"]["name"]), other_reading
        printed.append(f"The name {taken} is read as the column {taken} of the table {document['attribute']['table']}; "
                       f"it can also be read as the column {printable(column)} of the table {table_name}.")
    return printed


def _detail(named: dict, group: dict, qualified: bool) -> list[str]:
    label = printable(f"{named['table']}.{named['name']}" if qualified else named["name"])
    rows = [[MISSING if entry["value"] is None else printable(entry["value"]), str(entry["points"]),
             str(entry["deviating"])] + [total.get("sum", "not finite") for total in entry["sums"]]
            for entry in group["detail"]]
    header = [label, "points", "deviating"] + [f"sum {quantity}" for quantity in group["quantities"]]
    widths = [max(len(row[i]) for row in rows + [header]) for i in range(len(header))]

    def joined(cells: list[str]) -> str:
        return "  " + "  ".join(cell.ljust(widths[0]) if i == 0 else cell.rjust(widths[i])
                                for i, cell in enumerate(cells))

    return [f"  by {label}, every compared model point, the sums of right minus left over the deviation file:",
            joined(header)] + [joined(row) for row in rows]
