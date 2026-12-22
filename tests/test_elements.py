"""The elements of a revision and the run of a subset of them: ``degelmann/deltarecon/elements.py``, the
element manifest of ``derive.py``, the command ``elements``, and ``revision_files`` and ``open`` of the
reference model.

The split and the content of a subset are tested on files written in the test. What the reference model
restores and what it refuses is tested on a throw-away repository without a model: the engine stops
there before it reads the model. One revision on a throw-away clone of the reference model checks that
the subset runs export what the states before and after the revision export. Every revision of
``delib-history`` is split and put together again. Contract 3.4 closes the shape of the type in a manifest of
3.4, and 3.5 and 3.6 in one of theirs; a manifest written under 3.3 is read and run as before (the row "Element
manifest written under 3.3" of the plan "Model point tables and the breakdown of a comparison by attribute").
"""
from __future__ import annotations

import json
import os
import random
import subprocess
import sys
from itertools import combinations
from pathlib import Path

import pytest

from degelmann.deltarecon import derive as derive_module, elements as elements_module
from degelmann.deltarecon.__main__ import main
from degelmann.deltarecon.derive import build_element_manifest, derive_elements
from degelmann.deltarecon.documents import CHANGES_SCHEMA, Rejection, document_bytes, read_document, schema_errors
from degelmann.deltarecon.elements import REVISION_ELEMENT, split, subset_contents
from degelmann.deltarecon.engines import reference_model
from degelmann.deltarecon.engines.reference_model import MODEL_POINT_PATH, PARAMETER_TABLES, ReferenceModel
from degelmann.deltarecon.protocol import ChangedFile, RevisionFiles, UsageError
from degelmann.deltarecon.replay import replay
from degelmann.deltarecon.run import run_request, write_request

from conftest import (CLONE, CLONE_NAME, LAPSE_TABLE, MODEL_CODE, NEW_BUSINESS, POINT_TABLE, PRODUCT_FOLDER,
                      REPOSITORIES, ROOT, StubEngine, assert_documents_valid, branch, change, clone_state, commit,
                      committed, edit_file, empty_repository, git, merge, patch_text, stored, throwaway,
                      written_under)

# --- the split and the subset, on files written here ----------------------------------


def changed(path: str, before: bytes | None, after: bytes | None, change_class: str = "code") -> ChangedFile:
    return ChangedFile(path, change_class, before, after)


def files_of(*files: ChangedFile, left_out=()) -> RevisionFiles:
    return RevisionFiles("git", "r0", "r1", tuple(files), tuple(left_out))


def numbered(count: int, **replaced: str) -> bytes:
    """``count`` lines ``row <n>``; ``_<n>="text"`` replaces line n."""
    return "".join(f"{replaced.get(f'_{n}', f'row {n}')}\n" for n in range(1, count + 1)).encode("utf-8")


def subset(files: RevisionFiles, enabled: list[dict], base=None) -> dict[str, bytes | None]:
    """The content of the touched files with the changes ``enabled``, on the state before the revision."""
    contents = {file.path: file.before for file in files.files} if base is None else base
    return subset_contents(enabled, "git", lambda revision: files, contents.get)


def state(files: RevisionFiles, enabled: list[dict]) -> dict[str, bytes | None]:
    """The content of every file of the revision with the changes ``enabled``."""
    return {**{file.path: file.before for file in files.files}, **subset(files, enabled)}


def spliced(before: bytes, after: bytes, entries: list[dict]) -> bytes:
    """The hunks ``entries`` applied from the last to the first, written apart from the package."""
    result, new = before.split(b"\n"), after.split(b"\n")
    result, new = ([line + b"\n" for line in lines[:-1]] + [lines[-1]] * bool(lines[-1]) for lines in (result, new))
    for entry in sorted(entries, key=lambda entry: -entry["realisation"]["old"]["start"]):
        (start, count), (first, number) = (entry["realisation"][side].values() for side in ("old", "new"))
        result[start - 1:start - 1 + count] = new[first - 1:first - 1 + number]
    return b"".join(result)


def test_each_hunk_is_an_element_with_the_class_of_its_path():
    files = files_of(
        changed("pack/table.csv", numbered(30), numbered(30, _2="two"), "parameter"),
        changed("pack/code.py", numbered(40), numbered(40, _10="ten", _13="thirteen", _30="thirty\nand more")),
        changed("pack/points.csv", numbered(5), numbered(5, _5="five"), "data"), left_out=("README.md",))
    entries = split(files)
    assert [(e["id"], e["class"], e["description"]) for e in entries] == [
        ("r1:pack/code.py:1", "code", "pack/code.py: lines 7 to 16 before, lines 7 to 16 after"),
        ("r1:pack/code.py:2", "code", "pack/code.py: lines 27 to 33 before, lines 27 to 34 after"),
        ("r1:pack/points.csv:1", "data", "pack/points.csv: lines 2 to 5 before, lines 2 to 5 after"),
        ("r1:pack/table.csv:1", "parameter", "pack/table.csv: lines 1 to 5 before, lines 1 to 5 after")]
    assert all(e["prerequisites"] == e["conflicts"] == [] for e in entries)
    assert entries[1]["realisation"] == {
        "type": "revision_element", "source": "git", "revision": "r1", "path": "pack/code.py",
        "old": {"start": 27, "count": 7}, "new": {"start": 27, "count": 8}}
    # One element gives its own lines and no line of another one.
    assert subset(files, entries[:1]) == {"pack/code.py": numbered(40, _10="ten", _13="thirteen")}
    assert subset(files, entries[1:2]) == {"pack/code.py": numbered(40, _30="thirty\nand more")}
    assert state(files, []) == {file.path: file.before for file in files.files}
    assert state(files, entries) == {file.path: file.after for file in files.files}


