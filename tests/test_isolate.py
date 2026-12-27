"""The isolation of ``contracts/v3/localise.md``: ``degelmann/deltarecon/isolate.py`` and the command ``isolate``.

The core is tested on :class:`ElementStub`, a stub engine whose revisions are folders below the repositories
folder, named in its main line ``line.txt``, and whose code is a set of rules ``name = expression``; it splits a
revision into elements as every engine does, through ``degelmann.deltarecon.elements``. The groups of the
levels follow the token rule of the contract, which a test fixes. Each case is checked by
brute force: every subset of the searched elements is run on its own, judged against the state after without
``degelmann/deltarecon/compare.py``, and must have the outcome the result lists for it; the selected set
reproduces, and no set without one of its elements does, nor one without one of its groups over all files, which
the check forms on its own. The reference model is tested on a throw-away clone of two model points.

The subset runs of an isolation run on the input data of the older record when the folder holds it. A request on the
input data of a recorded run, ``request --input-data-from``, names the same release; it is tested here beside them, on
a history whose later states hold no ``points.csv``.

The stub engine hands the enabled elements on as it receives them, so it applies those of several revisions as well,
which ``elements`` writes and ``isolate`` does not search. Their rule is tested in ``test_elements_span.py``.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace

import pytest

from degelmann.deltarecon.__main__ import main
from degelmann.deltarecon.derive import derive_span
from degelmann.deltarecon.documents import (CHANGES_SCHEMA, RECORD_SCHEMA, RUN_SCHEMA, Rejection, document_bytes,
                                            read_document, schema_errors, sha256_bytes, sha256_file)
from degelmann.deltarecon.elements import REVISION_ELEMENT, changed_lines, subset_contents
from degelmann.deltarecon.isolate import changed_tokens, isolate
from degelmann.deltarecon.protocol import ChangedFile, ModelPointFailure, RevisionFiles
from degelmann.deltarecon.run import run_request
from degelmann.deltarecon.walk import walk

from conftest import (AUTHORED_MANIFEST, INTERRUPTED, MANIFEST_DAMAGES, NEEDS_NO_AUTHORED_MANIFEST,
                      NEEDS_NO_MANIFEST, PARAMS, POINTS, POINTS_B, ROOT, SELECTIONS, StubEngine, WalkSession, WalkStub,
                      assert_a_path_with_a_drive_counts_as_missing, assert_each_unreadable_file_is_named,
                      at_a_terminal, authored_manifests, deviates, export_coordinates, file_of_words, folder_hashes,
                      interrupted, projection_periods, put_authored_manifest, record, selected, selection_history,
                      state_0_names_a_manifest, stored, through_main, unreadable, written_under)

CASH = "Netto-Cashflow"
COUNT = "Anzahl Verträge"
EXACT = {"upper": {"abs_tol": 0, "rel_tol": 0}, "lower": {"abs_tol": 0, "rel_tol": 0}}
NUMBER = re.compile(r"-?[0-9]+(\.[0-9]+)?")


# --- the test engine ------------------------------------------------------------------------


def path_class(path: str) -> str | None:
    """``points.csv`` holds data, ``params.csv`` parameters, ``rules.txt`` and every file below ``lib/`` code;
    every other path has no class."""
    if path == "points.csv":
        return "data"
    if path == "params.csv":
        return "parameter"
    if path == "rules.txt" or path.startswith("lib/"):
        return "code"
    return None


def folder_files(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*"))
            if path.is_file()}


def rules(folder: Path) -> dict[str, float]:
    """The value of every name the rules of a state define: the lines ``name = expression`` of ``rules.txt`` and
    of every file below ``lib/``, an expression over numbers, names, ``+``, and ``*``; ``#`` starts a comment. A
    name no rule defines raises."""
    texts = [folder / "rules.txt"] if (folder / "rules.txt").is_file() else []
    texts += sorted(path for path in (folder / "lib").rglob("*") if path.is_file()) if (folder / "lib").is_dir() else []
    definitions: dict[str, str] = {}
    for path in texts:
        for line in path.read_text("utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                name, equals, expression = line.partition("=")
                if not equals:
                    raise ValueError("a rule is not of the form name = expression")
                definitions[name.strip()] = expression.strip()
    values: dict[str, float] = {}

    def value(name: str, seen: frozenset) -> float:
        if name not in values:
            if name not in definitions or name in seen:
                raise NameError("a rule names a name that no rule defines")
            values[name] = sum(eval_term(term, seen | {name}) for term in definitions[name].split("+"))
        return values[name]

    def eval_term(term: str, seen: frozenset) -> float:
        product = 1.0
        for factor in term.split("*"):
            factor = factor.strip()
            product *= float(factor) if NUMBER.fullmatch(factor) else value(factor, seen)
        return product

    for name in definitions:
        value(name, frozenset())
    return values


class ElementSession(WalkSession):
    """A state of :class:`ElementStub`: the points and the parameters of the stub, and the rules; ``factor``
    scales the Netto-Cashflow, and a negative one fails every model point; ``divisor`` divides it, and zero breaks
    the projection off; ``offset`` is added to the count."""

    def __init__(self, folder: Path):
        super().__init__(folder)
        named = rules(folder)  # an unknown name raises: the run ends with an error
        self.factor, self.offset = named.get("factor", 1.0), named.get("offset", 0.0)
        self.divisor = named.get("divisor", 1.0)

    def project(self, model_point_id):
        if self.factor < 0:
            raise ModelPointFailure("The factor is negative.")
        return [(period, [values[0] + self.offset, values[1] * self.factor / self.divisor])
                for period, values in super().project(model_point_id)]


class ElementStub(WalkStub):
    """The stub engine whose revisions are the folders the file ``line.txt`` of the repositories folder names,
    oldest first, and which splits a revision into elements. An identity names its release folder and the
    ``points.csv`` of a folder of the line as its input data, as :meth:`state_release` names a held state."""

    realisations = WalkStub.realisations | {REVISION_ELEMENT}

    def __init__(self, workers: int | None = None):
        super().__init__(line=())

    @staticmethod
    def names(repositories) -> list[str]:
        return (Path(repositories) / "line.txt").read_text("utf-8").split()

    def history(self, older, newer, repositories):
        names = self.names(repositories)
        self.line = tuple((name, f"{name}\n", tuple(sorted({path_class(file.path) for file in
                                                            self.revision_files("", name, repositories).files})))
                          if index else (name, f"{name}\n", ()) for index, name in enumerate(names))
        return super().history(older, newer, repositories)

    def revision_files(self, stage, revision, repositories):
        names = self.names(repositories)
        if revision not in names[1:]:
            raise Rejection("unknown_reference", "The stub history holds no such revision with a state before it.")
        before = names[names.index(revision) - 1]
        old, new = (folder_files(Path(repositories) / name) for name in (before, revision))
        touched = sorted(path for path in old.keys() | new.keys() if old.get(path) != new.get(path))
        split = [path for path in touched if path_class(path) is not None]
        return RevisionFiles("git", before, revision,
                             tuple(ChangedFile(path, path_class(path), old.get(path), new.get(path)) for path in split),
                             tuple(path for path in touched if path not in split))

    def locate(self, release, repositories) -> tuple[Path, Path]:
        """The release folder and the folder whose ``points.csv`` is the input data of an identity. The release
        folder needs no ``points.csv`` of its own when the identity names that of another folder."""
        folders = [r["value"] for r in release["references"] if r["kind"] == "release_folder"]
        data = [r["value"] for r in release["references"] if r["kind"] == "input_data"]
        if len(folders) != 1 or len(data) != 1 or not (Path(repositories) / folders[0]).is_dir():
            raise Rejection("unknown_reference", "The release folder cannot be resolved.")
        folder = Path(repositories) / folders[0]
        for name in [folders[0]] + self.names(repositories):
            holder = Path(repositories) / name
            if (holder / "points.csv").is_file() and StubEngine.references(holder, name)[1]["value"] == data[0]:
                return folder, holder
        raise Rejection("unknown_reference", "The input data names no points of the stub history.")

    def _folder(self, release, repositories):
        return self.locate(release, repositories)[0]

    @contextmanager
    def open(self, stage, release, enabled, manifest_dir, repositories, hold=frozenset()):
        folder, data = self.locate(release, repositories)
        revisions = [c["realisation"]["revision"] for c in enabled if c["realisation"]["type"] == "revision"]
        with tempfile.TemporaryDirectory() as scratch:
            state = Path(scratch) / "state"
            shutil.copytree(Path(repositories) / revisions[-1] if revisions else folder, state)
            if not revisions or "input_data" in hold:
                shutil.copyfile(data / "points.csv", state / "points.csv")

            def read_base(path: str) -> bytes | None:
                file = state.joinpath(*path.split("/"))
                return file.read_bytes() if file.is_file() else None

            contents = subset_contents(enabled, "git", lambda name: self.revision_files(stage, name, repositories),
                                       read_base)
            for path, content in contents.items():
                file = state.joinpath(*path.split("/"))
                if content is None:
                    file.unlink()
                else:
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_bytes(content)
            self.received, self.held = list(enabled), hold
            self.opened += 1
            yield ElementSession(state)


# --- histories ------------------------------------------------------------------------------


def rules_text(**lines: str) -> str:
    """Thirty rules ``filler_<n> = <n>``, ``factor = 1`` at line 10 and ``shift = -5`` at line 25; ``_<n>="text"``
    replaces line n. Changes ten lines apart are cut into hunks of their own."""
    lines = {"_10": "factor = 1", "_25": "shift = -5", **lines}
    return "".join(f"{lines.get(f'_{n}', f'filler_{n} = {n}')}\n" for n in range(1, 31))


BASE = {"points.csv": POINTS, "params.csv": PARAMS, "rules.txt": rules_text(), "notes.txt": "A note.\n"}


def build_line(world: Path, *revisions: dict) -> list[str]:
    """The folders ``r0``, ``r1``, ... below ``world`` and the line of them: ``r0`` holds ``BASE``, and each later
    folder the files of the one before with the files a revision names (``None`` deletes one)."""
    files, names = dict(BASE), []
    for index, changed in enumerate(({},) + revisions):
        files = {path: content for path, content in {**files, **changed}.items() if content is not None}
        name = f"r{index}"
        for path, content in files.items():
            target = world / name / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        names.append(name)
    (world / "line.txt").write_text("\n".join(names) + "\n", "utf-8")
    return names


def walked(world: Path, older: str, newer: str, output: str = "walk", tolerance=None) -> Path:
    """The records of two folders of the line and the walk between them."""
    engine = ElementStub()
    first = record(world, older, engine, label="N")
    second = record(world, newer, engine, label="N+1")
    done = walk(first, second, world / output, engine, repositories=world, tolerance=tolerance)
    assert done.attributed, done.result["findings"]
    return world / output


def run_isolate(world: Path, folder: Path, revision: str, output: str = "isolate", **options):
    return isolate(folder, revision, world / output, ElementStub(), repositories=world, **options)


# --- brute force ----------------------------------------------------------------------------


def on_target(path: Path, target: dict, first: int = 0) -> dict:
    """The values of an export on projection periods and restricted to a target, read without
    ``degelmann.deltarecon``; ``first`` is the first target period of a target-only run, whose window starts there."""
    values = {(point, period + first, quantity): value
              for (point, period, quantity), value in projection_periods(export_coordinates(path)).items()}
    periods = target.get("periods", {"first": 0, "last": 10 ** 9})
    return {key: value for key, value in values.items()
            if key[2] in target["quantities"] and periods["first"] <= key[1] <= periods["last"]}


def judged(subset: Path, after: Path, per_quantity: dict, target: dict, after_first: int = 0) -> bool:
    """Whether two exports hold the same coordinates of the target, on projection periods, and no value deviates
    under the tolerance rule."""
    left, right = on_target(subset, target), on_target(after, target, after_first)
    if set(left) != set(right):
        return False
    return not any(deviates(left[key], right[key], per_quantity.get(key[2], EXACT)) for key in left)


def brute_force(world: Path, folder: Path, engine=None, repositories: Path | None = None
                ) -> dict[frozenset, tuple[str, bool]]:
    """Every subset of the searched elements, the empty and the full one included, run on its own on the release
    and the selection of the subset runs, with its outcome and whether it reproduces the state after. The empty
    subset that a folder ran in full as its state before exports what that state exported."""
    result = stored(folder / "isolate.result.json")
    held = {element for entry in result["held"] for element in entry["elements"]}
    searched = [element for element in result["elements"] if element not in held]
    template = stored(folder / "run-001" / "request.json")
    procedure = "walk" if "walk" in result else "search"
    [state] = [state for state in stored(folder / result[procedure]["result"]["path"])["states"]
               if state["state"] == result["step"]["to_state"]]
    after = folder / procedure / state["export"]["path"]
    first = stored(folder / procedure / state["response"]["path"]).get("target", {}).get("periods", {}).get("first", 0)
    per_quantity = result["tolerance"]["per_quantity"]
    [before] = [state for state in stored(folder / result[procedure]["result"]["path"])["states"]
                if state["state"] == result["step"]["from_state"]]
    outcomes = {}
    for size in range(len(searched) + 1):
        for chosen in combinations(searched, size):
            run_folder = Path(tempfile.mkdtemp(dir=world, prefix="brute-"))
            shutil.copyfile(folder / "elements.json", run_folder / "elements.json")
            request = {**template, "run_id": run_folder.name,
                       "changes": {**template["changes"], "enabled": list(chosen)}}
            (run_folder / "request.json").write_bytes(document_bytes(request))
            run = run_request(run_folder / "request.json", engine or ElementStub(), repositories=repositories or world)
            reproduces = run.outcome == "succeeded" and judged(run.export_path, after, per_quantity, result["target"],
                                                               first)
            outcomes[frozenset(chosen)] = (run.outcome, reproduces)
            if not chosen and "target" not in stored(folder / procedure / before["response"]["path"]):
                assert run.export_path.read_bytes() == (folder / procedure / before["export"]["path"]).read_bytes()
    return outcomes


def groups_over_files(result: dict, engine, repositories: Path) -> list[list[str]]:
    """The groups of the selected elements that share an identifier over all files, formed without
    ``identifier_groups``: element by element, the groups that change a token of it become one with it."""
    lines = changed_lines(engine.revision_files(result["stage"], result["step"]["revision"], repositories))
    groups: list[tuple[list[str], set[str]]] = []
    for element in result["selected"]:
        joined = [([element], changed_tokens(*lines[element]))]
        joined += [group for group in groups if group[1] & joined[0][1]]
        groups = [group for group in groups if group not in joined]
        groups.append(([e for elements, _ in joined for e in elements], set().union(*(t for _, t in joined))))
    place = result["selected"].index
    return sorted((sorted(elements, key=place) for elements, _ in groups), key=lambda elements: place(elements[0]))


def assert_brute_force_agrees(world: Path, folder: Path, engine=None, repositories: Path | None = None) -> dict:
    """The result lists for every run the outcome brute force gives its set, runs no set twice and neither the
    empty nor the full set, and its selected set reproduces and no longer does without one of its elements or
    without one of its groups over all files; of up to three selected elements every combination was judged."""
    result = stored(folder / "isolate.result.json")
    held = {element for entry in result["held"] for element in entry["elements"]}
    searched = frozenset(element for element in result["elements"] if element not in held)
    if not result["runs"]:  # one searched element: it is the full set, which needs no run, and without it the empty set
        assert len(searched) == 1 and frozenset(result["selected"]) == searched
        assert result["without"] == [{"element": result["selected"][0], "reproduces": False}]
        assert result["without_groups"] == [{"elements": result["selected"], "reproduces": False}]
        assert result["counts"] == {"succeeded": 0, "does_not_apply": 0, "fails_in_core": 0}
        return result
    outcomes = brute_force(world, folder, engine, repositories)
    # The empty set is the state before and does not reproduce; the full set is the state after and reproduces.
    assert outcomes[frozenset()][1] is False and outcomes[searched] == ("succeeded", True)
    sets = [frozenset(entry["elements"]) for entry in result["runs"]]
    assert len(set(sets)) == len(sets) and frozenset() not in sets and searched not in sets
    for entry in result["runs"]:
        assert outcomes[frozenset(entry["elements"])] == (entry["outcome"], entry["reproduces"]), entry["run"]
    selected = frozenset(result["selected"])
    assert selected == searched or outcomes[selected][1]
    numbers = {frozenset(): None, **{frozenset(entry["elements"]): entry["run"] for entry in result["runs"]}}
    left = [({entry["element"]}, entry) for entry in result["without"]]
    left += [(set(entry["elements"]), entry) for entry in result["without_groups"]]
    for elements, entry in left:
        assert outcomes[selected - elements][1] is False and entry["reproduces"] is False
        assert entry.get("run") == numbers[selected - elements]
    if len(selected) <= 3:  # every combination of up to three selected elements has been judged
        assert all(frozenset(part) in numbers for size in range(len(selected)) for part in combinations(selected, size))
    assert [entry["element"] for entry in result["without"]] == result["selected"]
    assert [entry["elements"] for entry in result["without_groups"]] == groups_over_files(
        result, engine or ElementStub(), repositories or world)
    return result


def assert_isolation_folder_valid(folder: Path) -> dict:
    """Every document validates and every reference resolves with its hash; the result holds no time and
    references no run record."""
    result = read_document(folder / "isolate.result.json", "localise.schema.json", "isolation_result")
    record = read_document(folder / "isolate.run-record.json", RECORD_SCHEMA, "run_record")
    assert record["procedure"] == {"type": "isolate"} and record["outcome"] == "minimal"
    for entry in record["inputs"] + record["outputs"]:
        assert sha256_file(folder / entry["artifact"]["path"]) == entry["artifact"]["sha256"], entry
    assert [entry["role"] for entry in record["outputs"]] == (
        ["change_manifest", "result"] + ["compare_result"] * sum("compare" in run for run in result["runs"])
        + ["wall_times"])
    # The releases of the older and the newer record, as the copies of the folder hold them, in this order.
    procedure = "walk" if "walk" in result else "search"
    copied = stored(folder / procedure / f"{procedure}.run-record.json")
    assert record["releases"] == [stored(folder / procedure / entry["artifact"]["path"])["releases"][0]
                                  for role in ("older_record", "newer_record")
                                  for entry in copied["inputs"] if entry["role"] == role]
    assert_references_resolve(folder)
    assert not schema_errors(stored(folder / "elements.json"), CHANGES_SCHEMA)
    order = [change["id"] for change in stored(folder / "elements.json")["changes"]]
    for entry in result["runs"]:
        run_folder = folder / Path(entry["response"]["path"]).parent
        assert run_folder.name == f"run-{entry['run']:03d}"
        assert not schema_errors(stored(run_folder / "response.json"), RUN_SCHEMA)
        assert (run_folder / "elements.json").read_bytes() == (folder / "elements.json").read_bytes()
        # The elements of a run, and the changes its request enables, stand in manifest order.
        assert entry["elements"] == [element for element in order if element in entry["elements"]]
        assert stored(run_folder / "request.json")["changes"]["enabled"] == entry["elements"]
    text = (folder / "isolate.result.json").read_text("utf-8")
    assert "run-record" not in text and "recorded_at" not in text and str(folder.parent) not in text
    lines = (folder / "wall-times.csv").read_text("utf-8").splitlines()
    assert lines[0] == "run_id,seconds" and [line.split(",")[0] for line in lines[1:]] == [
        entry["run_id"] for entry in result["runs"]]
    return result


def references(node, found=None) -> list[dict]:
    """Every artifact reference of a document but those of release references."""
    found = [] if found is None else found
    if isinstance(node, dict):
        if set(node) == {"path", "sha256"}:
            found.append(node)
        for key, value in node.items():
            if key not in ("release", "releases", "remainder"):
                references(value, found)
    elif isinstance(node, list):
        for value in node:
            references(value, found)
    return found


def assert_references_resolve(folder: Path) -> None:
    """Every such reference of every document below ``folder`` leads to its file."""
    for path in folder.rglob("*.json"):
        for reference in references(stored(path)):
            target = path.parent / reference["path"]
            assert target.is_file() and sha256_file(target) == reference["sha256"], (path, reference["path"])


# --- one cause among hunks ------------------------------------------------------------------

# One hunk changes a comment, one the factor, and one a name nothing uses; the note has no class.
CAUSE = {"rules.txt": rules_text(_2="filler_2 = 2  # a comment changed", _10="factor = 2", _20="filler_20 = 21"),
         "notes.txt": "Another note.\n"}


def test_one_hunk_among_three_is_selected_and_brute_force_agrees(world, monkeypatch, capsys):
    build_line(world, CAUSE)
    folder = walked(world, "r0", "r1")
    before = folder_hashes(world)
    monkeypatch.chdir(world)
    assert main(["isolate", str(folder), "--revision", "r1", "--output", str(world / "isolate"),
                 "--repositories", str(world), "--engine", "test_isolate:ElementStub"]) == 0
    out = capsys.readouterr().out
    # The walk folder, the records, and the history are only read.
    assert {path: digest for path, digest in folder_hashes(world).items() if not path.startswith("isolate/")} == before
    result = assert_isolation_folder_valid(world / "isolate")
    assert_brute_force_agrees(world, world / "isolate")
    elements = [f"r1:rules.txt:{n}" for n in (1, 2, 3)]
    assert result["elements"] == elements and result["selected"] == ["r1:rules.txt:2"]
    # Both records hold the same points: the walk holds the input data, and no element is of its class.
    assert result["held"] == [{"kind": "input_data", "classes": ["data"], "elements": []}]
    # One file, and no two hunks that change one token: the groups are the elements, and the cause is found among
    # the groups already.
    assert result["levels"] == [{"units": [elements]}, {"units": [[e] for e in elements]}, {"units": [elements[1:2]]}]
    assert out.splitlines()[0] == "isolate: 1 of 3 elements selected; 3 subsets run"


# --- sets that run only together, and runs that do not apply or fail ---------------------------

# The factor reads a shift that its own revision changes: alone the factor is negative and every point fails.
TOGETHER = {"rules.txt": rules_text(_10="factor = 3 + shift", _25="shift = -1")}
# The divisor reads a shift that its own revision changes: alone it is zero, and the projection breaks off.
DIVIDED = {"rules.txt": rules_text(_10="divisor = 5 + shift", _25="shift = -3")}
# A parameter and a rule each carry a part of the deviation.
INDEPENDENT = {"rules.txt": rules_text(_10="factor = 2"), "params.csv": PARAMS.replace("rate,0.01", "rate,0.02")}
# The file lib/extra becomes the folder of lib/extra/one, which the factor reads: the addition names the deletion as
# its prerequisite, and the rule without the addition names a name no rule defines.
EXTRA = {"lib/extra": "bonus = 0\n"}
BLOCKED = {"lib/extra": None, "lib/extra/one": "bonus = 1\n", "rules.txt": rules_text(_10="factor = 1 + bonus")}


@pytest.mark.parametrize("revisions, selected, counts", [
    ((TOGETHER,), ["r1:rules.txt:1", "r1:rules.txt:2"], {"succeeded": 1, "does_not_apply": 0, "fails_in_core": 1}),
    ((DIVIDED,), ["r1:rules.txt:1", "r1:rules.txt:2"], {"succeeded": 1, "does_not_apply": 0, "fails_in_core": 1}),
    ((INDEPENDENT,), ["r1:params.csv:1", "r1:rules.txt:1"], {"succeeded": 2, "does_not_apply": 0, "fails_in_core": 0}),
    ((EXTRA, BLOCKED), ["r2:lib/extra:1", "r2:lib/extra/one:1", "r2:rules.txt:1"],
     {"succeeded": 3, "does_not_apply": 2, "fails_in_core": 1}),
], ids=["a-name-another-hunk-defines", "a-hunk-that-breaks-off-alone", "two-independent-parts", "a-blocking-deletion"])
def test_elements_that_reproduce_only_together_are_selected_together(world, revisions, selected, counts):
    names = build_line(world, *revisions)
    folder = walked(world, names[-2], names[-1])
    done = run_isolate(world, folder, names[-1])
    result = assert_isolation_folder_valid(world / "isolate")
    assert result == done.result
    assert_brute_force_agrees(world, world / "isolate")
    assert result["selected"] == selected and result["counts"] == counts
    # Each selected element left out: the rest does not reproduce, and the run that shows it is named.
    assert [entry["reproduces"] for entry in result["without"]] == [False] * len(selected)
    assert all("run" in entry for entry in result["without"])
    outcomes = {entry["outcome"] for entry in result["runs"]}
    assert ("rejected" in outcomes) == bool(counts["does_not_apply"])


def test_a_subset_that_breaks_off_fails_in_the_core_and_its_run_is_kept(world):
    build_line(world, DIVIDED)
    result = run_isolate(world, walked(world, "r0", "r1"), "r1").result
    assert [(entry["elements"], entry["outcome"], entry["reproduces"]) for entry in result["runs"]] == [
        (["r1:rules.txt:1"], "error", False), (["r1:rules.txt:2"], "succeeded", False)]
    broken = result["runs"][0]
    assert "compare" not in broken and "export" not in broken
    (diagnostic,) = stored(world / "isolate" / broken["response"]["path"])["diagnostics"]
    assert diagnostic["code"] == "state_not_calculated" and diagnostic["message"].startswith("ZeroDivisionError: ")
    for entry in result["runs"]:
        files = {path.name for path in (world / "isolate" / entry["response"]["path"]).parent.iterdir()}
        assert {"response.json", "run-record.json"} < files
        assert ("results.csv" in files) == (entry["outcome"] == "succeeded")


@pytest.mark.parametrize("while_it", INTERRUPTED)
def test_an_interrupted_isolation_leaves_no_folder(world, while_it):
    build_line(world, CAUSE)
    folder = walked(world, "r0", "r1")
    before = folder_hashes(world)
    with at_a_terminal(), pytest.raises(KeyboardInterrupt):  # at the second subset it runs
        isolate(folder, "r1", world / "isolate", interrupted(ElementStub(), while_it, 1), repositories=world)
    assert folder_hashes(world) == before and not (world / "isolate").exists()


def test_runs_that_do_not_apply_and_that_fail_in_the_core_are_counted_apart(world):
    names = build_line(world, EXTRA, BLOCKED)
    run_isolate(world, walked(world, names[-2], names[-1]), names[-1])
    result = stored(world / "isolate" / "isolate.result.json")
    by_set = {tuple(entry["elements"]): entry for entry in result["runs"]}
    deletion, addition, rule = result["elements"]
    assert by_set[(addition,)]["outcome"] == "rejected"  # combination rule 8: the deletion is not enabled
    response = stored(world / "isolate" / by_set[(addition,)]["response"]["path"])
    assert response["diagnostics"][0]["code"] == "unmet_prerequisite"
    assert by_set[(deletion, rule)]["outcome"] == "error"  # the rule names a name no rule defines
    assert all("compare" not in entry and not entry["reproduces"] for entry in result["runs"]
               if entry["outcome"] != "succeeded")


# A block of repeated lines three times: the revision changes the block in the middle and adds a file.
BLOCK = "# head\n" + "# same\n" * 8 + "# tail\n"
REPEATED = {"rules.txt": rules_text() + BLOCK * 3}
TWICE = {"rules.txt": rules_text() + BLOCK + BLOCK.replace("# tail", "factor = 2") + BLOCK,
         "lib/new": "unused_new = 1\n"}


def test_a_hunk_of_repeated_lines_and_an_added_file_apply_at_their_places(world):
    names = build_line(world, REPEATED, TWICE)
    run_isolate(world, walked(world, names[-2], names[-1]), names[-1])
    result = assert_brute_force_agrees(world, world / "isolate")
    assert result["elements"] == ["r2:lib/new:1", "r2:rules.txt:1"] and result["selected"] == ["r2:rules.txt:1"]
    manifest = stored(world / "isolate" / "elements.json")
    assert manifest["changes"][1]["realisation"]["old"] == {"start": 47, "count": 7}


# --- held kinds, selection ------------------------------------------------------------------


def held_record(world: Path, name: str, data: str, engine) -> Path:
    """The record of the folder ``name`` run on the points of the folder ``data``, as a regression run of it."""
    references = StubEngine.references(world / name, name)[:1] + StubEngine.references(world / data, data)[1:]
    return record_of(world, f"run-{name}-on-{data}", {"label": "N+1", "references": references}, engine)


def record_of(world: Path, folder: str, identity: dict, engine, **members) -> Path:
    from conftest import stub_request
    request = stub_request(world, run_id=folder, release=identity, **members)
    (world / folder).mkdir()
    (world / folder / "request.json").write_bytes(document_bytes(request))
    result = run_request(world / folder / "request.json", engine, repositories=world)
    assert result.outcome == "succeeded", result.response
    return result.record_path


def test_a_held_kind_leaves_the_elements_of_its_classes_out_and_names_them(world):
    """Both records run on the points of r0, so the walk holds the input data; r1 changes the points as well."""
    build_line(world, {**CAUSE, "points.csv": POINTS.replace("MP-B,0,2,2", "MP-B,0,2,4")})
    engine = ElementStub()
    older = record(world, "r0", engine, label="N")
    newer = held_record(world, "r1", "r0", engine)
    done = walk(older, newer, world / "walk", engine, repositories=world)
    assert done.attributed and done.result["held"][0]["not_shown"] == ["r1"]
    run_isolate(world, world / "walk", "r1")
    result = assert_isolation_folder_valid(world / "isolate")
    assert result["held"] == [{"kind": "input_data", "classes": ["data"], "elements": ["r1:points.csv:1"]}]
    assert result["elements"] == ["r1:rules.txt:1", "r1:rules.txt:2", "r1:rules.txt:3", "r1:points.csv:1"]
    assert result["selected"] == ["r1:rules.txt:2"]
    assert all("r1:points.csv:1" not in entry["elements"] for entry in result["runs"])
    for entry in result["runs"]:  # the release of the state before names the points of r0 and holds nothing
        request = stored(world / "isolate" / Path(entry["response"]["path"]).parent / "request.json")
        assert "hold" not in request["changes"] and request["release"] == {
            "label": "N", "references": StubEngine.references(world / "r0", "r0")}
    assert_brute_force_agrees(world, world / "isolate")


@pytest.mark.parametrize("moved, said", [((1,), "1 element left out"), ((1, 12), "2 elements left out")],
                         ids=["one", "two"])
def test_isolate_prints_how_many_elements_of_a_held_kind_it_leaves_out(world, monkeypatch, capsys, moved, said):
    """Both records run on the points of r1; r2 changes the first of twelve points, or the first and the last."""
    def points(moved=()) -> str:
        return "id,first,last,base\n" + "".join(f"MP-{n:02},0,2,{4 if n in moved else 2}\n" for n in range(1, 13))

    build_line(world, {"points.csv": points()}, {**CAUSE, "points.csv": points(moved)})
    engine = ElementStub()
    older, newer = record(world, "r1", engine, label="N"), held_record(world, "r2", "r1", engine)
    assert walk(older, newer, world / "walk", engine, repositories=world).attributed
    monkeypatch.chdir(world)
    assert main(["isolate", str(world / "walk"), "--revision", "r2", "--output", str(world / "isolate"),
                 "--repositories", str(world), "--engine", "test_isolate:ElementStub"]) == 0
    lines = capsys.readouterr().out.splitlines()
    held = lines.index(f"held: input_data; {said}")
    assert lines[held + 1:held + 1 + len(moved)] == [f"  r2:points.csv:{n}" for n in range(1, len(moved) + 1)]


@pytest.mark.parametrize("count, first, last", [
    (0, "isolate: 0 of 0 elements selected; 0 subsets run", "runs: 0 succeeded, 0 do not apply, 0 fail in the core"),
    (1, "isolate: 1 of 1 element selected; 1 subset run", "runs: 1 succeeded, 1 does not apply, 1 fails in the core"),
    (2, "isolate: 2 of 2 elements selected; 2 subsets run", "runs: 2 succeeded, 2 do not apply, 2 fail in the core")])
def test_isolate_prints_a_count_of_one_in_the_singular(tmp_path, monkeypatch, capsys, count, first, last):
    """A result whose counts are all ``count``, put in for that of an isolation; only its counts are of interest."""
    elements = [f"r1:rules.txt:{n}" for n in range(1, count + 1)]
    result = {"walk": {"walk_id": "walk-1"}, "step": {"from_state": 0, "to_state": 1, "revision": "r1"},
              "elements": elements, "selected": elements, "held": [], "levels": [],
              "runs": [{"run": n, "elements": elements, "outcome": "succeeded", "reproduces": True}
                       for n in range(1, count + 1)],
              "counts": dict.fromkeys(("succeeded", "does_not_apply", "fails_in_core"), count)}
    monkeypatch.setattr("degelmann.deltarecon.__main__.engine", lambda *workers: ElementStub())
    monkeypatch.setattr("degelmann.deltarecon.__main__.isolate", lambda *arguments: SimpleNamespace(
        result=result, result_path=tmp_path / "isolate.result.json"))
    assert main(["isolate", str(tmp_path), "--revision", "r1", "--output", str(tmp_path / "isolate")]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert (lines[0], lines[-2]) == (first, last)


class Asked(ElementStub):
    """The element stub with the optional operation ``stage_classes``. It reads every file for its one stage, so
    it names the classes ``history`` gives. ``asked`` holds the stage of every call."""

    def __init__(self, workers: int | None = None):
        super().__init__(workers)
        self.asked = []

    def stage_classes(self, stage, older, newer, repositories):
        self.asked.append(stage)
        return {revision.id: revision.classes for revision in self.history(older, newer, repositories).revisions}


@pytest.mark.parametrize("procedure", ["walk", "search"])
def test_an_isolation_asks_no_engine_which_revisions_change_a_path_the_stage_uses(world, procedure):
    """Both records run on the points of r0, so the walk and the search hold the input data; r1 changes the points
    as well. A folder written on an engine with the operation names the revisions of the stage, one written without
    it does not. An isolation of either, on an engine with the operation or without it, compares the kinds, their
    classes, and the revisions not shown alone and does not ask: it leaves the same elements out, selects the same
    set, and runs the same subsets."""
    from degelmann.deltarecon.search import search
    build_line(world, {**CAUSE, "points.csv": POINTS.replace("MP-B,0,2,2", "MP-B,0,2,4")})
    older = record(world, "r0", ElementStub(), label="N")
    newer = held_record(world, "r1", "r0", ElementStub())
    held = {"kind": "input_data", "classes": ["data"], "not_shown": ["r1"]}
    results = {}
    for writing in (ElementStub, Asked):
        folder, engine = world / f"{procedure}-{writing.__name__}", writing()
        done = (walk if procedure == "walk" else search)(older, newer, folder, engine, repositories=world)
        assert done.result["held"] == [{**held, "not_shown_for_stage": ["r1"]} if writing is Asked else held]
        assert getattr(engine, "asked", ["liability_cashflow"]) == ["liability_cashflow"]
        for isolating in (ElementStub, Asked):
            engine = isolating()
            output = world / f"isolate-{writing.__name__}-{isolating.__name__}"
            result = isolate(folder, "r1", output, engine, repositories=world).result
            assert result == assert_isolation_folder_valid(output)
            assert getattr(engine, "asked", []) == []
            assert_brute_force_agrees(world, output)
            results[writing, isolating] = {member: result[member] for member in (
                "held", "elements", "levels", "selected", "without", "counts", "runs")}
    first = results[ElementStub, ElementStub]
    assert first["held"] == [{"kind": "input_data", "classes": ["data"], "elements": ["r1:points.csv:1"]}]
    assert first["elements"] == ["r1:rules.txt:1", "r1:rules.txt:2", "r1:rules.txt:3", "r1:points.csv:1"]
    assert first["selected"] == ["r1:rules.txt:2"] and first["runs"]
    for variant, result in results.items():
        assert result == first, variant


def test_a_revision_of_one_searched_element_selects_it_without_a_run(world):
    """Both records run on the points of r0, so the walk holds the input data; r1 changes the points and one rule.
    The one element left to search is the full set: it reproduces, and the empty set, the state before, does not."""
    build_line(world, {"rules.txt": rules_text(_10="factor = 2"),
                       "points.csv": POINTS.replace("MP-B,0,2,2", "MP-B,0,2,4")})
    engine = ElementStub()
    assert walk(record(world, "r0", engine, label="N"), held_record(world, "r1", "r0", engine), world / "walk",
                engine, repositories=world).attributed
    result = run_isolate(world, world / "walk", "r1").result
    assert_isolation_folder_valid(world / "isolate")
    assert result["held"] == [{"kind": "input_data", "classes": ["data"], "elements": ["r1:points.csv:1"]}]
    assert result["runs"] == [] and result["selected"] == ["r1:rules.txt:1"]
    assert result["without"] == [{"element": "r1:rules.txt:1", "reproduces": False}]
    assert result["counts"] == {"succeeded": 0, "does_not_apply": 0, "fails_in_core": 0}
    assert (world / "isolate" / "wall-times.csv").read_text("utf-8") == "run_id,seconds\n"
    assert not list((world / "isolate").glob("run-*"))
    assert_brute_force_agrees(world, world / "isolate")


def test_a_walk_with_a_tolerance_profile_judges_every_coordinate_under_it(world):
    """The offset of the count stays within the tolerance of the walk: it is not selected, though without the
    profile it changes the count."""
    import json
    build_line(world, {"rules.txt": rules_text(_10="factor = 2", _20="offset = 0.005")})
    (world / "tolerance.json").write_text(json.dumps(PROFILE), "utf-8")
    folder = walked(world, "r0", "r1", tolerance=world / "tolerance.json")
    # Compared exactly, the two states of the step differ in the count by the offset; the profile tolerates that.
    before, after = (export_coordinates(folder / name / "results.csv") for name in ("state-00", "state-01"))
    counts = [key for key in before if key[2] == COUNT]
    assert counts and all(abs(after[key] - before[key]) <= 0.005 + 1e-12 for key in counts)
    assert any(deviates(before[key], after[key], EXACT) for key in counts)
    assert not any(deviates(before[key], after[key], PROFILE["per_quantity"][COUNT]) for key in counts)
    result = run_isolate(world, folder, "r1").result
    assert result["tolerance"] == PROFILE and result["target"] == {"quantities": [COUNT, CASH]}
    assert result["elements"] == ["r1:rules.txt:1", "r1:rules.txt:2"] and result["selected"] == ["r1:rules.txt:1"]
    assert result["runs"][0]["reproduces"]
    compared = stored(world / "isolate" / result["runs"][0]["compare"]["result"]["path"])
    assert compared["tolerance"] == PROFILE
    assert_brute_force_agrees(world, world / "isolate")


def test_every_subset_runs_on_the_selection_of_the_folder(world):
    build_line(world, CAUSE)
    engine = ElementStub()
    selection = {"mode": "subset", "model_point_ids": ["MP-A", "MP-B"]}
    older = record(world, "r0", engine, label="N", selection=selection)
    newer = record(world, "r1", engine, label="N+1", selection=selection)
    assert walk(older, newer, world / "walk", engine, repositories=world).attributed
    run_isolate(world, world / "walk", "r1")
    result = assert_brute_force_agrees(world, world / "isolate")
    assert result["runs"]
    for entry in result["runs"]:
        request = stored(world / "isolate" / Path(entry["response"]["path"]).parent / "request.json")
        assert request["selection"] == selection and "target" not in request
        response = stored(world / "isolate" / entry["response"]["path"])
        assert [point["model_point_id"] for point in response["model_points"]] == ["MP-A", "MP-B"]


def test_the_ends_are_taken_from_the_folder_and_each_set_runs_once(world):
    build_line(world, INDEPENDENT)
    folder = walked(world, "r0", "r1")
    engine = ElementStub()
    done = isolate(folder, "r1", world / "isolate", engine, repositories=world)
    runs = done.result["runs"]
    assert engine.opened == len(runs) == len({frozenset(entry["elements"]) for entry in runs})
    # The state after of the step is the walk's: its comparison is copied, and each kept comparison names it.
    walk_result = stored(folder / "walk.result.json")
    assert done.result["step"]["compare"]["result"] == {
        "path": "walk/" + walk_result["steps"][0]["compare"]["result"]["path"],
        "sha256": walk_result["steps"][0]["compare"]["result"]["sha256"]}
    for entry in runs:
        request = stored(world / "isolate" / Path(entry["compare"]["result"]["path"]).name.replace(
            ".result.json", ".request.json"))
        assert request["right"]["response"]["path"] == "walk/state-01/response.json"
        assert request["left"]["response"]["path"] == entry["response"]["path"]


@pytest.mark.parametrize("version", ["2.0", "3.0", "3.4", "3.5", "3.6"])
def test_a_walk_folder_written_under_an_earlier_version_is_read(world, version):
    build_line(world, CAUSE)
    with written_under(version):
        folder = walked(world, "r0", "r1")
    assert stored(folder / "walk.result.json")["contract_version"] == version
    result = run_isolate(world, folder, "r1").result
    assert result["contract_version"] == "3.7" and result["selected"] == ["r1:rules.txt:2"]
    assert stored(world / "isolate" / "run-001" / "request.json")["contract_version"] == "3.7"


# --- refusals --------------------------------------------------------------------------------


class ElementVersioned(ElementStub):
    """The element stub that records an engine version in the release of every state."""

    version = "1"

    def state_release(self, base, revision, hold, repositories):
        identity = super().state_release(base, revision, hold, repositories)
        return {**identity, "references": identity["references"] + [{"kind": "engine_version",
                                                                      "value": self.version}]}


def tamper(folder: Path) -> None:
    path = folder / "state-01" / "results.csv"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n", 1))


@pytest.mark.parametrize("case, code", [
    ("two-revisions", "several_revisions"), ("no-deviation", "no_deviation"), ("wrong-hash", "walk_mismatch"),
    ("other-engine", "walk_mismatch"), ("not-carried", "revision_not_carried"),
])
def test_a_refused_input_writes_nothing(world, monkeypatch, capsys, case, code):
    if case == "two-revisions":  # the state of r1 does not run, so the step to r2 carries both revisions
        build_line(world, {"rules.txt": rules_text(_10="factor = nowhere")},
                   {"rules.txt": rules_text(_10="factor = 2")})
        folder, revision = walked(world, "r0", "r2"), "r2"
        assert stored(folder / "walk.result.json")["steps"][0]["revisions"] == ["r1", "r2"]
    elif case == "no-deviation":
        build_line(world, {"rules.txt": rules_text(_2="filler_2 = 2  # a comment changed")})
        folder, revision = walked(world, "r0", "r1"), "r1"
    elif case == "other-engine":
        build_line(world, CAUSE)
        engine = ElementVersioned()
        older, newer = record(world, "r0", engine, label="N"), record(world, "r1", engine, label="N+1")
        assert walk(older, newer, world / "walk", engine, repositories=world).attributed
        folder, revision = world / "walk", "r1"
    else:
        build_line(world, CAUSE)
        folder, revision = walked(world, "r0", "r1"), "r1" if case == "wrong-hash" else "r9"
        if case == "wrong-hash":
            tamper(folder)
    before = folder_hashes(world)
    monkeypatch.chdir(world)
    assert main(["isolate", str(folder), "--revision", revision, "--output", str(world / "isolate"),
                 "--repositories", str(world), "--engine", "test_isolate:ElementStub"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("isolate: rejected\n") and f"diagnostic: {code}: " in out
    # The hint on the intervals of a search is never given for a walk folder, and a walk names its steps.
    assert INTERVAL_HINT not in out
    assert ("names no revision of the manifest" in out) == (case == "not-carried")
    fragment = {"two-revisions": "The step from state 0 to state 2 carries 2 revisions",
                "not-carried": "'r9' names no revision of the manifest of the folder, so no step carries it"}
    assert fragment.get(case, "") in out
    assert folder_hashes(world) == before and not (world / "isolate").exists()


def test_what_the_caller_names_wrongly_is_a_usage_error_and_writes_nothing(world, monkeypatch, capsys):
    build_line(world, {"rules.txt": rules_text(_10="factor = nowhere")}, {"rules.txt": rules_text(_10="factor = 2")})
    folder = walked(world, "r0", "r2")
    monkeypatch.chdir(world)

    def isolate_with(*options: str, output: Path = world / "isolate", engine: str = "test_isolate:ElementStub") -> int:
        return main(["isolate", *options, "--output", str(output), "--repositories", str(world), "--engine", engine])

    before = folder_hashes(world)
    for options, message in (((str(folder), "--revision", "r"), "names 2 revisions of the manifest"),
                             ((str(folder), "--revision", ""), "not by an empty text"),
                             ((str(world / "r0"), "--revision", "r2"), "an isolation reads a walk or a search folder")):
        assert isolate_with(*options) == 2
        assert message in capsys.readouterr().err
    (world / "taken").mkdir()
    assert isolate_with(str(folder), "--revision", "r2", output=world / "taken") == 2
    assert "exists already" in capsys.readouterr().err
    (world / "taken").rmdir()
    # An empty name is refused before the folder is read: a broken walk folder would give walk_mismatch.
    (world / "broken").mkdir()
    (world / "broken" / "walk.result.json").write_text("{}", "utf-8")
    assert isolate_with(str(world / "broken"), "--revision", "r2") == 1
    assert "diagnostic: walk_mismatch: " in capsys.readouterr().out
    assert isolate_with(str(world / "broken"), "--revision", "") == 2
    assert "not by an empty text" in capsys.readouterr().err
    shutil.rmtree(world / "broken")
    assert folder_hashes(world) == before and not (world / "isolate").exists()


class Unsplit(ElementStub):
    """The element stub without the realisation type of an element."""

    realisations = WalkStub.realisations


def test_an_engine_that_does_not_split_a_revision_is_a_usage_error(world, monkeypatch, capsys):
    build_line(world, CAUSE)
    folder = walked(world, "r0", "r1")
    monkeypatch.chdir(world)
    assert main(["isolate", str(folder), "--revision", "r1", "--output", str(world / "isolate"), "--repositories",
                 str(world), "--engine", "test_isolate:Unsplit"]) == 2
    assert "does not split a revision into elements" in capsys.readouterr().err
    assert not (world / "isolate").exists()


# --- the same bytes, and no line of a file --------------------------------------------------

ISOLATE = ["-m", "degelmann.deltarecon", "isolate", "--engine", "test_isolate:ElementStub", "--engine-path",
           str(ROOT / "tests")]


def test_two_processes_write_the_same_result_bytes(world):
    names = build_line(world, EXTRA, BLOCKED)
    folder = walked(world, names[-2], names[-1])
    for seed in ("1", "2"):
        done = subprocess.run([sys.executable, *ISOLATE, str(folder), "--revision", names[-1], "--output",
                               str(world / f"isolate-{seed}"), "--repositories", str(world)],
                              cwd=ROOT, capture_output=True, text=True, env={**os.environ, "PYTHONHASHSEED": seed})
        assert done.returncode == 0, done.stdout + done.stderr
    first, second = world / "isolate-1", world / "isolate-2"
    assert (first / "isolate.result.json").read_bytes() == (second / "isolate.result.json").read_bytes()
    # The wall times are written beside the run records and nowhere else.
    assert "seconds" not in (first / "isolate.result.json").read_text("utf-8")
    one, two = folder_hashes(first), folder_hashes(second)
    assert set(one) == set(two)
    assert all(path == "wall-times.csv" or path.endswith("run-record.json")
               or (path.endswith(".request.json") and "/" not in path) for path in one if one[path] != two[path])


# Marked lines and identifiers that stand in no path; the factor reads a name another hunk defines.
MARKED = {"rules.txt": rules_text(_2="zqmarkone = 3  # zqmarktwo", _10="factor = 2 + zqmarkthree * 0",
                                  _20="zqmarkthree = 7", _28="zqmarkfour = 1")}


def test_no_line_of_a_file_and_no_identifier_is_printed_or_written(world, monkeypatch, capsys):
    build_line(world, MARKED)
    folder = walked(world, "r0", "r1")
    monkeypatch.chdir(world)
    assert main(["isolate", str(folder), "--revision", "r1", "--output", str(world / "isolate"), "--repositories",
                 str(world), "--engine", "test_isolate:ElementStub"]) == 0
    out = capsys.readouterr().out
    result = stored(world / "isolate" / "isolate.result.json")
    assert result["runs"] and result["counts"]["fails_in_core"]
    marked = [line for line in MARKED["rules.txt"].splitlines() if "zqmark" in line]
    for path in (world / "isolate").rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            assert not any(line.encode("utf-8") in data for line in marked), path
    assert "zqmark" not in out and "zqmark" not in (world / "isolate" / "isolate.result.json").read_text("utf-8")


# --- a request on the input data of a recorded run --------------------------------------------

# r1 changes the factor, r2 deletes the points, and r3 changes the factor and the offset: two elements.
WITHOUT_POINTS = ({"rules.txt": rules_text(_10="factor = 2")}, {"points.csv": None},
                  {"rules.txt": rules_text(_10="factor = 3", _20="offset = 1")})


def request_for(world: Path, revision: str, folder: str, *options, label: str = "N") -> int:
    """The exit status of ``request`` for ``revision`` of the stub history, written into ``folder``."""
    return main(["request", "--revision", revision, "--label", label, "--run-id", folder, "--output",
                 str(world / folder / "request.json"), "--repositories", str(world), "--engine",
                 "test_isolate:ElementStub", *map(str, options)])


def by_hand(values: dict[tuple[str, int], tuple[float, float]]):
    """Values worked out by hand, the count and the cashflow per point and period, by coordinate."""
    return pytest.approx({(*key, name): value for key, both in values.items() for name, value in zip((COUNT, CASH), both)})


def test_a_state_without_input_files_runs_on_the_input_data_of_a_recorded_run(world, monkeypatch, capsys):
    """r2 deletes the points and r3 has none either, so no request names them on their own input data. On that of the
    run of r0, r3 runs with its own rules: the count is the base plus the offset 1, the cashflow the base times the
    number of the period, counted from 1, times 1.01 for the rate, times the factor 3."""
    build_line(world, *WITHOUT_POINTS)
    older = record(world, "r0", ElementStub())
    before = folder_hashes(world)
    monkeypatch.chdir(world)
    for revision in ("r2", "r3"):
        assert request_for(world, revision, "alone") == 1
        assert capsys.readouterr().out.startswith("request: rejected\ndiagnostic: unknown_reference: ")
        assert folder_hashes(world) == before and not (world / "alone").exists()
    assert request_for(world, "r3", "held", "--input-data-from", older) == 0
    assert stored(world / "held" / "request.json")["release"]["references"] == [
        {"kind": "release_folder", "value": "r3"}, StubEngine.references(world / "r0", "r0")[1]]
    result = run_request(world / "held" / "request.json", ElementStub(), repositories=world)
    assert result.outcome == "succeeded"
    assert export_coordinates(result.export_path) == by_hand({
        ("MP-A", 12): (2.5, 59.085), ("MP-A", 13): (2.5, 63.63), ("MP-B", 0): (3, 6.06), ("MP-B", 1): (3, 12.12),
        ("MP-B", 2): (3, 18.18), ("MP-C", 0): (1.00001, 3.03e-05), ("MP-D", 3): (1e16, 1.212e17),
        ("MP-D", 4): (1e16, 1.515e17)})


def test_a_request_on_the_older_record_of_a_walk_names_the_release_of_the_subset_runs(world, monkeypatch):
    """Both records run on the points of r0, so the walk holds the input data and ``isolate`` runs its subsets of r3
    on r2, the state before, which has no points. The request for r2 on the older record, or on that of state 0 of
    the walk folder, names the release of every subset run apart from the label."""
    build_line(world, *WITHOUT_POINTS)
    engine = ElementStub()
    older, newer = record(world, "r0", engine, label="N"), held_record(world, "r3", "r0", engine)
    done = walk(older, newer, world / "walk", engine, repositories=world)
    assert done.attributed and [entry["kind"] for entry in done.result["held"]] == ["input_data"]
    runs = run_isolate(world, world / "walk", "r3").result["runs"]
    releases = [stored(world / "isolate" / Path(entry["response"]["path"]).parent / "request.json")["release"]
                for entry in runs]
    monkeypatch.chdir(world)
    for folder, recorded in (("on-the-record", older), ("on-state-0", world / "walk" / "state-00" / "run-record.json")):
        assert request_for(world, "r2", folder, "--input-data-from", recorded, label="before r3") == 0
        release = stored(world / folder / "request.json")["release"]
        assert release["label"] == "before r3"
        assert [{**subset, "label": "before r3"} for subset in releases] == [release, release]


def test_a_request_on_recorded_input_data_takes_a_selection_and_an_enabled_element(world, monkeypatch):
    """The first element of r3, the factor, enabled on r2 for two points of the run of r0: the run succeeds, without
    the offset of the other element."""
    build_line(world, *WITHOUT_POINTS)
    older = record(world, "r0", ElementStub())
    folder = world / "one-element"
    folder.mkdir()
    monkeypatch.chdir(world)
    options = ["--repositories", str(world), "--engine", "test_isolate:ElementStub"]
    assert main(["elements", "--revision", "r3", "--label", "N", "--output", str(folder / "elements.json"), *options]) == 0
    assert request_for(world, "r2", folder.name, "--input-data-from", older, "--subset", "MP-A", "MP-B", "--manifest",
                       folder / "elements.json", "--enable", "r3:rules.txt:1") == 0
    assert main(["run", str(folder / "request.json"), *options]) == 0
    assert export_coordinates(folder / "results.csv") == by_hand({
        ("MP-A", 12): (1.5, 59.085), ("MP-A", 13): (1.5, 63.63), ("MP-B", 0): (2, 6.06), ("MP-B", 1): (2, 12.12),
        ("MP-B", 2): (2, 18.18)})


# --- elements of several revisions ---------------------------------------------------------------


def test_every_selection_worked_out_by_hand_gives_its_files_on_the_stub(world):
    """Each case of ``SELECTIONS`` is one file below ``lib/`` of a history. The selections that fit are enabled
    together, and each of the others is refused before a state is opened."""
    texts = {f"lib/{number}.txt": selection_history(name) for number, name in enumerate(SELECTIONS)}
    line = build_line(world, *({path: history[min(number, len(history) - 1)] for path, history in texts.items()}
                               for number in range(max(map(len, texts.values())))))[1:]
    engine = ElementStub()
    entries = derive_span(engine, world / "elements.json", stage=None, label="N", older=line[0], newer=line[-1],
                          repositories=world).manifest["changes"]
    release = engine.describe("liability_cashflow", "N", line[0], {}, world)

    def files(enabled: list[dict]) -> dict[str, bytes]:
        with engine.open("liability_cashflow", release, enabled, world, world) as session:
            return folder_files(session.folder)

    fitting, expected = [], folder_files(world / line[0])
    for path, (name, (_, words, result)) in zip(texts, SELECTIONS.items()):
        enabled = selected(entries, line, path, words)
        if result.startswith("refused "):
            [misfit] = selected(entries, line, path, result.removeprefix("refused "))
            with pytest.raises(Rejection) as caught:
                files(enabled)
            assert (caught.value.code, caught.value.change_ids) == ("elements_not_applicable", [misfit["id"]]), name
        else:
            fitting += enabled
            expected[path] = file_of_words(result)
    assert engine.opened == 0 and len(fitting) > 30
    assert files(sorted(fitting, key=entries.index)) == {path: content for path, content in expected.items()
                                                         if content is not None}


def test_a_selection_over_several_revisions_runs_on_the_input_data_of_a_recorded_run(world, monkeypatch, capsys):
    """r1 doubles the factor, r2 raises MP-B, and r3 changes the factor again and adds an offset. The recorded run is
    one of r2, so its MP-B has the base 4. On these points r0 runs with the offset alone and with every element but
    that of the points; the changed factor of r3 without the one of r1 does not fit."""
    build_line(world, {"rules.txt": rules_text(_10="factor = 2")}, {"points.csv": POINTS_B},
               {"rules.txt": rules_text(_10="factor = 3", _20="offset = 1")})
    recorded = record(world, "r2", ElementStub())
    monkeypatch.chdir(world)
    options = ["--repositories", str(world), "--engine", "test_isolate:ElementStub"]
    assert main(["elements", "--older", "r0", "--newer", "r3", "--label", "N", "--output",
                 str(world / "elements.json"), *options]) == 0
    assert [change["id"] for change in stored(world / "elements.json")["changes"]] == [
        "r1:rules.txt:1", "r2:points.csv:1", "r3:rules.txt:1", "r3:rules.txt:2"]

    def run(folder: str, *enabled: str) -> int:
        (world / folder).mkdir()
        shutil.copyfile(world / "elements.json", world / folder / "elements.json")
        assert request_for(world, "r0", folder, "--input-data-from", recorded, "--subset", "MP-A", "MP-B",
                           "--manifest", world / folder / "elements.json", "--enable", *enabled) == 0
        return main(["run", str(world / folder / "request.json"), *options])

    assert run("offset", "r3:rules.txt:2") == 0
    assert export_coordinates(world / "offset" / "results.csv") == by_hand({
        ("MP-A", 12): (2.5, 19.695), ("MP-A", 13): (2.5, 21.21), ("MP-B", 0): (5, 4.04), ("MP-B", 1): (5, 8.08),
        ("MP-B", 2): (5, 12.12)})
    assert run("newer", "r1:rules.txt:1", "r3:rules.txt:1", "r3:rules.txt:2") == 0
    assert export_coordinates(world / "newer" / "results.csv") == by_hand({
        ("MP-A", 12): (2.5, 59.085), ("MP-A", 13): (2.5, 63.63), ("MP-B", 0): (5, 12.12), ("MP-B", 1): (5, 24.24),
        ("MP-B", 2): (5, 36.36)})
    for folder, enabled, code in (("factor", "r3:rules.txt:1", "elements_not_applicable"),
                                  ("points", "r2:points.csv:1", "invalid_manifest")):
        assert run(folder, enabled) == 1
        [diagnostic] = stored(world / folder / "response.json")["diagnostics"]
        assert (diagnostic["code"], diagnostic["change_ids"]) == (code, [enabled])
        assert not (world / folder / "results.csv").exists()


@pytest.mark.parametrize("members", [
    {}, {"selection": {"mode": "subset", "model_point_ids": ["MP-A", "MP-B"]}},
    {"target": {"quantities": [CASH], "periods": {"first": 0, "last": 1}}}], ids=["full", "two-points", "target"])
def test_the_record_of_a_full_run_of_some_points_or_of_a_target_serves_and_nothing_runs(world, monkeypatch, capsys,
                                                                                        members):
    """The request takes the input data alone from the record, not what that run selected, and opens no state."""
    build_line(world, *WITHOUT_POINTS)
    engine = ElementStub()
    older = record(world, "r0", engine, **members)
    assert engine.opened == 1
    status, _ = through_main(monkeypatch, capsys, engine, "request", "--revision", "r3", "--label", "N", "--run-id",
                             "run-new", "--output", world / "new" / "request.json", "--repositories", world,
                             "--input-data-from", older)
    assert status == 0 and engine.opened == 1
    request = stored(world / "new" / "request.json")
    assert request["release"]["references"] == [{"kind": "release_folder", "value": "r3"},
                                                StubEngine.references(world / "r0", "r0")[1]]
    assert request["selection"] == {"mode": "full"} and "target" not in request


# --- the reference model --------------------------------------------------------------------

COMMENT_BEFORE = "# This file is part of a modelx model.\n"
COMMENT_AFTER = "# This file is part of a modelx model, still.\n"


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    """A throw-away clone with a base of two model points and one revision of three elements: a comment of the
    code, the factor of the mortality, and the sum assured of the first model point; the records of both, a
    regression record of the revision on the points of the base, and the records of both on the computation path
    modelx and the first model point alone."""
    from conftest import (MODEL_CODE, NEW_BUSINESS, POINT_TABLE, commit, edit_file, model_request, throwaway,
                          write_files)
    tmp = tmp_path_factory.mktemp("isolate-chain")
    repositories, clone = throwaway(tmp)
    lines = (clone / POINT_TABLE).read_text("utf-8").splitlines(keepends=True)
    write_files(clone, {POINT_TABLE: lines[0] + lines[1] + lines[2]})
    base = commit(clone, "Keep two model points")
    edit_file(clone, MODEL_CODE, COMMENT_BEFORE, COMMENT_AFTER)
    edit_file(clone, MODEL_CODE, "\nmort_be_factor = 1.0\n", "\nmort_be_factor = 0.9\n")
    edit_file(clone, POINT_TABLE, f"\n1,{NEW_BUSINESS},35,M,N,300000.0,", f"\n1,{NEW_BUSINESS},35,M,N,400000.0,")
    revision = commit(clone, "Change a comment, the mortality, and a sum assured")
    records = {}
    with pytest.MonkeyPatch.context() as patch:
        for name, commit_name, options in (("older", base, {}), ("newer", revision, {}),
                                            ("older-modelx", base, {"path": "modelx"}),
                                            ("newer-modelx", revision, {"path": "modelx"})):
            folder = tmp / name
            ids = (NEW_BUSINESS,) if options else ()
            model_request(patch, folder, *ids, revision=commit_name, repositories=repositories, run_id=f"run-{name}",
                          path=options.get("path"))
            assert main(["run", str(folder / "request.json"), "--repositories", str(repositories)]) == 0
            records[name] = folder / "run-record.json"
    assert main(["regression", str(records["older"]), "--revision", revision, "--repositories", str(repositories),
                 "--output", str(tmp / "regression")]) == 1
    records["regression"] = tmp / "regression" / "run" / "run-record.json"
    for name, older, newer in (("walk", "older", "newer"), ("held", "older", "regression"),
                               ("modelx", "older-modelx", "newer-modelx")):
        assert main(["walk", str(records[older]), str(records[newer]), "--output", str(tmp / name),
                     "--repositories", str(repositories)]) == 0
    return {"tmp": tmp, "repositories": repositories, "clone": clone, "base": base, "revision": revision}


def reference_isolate(chain, walk_name: str, output: str) -> dict:
    tmp = chain["tmp"]
    assert main(["isolate", str(tmp / walk_name), "--revision", chain["revision"][:12], "--output",
                 str(tmp / output), "--repositories", str(chain["repositories"])]) == 0
    return assert_isolation_folder_valid(tmp / output)


def test_the_reference_model_selects_the_mortality_and_the_sum_assured(chain):
    from conftest import MODEL_CODE, POINT_TABLE, clone_state
    from degelmann.deltarecon.engines.reference_model import ReferenceModel
    state = clone_state(chain["clone"])
    result = reference_isolate(chain, "walk", "isolate")
    revision = chain["revision"]
    comment, mortality = f"{revision}:{MODEL_CODE}:1", f"{revision}:{MODEL_CODE}:2"
    points = f"{revision}:{POINT_TABLE}:1"
    assert result["elements"] == [comment, mortality, points] and result["held"] == []
    assert result["selected"] == [mortality, points]
    assert_brute_force_agrees(chain["tmp"], chain["tmp"] / "isolate", ReferenceModel(1), chain["repositories"])
    assert clone_state(chain["clone"]) == state


def test_the_reference_model_holds_the_input_data_of_a_regression_pair(chain):
    from conftest import MODEL_CODE, POINT_TABLE
    result = reference_isolate(chain, "held", "isolate-held")
    revision = chain["revision"]
    assert result["held"] == [{"kind": "input_data", "classes": ["data"], "elements": [f"{revision}:{POINT_TABLE}:1"]}]
    assert result["selected"] == [f"{revision}:{MODEL_CODE}:2"]
    for entry in result["runs"]:  # the model point table of every subset run is that of the base
        request = stored(chain["tmp"] / "isolate-held" / Path(entry["response"]["path"]).parent / "request.json")
        values = {reference["kind"]: reference["value"] for reference in request["release"]["references"]}
        assert values["input_data"].endswith(chain["base"]) and "hold" not in request["changes"]


def test_the_reference_model_runs_every_subset_on_the_path_and_the_points_of_the_folder(chain):
    from conftest import NEW_BUSINESS
    from degelmann.deltarecon.engines.reference_model import engine_version
    result = reference_isolate(chain, "modelx", "isolate-modelx")
    assert result["runs"]
    for entry in result["runs"]:
        request = stored(chain["tmp"] / "isolate-modelx" / Path(entry["response"]["path"]).parent / "request.json")
        assert request["selection"] == {"mode": "subset", "model_point_ids": [NEW_BUSINESS]}
        assert {reference["value"] for reference in request["release"]["references"]
                if reference["kind"] == "engine_version"} == {engine_version("modelx")}


@pytest.mark.parametrize("name, options", [
    ("older", ()), ("older-modelx", ("--engine-option", "path=modelx")), ("regression/run", ())])
def test_a_request_to_the_reference_model_names_the_state_that_holds_the_input_data(chain, name, options):
    """The release of a subset run is what ``state_release`` gives for the older record. The request for the same
    commit on that record and its computation path names it too, apart from the label; the commit changes the model
    point table, so without the record its input data would be another. The run of the regression has that commit as
    its state and the base as its input data: the base counts."""
    from degelmann.deltarecon.engines.reference_model import ReferenceModel
    recorded, output = chain["tmp"] / name / "run-record.json", chain["tmp"] / f"request-{name}" / "request.json"
    assert main(["request", "--revision", chain["revision"], "--label", "of the request", "--run-id", "run-held",
                 "--output", str(output), "--repositories", str(chain["repositories"]), "--input-data-from",
                 str(recorded), *options]) == 0
    release = stored(output)["release"]
    state = ReferenceModel(1).state_release(stored(recorded)["releases"][0], chain["revision"],
                                            frozenset({"input_data"}), chain["repositories"])
    assert release == {**state, "label": "of the request"}
    commits = [reference["value"][-40:] for reference in release["references"][:3]]
    assert commits == [chain["revision"], chain["revision"], chain["base"]]


def test_a_request_takes_no_computation_path_from_the_record(chain):
    """The record is that of a run on the path modelx. Without an engine option the request names the default path,
    ``export``, as it does without the record."""
    from degelmann.deltarecon.engines.reference_model import engine_version
    recorded, output = chain["tmp"] / "older-modelx" / "run-record.json", chain["tmp"] / "request-path" / "request.json"
    assert main(["request", "--revision", chain["revision"], "--label", "N", "--run-id", "run-path", "--output",
                 str(output), "--repositories", str(chain["repositories"]), "--input-data-from", str(recorded)]) == 0
    values = {reference["kind"]: reference["value"] for reference in stored(output)["release"]["references"]}
    assert values["input_data"].endswith(chain["base"]) and values["engine_version"] == engine_version("export")
    assert engine_version("modelx") in [r["value"] for r in stored(recorded)["releases"][0]["references"]]


# --- the levels: files, identifiers, elements -----------------------------------------------


def test_the_token_rule_reads_maximal_ascii_runs_that_start_with_a_letter_or_underscore():
    """``localise.md``, Delta debugging: a token is a maximal run of ASCII letters, digits, and ``_`` that starts
    with a letter or ``_``, read as UTF-8; an element changes a token of its added lines that its removed lines do
    not hold, or the reverse."""
    from degelmann.deltarecon.isolate import changed_tokens, tokens
    line = "x1 = _y2 + 3z + \u00e4_b * 0x1F  # \u00dcn\u00efcode name9, x1\n".encode("utf-8")
    assert tokens([line]) == {"x1", "_y2", "_b", "n", "code", "name9"}
    assert changed_tokens([b"factor = 1\n"], [b"factor = 2 * scale\n", b"# factor\n"]) == {"scale"}
    assert changed_tokens([b"old_name = 1\n"], [b"new_name = 1\n"]) == {"old_name", "new_name"}
    assert changed_tokens([b"a = 1  # same\n"], [b"a = 2  # same\n"]) == set()


def test_the_identifier_groups_are_the_connected_components_within_one_file():
    from degelmann.deltarecon.isolate import identifier_groups
    changed = {"e1": {"alpha"}, "e2": {"gamma"}, "e3": {"gamma", "alpha", "other"}, "e4": set(), "e5": {"beta"},
               "e6": {"beta"}}
    assert identifier_groups(["e1", "e2", "e3", "e4", "e5", "e6"], changed) == [["e1", "e2", "e3"], ["e4"],
                                                                                   ["e5", "e6"]]
    assert identifier_groups(["e6", "e4", "e5"], changed) == [["e6", "e5"], ["e4"]]


# lib/a and rules.txt: the factor reads gamma, which reads alpha of lib/a; the comment of lib/a names gamma, but a
# group of the second level never joins elements of two files. In rules.txt the hunks of lines 2, 10, and 20 share
# alpha and gamma.
LIBRARY = {"lib/a": "alpha = 1\n"}
LEVELS = {"lib/a": "alpha = 2  # gamma\n", "notes.txt": "Another note.\n",
          "rules.txt": rules_text(_2="filler_2 = 2 * alpha", _10="factor = 1 + gamma", _20="gamma = alpha",
                                  _28="filler_28 = 29")}


def test_the_levels_are_the_files_then_the_identifier_groups_then_the_elements(world, monkeypatch, capsys):
    build_line(world, LIBRARY, LEVELS)
    folder = walked(world, "r1", "r2")
    monkeypatch.chdir(world)
    assert main(["isolate", str(folder), "--revision", "r2", "--output", str(world / "isolate"), "--repositories",
                 str(world), "--engine", "test_isolate:ElementStub"]) == 0
    out = capsys.readouterr().out
    result = assert_brute_force_agrees(world, world / "isolate")
    library, rules = ["r2:lib/a:1"], [f"r2:rules.txt:{n}" for n in (1, 2, 3, 4)]
    assert result["elements"] == library + rules
    assert result["levels"] == [{"units": [library, rules]}, {"units": [library, rules[:3], rules[3:]]},
                                {"units": [library] + [[element] for element in rules[:3]]}]
    assert result["selected"] == library + rules[1:3]
    assert "level 1: 2 units\nlevel 2: 3 units\nlevel 3: 4 units\n" in out
    # ddmin as published, level by level: the parts, then the complements, then twice the parts, each set once.
    lib, (one, two, three, four) = library[0], rules
    assert [entry["elements"] for entry in result["runs"]] == [
        [lib], rules,  # the files; both are kept
        rules[:3], [four], [lib, four], [lib, one, two, three],  # the groups, at three parts: a complement reproduces
        [lib, one], [two, three], [one], [two], [three], [lib, two, three],  # the elements of the groups kept
        [lib, three], [lib, two]]  # the complements of three parts
    assert [entry["outcome"] for entry in result["runs"]].count("error") == 2  # gamma without the rule that defines it


# --- the groups of the selected elements over all files -------------------------------------


def spaced(*lines: str) -> str:
    """The lines, each before ten comment lines of its own: a change of each is a hunk of its own."""
    return "".join(f"{line}\n" + "".join(f"# {n}.{m}\n" for m in range(10)) for n, line in enumerate(lines))


# lib/a defines a name that rules.txt reads. The revision renames it in both files, which moves no value: one place
# without the other reads a name no rule defines. A comment changes as well.
NAMED = {"lib/a": "scale = 3\n", "rules.txt": rules_text(_20="unused = 2 * scale")}
RENAMED = {"lib/a": "width = 3\n",
           "rules.txt": rules_text(_1="filler_1 = 1  # a comment", _10="factor = 2", _20="unused = 2 * width")}
RATE = {"params.csv": PARAMS.replace("rate,0.01", "rate,0.02")}


def test_a_rename_over_two_files_that_moves_no_value_is_not_selected_beside_a_cause_in_one_place(world):
    """The cause is one element. ``ddmin`` over the elements judges it alone, so the groups have nothing to do."""
    build_line(world, NAMED, RENAMED)
    result = run_isolate(world, walked(world, "r1", "r2"), "r2").result
    assert_isolation_folder_valid(world / "isolate")
    assert_brute_force_agrees(world, world / "isolate")
    assert result["elements"] == ["r2:lib/a:1"] + [f"r2:rules.txt:{n}" for n in (1, 2, 3)]
    assert result["selected"] == ["r2:rules.txt:2"] and len(result["levels"]) == 3
    assert result["without_groups"] == [{"elements": ["r2:rules.txt:2"], "reproduces": False}]


def test_a_rename_over_two_files_that_moves_no_value_is_left_out_as_a_group(world, monkeypatch, capsys):
    """The cause is a rate of params.csv and the factor of rules.txt, which no unit of the first three levels holds
    together. No single one of the four elements can be left out, and the two places of the rename can: they form
    a group over both files, and the level over the groups leaves it out."""
    build_line(world, NAMED, {**RENAMED, **RATE})
    folder = walked(world, "r1", "r2")
    monkeypatch.chdir(world)
    assert main(["isolate", str(folder), "--revision", "r2", "--output", str(world / "isolate"), "--repositories",
                 str(world), "--engine", "test_isolate:ElementStub"]) == 0
    out = capsys.readouterr().out
    result = assert_isolation_folder_valid(world / "isolate")
    assert_brute_force_agrees(world, world / "isolate")
    library, rate, factor, use = "r2:lib/a:1", "r2:params.csv:1", "r2:rules.txt:2", "r2:rules.txt:3"
    assert sorted(element for unit in result["levels"][2]["units"] for element in unit) == [library, rate, factor, use]
    assert result["levels"][3:] == [{"units": [[library, use], [rate], [factor]]}, {"units": [[rate], [factor]]}]
    assert result["selected"] == [rate, factor]
    # The cause shares no token: each element is a group of its own, and the set without it is the one of `without`.
    runs = {entry["element"]: entry["run"] for entry in result["without"]}
    assert result["without_groups"] == [{"elements": [element], "reproduces": False, "run": runs[element]}
                                        for element in (rate, factor)]
    assert out.splitlines()[0].startswith("isolate: 2 of 5 elements selected; ")
    assert "level 3: 4 units\nlevel 4: 3 units\nlevel 5: 2 units\n" in out


def test_groups_that_cannot_be_left_out_leave_the_selection_as_it_was(world):
    """lib/a defines a name the factor reads, one group over two files, and the rate is a part of its own. Neither
    group can be left out: the level over the groups keeps both, no level follows, and the selection is that of
    the elements level."""
    build_line(world, {"lib/a": "bonus = 0\n"},
               {"lib/a": "bonus = 1\nmore = 1\n", **RATE,
                "rules.txt": rules_text(_1="filler_1 = 1  # a comment", _10="factor = 1 + more")})
    result = run_isolate(world, walked(world, "r1", "r2"), "r2").result
    assert_isolation_folder_valid(world / "isolate")
    assert_brute_force_agrees(world, world / "isolate")
    library, rate, factor = "r2:lib/a:1", "r2:params.csv:1", "r2:rules.txt:2"
    assert result["selected"] == [library, rate, factor]
    assert sorted(element for unit in result["levels"][2]["units"] for element in unit) == result["selected"]
    assert result["levels"][3:] == [{"units": [[library, factor], [rate]]}]
    assert [entry["elements"] for entry in result["without_groups"]] == [[library, factor], [rate]]
    assert all("run" in entry for entry in result["without_groups"])


def test_the_search_ends_with_the_first_further_level_that_leaves_nothing_out(world):
    """The name lib/a adds and the factor that reads it are one group, the rename another, the rate a third. The
    level over the groups leaves the rename out. The level over the elements that follows, its units in the order
    of their groups, leaves nothing out: the search ends there, although two groups are left, and the selected set
    stands in the order of the manifest, which is not that of the units."""
    build_line(world, {"lib/a": spaced("bonus = 0", "scale = 3"), "rules.txt": rules_text(_20="unused = 2 * scale")},
               {"lib/a": spaced("bonus = 0  # more\nmore = 1", "width = 3"), **RATE,
                "rules.txt": rules_text(_10="factor = 1 + more", _20="unused = 2 * width")})
    result = run_isolate(world, walked(world, "r1", "r2"), "r2").result
    assert_isolation_folder_valid(world / "isolate")
    assert_brute_force_agrees(world, world / "isolate")
    more, name, rate, factor, use = ("r2:lib/a:1", "r2:lib/a:2", "r2:params.csv:1", "r2:rules.txt:1",
                                     "r2:rules.txt:2")
    assert result["levels"][3:] == [{"units": [[more, factor], [name, use], [rate]]},
                                    {"units": [[more], [factor], [rate]]}]
    assert result["selected"] == [more, rate, factor]


def test_the_groups_beside_a_held_kind_are_formed_without_its_elements(world):
    """Both records run on the points of r1, so the walk holds the input data, which r2 changes as well: the element
    of the points stands in no unit and in no group, and the rename is left out as before."""
    build_line(world, NAMED, {**RENAMED, **RATE, "points.csv": POINTS.replace("MP-B,0,2,2", "MP-B,0,2,4")})
    engine = ElementStub()
    assert walk(record(world, "r1", engine, label="N"), held_record(world, "r2", "r1", engine), world / "walk", engine,
                repositories=world).attributed
    result = run_isolate(world, world / "walk", "r2").result
    assert_isolation_folder_valid(world / "isolate")
    assert_brute_force_agrees(world, world / "isolate")
    library, rate, factor, use = "r2:lib/a:1", "r2:params.csv:1", "r2:rules.txt:2", "r2:rules.txt:3"
    assert result["held"][0]["elements"] == ["r2:points.csv:1"]
    assert result["levels"][3:] == [{"units": [[library, use], [rate], [factor]]}, {"units": [[rate], [factor]]}]
    assert result["selected"] == [rate, factor]


# Seven changes. g1 and g2 rename old to new, and g2 reads k as well, which e sets to the value that keeps the
# result; without the rename nothing reads k. a and b rename aa to bb. The factor and the shift are the cause. A
# comment word joins e to a, another one e to the factor.
JOINED = {"lib/a": spaced("aa = 4", "factor = 1", "v = aa", "k = 2", "old = 3"),
          "rules.txt": spaced("offset = u + shift + -3", "shift = 0", "u = old")}
PARTED = {"lib/a": spaced("bb = 4  # wone", "factor = 2  # wtwo", "v = bb", "k = 1  # wone wtwo", "new = 3"),
          "rules.txt": spaced("offset = u + shift + -3", "shift = 5", "u = new * k")}


def test_the_groups_are_formed_again_once_an_element_went_with_a_group(world):
    """The first level over the groups leaves the rename of old out. The value of k is then read nowhere, so the
    level over the elements leaves e out, which joined the rename of aa to the factor. The remaining elements form
    other groups, and a second level over them leaves the rename of aa out."""
    build_line(world, JOINED, PARTED)
    result = run_isolate(world, walked(world, "r1", "r2"), "r2").result
    assert_isolation_folder_valid(world / "isolate")
    assert_brute_force_agrees(world, world / "isolate")
    a, factor, b, e, g1 = (f"r2:lib/a:{n}" for n in (1, 2, 3, 4, 5))
    shift, g2 = "r2:rules.txt:1", "r2:rules.txt:2"
    assert result["elements"] == [a, factor, b, e, g1, shift, g2]
    assert result["levels"][3:] == [
        {"units": [[a, factor, b, e], [g1, g2], [shift]]}, {"units": [[a], [factor], [b], [e], [shift]]},
        {"units": [[a, b], [factor], [shift]]}, {"units": [[factor], [shift]]}]
    assert result["selected"] == [factor, shift]


# --- search folders -------------------------------------------------------------------------

# The target is the count in the projection periods 0 and 1, with a tolerance of 0.01. r1 changes the factor, the
# Netto-Cashflow alone; the revision under test changes the count of MP-B, the rate, which moves the Netto-Cashflow
# alone, and adds an offset to the count that stays within the tolerance.
TARGET = ["--quantity", COUNT, "--periods", "0-1"]
PROFILE = {"per_quantity": {COUNT: {"upper": {"abs_tol": 0.01, "rel_tol": 0}, "lower": {"abs_tol": 0.01, "rel_tol": 0},
                                    "derivation": "A test bound of 0.01 policies."}}}
FACTOR = {"rules.txt": rules_text(_10="factor = 2")}
MIXED = {"points.csv": POINTS.replace("MP-B,0,2,2", "MP-B,0,2,4"),
         "params.csv": PARAMS.replace("rate,0.01", "rate,0.02"),
         "rules.txt": rules_text(_10="factor = 2", _20="offset = 0.005")}
NOTE = {"notes.txt": "A later note.\n"}


def searched(world: Path, older: str, newer: str, *options: str, output: str = "search") -> Path:
    """The records of two folders of the line and the search between them for the target, with the tolerance."""
    import json
    from degelmann.deltarecon.search import search
    engine = ElementStub()
    (world / "tolerance.json").write_text(json.dumps(PROFILE), "utf-8")
    first, second = record(world, older, engine, label="N"), record(world, newer, engine, label="N+1")
    walk_folder = None
    if "walk" in options:
        assert walk(first, second, world / "walk", engine, repositories=world,
                    tolerance=world / "tolerance.json").attributed
        walk_folder = world / "walk"
    done = search(first, second, world / output, engine, repositories=world, tolerance=world / "tolerance.json",
                  quantities=[COUNT], periods="0-1", walk=walk_folder, reuse="reuse" in options,
                  target_only="target_only" in options)
    assert done.searched, done.result["findings"]
    return world / output


@pytest.mark.parametrize("revisions, options, views", [
    ((FACTOR, MIXED, NOTE), (), []),
    ((FACTOR, MIXED), ("target_only",), ["state-02.target"]),
    ((FACTOR, MIXED, NOTE), ("target_only",), []),
    ((FACTOR, MIXED, NOTE), ("walk", "reuse", "target_only"), ["state-02.target"]),
], ids=["full-states", "target-only-to-the-last-state", "target-only-inner-states", "reused-walk-states"])
def test_a_contribution_of_a_search_is_judged_on_the_target_of_the_search(world, revisions, options, views):
    """Of the three elements of r2 one changes the count of the target; the rate moves another quantity, and the
    offset of the count stays within the tolerance: neither is selected."""
    names = build_line(world, *revisions)
    folder = searched(world, "r0", names[-1], *options)
    search_result = stored(folder / "search.result.json")
    assert [entry["revisions"] for entry in search_result["contributions"]] == [["r2"]]
    before = folder_hashes(world)
    done = run_isolate(world, folder, "r2")
    assert {path: digest for path, digest in folder_hashes(world).items() if not path.startswith("isolate/")} == before
    result = assert_isolation_folder_valid(world / "isolate")
    assert result == done.result and "walk" not in result
    assert result["search"] == {"search_id": search_result["search_id"],
                                "result": {"path": "search/search.result.json",
                                           "sha256": sha256_file(folder / "search.result.json")}}
    assert result["isolation_id"] == f"isolate-{search_result['search_id']}-2"
    assert result["target"] == {"quantities": [COUNT], "periods": {"first": 0, "last": 1}}
    assert result["tolerance"] == PROFILE
    assert result["elements"] == ["r2:params.csv:1", "r2:points.csv:1", "r2:rules.txt:1"]
    assert result["selected"] == ["r2:points.csv:1"]
    assert_brute_force_agrees(world, world / "isolate")
    # The evidence of a run: as the search keeps its comparisons, on the target under the switch target_only.
    assert sorted(path.name for path in (world / "isolate").glob("*.target")) == sorted(
        [f"run-{entry['run']:03d}.target" for entry in result["runs"] if "compare" in entry] + views
        if "target_only" in options else [])
    state = next(entry for entry in search_result["states"] if entry["state"] == 2)
    for entry in result["runs"]:
        if "compare" not in entry:
            continue
        compared = stored(world / "isolate" / entry["compare"]["result"]["path"])
        request = stored(world / "isolate" / entry["compare"]["result"]["path"].replace(".result.", ".request."))
        right = request["right"]["response"]["path"]
        if "target_only" not in options:
            assert compared["tolerance"] == PROFILE and right == f"search/{state['response']['path']}"
            assert [q["name"] for q in compared["quantities"]] == [COUNT, CASH]
        else:
            assert [q["name"] for q in compared["quantities"]] == [COUNT]
            assert request["left"]["response"]["path"] == f"run-{entry['run']:03d}.target/response.json"
            assert right == (f"{views[0]}/response.json" if views else f"search/{state['response']['path']}")
            assert ("run_record" in request["right"]) == (not views)
    if "reuse" in options:
        assert state["reused"] and state["response"]["path"].startswith("walk/")


@pytest.mark.parametrize("options", [(), ("target_only",), ("walk", "reuse", "target_only")],
                         ids=["full-states", "target-only", "reused-walk-states"])
def test_a_rename_is_left_out_as_a_group_on_the_target_of_a_search(world, options):
    """The points and an offset of the count are the cause on the target of the search, in two files, and a rename
    over two other places moves no value: the level over the groups leaves it out, judged on the target."""
    build_line(world, NAMED, {"lib/a": "width = 3\n", "points.csv": POINTS.replace("MP-B,0,2,2", "MP-B,0,2,4"),
                              "rules.txt": rules_text(_10="offset = 1", _20="unused = 2 * width")}, NOTE)
    result = run_isolate(world, searched(world, "r1", "r3", *options), "r2").result
    assert_isolation_folder_valid(world / "isolate")
    assert_brute_force_agrees(world, world / "isolate")
    library, points, offset, use = "r2:lib/a:1", "r2:points.csv:1", "r2:rules.txt:1", "r2:rules.txt:2"
    assert result["target"] == {"quantities": [COUNT], "periods": {"first": 0, "last": 1}}
    assert result["levels"][3:] == [{"units": [[library, use], [points], [offset]]}, {"units": [[points], [offset]]}]
    assert result["selected"] == [points, offset]


@pytest.mark.parametrize("version", ["3.0", "3.4", "3.5", "3.6"])
def test_a_search_folder_written_under_an_earlier_version_is_read(world, version):
    build_line(world, FACTOR, MIXED, NOTE)
    with written_under(version):
        folder = searched(world, "r0", "r3", "target_only")
    assert stored(folder / "search.result.json")["contract_version"] == version
    result = run_isolate(world, folder, "r2").result
    assert result["contract_version"] == "3.7" and result["selected"] == ["r2:points.csv:1"]


@pytest.mark.parametrize("sides, version", [(("older",), "3.7"), (("newer",), "3.7"), (("older", "newer"), "3.7"),
                                            (("older", "newer"), "3.6"), (("older", "newer"), "3.0")])
def test_every_reader_takes_a_folder_whose_recorded_run_names_a_manifest_and_enables_nothing(world, monkeypatch, capsys,
                                                                                            sides, version):
    """``request --manifest`` without ``--enable`` writes such a run. ``walk`` and ``search`` copy it without the
    manifest, which no run needs, and so do the commands that read their folders."""
    build_line(world, FACTOR, MIXED, NOTE)
    monkeypatch.chdir(world)

    def command(*arguments) -> None:
        status = main([*map(str, arguments), "--repositories", str(world), "--engine", "test_isolate:ElementStub"])
        assert status == 0, (arguments, *capsys.readouterr())

    records = [world / side / "run-record.json" for side in ("older", "newer")]
    target = ["--quantity", COUNT, "--periods", "0-1"]
    with written_under(version):
        for path, revision, label in zip(records, ("r0", "r3"), ("N", "N+1")):
            folder, named = path.parent, []
            folder.mkdir()
            if folder.name in sides:
                named = ["--manifest", folder / "named.json"]
                command("elements", "--revision", "r1", "--label", label, "--output", named[1])
            command("request", "--revision", revision, "--label", label, "--run-id", folder.name, *named, "--output",
                    folder / "request.json")
            command("run", folder / "request.json")
            assert ("manifest" in stored(folder / "response.json")["changes"]) == bool(named)
        command("walk", *records, "--output", world / "walk")
        command("search", *records, *target, "--output", world / "search")
    command("search", *records, *target, "--walk", world / "walk", "--output", world / "checked")
    for kind in ("walk", "search", "checked"):
        assert stored(world / kind / "older" / "request.json")["contract_version"] == version
        command("isolate", world / kind, "--revision", "r2", "--output", world / f"isolate-{kind}")
    assert sorted(world.rglob("named.json")) == sorted(world / side / "named.json" for side in sides)


@pytest.mark.parametrize("version, path", [("3.0", "basis.txt"), ("3.6", "basis.txt"), ("3.7", "basis.txt"),
                                           ("3.7", "changes.json")])
def test_every_reader_takes_a_folder_without_the_artifact_of_a_release_reference(world, version, path):
    """The release identity of each recorded run names a file ``path`` of its own, which stands beside the request. No
    revision fixes this kind, so the manifest and the result name both files in ``remainder``. No copy holds one: under
    the name ``changes.json`` it holds the manifest of the folder, another file than the one these references name."""
    from degelmann.deltarecon.search import search
    build_line(world, FACTOR, MIXED)
    records, sides = [], []
    with written_under(version):
        for name in ("r0", "r2"):
            content = f"The basis of {name}.\n".encode()
            sides.append([{"kind": "basis", "value": name,
                           "artifact": {"path": path, "sha256": sha256_bytes(content)}}])
            records.append(record(world, name, ElementStub(), further=sides[-1], contract_version=version))
            (records[-1].parent / path).write_bytes(content)
        walk(*records, world / "walk", ElementStub(), repositories=world)
        search(*records, world / "search", ElementStub(), repositories=world)
    search(*records, world / "checked", ElementStub(), repositories=world, walk=world / "walk")
    for kind in ("walk", "search", "checked"):
        assert stored(world / kind / "changes.json")["history"]["remainder"] == [
            {"kind": "basis", "from": sides[0], "to": sides[1]}]
        assert run_isolate(world, world / kind, "r1", f"isolate-{kind}").result["selected"]
        assert_isolation_folder_valid(world / f"isolate-{kind}")
    assert [file for file in sorted(world.rglob("*")) if file.is_file() and file.read_bytes().startswith(b"The basis")
            ] == [folder.parent / path for folder in records]


@pytest.mark.parametrize("kind", ["walk", "search"])
def test_a_folder_need_not_hold_the_manifest_its_state_0_names(world, kind):
    build_line(world, MIXED)
    with state_0_names_a_manifest():
        folder = {"walk": walked, "search": searched}[kind](world, "r0", "r1")
    assert stored(folder / "state-00" / "request.json")["changes"] == NEEDS_NO_MANIFEST
    assert run_isolate(world, folder, "r1").result["step"]["from_state"] == 0
    assert stored(world / "isolate" / kind / "state-00" / "request.json")["changes"] == NEEDS_NO_MANIFEST
    assert not list(world.rglob("named.json"))


@pytest.mark.parametrize("damage", [None, *MANIFEST_DAMAGES])
@pytest.mark.parametrize("kind", ["walk", "search", "checked"])
def test_an_isolation_copies_a_manifest_no_reader_asks_for_where_the_folder_holds_all_of_it(world, kind, damage):
    """Both recorded runs and state 0 enable no change and name a manifest, which stands beside each of them in the
    folder with the files it references. The copy holds them all, and that of a search folder with a copy of such a
    walk folder those of state 0, the only one of the three that the walk result names. When the manifest or a file of
    it is damaged, no part of it is copied."""
    from degelmann.deltarecon.search import search
    build_line(world, MIXED)
    older, newer = (record(world, name, ElementStub(), label=label, changes=NEEDS_NO_AUTHORED_MANIFEST)
                    for name, label in (("r0", "N"), ("r1", "N+1")))
    folder = world / ("search" if kind == "search" else "walk")
    with state_0_names_a_manifest(NEEDS_NO_AUTHORED_MANIFEST):
        {"walk": walk, "search": search}[folder.name](older, newer, folder, ElementStub(), repositories=world)
    for name in ("older", "newer", "state-00"):
        put_authored_manifest(folder / name, damage)
    held = authored_manifests(folder)
    if kind == "checked":
        search(older, newer, world / "checked", ElementStub(), repositories=world, walk=folder)
        folder = world / "checked"
        held = {f"walk/{name}": data for name, data in held.items() if name.startswith("state-00/")}
    assert run_isolate(world, folder, "r1").result["selected"]
    copy = "walk" if kind == "walk" else "search"
    assert authored_manifests(world / "isolate") == ({} if damage else {f"{copy}/{name}": data
                                                                       for name, data in held.items()})


@pytest.mark.parametrize("member, holds", [
    ("remainder", lambda table: table),
    ("replaces", lambda table: {"kind": "basis", "value": "The basis of r0.", "artifact": table}),
], ids=["a-member-remainder", "a-release-reference"])
def test_a_copy_holds_the_file_that_a_change_of_a_type_of_the_engine_s_own_names(world, member, holds):
    """The realisation of such a change is an open object. The member ``remainder`` of this one has not the form of the
    contract, and the other one names a release reference that the change replaces. The older recorded run names the
    manifest and enables no change, and the walk folder holds the manifest with its file."""
    from degelmann.deltarecon.search import search
    build_line(world, MIXED)
    files = {"table.csv": b"A table of the change.\n"}
    manifest = stored(AUTHORED_MANIFEST)
    manifest["changes"] = [{**manifest["changes"][0], "realisation": {
        "type": "own_type", member: holds({"path": "table.csv", "sha256": sha256_bytes(files["table.csv"])})}}]
    assert not schema_errors(manifest, CHANGES_SCHEMA)
    files["named.json"] = document_bytes(manifest)
    named = {"enabled": [], "manifest": {"path": "named.json", "sha256": sha256_bytes(files["named.json"])}}
    records = [record(world, "r0", ElementStub(), changes=named), record(world, "r1", ElementStub())]
    walk(*records, world / "walk", ElementStub(), repositories=world)
    for name, data in files.items():
        (world / "walk" / "older" / name).write_bytes(data)
    search(*records, world / "search", ElementStub(), repositories=world, walk=world / "walk")
    assert run_isolate(world, world / "walk", "r1").result["selected"]
    for copy in ("search", "isolate"):
        older = world / copy / "walk" / "older"
        assert {name: (older / name).read_bytes() for name in files if (older / name).exists()} == files


@pytest.mark.skipif(os.name == "nt", reason="a symbolic link needs a privilege on Windows")
@pytest.mark.parametrize("linked, leads_to", [
    ("state-01/changes.json", "changes.json"), ("state-00/changes.json", "changes.json"),
    ("older/results.csv", "state-00/results.csv"), ("state-01/response.json", "store/response.json"),
    ("state-02", "store/state-02")])
def test_every_reader_takes_a_walk_folder_in_which_a_link_stands_for_a_file(world, linked, leads_to):
    """A tool that removes duplicates leaves a link to an equal file, one that moves files into a store a link to a file
    or a folder there. State 0 names the manifest as well, although it enables no change. Every copy holds each file, no
    link, where the references of its documents lead."""
    from degelmann.deltarecon.search import search
    build_line(world, FACTOR, MIXED)
    records = [record(world, name, ElementStub()) for name in ("r0", "r2")]
    named = walk(*records, world / "first", ElementStub(), repositories=world).result["manifest"]
    folder = world / "walk"
    with state_0_names_a_manifest({"enabled": [], "manifest": named}):
        walk(*records, folder, ElementStub(), repositories=world)
    shutil.copyfile(folder / "changes.json", folder / "state-00" / "changes.json")
    link, target = folder / linked, folder / leads_to
    if target.exists():
        assert link.read_bytes() == target.read_bytes()
        link.unlink()
    else:
        target.parent.mkdir()
        link.rename(target)
    link.symlink_to(os.path.relpath(target, link.parent))

    both = {"reuse": True, "target_only": True, "quantities": [COUNT, CASH], "periods": "0-1"}
    for name, options in (("checked", {}), ("reused", {"reuse": True}), ("both", both)):
        assert search(*records, world / name, ElementStub(), repositories=world, walk=folder, **options).searched
        assert_references_resolve(world / name)
    for name in ("walk", "checked", "reused", "both"):
        assert run_isolate(world, world / name, "r2", f"isolate-{name}").result["selected"]
        assert_isolation_folder_valid(world / f"isolate-{name}")
    assert {path.parent.name: sha256_file(path) for path in (world / "both").glob("*.target/changes.json")} == {
        f"state-0{k}.target": named["sha256"] for k in range(3)}
    assert [path for path in world.rglob("*") if path.is_symlink()] == [link]


@pytest.mark.skipif(os.name == "nt", reason="a symbolic link needs a privilege on Windows")
@pytest.mark.parametrize("kind, command", [("walk", "search"), ("walk", "isolate"), ("search", "isolate")])
def test_a_folder_with_a_link_that_leads_out_of_it_is_refused(world, kind, command):
    """The link leads to an equal file beside the folder."""
    from degelmann.deltarecon.search import search
    build_line(world, FACTOR, MIXED)
    folder = {"walk": walked, "search": searched}[kind](world, "r0", "r2")
    manifest = folder / "state-01" / "changes.json"
    manifest.rename(world / "changes.json")
    manifest.symlink_to("../../changes.json")
    assert sha256_file(manifest) == sha256_file(folder / "changes.json")
    with pytest.raises(Rejection) as caught:
        if command == "isolate":
            run_isolate(world, folder, "r2", "refused")
        else:
            search(*(world / f"run-{name}" / "run-record.json" for name in ("r0", "r2")), world / "refused",
                   ElementStub(), repositories=world, walk=folder)
    assert (caught.value.code, caught.value.message) == (
        f"{kind}_mismatch", f"The file state-01/request.json references a file outside the {kind} folder.")
    assert not (world / "refused").exists()


@pytest.mark.skipif(os.name == "nt", reason="a symbolic link needs a privilege on Windows")
def test_a_path_that_leaves_a_walk_folder_and_comes_back_through_a_link_is_refused(world):
    """A comparison is read for its references alone, without a check of its schema, so its path may hold ``..``. Under
    this path a copy of the walk folder would put the file beside the output folder."""
    from degelmann.deltarecon.search import search
    build_line(world, FACTOR, MIXED)
    folder = walked(world, "r0", "r2", "there/walk")
    (world / "back").symlink_to("there/walk")
    for name in ("step-01.compare.result.json", "walk.result.json", "walk.run-record.json"):  # the later ones name it
        document = stored(folder / name)
        for reference in references(document):
            if name == "step-01.compare.result.json":
                reference["path"] = f"../../back/{reference['path']}"
            reference["sha256"] = sha256_file(folder / reference["path"])
        (folder / name).write_bytes(document_bytes(document))
    with pytest.raises(Rejection) as caught:
        search(*(world / f"run-{name}" / "run-record.json" for name in ("r0", "r2")), world / "output" / "search",
               ElementStub(), repositories=world, walk=folder)
    assert (caught.value.code, caught.value.message) == (
        "walk_mismatch", "The file step-01.compare.result.json references a file outside the walk folder.")
    assert not (world / "output").exists()


@pytest.mark.parametrize("kind", ["walk", "search"])
@pytest.mark.parametrize("damage", ["missing", "another-hash"])
def test_a_folder_holds_the_manifest_of_a_state_that_enables_a_change(world, kind, damage):
    build_line(world, FACTOR, MIXED)
    folder = {"walk": walked, "search": searched}[kind](world, "r0", "r2")
    state = folder / "state-02"
    if damage == "missing":
        (state / "changes.json").unlink()
        message = f"State 2 of the {kind} ran on another manifest than the one derived again."
    else:  # the request names another hash, and the run record of the state the new hash of the request
        request, run_record = stored(state / "request.json"), stored(state / "run-record.json")
        request["changes"]["manifest"]["sha256"] = "0" * 64
        (state / "request.json").write_bytes(document_bytes(request))
        for entry in run_record["inputs"]:
            entry["artifact"]["sha256"] = sha256_file(state / entry["artifact"]["path"])
        (state / "run-record.json").write_bytes(document_bytes(run_record))
        message = "The file state-02/changes.json, which state-02/request.json references, is missing or has another hash."
    with pytest.raises(Rejection) as caught:
        run_isolate(world, folder, "r2")
    assert (caught.value.code, caught.value.message) == (f"{kind}_mismatch", message)
    assert not (world / "isolate").exists()


def test_a_contribution_from_a_later_state_of_a_search_that_holds_the_input_data(world):
    """Both records run on the points of r0, so the search holds the input data. r1 raises the offset of the count
    and is a contribution of its own. It also adds a period to MP-B: r1's points must differ from r0's, so that a
    hold the release dropped would show in it, and the period lies outside the target periods, so that the search
    does not change. r2 changes the factor, the offset again, and the points, which are held. The subset runs of r2
    run on the state after r1 with the points of the older record, not with those of r1."""
    import json
    from degelmann.deltarecon.search import search
    build_line(world, {"rules.txt": rules_text(_20="offset = 1"),
                       "points.csv": POINTS.replace("MP-B,0,2,2", "MP-B,0,3,2")},
               {"rules.txt": rules_text(_10="factor = 2", _20="offset = 2"),
                "points.csv": POINTS.replace("MP-B,0,2,2", "MP-B,0,3,4")})
    (world / "tolerance.json").write_text(json.dumps(PROFILE), "utf-8")
    engine = ElementStub()
    older = record(world, "r0", engine, label="N")
    done = search(older, held_record(world, "r2", "r0", engine), world / "search", engine, repositories=world,
                  tolerance=world / "tolerance.json", quantities=[COUNT], periods="0-1")
    assert done.searched and done.result["held"][0]["kind"] == "input_data"
    assert [(entry["from_state"], entry["revisions"]) for entry in done.result["contributions"]] == [
        (0, ["r1"]), (1, ["r2"])]
    result = run_isolate(world, world / "search", "r2").result
    assert_isolation_folder_valid(world / "isolate")
    assert result["held"] == [{"kind": "input_data", "classes": ["data"], "elements": ["r2:points.csv:1"]}]
    assert result["elements"] == ["r2:rules.txt:1", "r2:rules.txt:2", "r2:points.csv:1"]
    assert result["selected"] == ["r2:rules.txt:2"] and result["runs"]
    release = ElementStub().state_release(stored(older)["releases"][0], "r1", frozenset({"input_data"}), world)
    points_of = {name: next(r for r in StubEngine.references(world / name, name) if r["kind"] == "input_data")
                 for name in ("r0", "r1")}
    assert points_of["r0"] != points_of["r1"]
    assert [r for r in release["references"] if r["kind"] == "input_data"] == [points_of["r0"]]
    for entry in result["runs"]:
        request = stored(world / "isolate" / Path(entry["response"]["path"]).parent / "request.json")
        assert request["release"] == release and "hold" not in request["changes"]
        assert "r2:points.csv:1" not in entry["elements"]
    assert_brute_force_agrees(world, world / "isolate")


def test_the_record_of_an_isolation_of_a_search_names_the_copied_search_result(world):
    build_line(world, FACTOR, MIXED, NOTE)
    folder = searched(world, "r0", "r3", "target_only")
    run_isolate(world, folder, "r2")
    record_document = stored(world / "isolate" / "isolate.run-record.json")
    assert [entry["role"] for entry in record_document["inputs"]] == ["search_result"]
    assert record_document["inputs"][0]["artifact"]["path"] == "search/search.result.json"
    # Every request and run record of the search is copied, so the environment rule can be checked again.
    for state in stored(folder / "search.result.json")["states"]:
        state_folder = Path(state["response"]["path"]).parent
        for name in ("request.json", "run-record.json"):
            assert (world / "isolate" / "search" / state_folder / name).read_bytes() == (
                folder / state_folder / name).read_bytes()


class Drifting(ElementStub):
    """The element stub whose state of r2 holds one count more: a record of it is not reproduced."""

    def open(self, stage, release, enabled, manifest_dir, repositories, hold=frozenset()):
        context = super().open(stage, release, enabled, manifest_dir, repositories, hold)

        @contextmanager
        def drifted():
            with context as session:
                if session.folder.joinpath("params.csv").read_text("utf-8") != PARAMS:
                    session.offset += 1
                yield session
        return drifted()


INTERVAL_HINT = "A search names no contribution for a revision inside an interval whose ends agree on its target"


@pytest.mark.parametrize("case, code", [
    ("tampered-export", "search_mismatch"), ("other-engine", "search_mismatch"),
    ("no-record", "search_mismatch"), ("stopped", "revision_not_carried"), ("carried", "several_revisions"),
    ("inside-an-agreeing-interval", "revision_not_carried"), ("no-revision", "revision_not_carried"),
])
def test_a_search_folder_that_does_not_fit_is_refused_and_nothing_is_written(world, monkeypatch, capsys, case, code):
    """A search that stopped names no contribution; r1 changes the factor alone, so the interval of states 0 and 1
    agrees on the target count and no contribution carries r1: the message says why. A name that is no revision of
    the manifest gets no such hint."""
    import json
    from degelmann.deltarecon.search import search
    revision = {"inside-an-agreeing-interval": "r1", "no-revision": "r9"}.get(case, "r2")
    newest = "r3" if case in ("inside-an-agreeing-interval", "no-revision") else "r2"
    if case == "carried":  # the state of r1 does not run, so the contribution carries r1 and r2
        build_line(world, {"rules.txt": rules_text(_10="factor = nowhere")}, MIXED)
    else:
        build_line(world, FACTOR, MIXED, NOTE)
    (world / "tolerance.json").write_text(json.dumps(PROFILE), "utf-8")
    engine = ElementVersioned() if case == "other-engine" else ElementStub()
    older = record(world, "r0", engine, label="N")
    newer = record(world, newest, Drifting() if case == "stopped" else engine, label="N+1")
    done = search(older, newer, world / "search", engine, repositories=world, tolerance=world / "tolerance.json",
                  quantities=[COUNT], periods="0-1")
    assert done.searched == (case != "stopped")
    if case == "carried":
        assert [entry["revisions"] for entry in done.result["contributions"]] == [["r1", "r2"]]
    if case == "inside-an-agreeing-interval":  # r1 lies in an interval whose ends agree on the target
        assert any("r1" in interval["revisions"] and not interval["differs"] for interval in done.result["intervals"])
        assert [entry["revisions"] for entry in done.result["contributions"]] == [["r2"]]
    if case == "tampered-export":
        path = world / "search" / "state-02" / "results.csv"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n", 1))
    elif case == "no-record":
        (world / "search" / "search.run-record.json").unlink()
    before = folder_hashes(world)
    monkeypatch.chdir(world)
    assert main(["isolate", str(world / "search"), "--revision", revision, "--output", str(world / "isolate"),
                 "--repositories", str(world), "--engine", "test_isolate:ElementStub"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("isolate: rejected\n") and f"diagnostic: {code}: " in out
    assert (INTERVAL_HINT in out) == (case in ("stopped", "inside-an-agreeing-interval"))
    assert ("names no revision of the manifest" in out) == (case == "no-revision")
    # A search names its contributions.
    fragment = {"carried": "The contribution from state 0 to state 2 carries 2 revisions",
                "no-revision": "'r9' names no revision of the manifest of the folder, so no contribution carries it"}
    assert fragment.get(case, "") in out
    assert folder_hashes(world) == before and not (world / "isolate").exists()


RESULT_EDITS = ("other-revision", "broken-chain", "duplicated-state", "end-of-a-failed-state", "other-tolerance",
                "other-held-kinds", "other-run-id", "reused-state-outside-walk")
# The rule that refuses each edit, by a fragment of its message.
REFUSED_BY = {"another-target": "names another target than the search runs it on",
              "no-target": "names another target than the search runs it on",
              # One rule checks the revision, the run id, and the folder of a state: three edits break it.
              "other-revision": "State 1 of the search does not name revision 1 of the manifest, its run id, and its "
                                "folder",
              "broken-chain": "does not lead from a state that succeeded to a later one",
              "duplicated-state": "each at most once and in order",
              "end-of-a-failed-state": "The ends of the search do not agree with the outcomes",
              "other-tolerance": "The search has another tolerance profile",
              "other-held-kinds": "The search holds other kinds",
              "other-run-id": "State 1 of the search does not name revision 1 of the manifest, its run id, and its "
                              "folder",
              "other-switches": "names other switches than its result",
              "newer-release-first": "holds other release identities than the two records",
              "reused-state-outside-walk": "State 1 of the search does not name revision 1 of the manifest, its run "
                                           "id, and its folder"}


@pytest.mark.parametrize("edit", ["another-target", "no-target", *RESULT_EDITS, "other-switches", "newer-release-first"])
def test_a_search_folder_that_breaks_a_reader_rule_is_refused_with_search_mismatch(world, edit):
    """The rules of a search folder: an inner state the search ran under the switch target_only names the target
    of the search, and no other state names one; a state stands once and names its revision, its run id, and its
    folder; an end that ran belongs to a state that succeeded; a contribution leads from a state that succeeded to
    a later one and carries the revisions between them; the search has the tolerance profile of the folder and
    holds the kinds of its two records; its run record names the switches of its result, and the older release before
    the newer one."""
    build_line(world, FACTOR, MIXED, NOTE)
    folder = searched(world, "r0", "r3", "target_only", *(("walk",) if edit == "reused-state-outside-walk" else ()))
    result = stored(folder / "search.result.json")
    record_document = stored(folder / "search.run-record.json")
    if edit in ("another-target", "no-target"):
        path = folder / "state-02" / "request.json"
        request = stored(path)
        if edit == "no-target":
            del request["target"]
        else:
            request["target"] = {"quantities": [COUNT]}
        path.write_bytes(document_bytes(request))
    elif edit == "other-revision":
        result["states"][1]["revision"] = "r3"
    elif edit == "broken-chain":
        result["contributions"][0]["from_state"] = 0
    elif edit == "duplicated-state":
        result["states"].insert(1, result["states"][1])
    elif edit == "end-of-a-failed-state":  # state 3 reproduces the newer record, but is said to have failed
        result["states"][-1]["outcome"] = "error"
        del result["states"][-1]["export"]
    elif edit == "other-tolerance":
        result["tolerance"] = {"per_quantity": {}}
    elif edit == "other-held-kinds":  # the two records name their own input data, so the search holds nothing
        assert result["held"] == []
        result["held"] = [{"kind": "input_data", "classes": ["data"], "not_shown": ["r3"]}]
    elif edit == "other-run-id":
        result["states"][1]["run_id"] = "another-run"
    elif edit == "reused-state-outside-walk":  # reused, with the walk's run id, but in a state folder of the search
        result["switches"] = record_document["switches"] = ["reuse_walk", "target_only"]
        result["runs"]["reused"] = 1
        result["states"][1].update(run_id=f"{result['walk']['walk_id']}-state-1", reused=True)
        result["states"][1] = {member: result["states"][1][member] for member in
                               ("state", "revision", "run_id", "outcome", "reused", "response", "export")}
    elif edit == "newer-release-first":
        record_document["releases"].reverse()
    else:
        del record_document["switches"]
    if edit in RESULT_EDITS:
        (folder / "search.result.json").write_bytes(document_bytes(result))
        for entry in record_document["outputs"]:
            if entry["role"] == "result":
                entry["artifact"]["sha256"] = sha256_file(folder / "search.result.json")
    (folder / "search.run-record.json").write_bytes(document_bytes(record_document))
    assert not schema_errors(record_document, RECORD_SCHEMA) and not schema_errors(result, "localise.schema.json")
    with pytest.raises(Rejection) as caught:
        run_isolate(world, folder, "r2")
    assert caught.value.code == "search_mismatch" and REFUSED_BY[edit] in caught.value.message, caught.value.message
    assert not (world / "isolate").exists()


# --- the order file -------------------------------------------------------------------------


def order_file(world: Path, groups, name: str = "order.json", **members) -> Path:
    document = {"document": "element_order", "contract_version": "3.7", "groups": groups, **members}
    path = world / name
    path.write_bytes(document_bytes(document))
    return path


def test_an_order_file_gives_the_groups_and_their_order(world, monkeypatch, capsys):
    """The groups of the file in its order, the element it does not name after them, then the elements."""
    build_line(world, LIBRARY, LEVELS)
    folder = walked(world, "r1", "r2")
    library, (one, two, three, four) = "r2:lib/a:1", [f"r2:rules.txt:{n}" for n in (1, 2, 3, 4)]
    order = order_file(world, [[four, three], [two], [library]])
    before = folder_hashes(world)
    monkeypatch.chdir(world)
    assert main(["isolate", str(folder), "--revision", "r2", "--order", str(order), "--output",
                 str(world / "isolate"), "--repositories", str(world), "--engine", "test_isolate:ElementStub"]) == 0
    capsys.readouterr()
    assert {path: digest for path, digest in folder_hashes(world).items() if not path.startswith("isolate/")} == before
    result = assert_isolation_folder_valid(world / "isolate")
    assert (world / "isolate" / "order.json").read_bytes() == order.read_bytes()
    assert result["order"] == {"path": "order.json", "sha256": sha256_file(order)}
    assert result["elements"] == [four, three, two, library, one]
    assert result["levels"][0] == {"units": [[four, three], [two], [library], [one]]} and len(result["levels"]) == 2
    # The groups kept, each element a unit of its own in the order of its group.
    assert result["levels"][1] == {"units": [[four], [three], [two], [library]]}
    assert result["selected"] == [library, two, three]
    record_document = stored(world / "isolate" / "isolate.run-record.json")
    assert [entry["role"] for entry in record_document["inputs"]] == ["walk_result", "element_order"]
    assert record_document["inputs"][1]["artifact"] == result["order"]
    assert_brute_force_agrees(world, world / "isolate")


def test_a_group_of_the_cause_and_a_comment_selects_the_cause_alone(world):
    build_line(world, CAUSE)
    folder = walked(world, "r0", "r1")
    comment, cause, unused = (f"r1:rules.txt:{n}" for n in (1, 2, 3))
    result = run_isolate(world, folder, "r1", order=order_file(world, [[comment, cause], [unused]])).result
    assert result["levels"] == [{"units": [[comment, cause], [unused]]}, {"units": [[comment], [cause]]}]
    assert result["selected"] == [cause]
    assert_brute_force_agrees(world, world / "isolate")


@pytest.mark.parametrize("version", ["3.5", "3.6", "3.7"])
def test_the_groups_over_all_files_follow_the_levels_of_an_order_file(world, version):
    """An order file that names every element alone, also one of 3.5: the elements level keeps the four elements of
    which none can be left out alone, and the level over the groups leaves the rename out, as without a file."""
    build_line(world, NAMED, {**RENAMED, **RATE})
    folder = walked(world, "r1", "r2")
    library, rate, comment, factor, use = "r2:lib/a:1", "r2:params.csv:1", *(f"r2:rules.txt:{n}" for n in (1, 2, 3))
    order = order_file(world, [[use], [rate], [library], [factor]], contract_version=version)
    result = run_isolate(world, folder, "r2", order=order).result
    assert_isolation_folder_valid(world / "isolate")
    assert_brute_force_agrees(world, world / "isolate")
    assert result["levels"][0] == {"units": [[use], [rate], [library], [factor], [comment]]}
    # The groups stand in the order of the manifest, whatever the order of the file.
    assert result["levels"][2:] == [{"units": [[library, use], [rate], [factor]]}, {"units": [[rate], [factor]]}]
    assert result["selected"] == [rate, factor]


def test_an_order_file_that_names_the_groups_needs_no_further_level(world):
    build_line(world, NAMED, {**RENAMED, **RATE})
    folder = walked(world, "r1", "r2")
    library, rate, comment, factor, use = "r2:lib/a:1", "r2:params.csv:1", *(f"r2:rules.txt:{n}" for n in (1, 2, 3))
    order = order_file(world, [[rate, factor], [library, use], [comment]])
    result = run_isolate(world, folder, "r2", order=order).result
    assert_brute_force_agrees(world, world / "isolate")
    assert result["selected"] == [rate, factor]
    assert result["levels"] == [{"units": [[rate, factor], [library, use], [comment]]}, {"units": [[rate], [factor]]}]
    assert [entry["elements"] for entry in result["runs"]] == [[rate, factor], [rate], [factor]]


@pytest.mark.parametrize("named", ["alone", "in-a-group"])
def test_an_element_left_out_for_a_held_kind_is_dropped_from_its_group(world, named):
    """The held points are named alone, so their group is left empty and dropped, or with another element."""
    build_line(world, {**CAUSE, "points.csv": POINTS.replace("MP-B,0,2,2", "MP-B,0,2,4")})
    engine = ElementStub()
    assert walk(record(world, "r0", engine, label="N"), held_record(world, "r1", "r0", engine), world / "walk",
                engine, repositories=world).attributed
    points, (comment, cause, unused) = "r1:points.csv:1", (f"r1:rules.txt:{n}" for n in (1, 2, 3))
    groups = [[points], [unused], [cause]] if named == "alone" else [[points, unused], [cause]]
    result = run_isolate(world, world / "walk", "r1", order=order_file(world, groups)).result
    assert result["levels"][0] == {"units": [[unused], [cause], [comment]]}
    assert result["elements"] == [unused, cause, comment, points] and result["selected"] == [cause]
    assert result["held"][0]["elements"] == [points]


@pytest.mark.parametrize("groups, members, code", [
    ([["r1:rules.txt:9"]], {}, "invalid_order"),
    ([["r1:rules.txt:1"], ["r1:rules.txt:2", "r1:rules.txt:1"]], {}, "invalid_order"),
    ([["r1:rules.txt:2", "r1:rules.txt:2"]], {}, "invalid_order"),
    ([["r1:rules.txt:1"], []], {}, "schema_violation"),
    ([], {}, "schema_violation"),
    ([["r1:rules.txt:1"]], {"contract_version": "3.4"}, "schema_violation"),
    ([["r1:rules.txt:1"]], {"weights": [1]}, "schema_violation"),
    ([["r1:rules.txt:1"]], {"contract_version": "4.0"}, "unsupported_version"),
], ids=["unknown-id", "id-twice", "id-twice-in-a-group", "empty-group", "no-group", "version-3.4", "further-member",
        "version-4.0"])
def test_a_faulty_order_file_is_refused_before_any_run(world, monkeypatch, capsys, groups, members, code):
    build_line(world, CAUSE)
    folder = walked(world, "r0", "r1")
    order = order_file(world, groups, **members)
    before = folder_hashes(world)
    monkeypatch.chdir(world)
    assert main(["isolate", str(folder), "--revision", "r1", "--order", str(order), "--output",
                 str(world / "isolate"), "--repositories", str(world), "--engine", "test_isolate:ElementStub"]) == 1
    out = capsys.readouterr().out
    assert out.startswith("isolate: rejected\n") and f"diagnostic: {code}: " in out
    assert folder_hashes(world) == before and not (world / "isolate").exists()


@pytest.mark.parametrize("kind", ["walk", "search"])
def test_isolate_names_each_file_it_cannot_read_and_writes_nothing(world, monkeypatch, capsys, kind):
    """The order file and every file the isolation copies from the folder. The contract names the answer for one of
    them: a folder whose run record cannot be read is refused with its mismatch."""
    build_line(world, MIXED)
    folder = {"walk": walked, "search": searched}[kind](world, "r0", "r1")
    order = order_file(world, [["r1:rules.txt:1"]])
    copied = run_isolate(world, folder, "r1", "done", order=order).result_path.parent / kind
    files = [folder / path.relative_to(copied) for path in sorted(copied.rglob("*")) if path.is_file()]
    record_path = folder / f"{kind}.run-record.json"
    files.remove(record_path)
    assert {path.name for path in files} >= {f"{kind}.result.json", "changes.json", "request.json", "response.json",
                                             "run-record.json", "results.csv"}
    monkeypatch.setattr("degelmann.deltarecon.__main__.engine", lambda *workers: ElementStub())
    arguments = ["isolate", folder, "--revision", "r1", "--order", order, "--output", world / "isolate",
                 "--repositories", world]
    assert_each_unreadable_file_is_named(world, capsys, [order, *files], *arguments)
    refusal = (f"isolate: rejected\ndiagnostic: {kind}_mismatch: The run record {record_path.name} of the folder is "
               f"not readable: the file {record_path} cannot be read: ")
    with unreadable(record_path):
        assert main([str(argument) for argument in arguments]) == 1
    assert capsys.readouterr().out == refusal + "Permission denied\n"
    record_path.unlink()
    assert main([str(argument) for argument in arguments]) == 1
    assert capsys.readouterr().out == refusal + "No such file or directory\n"
    assert not (world / "isolate").exists()


@pytest.mark.parametrize("kind", ["walk", "search"])
def test_isolate_counts_a_path_with_a_drive_in_the_folder_as_missing(world, monkeypatch, capsys, kind):
    build_line(world, MIXED)
    folder = {"walk": walked, "search": searched}[kind](world, "r0", "r1")
    monkeypatch.setattr("degelmann.deltarecon.__main__.engine", lambda *workers: ElementStub())
    documents = [folder / name for name in (f"{kind}.run-record.json", f"{kind}.result.json", "state-01/request.json",
                                            "state-01/response.json", "state-01/run-record.json")]
    assert_a_path_with_a_drive_counts_as_missing(world, capsys, f"{kind}_mismatch", documents, "isolate", folder,
                                                 "--revision", "r1", "--output", world / "isolate",
                                                 "--repositories", world)


@pytest.mark.parametrize("kind", ["walk", "search"])
def test_a_folder_that_lacks_a_file_of_a_state_is_refused_and_the_file_is_named(world, monkeypatch, capsys, kind):
    build_line(world, MIXED)
    folder = {"walk": walked, "search": searched}[kind](world, "r0", "r1")
    monkeypatch.setattr("degelmann.deltarecon.__main__.engine", lambda *workers: ElementStub())
    for name in ("request.json", "run-record.json", "response.json"):
        (folder / "state-01" / name).rename(world / "aside")
        assert main(["isolate", str(folder), "--revision", "r1", "--output", str(world / "isolate"),
                     "--repositories", str(world)]) == 1
        assert capsys.readouterr().out == (f"isolate: rejected\ndiagnostic: {kind}_mismatch: The {kind} folder holds "
                                           f"no file state-01/{name}.\n")
        (world / "aside").rename(folder / "state-01" / name)
    assert not (world / "isolate").exists()


def test_an_order_file_that_is_no_json_or_missing_writes_nothing(world, monkeypatch, capsys):
    build_line(world, CAUSE)
    folder = walked(world, "r0", "r1")
    (world / "order.json").write_text('{"document": "element_order", "groups": [}', "utf-8")
    monkeypatch.chdir(world)
    arguments = ["isolate", str(folder), "--revision", "r1", "--output", str(world / "isolate"), "--repositories",
                 str(world), "--engine", "test_isolate:ElementStub", "--order"]
    assert main(arguments + [str(world / "order.json")]) == 1
    assert "diagnostic: invalid_json: " in capsys.readouterr().out
    for missing in (str(world / "absent.json"), ""):  # an empty name names no file either
        assert main(arguments + [missing]) == 2
        assert "no order file at" in capsys.readouterr().err
    assert not (world / "isolate").exists()
