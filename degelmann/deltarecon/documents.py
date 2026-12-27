"""JSON documents of the stage contracts: reading, checking, hashing, and writing.

Reading follows the order of ``contracts/v3/README.md``: the JSON profile, the contract
version, and then the schema. Every broken rule raises a :class:`Rejection` that carries
the diagnostic of the contract.

The tool writes contract version 3.7 and reads 1.0, 2.0, 3.0, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, and 3.7. A document
is checked against the schemas of its own version: a 1.0 document against ``contracts/v1/schemas``,
a 2.0 document against ``contracts/v2/schemas``, a 3.0, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, or 3.7 document against
``contracts/v3/schemas``, which accept the eight minor versions of 3.

The pack is read from ``contracts/`` at the root of a checkout. A wheel carries a copy of it,
made at build time, as ``degelmann/deltarecon/contracts`` beside this module; an installed
package reads that copy.
"""
from __future__ import annotations

import errno
import hashlib
import json
import shutil
import uuid
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path, PurePath
from stat import S_ISREG

from jsonschema import Draft202012Validator, ValidationError
from jsonschema.protocols import Validator
from jsonschema.validators import extend
from referencing import Registry, Resource

from . import interruption
from .protocol import Rejection, UsageError  # Rejection re-exported: the core and the tests import it from here

CONTRACT_VERSION = "3.7"
PACKAGED_CONTRACTS = Path(__file__).resolve().parent / "contracts"
CONTRACTS = PACKAGED_CONTRACTS if PACKAGED_CONTRACTS.is_dir() else Path(__file__).resolve().parents[2] / "contracts"
# The versions a reader accepts, each with the schemas of its pack.
SCHEMA_FOLDERS = {"1.0": CONTRACTS / "v1" / "schemas", "2.0": CONTRACTS / "v2" / "schemas",
                  "3.0": CONTRACTS / "v3" / "schemas", "3.1": CONTRACTS / "v3" / "schemas",
                  "3.2": CONTRACTS / "v3" / "schemas", "3.3": CONTRACTS / "v3" / "schemas",
                  "3.4": CONTRACTS / "v3" / "schemas", "3.5": CONTRACTS / "v3" / "schemas",
                  "3.6": CONTRACTS / "v3" / "schemas", "3.7": CONTRACTS / "v3" / "schemas"}
SCHEMA_NAMES = ["common", "run", "changes", "compare", "localise", "run-record"]

RUN_SCHEMA = "run.schema.json"
CHANGES_SCHEMA = "changes.schema.json"
RECORD_SCHEMA = "run-record.schema.json"
RUN_REQUEST = f"{RUN_SCHEMA}#/$defs/run_request"


class DuplicateMember(ValueError):
    """An object repeats a member name."""


# --- JSON profile -------------------------------------------------------------------


def strict_json_text(text: str):
    """Parse under the JSON profile: unique member names and finite binary64 numbers."""
    def unique(pairs):
        names = [name for name, _ in pairs]
        if len(names) != len(set(names)):
            repeated = sorted({name for name in names if names.count(name) > 1})
            raise DuplicateMember(f"duplicate member name {repeated[0]!r}")
        return dict(pairs)

    def reject(literal):
        raise ValueError(f"non-finite literal {literal}")

    def finite_float(literal):
        value = float(literal)
        if value in (float("inf"), float("-inf")):
            raise ValueError(f"number too large for binary64: {literal}")
        return value

    def finite_int(literal):
        value = int(literal)
        try:
            float(value)
        except OverflowError:
            raise ValueError(f"number too large for binary64: {literal[:40]}") from None
        return value

    return json.loads(text, object_pairs_hook=unique, parse_constant=reject,
                      parse_float=finite_float, parse_int=finite_int)


def parse_document(data: bytes) -> dict:
    """Read stored bytes as one document under the JSON profile."""
    if data.startswith(b"\xef\xbb\xbf"):
        raise Rejection("invalid_json", "The text starts with a byte order mark.")
    try:
        value = strict_json_text(data.decode("utf-8"))
    except DuplicateMember as exc:
        raise Rejection("duplicate_member", f"The text is rejected: {exc}.") from None
    except RecursionError:
        raise Rejection("invalid_json", "The text is nested too deeply.") from None
    except ValueError as exc:  # also a JSONDecodeError and a UnicodeDecodeError
        raise Rejection("invalid_json", f"The text is not JSON under the JSON profile: {exc}.") from None
    if not isinstance(value, dict):
        raise Rejection("invalid_json", "The top-level value is not an object.")
    try:  # an escaped lone surrogate parses, but no UTF-8 text can hold it
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        raise Rejection("invalid_json", "A string holds a surrogate code point without its pair.") from None
    return value