def test_the_changed_lines_of_each_element_are_its_lines_without_context():
    """The lines an element takes away and puts in, which an isolation reads its groups from: of a hunk the lines
    its opcodes change, of an added or a deleted file every line, of a file that is not UTF-8 none."""
    files = files_of(
        changed("pack/code.py", numbered(40), numbered(40, _10="ten", _13="thirteen", _30="thirty\nand more")),
        changed("pack/new.py", None, b"one\ntwo"), changed("pack/old.py", b"gone\n", None),
        changed("pack/raw.csv", b"\xff\n", b"text\n"))
    changed_lines = elements_module.changed_lines(files)
    assert list(changed_lines) == [entry["id"] for entry in split(files)]
    assert changed_lines == {
        "r1:pack/code.py:1": ([b"row 10\n", b"row 13\n"], [b"ten\n", b"thirteen\n"]),
        "r1:pack/code.py:2": ([b"row 30\n"], [b"thirty\n", b"and more\n"]),
        "r1:pack/new.py:1": ([], [b"one\n", b"two"]), "r1:pack/old.py:1": ([b"gone\n"], []),
        "r1:pack/raw.csv:1": ([], [])}


def test_the_order_of_the_files_an_engine_returns_changes_nothing():
    files = [changed(f"pack/{name}", numbered(3), numbered(3, _2=name)) for name in ("b", "a/z", "a", "c")]
    assert split(files_of(*files)) == split(files_of(*reversed(files)))


def test_the_files_stand_by_path_compared_by_unicode_code_point():
    """``changes.md``, revision-element profile, and Deterministic ordering of the pack README: the elements stand
    by the path of their file, the whole paths compared by Unicode code point, without normalization or case
    folding. A capital letter stands before a small one; ``a.b`` before ``a/z`` (``.`` is U+002E, ``/`` U+002F),
    which a comparison folder by folder would turn round; ``a/z`` before ``a0`` (``0`` is U+0030); ``ä`` written
    as ``a`` and U+0308 before ``b``, and written as U+00E4 after it; U+FF21 before U+1F600, which an order by
    UTF-16 code units would turn round. A collation by locale would order them otherwise."""
    names = ["pack/\U0001F600", "pack/\uff21", "pack/\u00e4", "pack/b", "pack/a\u0308", "pack/a0", "pack/a/z",
             "pack/a.b", "pack/B"]
    files = [changed(name, numbered(3), numbered(3, _2="x")) for name in names]
    assert [entry["realisation"]["path"] for entry in split(files_of(*files))] == [
        "pack/B", "pack/a.b", "pack/a/z", "pack/a0", "pack/a\u0308", "pack/b", "pack/\u00e4", "pack/\uff21",
        "pack/\U0001F600"]


def test_a_hunk_whose_lines_stand_twice_in_the_file_lands_at_its_own_place():
    block = b"head\n" + b"same\n" * 8 + b"tail\n"
    before, after = block * 3, block + block.replace(b"tail", b"end") + block
    files = files_of(changed("x", before, after))
    [entry] = split(files)
    assert entry["realisation"]["old"] == {"start": 17, "count": 7}
    old = b"same\n" * 3 + b"tail\nhead\n" + b"same\n" * 2
    assert b"".join(before.splitlines(keepends=True)[16:23]) == old and before.count(old) == 2
    assert subset(files, [entry]) == {"x": after}


@pytest.mark.parametrize("before, after", [
    (b"a\nb", b"a\nb\n"), (b"a\nb\n", b"a\nb"), (b"a\nb", b"a\nb\nc"), (b"a\nb\nc", b"a\nb\n"),
    (b"a\r\nb\r\n", b"a\r\nB\r\n"), (b"a\rb\rc\n", b"a\rB\rc\n"), (b"a\n\x0cb\x85c\n", b"a\n\x0cb\x85\n"),
    ("a b\n".encode(), "a c\n".encode()), (b"", b"a\nb"), (b"a\nb", b""), (b"\n", b""),
], ids=repr)
def test_lines_end_at_a_line_feed_only_and_the_last_one_may_lack_it(before, after):
    files = files_of(changed("x", before, after))
    [entry] = split(files)
    for content, side in ((before, "old"), (after, "new")):
        stated = entry["realisation"].get(side)
        if stated is not None:
            count = content.count(b"\n") + (content[-1:] not in (b"", b"\n"))
            assert stated == {"start": 1, "count": count}
    assert subset(files, [entry]) == {"x": after}


@pytest.mark.parametrize("before, after, what", [
    (None, b"a\nb\n" * 20, "added"), (b"a\nb\n" * 20, None, "deleted"), (None, b"", "added"), (b"", None, "deleted"),
    (b"\xff" + numbered(30), b"\xff" + numbered(30, _2="x", _28="y"), "replaced as a whole, because it is not UTF-8"),
    (numbered(30), numbered(30, _2="x") + b"\xff\n", "replaced as a whole, because it is not UTF-8"),
    (b"\xff\n", b"text\n", "replaced as a whole, because it is not UTF-8"),
])
def test_an_added_a_deleted_and_a_file_that_is_not_utf_8_are_one_element_each(before, after, what):
    files = files_of(changed("x", before, after))
    [entry] = split(files)
    assert entry["id"] == "r1:x:1" and entry["description"] == f"x: {what}"
    assert entry["realisation"] == {"type": REVISION_ELEMENT, "source": "git", "revision": "r1", "path": "x"}
    assert subset(files, [entry]) == {"x": after}


def test_every_subset_of_random_files_holds_the_hunks_enabled_and_nothing_else():
    """Few distinct lines, so that most lines are repeated; a last line may lack its line end."""
    generator, seen = random.Random(20261216), 0
    for _ in range(150):
        before = [generator.choice("abc") for _ in range(generator.randrange(0, 60))]
        after = list(before)
        for _ in range(generator.randrange(1, 5)):
            at = generator.randrange(0, len(after) + 1)
            added = [generator.choice("abcd") for _ in range(generator.randrange(0, 3))]
            after[at:at + generator.randrange(0, 3)] = added
        texts = ["\n".join(lines) + generator.choice(["", "\n"]) * bool(lines) for lines in (before, after)]
        old, new = (text.encode("ascii") for text in texts)
        files = files_of(changed("x", old, new))
        entries = split(files)
        assert (entries == []) == (old == new)
        assert state(files, entries) == {"x": new}
        for size in range(len(entries) + 1):
            for chosen in combinations(entries, size):
                seen += 1
                assert state(files, list(chosen)) == {"x": spliced(old, new, chosen)}
                assert state(files, list(reversed(chosen))) == state(files, list(chosen))
    assert seen > 400