def check_version(document: dict) -> None:
    """Reject every contract version but the ones this reader reads, before any schema."""
    version = document.get("contract_version", CONTRACT_VERSION)
    if not isinstance(version, str) or version not in SCHEMA_FOLDERS:
        raise Rejection(
            "unsupported_version",
            f"This reader implements the contract versions {', '.join(SCHEMA_FOLDERS)} only, "
            f"not {json.dumps(document['contract_version'], ensure_ascii=False)[:40]}.")


def document_version(document) -> str:
    """The contract version whose schemas check ``document``: its own when this reader reads it,
    otherwise the version the tool writes."""
    version = document.get("contract_version") if isinstance(document, dict) else None
    return version if isinstance(version, str) and version in SCHEMA_FOLDERS else CONTRACT_VERSION


# --- schemas ------------------------------------------------------------------------


def load_schemas(version: str | None = None) -> dict[str, dict]:
    """The schemas of one contract version, by file name; by default those of the version the tool
    writes."""
    return _schemas(version or CONTRACT_VERSION)


@lru_cache(maxsize=None)
def _schemas(version: str) -> dict[str, dict]:
    folder = SCHEMA_FOLDERS[version]
    return {f"{name}.schema.json": json.loads(read_bytes(folder / f"{name}.schema.json"))
            for name in SCHEMA_NAMES}


def _json_key(value) -> tuple:
    """A key of a JSON value: two values have the same key exactly when JSON Schema counts them as equal. Numbers are
    equal by their value, so ``3`` equals ``3.0``; the order of the members of an object does not count; values of two
    JSON types are never equal, so ``true`` is not ``1``. No recursion builds the key, because a value may be nested
    more deeply than Python recurses."""
    key, rest = [], [value]
    while rest:
        part = rest.pop()
        if isinstance(part, dict):
            key += (dict, len(part))
            for name in sorted(part):
                rest += (part[name], name)
        elif isinstance(part, list):
            key += (list, len(part))
            rest += part
        elif isinstance(part, bool):
            key += (bool, part)
        else:
            key.append(part)
    return tuple(key)


def _unique_items(validator, unique, instance, schema):
    """The keyword ``uniqueItems`` with the error of ``jsonschema``, whose own check compares objects in pairs: with ten
    thousand entries of ``left_out`` that takes most of a minute, with a hundred thousand more than an hour."""
    if unique and validator.is_type(instance, "array") and len({_json_key(e) for e in instance}) < len(instance):
        yield ValidationError(f"{instance!r} has non-unique elements")


_SchemaValidator = extend(Draft202012Validator, {"uniqueItems": _unique_items})


def validator(schema: str, version: str | None = None) -> Validator:
    """A validator for a schema file, or for one definition ``<file>#/$defs/<name>``, of one
    contract version; by default the version the tool writes. The schema ids are bare file
    names, so each version has a registry of its own."""
    return _validator(schema, version or CONTRACT_VERSION)


@lru_cache(maxsize=None)
def _validator(schema: str, version: str) -> Validator:
    schemas = _schemas(version)
    registry = Registry().with_resources(
        (name, Resource.from_contents(content)) for name, content in schemas.items())
    if "#" in schema:
        return _SchemaValidator({"$ref": schema}, registry=registry)
    return _SchemaValidator(schemas[schema], registry=registry)


def schema_errors(document, schema: str) -> list[str]:
    """Schema violations as text, in a stable order, under the schemas of the document's version."""
    errors = sorted(validator(schema, document_version(document)).iter_errors(document),
                    key=lambda e: ([str(p) for p in e.absolute_path], e.message))
    return [f"{'/'.join(str(p) for p in e.absolute_path) or '(document)'}: {e.message}"[:300]
            for e in errors]


def check_schema(document: dict, schema: str, document_type: str | None = None) -> None:
    errors = schema_errors(document, schema)
    if not errors and document_type is not None and document.get("document") != document_type:
        errors = [f"(document): the document type is not {document_type}"]
    if errors:
        raise Rejection("schema_violation", f"The document violates its schema at {errors[0]}")


@contextmanager
def _reading(path: Path):
    """Around the reading of the file ``path``: a file that cannot be read, for example without read permission, is
    a usage error that names it and the reason."""
    try:
        yield
    except OSError as error:
        raise UsageError(f"the file {path} cannot be read: {error.strerror}") from None


def read_bytes(path: Path) -> bytes:
    """The bytes of a file; one that cannot be read is a :class:`UsageError`."""
    with _reading(path):
        return path.read_bytes()


def _no_file(error: OSError) -> bool:
    """Whether ``error`` says that there is no file of this name, or that there can be none."""
    if error.errno == errno.EINVAL:
        # Windows gives this number to every error it has no other for. Only two of those say so: 123, a name that
        # is not allowed, and 1921, a name that cannot be resolved, as of a link to itself.
        return getattr(error, "winerror", None) in (None, 123, 1921)
    return error.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP, errno.ENAMETOOLONG)