def test_an_addition_names_the_deletions_that_block_its_path():
    """``x`` becomes a folder, and the folder ``y`` a file that stands after the files of the folder."""
    files = files_of(
        changed("x", b"file\n", None), changed("x/one", None, b"1\n"), changed("x/two", None, b"2\n"),
        changed("y", None, b"file\n"), changed("y/a", b"a\n", None), changed("y/b/c", b"c\n", None),
        changed("y.csv", b"beside\n", None), changed("z", b"1\n", b"2\n"))
    entries = split(files)
    assert [(e["realisation"]["path"], e["prerequisites"]) for e in entries] == [
        ("x", []), ("x/one", ["r1:x:1"]), ("x/two", ["r1:x:1"]),
        ("y/a", []), ("y/b/c", []), ("y", ["r1:y/a:1", "r1:y/b/c:1"]), ("y.csv", []), ("z", [])]
    build_element_manifest(files, "liability_cashflow", "N")  # the prerequisites stand before the addition
    # A manifest altered by hand so that it lacks the prerequisite does not put both files into one state.
    with pytest.raises(Rejection) as caught:
        subset(files, [entries[1]])
    assert caught.value.code == "invalid_manifest" and caught.value.change_ids == ["r1:x/one:1"]


def test_an_addition_in_the_place_of_a_path_left_out_is_refused():
    files = files_of(changed("x/one", None, b"1\n"), left_out=("README.md", "x"))
    with pytest.raises(UsageError, match="in the place of x, which is left out"):
        split(files)


@pytest.mark.parametrize("path", ["a\nb", "tab\there", "end\n", "\x1f", "half \udc80"])
def test_a_path_no_id_can_hold_is_a_usage_error(path):
    with pytest.raises(UsageError, match="has no elements"):
        split(files_of(changed("fine", b"1\n", b"2\n"), changed(path, b"1\n", b"2\n")))


def test_a_manifest_is_refused_when_its_elements_do_not_give_the_files(monkeypatch):
    files = files_of(changed("x", numbered(30), numbered(30, _2="two", _20="twenty")))
    assert len(build_element_manifest(files, "liability_cashflow", "N")["changes"]) == 2
    whole = derive_module.split
    monkeypatch.setattr(derive_module, "split", lambda files: whole(files)[:1])
    with pytest.raises(RuntimeError, match="together do not give its files"):
        build_element_manifest(files, "liability_cashflow", "N")


@pytest.mark.parametrize("files, reason", [
    (files_of(changed("x", b"1", b"2"), changed("x", b"1", b"3")), "more than once"),
    (files_of(changed("x", b"1", b"2"), left_out=("x",)), "more than once"),
    (files_of(changed("x", b"1", b"2", "prose")), "a class the changes contract does not define: prose"),
    (RevisionFiles("My Git", "r0", "r1", (changed("x", b"1", b"2"),), ()), "not a lower-case identifier"),
])
def test_an_answer_of_the_engine_that_no_manifest_can_hold_is_an_error_of_the_engine(files, reason):
    with pytest.raises(RuntimeError, match=reason):
        build_element_manifest(files, "liability_cashflow", "N")


def test_the_module_loads_neither_the_core_nor_an_engine():
    script = ("import sys; import degelmann.deltarecon.elements; "
              "print(sorted(m for m in sys.modules if m.startswith('degelmann.deltarecon.') or m.split('.')[0] in "
              "('jsonschema', 'modelx', 'referencing', 'pandas', 'numpy', 'dulwich', 'subprocess')))")
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, cwd=ROOT, check=True)
    assert done.stdout.strip() == "['degelmann.deltarecon.elements', 'degelmann.deltarecon.protocol']"


# --- the reference model on a history without a model ---------------------------------

CODE = f"{PRODUCT_FOLDER}/RLV_DE_S/__init__.py"
EXTRA, OLD, NEW, RAW = (f"{PRODUCT_FOLDER}/{name}.csv" for name in ("extra", "old", "new", "raw"))
# Every file a release must hold, with a line of its own each, so that a leaked line is found.
BASE = {CODE: numbered(40), MODEL_POINT_PATH: b"the points before\n", "README.md": b"the readme before\n",
        OLD: b"the old table\n", RAW: b"\xff the raw table before\n",
        **{f"{PRODUCT_FOLDER}/{name}.csv": f"the table {name}\n".encode() for name in PARAMETER_TABLES}}
REVISED = {CODE: numbered(40, _3="three changed", _30="thirty changed"), MODEL_POINT_PATH: b"the points after",
           LAPSE_TABLE: b"the lapse table after\n", OLD: None, NEW: b"the new table",
           RAW: b"\xff the raw table after\n", "README.md": b"the readme after\n", "docs/new.md": b"the new document\n"}
LEFT_OUT = ["README.md", "docs/new.md"]


def write_bytes(clone: Path, files: dict[str, bytes | None]) -> None:
    """Write files into the working tree of a throw-away clone, byte for byte; ``None`` removes a file."""
    for path, content in files.items():
        target = clone.joinpath(*path.split("/"))
        if content is None:
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)


def tree(clone: Path, revision: str) -> dict[str, bytes]:
    """Path and bytes of every file of a commit, read with Git."""
    names = git(clone, "ls-tree", "-r", "-z", "--name-only", revision).decode("utf-8").split("\0")[:-1]
    return {name: committed(name, revision, clone) for name in names}


@pytest.fixture
def small(tmp_path):
    """A repositories folder, its repository, the commit before, and the revision ``REVISED`` on it."""
    repositories, clone = empty_repository(tmp_path)
    write_bytes(clone, BASE)
    before = commit(clone, "The base")
    write_bytes(clone, REVISED)
    return repositories, clone, before, commit(clone, "Quote a line: three changed")


class Restored(Exception):
    """The engine has restored the state and starts to read the model."""


@pytest.fixture
def reading(monkeypatch):
    """The states the engine restored, each as path and bytes; it reads no model."""
    states = []

    def read(product: Path):
        root = product.parent
        states.append({p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()})
        states[-1].update({f"{p.relative_to(root).as_posix()}/": b"" for p in root.rglob("*")
                           if p.is_dir() and not any(p.iterdir())})  # an empty folder would show here
        raise Restored

    monkeypatch.setattr(reference_model, "_read_model", read)
    return states


def restored(reading, repositories: Path, revision: str, enabled: list[dict]) -> dict[str, bytes]:
    engine = ReferenceModel(1)
    release = engine.describe("liability_cashflow", "N", revision, {}, repositories)
    with pytest.raises(Restored):
        with engine.open("liability_cashflow", release, enabled, None, repositories):
            pass
    return reading[-1]


def elements(repositories: Path, output: Path, revision: str):
    return derive_elements(ReferenceModel(1), output, stage=None, label="N", revision=revision,
                           repositories=repositories)


def element(manifest: dict, path: str, number: int = 1) -> dict:
    """The change of ``manifest`` for the element ``number`` of ``path``."""
    [found] = [c for c in manifest["changes"] if c["id"].endswith(f":{path}:{number}")]
    return found


def test_every_subset_restores_the_files_before_with_the_enabled_elements(small, reading, tmp_path):
    repositories, clone, before, revision = small
    unchanged = clone_state(clone)
    result = elements(repositories, tmp_path / "elements.json", revision)
    manifest = read_document(tmp_path / "elements.json", CHANGES_SCHEMA)
    assert manifest == result.manifest and result.manifest_path == tmp_path / "elements.json"
    changes = manifest["changes"]
    assert "history" not in manifest and manifest["contract_version"] == "3.6"
    assert (manifest["manifest_id"], manifest["base_release"]) == (f"elements-{before}-{revision}", "N")
    assert [(c["realisation"]["path"], c["class"]) for c in changes] == [
        (CODE, "code"), (CODE, "code"), (LAPSE_TABLE, "parameter"), (MODEL_POINT_PATH, "data"),
        (NEW, "parameter"), (OLD, "parameter"), (RAW, "parameter")]
    assert (result.files.before, result.files.revision) == (before, revision)
    assert list(result.files.left_out) == LEFT_OUT

    old, new = tree(clone, before), tree(clone, revision)
    assert old == BASE
    assert restored(reading, repositories, before, []) == old
    full = {**{path: content for path, content in new.items() if path not in LEFT_OUT}, "README.md": old["README.md"]}
    assert restored(reading, repositories, before, changes) == full
    first = {**old, CODE: numbered(40, _3="three changed")}
    second = {**old, CODE: numbered(40, _30="thirty changed")}
    assert restored(reading, repositories, before, [element(manifest, CODE, 1)]) == first
    assert restored(reading, repositories, before, [element(manifest, CODE, 2)]) == second
    others = [element(manifest, OLD), element(manifest, NEW), element(manifest, RAW)]
    expected = {**old, NEW: new[NEW], RAW: new[RAW]}
    del expected[OLD]
    assert restored(reading, repositories, before, others) == expected
    assert clone_state(clone) == unchanged


def test_a_folder_becomes_a_file_and_a_file_a_folder(tmp_path, reading):
    """A folder emptied by a deletion is gone, and the place of a deleted file is free."""
    repositories, clone = empty_repository(tmp_path)
    pack = f"{PRODUCT_FOLDER}/RLV_DE_S"
    write_bytes(clone, {**BASE, f"{pack}/x": b"file\n", f"{pack}/y/a": b"a\n", f"{pack}/y/b/c": b"c\n"})
    before = commit(clone, "The base")
    write_bytes(clone, {f"{pack}/x": None, f"{pack}/y/a": None, f"{pack}/y/b/c": None})
    (clone / pack / "y" / "b").rmdir()
    (clone / pack / "y").rmdir()
    write_bytes(clone, {f"{pack}/x/one": b"1\n", f"{pack}/y": b"file\n"})
    revision = commit(clone, "Exchange files and folders")
    manifest = elements(repositories, tmp_path / "elements.json", revision).manifest
    assert [(c["realisation"]["path"].removeprefix(f"{pack}/"), len(c["prerequisites"]))
            for c in manifest["changes"]] == [("x", 0), ("x/one", 1), ("y/a", 0), ("y/b/c", 0), ("y", 2)]
    assert restored(reading, repositories, before, manifest["changes"]) == tree(clone, revision)
    deletions = [c for c in manifest["changes"] if not c["prerequisites"]]
    assert restored(reading, repositories, before, deletions) == BASE
    # Only the addition: the combination rule 8 refuses it before the engine is asked.
    result = run_elements(repositories, tmp_path / "run", before, manifest, [element(manifest, f"{pack}/x/one")["id"]])
    assert refusal(result) == ("unmet_prerequisite", [element(manifest, f"{pack}/x/one")["id"]])
    # A manifest whose addition does not name the deletion, which it keeps: reader rule 13 refuses the addition
    # enabled alone, since the file x would still stand in the place of the folder.
    addition = element(manifest, f"{pack}/x/one")
    addition["prerequisites"] = []
    assert element(manifest, f"{pack}/x")["realisation"]["path"] == f"{pack}/x"
    result = run_elements(repositories, tmp_path / "unnamed", before, manifest, [addition["id"]])
    assert refusal(result) == ("invalid_manifest", [addition["id"]])
    assert result.response["diagnostics"][0]["message"] == (
        f"The element adds the file {pack}/x/one, but no enabled element deletes {pack}/x, which stands in its place.")


def run_elements(repositories: Path, folder: Path, revision: str, manifest: dict, enabled: list[str],
                 input_revision: str | None = None, subset_ids=(), engine=None):
    """Store ``manifest`` in ``folder`` and run ``revision`` with the changes ``enabled`` there."""
    folder.mkdir(exist_ok=True)
    (folder / "elements.json").write_bytes(document_bytes(manifest))
    engine = engine or ReferenceModel(1)
    path = write_request(engine, folder / "request.json", stage=None, label=manifest["base_release"],
                         revision=revision, options={}, run_id=folder.name, subset=subset_ids, enable=enabled,
                         manifest=folder / "elements.json", repositories=repositories)
    if input_revision is not None:
        request = stored(path)
        request["release"] = engine.describe("liability_cashflow", manifest["base_release"], revision, {},
                                             repositories, input_revision)
        path.write_bytes(document_bytes(request))
    return run_request(path, engine, repositories)