def is_file(path: Path) -> bool:
    """Whether ``path`` is a file. ``Path.is_file`` says no as well when the system cannot tell, as in a folder
    without permission; here that file cannot be read, a :class:`UsageError`."""
    with _reading(path):
        try:
            return S_ISREG(path.stat().st_mode)
        except ValueError:  # a name with a null character
            return False
        except OSError as error:
            if _no_file(error):
                return False
            raise


def read_document(path: Path, schema: str, document_type: str | None = None) -> dict:
    """Read a stored document: JSON profile, contract version, schema."""
    document = parse_document(read_bytes(path))
    check_version(document)
    check_schema(document, schema, document_type)
    return document


# --- artifacts ----------------------------------------------------------------------


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """The SHA-256 of a file, read in blocks, so a large archive needs no more memory than a small one. A file that
    cannot be read is a :class:`UsageError`."""
    with _reading(path), path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def artifact_reference(base: Path, path: Path) -> dict:
    """The artifact reference of a stored file, relative to the folder of its document."""
    return {"path": path.relative_to(base).as_posix(), "sha256": sha256_file(path)}


def artifact_path(base: Path, reference: dict) -> Path:
    """The path an artifact reference names, relative to ``base``, the folder of its document. No other place joins
    the path of a reference to a folder. A path that names a drive by the path rules of the system, as ``D:x.json``
    does on Windows, names no file of the folder, also when the folder lies on that drive: it is rejected as a file
    that does not exist, before any file is asked for. Elsewhere ``D:x.json`` is the name of a file."""
    if PurePath(reference["path"]).drive:
        raise Rejection("artifact_missing", f"The path {reference['path']} names a drive and no file of the folder.")
    return base / reference["path"]


def artifact_file(base: Path, reference: dict) -> Path | None:
    """The file an artifact reference names, ``None`` when there is none, as for a path that names a drive: for a
    place that refuses a missing file with a code of its own."""
    try:
        path = artifact_path(base, reference)
    except Rejection:
        return None
    return path if is_file(path) else None


def check_artifact(base: Path, reference: dict) -> Path:
    """The file an artifact reference names, once it exists and has the stated hash."""
    path = artifact_path(base, reference)
    if not is_file(path):
        raise Rejection("artifact_missing", f"The file {reference['path']} does not exist.")
    if sha256_file(path) != reference["sha256"]:
        raise Rejection("artifact_hash_mismatch",
                        f"The file {reference['path']} has another hash than stated.")
    return path


# --- run records --------------------------------------------------------------------


def new_record_id() -> str:
    """The identity of one execution of a procedure: ``record-`` and a random UUID of version 4.

    It is generated anew for every execution and is the only member that names an
    execution; ``run_id`` and ``compare_id`` name the request.
    """
    return f"record-{uuid.uuid4()}"


# --- release identity ---------------------------------------------------------------


def _reference_key(reference: dict) -> str:
    return json.dumps(reference, sort_keys=True, ensure_ascii=False)


def same_release(left: dict, right: dict) -> bool:
    """Equal labels, and references equal as sets (README rule 3)."""
    return (left["label"] == right["label"]
            and {_reference_key(r) for r in left["references"]}
            == {_reference_key(r) for r in right["references"]})


# --- keys of keyed tables -----------------------------------------------------------


def key_order(key: list):
    """The sort key of a row key: numbers numerically, strings by code point; a column holds one
    of the two."""
    return [(0, element, "") if not isinstance(element, str) else (1, 0, element) for element in key]


def typed_key(key: list) -> tuple:
    """A row key under equality as the parameter model states it: numbers as binary64 values, and
    a number, a string, and a boolean are never equal."""
    def typed(element):
        if isinstance(element, (bool, str)):
            return (type(element).__name__, element)
        try:
            return ("number", float(element))
        except OverflowError:
            return ("number", element)
    return tuple(typed(element) for element in key)


# --- writing ------------------------------------------------------------------------


def document_bytes(document: dict) -> bytes:
    """The stored form: members in the order given, two-space indent, one final line feed."""
    return (json.dumps(document, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")


def write_new(path: Path, data: bytes) -> None:
    """Write a file that must not exist yet. An existing file is never overwritten, and none is written once the
    user has interrupted the command."""
    interruption.check()
    with open(path, "xb") as handle:
        handle.write(data)


def check_document(document: dict, schema: str, name: str) -> bytes:
    """The stored form of a document that passes its schema. ``name`` names the file in the error."""
    errors = schema_errors(document, schema)
    if errors:
        raise AssertionError(f"{name} would violate {schema}: {errors[0]}")
    return document_bytes(document)


def write_document(path: Path, document: dict, schema: str) -> None:
    """Write a document after checking that it passes its schema."""
    write_new(path, check_document(document, schema, path.name))


def copy_files(source: Path, target: Path, relatives) -> None:
    """Copy the files ``relatives`` names, relative to ``source``, byte for byte into the same
    layout below ``target``. A name given twice is copied once."""
    for relative in dict.fromkeys(relatives):
        copy = target / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, copy)