def refusal(result) -> tuple[str, list[str]]:
    """The code and the change ids of a run that was rejected."""
    assert result.outcome == "rejected", result.response
    [diagnostic] = result.response["diagnostics"]
    return diagnostic["code"], diagnostic["change_ids"]


def altered(of: str, number: int = 1, /, **members):
    """A function that sets members of the realisation of one element; ``None`` removes a member."""
    def alter(manifest: dict, small) -> list[str]:
        change = element(manifest, of, number)
        for member, value in members.items():
            if value is None:
                del change["realisation"][member]
            else:
                change["realisation"][member] = value
        return [change["id"]]
    return alter


def named(revision_name: str):
    """The first element names the revision as Git resolves ``revision_name``, or as it is written."""
    def alter(manifest: dict, small) -> list[str]:
        _, clone, _, revision = small
        name = {"short": revision[:12], "tree": git(clone, "rev-parse", f"{revision}^{{tree}}").decode().strip(),
                "first": git(clone, "rev-list", "--max-parents=0", "HEAD").decode().strip()}
        return altered(CODE, revision=name.get(revision_name, revision_name))(manifest, small)
    return alter


def same_place(manifest: dict, small) -> list[str]:
    """The second hunk names the last line of the first one too."""
    first, second = element(manifest, CODE, 1), element(manifest, CODE, 2)
    assert first["realisation"]["old"] == {"start": 1, "count": 6}
    second["realisation"]["old"] = {"start": 6, "count": 28}
    return [first["id"], second["id"]]


def same_new_lines(manifest: dict, small) -> list[str]:
    first, second = element(manifest, CODE, 1), element(manifest, CODE, 2)
    second["realisation"]["new"] = first["realisation"]["new"]
    return [first["id"], second["id"]]


def whole_and_hunk(manifest: dict, small) -> list[str]:
    altered(CODE, 2, old=None, new=None)(manifest, small)
    return [element(manifest, CODE, 1)["id"], element(manifest, CODE, 2)["id"]]


HUNK = {"old": {"start": 1, "count": 1}, "new": {"start": 1, "count": 1}}
BROKEN = {
    "no source": altered(CODE, source=None), "no revision": altered(CODE, revision=None),
    "no path": altered(CODE, path=None), "path is a number": altered(CODE, path=1),
    "source is a list": altered(CODE, source=["git"]), "revision is an object": altered(CODE, revision={}),
    "no old": altered(CODE, old=None), "no new": altered(CODE, new=None),
    "neither range of a hunk": altered(CODE, old=None, new=None),
    "old is a list": altered(CODE, old=[1, 6]), "old without count": altered(CODE, old={"start": 1}),
    "start is a string": altered(CODE, old={"start": "1", "count": 6}),
    "start is a fraction": altered(CODE, old={"start": 1.0, "count": 6}),
    "count is a boolean": altered(CODE, new={"start": 1, "count": True}),
    "a further member of a range": altered(CODE, new={"start": 1, "count": 6, "end": 6}),
    "a further member": altered(CODE, lines="1-6"),
    "a path left out": altered(CODE, path="README.md"), "a path not touched": altered(CODE, path=".gitignore"),
    "a revision not held": named("1" * 40), "a short hash": named("short"), "a name": named("HEAD"),
    "a tree": named("tree"), "a revision without a state before it": named("first"), "an empty name": named(""),
    "start is 0": altered(CODE, old={"start": 0, "count": 6}),
    "start is negative": altered(CODE, new={"start": -5, "count": 6}),
    "count is 0": altered(CODE, old={"start": 1, "count": 0}),
    "past the end before": altered(CODE, old={"start": 36, "count": 6}),
    "past the end after": altered(CODE, new={"start": 41, "count": 1}),
    "the lines of an added file": altered(NEW, **HUNK), "the lines of a deleted file": altered(OLD, **HUNK),
    "the lines of a file that is not UTF-8": altered(RAW, **HUNK),
    "overlapping lines before": same_place, "overlapping lines after": same_new_lines,
    "a whole file and a hunk of it": whole_and_hunk,
}


# The broken realisations that the closed shape of contracts 3.4 to 3.6 refuses before the engine sees them.
SHAPE_REFUSED = {"no source", "no revision", "no path", "path is a number", "source is a list", "revision is an object",
                 "no old", "no new", "old is a list", "old without count", "start is a string", "count is a boolean",
                 "a further member of a range", "a further member", "an empty name", "start is 0",
                 "start is negative"}


@pytest.mark.parametrize("version", ["3.3", "3.4", "3.5", "3.6"])
@pytest.mark.parametrize("case", BROKEN)
def test_a_broken_realisation_is_rejected_before_the_core_starts(small, reading, tmp_path, case, version):
    """In a manifest of 3.3 the type is one the engine declares, and the engine refuses a broken element with
    ``invalid_manifest``, naming it. In a manifest of 3.4 to 3.6 the closed shape of the type refuses a broken
    shape first, with ``schema_violation``; what the shape does not see, the engine refuses as under 3.3."""
    repositories, clone, before, revision = small
    manifest = {**elements(repositories, tmp_path / "elements.json", revision).manifest, "contract_version": version}
    enabled = BROKEN[case](manifest, small)
    result = run_elements(repositories, tmp_path / "run", before, manifest, enabled)
    if version in ("3.4", "3.5", "3.6") and case in SHAPE_REFUSED:
        assert result.outcome == "rejected"
        assert [d["code"] for d in result.response["diagnostics"]] == ["schema_violation"]
    else:
        assert refusal(result) == ("invalid_manifest", enabled)
    assert bool(schema_errors(manifest, CHANGES_SCHEMA)) == (version in ("3.4", "3.5", "3.6") and case in SHAPE_REFUSED)
    assert reading == [] and not (tmp_path / "run" / "results.csv").exists()
    assert_documents_valid(tmp_path / "run")


def test_an_element_manifest_written_under_3_3_is_read_and_run_as_before(small, reading, tmp_path):
    """Contract 3.4: a manifest of elements written under 3.3 keeps the open form, is read, and every subset of it
    restores the state a manifest written under 3.6 restores; a new one carries 3.6 and passes the closed shape."""
    repositories, clone, before, revision = small
    with written_under("3.3"):
        earlier = elements(repositories, tmp_path / "earlier.json", revision).manifest
    manifest = elements(repositories, tmp_path / "elements.json", revision).manifest
    assert (earlier["contract_version"], manifest["contract_version"]) == ("3.3", "3.6")
    assert {**earlier, "contract_version": "3.6"} == manifest
    assert read_document(tmp_path / "earlier.json", CHANGES_SCHEMA) == earlier
    assert not schema_errors(manifest, CHANGES_SCHEMA) and not schema_errors(earlier, CHANGES_SCHEMA)
    ids = [change["id"] for change in manifest["changes"]]
    for subset_ids in ([], ids[:1], ids):
        states = []
        for name, document in (("earlier", earlier), ("present", manifest)):
            result = run_elements(repositories, tmp_path / f"{name}-{len(subset_ids)}", before, document, subset_ids)
            # The engine reads no model here: the run ends when the state is restored.
            assert result.outcome == "error" and "Restored" in result.response["diagnostics"][0]["message"]
            states.append(reading[-1])
        assert states[0] == states[1]


def test_a_line_without_a_line_end_stands_at_the_end_only():
    files = files_of(changed("x", numbered(20), numbered(20) + b"last"))
    [entry] = split(files)
    entry["realisation"].update(old={"start": 3, "count": 1}, new={"start": 21, "count": 1})
    with pytest.raises(Rejection, match="without a line end") as caught:
        subset(files, [entry])
    assert (caught.value.code, caught.value.change_ids) == ("invalid_manifest", ["r1:x:1"])


def test_elements_whose_order_is_another_after_the_revision_are_rejected():
    files = files_of(changed("x", numbered(40), numbered(40, _5="five", _30="thirty")))
    first, second = (entry["realisation"] for entry in split(files))
    first["new"], second["new"] = second["new"], first["new"]
    [first, second] = [{"id": name, "realisation": one} for name, one in (("first", first), ("second", second))]
    with pytest.raises(Rejection, match="another order") as caught:
        subset(files, [first, second])
    assert (caught.value.code, caught.value.change_ids) == ("invalid_manifest", ["first", "second"])


def test_elements_of_two_revisions_and_a_change_of_another_type_are_rejected(small, reading, tmp_path):
    repositories, clone, before, revision = small
    write_bytes(clone, {EXTRA: b"one more\n"})
    later = commit(clone, "Later")
    manifest = elements(repositories, tmp_path / "one.json", revision).manifest
    other = elements(repositories, tmp_path / "two.json", later).manifest["changes"]
    mixed = {**manifest, "changes": manifest["changes"] + other}
    result = run_elements(repositories, tmp_path / "two", before, mixed, [manifest["changes"][0]["id"], other[0]["id"]])
    assert refusal(result) == ("invalid_manifest", [other[0]["id"]])

    folder = tmp_path / "patched"
    folder.mkdir()
    patch = change("a-patch", patch_text(LAPSE_TABLE, BASE[LAPSE_TABLE].decode(), "patched\n"), folder)
    mixed = {**manifest, "changes": [patch] + manifest["changes"]}
    result = run_elements(repositories, folder, before, mixed, ["a-patch", manifest["changes"][0]["id"]])
    assert refusal(result) == ("invalid_manifest", ["a-patch"])
    assert reading == []


def test_an_element_of_another_history_source_is_one_the_engine_cannot_realise(small, reading, tmp_path):
    repositories, _, before, revision = small
    manifest = elements(repositories, tmp_path / "elements.json", revision).manifest
    element(manifest, CODE, 2)["realisation"]["source"] = "toy_folders"
    enabled = [element(manifest, CODE, 1)["id"], element(manifest, CODE, 2)["id"]]
    result = run_elements(repositories, tmp_path / "run", before, manifest, enabled)
    assert refusal(result) == ("unsupported_realisation", enabled[1:])
    assert reading == []


def test_a_file_of_the_release_that_is_not_the_one_before_the_revision_is_rejected(small, reading, tmp_path):
    repositories, clone, before, revision = small
    manifest = elements(repositories, tmp_path / "elements.json", revision).manifest
    ids = [c["id"] for c in manifest["changes"]]
    code, points = [element(manifest, CODE, n)["id"] for n in (1, 2)], element(manifest, MODEL_POINT_PATH)["id"]
    # The release is the revision itself: its code has been changed already, its table is there already.
    assert refusal(run_elements(repositories, tmp_path / "a", revision, manifest, code)) == ("invalid_manifest", code)
    for number, path in enumerate((NEW, OLD, RAW)):
        enabled = [element(manifest, path)["id"]]
        result = run_elements(repositories, tmp_path / f"b{number}", revision, manifest, enabled)
        assert refusal(result) == ("invalid_manifest", enabled)
    # The state before on the points after: the input data is that of the input-data commit.
    result = run_elements(repositories, tmp_path / "c", before, manifest, ids, input_revision=revision)
    assert refusal(result) == ("invalid_manifest", [points])
    assert reading == []
    # An element of another file fits that release, and the points stay those of the input-data commit.
    result = run_elements(repositories, tmp_path / "d", before, manifest, code, input_revision=revision)
    assert result.outcome == "error" and len(reading) == 1  # ``reading`` stops the run where the core starts
    assert reading[0] == {**BASE, CODE: REVISED[CODE], MODEL_POINT_PATH: REVISED[MODEL_POINT_PATH]}


def test_a_merge_is_split_against_its_first_parent(small, reading, tmp_path):
    repositories, clone, _, base = small
    branch(clone, "side")
    write_bytes(clone, {LAPSE_TABLE: b"from the branch\n"})
    commit(clone, "On the branch")
    git(clone, "checkout", "--quiet", "work")
    write_bytes(clone, {CODE: numbered(40, _20="on the main line")})
    main_line = commit(clone, "On the main line")
    merged = merge(clone, "work", "side", "Merge the branch")
    result = elements(repositories, tmp_path / "elements.json", "work")
    assert (result.files.before, result.files.revision) == (main_line, merged)
    assert [c["realisation"]["path"] for c in result.manifest["changes"]] == [LAPSE_TABLE]
    assert restored(reading, repositories, main_line, result.manifest["changes"]) == tree(clone, merged)


# --- the command ----------------------------------------------------------------------


def command(repositories: Path, output: Path, revision: str, *options: str, label: str = "N") -> int:
    return main(["elements", "--revision", revision, "--label", label, "--repositories", str(repositories),
                 "--output", str(output), *options])


def test_the_command_names_the_elements_and_shows_no_line_of_a_file(small, tmp_path, capsys):
    repositories, clone, before, revision = small
    assert command(repositories, tmp_path / "elements.json", "HEAD", "--stage", "liability_cashflow") == 0
    out, written = capsys.readouterr().out, (tmp_path / "elements.json").read_text("utf-8")
    changes = json.loads(written)["changes"]
    lines = out.splitlines()
    assert lines[:2] == [f"elements: 7 of {revision}", f"state before: {before}"]
    assert lines[2:9] == [f"  {c['id']} [{c['class']}] {c['description']}" for c in changes]
    assert lines[9:12] == ["left out: 2", "  README.md", "  docs/new.md"] and lines[12].startswith("manifest: ")
    assert "lines 27 to 33 before, lines 27 to 33 after" in lines[3]
    for content in (*BASE.values(), *REVISED.values()):
        for line in (content or b"").decode("latin-1").splitlines():
            assert line not in written and line not in out, line


def test_two_processes_write_the_same_bytes(small, tmp_path):
    repositories, _, _, revision = small
    for seed in ("1", "2"):
        subprocess.run([sys.executable, "-m", "degelmann.deltarecon", "elements", "--revision", revision,
                        "--label", "N", "--repositories", str(repositories),
                        "--output", str(tmp_path / f"{seed}.json")],
                       cwd=ROOT, check=True, capture_output=True, env={**os.environ, "PYTHONHASHSEED": seed})
    assert (tmp_path / "1.json").read_bytes() == (tmp_path / "2.json").read_bytes()


def test_a_revision_that_yields_no_element_writes_nothing(small, tmp_path, capsys):
    repositories, clone, _, _ = small
    output = tmp_path / "elements.json"
    write_bytes(clone, {"README.md": b"only prose\n"})
    prose = commit(clone, "Prose")
    (clone / CODE).chmod(0o755)
    mode = commit(clone, "Mode")
    assert git(clone, "diff", "--name-only", prose, mode).decode("utf-8").split() == [CODE]
    for revision in (prose, mode):
        assert command(repositories, output, revision) == 2
        assert f"error: the revision {revision} yields no element" in capsys.readouterr().err
    assert not output.exists()
    # Beside an element the path whose mode alone changed is listed as left out.
    write_bytes(clone, {LAPSE_TABLE: b"changed\n"})
    (clone / CODE).chmod(0o644)
    result = elements(repositories, output, commit(clone, "Both"))
    assert [c["realisation"]["path"] for c in result.manifest["changes"]] == [LAPSE_TABLE]
    assert result.files.left_out == (CODE,)


def test_a_path_with_a_control_character_writes_nothing(small, tmp_path, capsys):
    repositories, clone, _, _ = small
    output = tmp_path / "elements.json"
    write_bytes(clone, {f"{PRODUCT_FOLDER}/two\nlines.csv": b"1\n", LAPSE_TABLE: b"changed\n"})
    assert command(repositories, output, commit(clone, "A path of two lines")) == 2
    assert "control character" in capsys.readouterr().err and not output.exists()
    # A path left out needs no id; it is shown in one line.
    write_bytes(clone, {"docs/two\nlines.md": b"1\n", LAPSE_TABLE: b"changed again\n"})
    assert command(repositories, output, commit(clone, "A document of two lines")) == 0
    assert "\n  'docs/two\\nlines.md'\n" in capsys.readouterr().out


def test_a_revision_without_a_state_before_it_is_an_unknown_reference(small, tmp_path, capsys):
    repositories, _, before, _ = small
    for revision, reason in ((before, "there is no state before it"), ("1" * 40, "holds no commit named")):
        assert command(repositories, tmp_path / "elements.json", revision) == 1
        out = capsys.readouterr().out
        assert out.startswith("elements: rejected\ndiagnostic: unknown_reference: ") and reason in out
    assert not (tmp_path / "elements.json").exists()


def test_a_shallow_clone_does_not_start_the_command(small, tmp_path, capsys):
    _, clone, before, revision = small
    shallow = tmp_path / "shallow"
    shallow.mkdir()
    git(tmp_path, "clone", "--quiet", "--depth", "1", clone.as_uri(), str(shallow / CLONE_NAME))
    for name in (revision, before):  # at the cut, and behind it: the clone does not hold it
        assert command(shallow, tmp_path / "elements.json", name) == 2
        assert "cut off" in capsys.readouterr().err and not (tmp_path / "elements.json").exists()


def test_what_the_caller_names_wrongly_writes_nothing(small, tmp_path, capsys):
    repositories, _, _, revision = small
    output = tmp_path / "elements.json"
    for label in ("", "two\nlines"):
        assert command(repositories, output, revision, label=label) == 2
        assert "the manifest would violate its schema at base_release" in capsys.readouterr().err
    assert command(repositories, tmp_path / "absent" / "elements.json", revision) == 2
    assert "does not exist" in capsys.readouterr().err
    assert command(repositories, output, revision, "--stage", "other_stage") == 1
    assert "unsupported_stage" in capsys.readouterr().out
    assert not output.exists() and not (tmp_path / "absent").exists()
    output.write_bytes(b"mine")
    assert command(repositories, output, revision) == 2
    assert "exists already" in capsys.readouterr().err and output.read_bytes() == b"mine"


class Offers(StubEngine):
    """The stub engine with ``revision_files``, without the realisation type."""

    def revision_files(self, stage, revision, repositories):
        return files_of(changed("points.csv", b"1\n", b"2\n", "data"))


class Declares(StubEngine):
    """The stub engine with the realisation type, without ``revision_files``."""

    realisations = StubEngine.realisations | {REVISION_ELEMENT}


class Splits(Offers, Declares):
    """The stub engine with both: an engine of its own, and the same elements."""


@pytest.mark.parametrize("engine", [StubEngine, Offers, Declares])
def test_an_engine_without_the_operation_or_the_type_is_a_usage_error(engine, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("degelmann.deltarecon.__main__.engine", lambda workers: engine())
    assert command(tmp_path, tmp_path / "elements.json", "r1") == 2
    assert "the engine does not split a revision into elements" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setattr("degelmann.deltarecon.__main__.engine", lambda workers: Splits())
    assert command(tmp_path, tmp_path / "elements.json", "r1") == 0


# --- runs of the reference model ------------------------------------------------------

POINTS_RUN = (NEW_BUSINESS, "RLV-000002")


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """One revision with hunks of every class and whole files, its element manifest, and the runs of the
    states before and after it and of three subsets, each with the state the engine restored."""
    folder = tmp_path_factory.mktemp("subset-runs")
    repositories, clone = throwaway(folder)
    write_bytes(clone, {OLD: b"an old table\n", RAW: b"\xff raw\n"})
    before = commit(clone, "State before")
    edit_file(clone, MODEL_CODE, "\nmort_be_factor = 1.0\n", "\nmort_be_factor = 0.9\n")
    edit_file(clone, MODEL_CODE, "\ncomm_rate_renew = 0.01\n", "\ncomm_rate_renew = 0.008\n")
    edit_file(clone, LAPSE_TABLE, "\n1,0.06,", "\n1,0.05,")
    edit_file(clone, LAPSE_TABLE, "\n20,0.03,", "\n20,0.04,")
    edit_file(clone, POINT_TABLE, f"\n1,{NEW_BUSINESS},35,M,N,300000.0,", f"\n1,{NEW_BUSINESS},35,M,N,400000.0,")
    write_bytes(clone, {OLD: None, NEW: b"a new table", RAW: b"\xff raw after\n", "README.md": b"prose\n"})
    after = commit(clone, "The revision")
    manifest = elements(repositories, folder / "elements.json", after).manifest
    ids = [c["id"] for c in manifest["changes"]]
    one = [element(manifest, LAPSE_TABLE)["id"]]

    states, read = {}, reference_model._read_model
    done, names = {}, []

    def reading_state(product: Path):
        root = product.parent
        states[names[-1]] = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        return read(product)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(reference_model, "_read_model", reading_state)
        shared = ReferenceModel(1)  # keeps the export of a state without changes: no subset may take or leave it
        for name, revision, enabled, engine in (
                ("before", before, [], ReferenceModel(1)), ("none", before, [], shared), ("one", before, one, shared),
                ("all", before, ids, shared), ("none-again", before, [], shared), ("after", after, [], shared)):
            names.append(name)
            done[name] = run_elements(repositories, folder / name, revision, manifest, enabled, subset_ids=POINTS_RUN,
                                      engine=engine)
    return {"repositories": repositories, "clone": clone, "before": before, "after": after, "manifest": manifest,
            "done": done, "states": states}


def test_the_empty_set_gives_the_state_before_and_the_full_set_the_state_after(runs):
    assert [(c["realisation"]["path"], c["class"]) for c in runs["manifest"]["changes"]] == [
        (MODEL_CODE, "code"), (MODEL_CODE, "code"), (LAPSE_TABLE, "parameter"), (LAPSE_TABLE, "parameter"),
        (POINT_TABLE, "data"), (NEW, "parameter"), (OLD, "parameter"), (RAW, "parameter")]
    for name, result in runs["done"].items():
        assert result.outcome == "succeeded", (name, result.response)
        assert_documents_valid(result.response_path.parent)
    exports = {name: result.export_path.read_bytes() for name, result in runs["done"].items()}
    assert exports["none"] == exports["none-again"] == exports["before"]
    assert exports["all"] == exports["after"]
    assert len({exports["before"], exports["one"], exports["after"]}) == 3

    old, new = tree(runs["clone"], runs["before"]), tree(runs["clone"], runs["after"])
    assert runs["states"]["none"] == runs["states"]["before"] == old
    assert runs["states"]["after"] == new
    assert runs["states"]["all"] == {**new, "README.md": old["README.md"]}


def test_one_of_two_hunks_gives_its_own_lines_and_no_line_of_the_other(runs):
    old = tree(runs["clone"], runs["before"])
    table = old[LAPSE_TABLE].replace(b"\n1,0.06,", b"\n1,0.05,")
    assert runs["states"]["one"] == {**old, LAPSE_TABLE: table} and b"\n20,0.03," in table


def test_the_replay_of_a_subset_run_reproduces_it_exactly(runs):
    state = clone_state(runs["clone"])
    result = replay(runs["done"]["one"].record_path, ReferenceModel(1), runs["repositories"])
    assert result.outcome == "reproduced_exactly" and not result.comparison.deviations
    assert clone_state(runs["clone"]) == state


# --- every revision of delib-history --------------------------------------------------


def test_every_revision_of_the_reference_history_is_split_and_put_together_again():
    """Each commit of the main line with a parent: the elements hold every changed line of the classed
    paths once, and their places are those of the files as Git reads them."""
    engine = ReferenceModel(1)
    line = git(CLONE, "rev-list", "--first-parent", "HEAD").decode("ascii").split()
    split_up, hunks = 0, 0
    for revision, parent in zip(line, line[1:]):
        files = engine.revision_files("liability_cashflow", revision, REPOSITORIES)
        assert (files.revision, files.before, files.source) == (revision, parent, "git")
        names = git(CLONE, "diff", "--name-only", "--no-renames", "-z", parent, revision).decode("utf-8")
        assert sorted([file.path for file in files.files] + list(files.left_out)) == sorted(names.split("\0")[:-1])
        assert all(reference_model.path_class(path) is None for path in files.left_out)
        if not files.files:
            with pytest.raises(UsageError, match="yields no element"):
                build_element_manifest(files, "liability_cashflow", "N")
            continue
        entries = build_element_manifest(files, "liability_cashflow", "N")["changes"]
        split_up += 1
        for file in files.files:
            assert (file.before, file.after) == (committed(file.path, parent), committed(file.path, revision))
            own = [entry for entry in entries if entry["realisation"]["path"] == file.path]
            hunks += len(own)
            assert spliced(file.before, file.after, own) == file.after
            for entry in own:
                assert subset(files, [entry]) == {file.path: spliced(file.before, file.after, [entry])}
    assert split_up > 30 and hunks > split_up
