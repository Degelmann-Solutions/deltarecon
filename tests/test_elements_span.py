"""A selection of the elements of several revisions: the rule of ``contracts/v3/changes.md``, "Elements of several
revisions", as ``degelmann/deltarecon/elements.py`` applies it, and the manifest over several revisions that
``derive.py`` builds and the command ``elements`` writes.

The histories stand in the test and need no engine that restores a state. What a selection gives is worked out by hand,
in the table ``SELECTIONS`` of ``conftest.py`` and for every selection of one history here. For random histories it is
worked out twice, without code of the package: from the terms of the contract, with every shortest comparison of two
files enumerated, and from an author who knows each line of the file. Where a selection leads to the file before a
revision, the rule for a manifest of that revision alone gives the result as well. The reference model and the stub
engine of the isolation apply the same table in ``test_elements.py`` and ``test_isolate.py``.
"""
from __future__ import annotations

import json
import random
import tracemalloc
from collections import Counter
from dataclasses import replace
from functools import lru_cache
from itertools import combinations, compress, count, pairwise, product

import pytest

from degelmann.deltarecon import elements as elements_module
from degelmann.deltarecon.__main__ import main
from degelmann.deltarecon.derive import build_span_manifest
from degelmann.deltarecon.documents import CHANGES_SCHEMA, Rejection, read_document
from degelmann.deltarecon.elements import REVISION_ELEMENT, split, subset_contents
from degelmann.deltarecon.protocol import ChangedFile, RevisionFiles, UsageError

from conftest import NO_FILE, ROOT, SELECTIONS, StubEngine, file_of_words, selected, selection_history

STAGE = "liability_cashflow"
CLASSES = {"points.csv": "data", "riders.csv": "data", "table.csv": "parameter"}  # every other path holds code


def revisions_of(*states: dict[str, bytes | None], left_out: dict[str, tuple[str, ...]] | None = None
                 ) -> list[RevisionFiles]:
    """What each revision of a history changes. ``states`` are its files after the revisions r0, r1, and so on;
    ``left_out`` names by revision the paths whose changes the engine leaves out."""
    revisions = []
    for number, (before, after) in enumerate(pairwise(states), start=1):
        hidden = (left_out or {}).get(f"r{number}", ())
        paths = sorted(path for path in {*before, *after} if before.get(path) != after.get(path))
        revisions.append(RevisionFiles("git", f"r{number - 1}", f"r{number}", tuple(
            ChangedFile(path, CLASSES.get(path, "code"), before.get(path), after.get(path)) for path in paths
            if path not in hidden), tuple(path for path in paths if path in hidden)))
    return revisions


def manifest_of(revisions: list[RevisionFiles]) -> dict:
    span = {"source": "git", "from": revisions[0].before, "to": revisions[-1].revision}
    return build_span_manifest(span, revisions, STAGE, "N")


def reader_of(revisions: list[RevisionFiles]):
    """The files of a revision by its name, as an engine gives them; it refuses a name that its history does not hold
    or that has no state before it."""
    by_name = {files.revision: files for files in revisions}

    def files_of(name: str) -> RevisionFiles:
        if name not in by_name:
            raise Rejection("unknown_reference", f"The history holds no revision {name} with a state before it.")
        return by_name[name]
    return files_of


def state_of(revisions: list[RevisionFiles], enabled: list[dict], release: dict[str, bytes | None]) -> dict[str, bytes]:
    """The files of ``release`` with the elements ``enabled``. Only a file that the release holds is one to delete: an
    engine may do so without looking."""
    contents = subset_contents(enabled, "git", reader_of(revisions), release.get)
    assert all(content is not None or release.get(path) is not None for path, content in contents.items())
    return {path: content for path, content in {**release, **contents}.items() if content is not None}


def refusal_of(revisions: list[RevisionFiles], enabled: list[dict], release: dict[str, bytes | None]):
    """The code and the change ids of the refusal of a selection, whose message quotes no line of a file."""
    with pytest.raises(Rejection) as caught:
        state_of(revisions, enabled, release)
    assert "marked" not in caught.value.message
    return caught.value.code, caught.value.change_ids


def files(**words: str) -> dict[str, bytes | None]:
    """Files of words; ``__`` in a name stands for ``/`` and ``_`` for a dot."""
    return {name.replace("__", "/").replace("_", "."): file_of_words(text) for name, text in words.items()}


# --- selections worked out by hand ------------------------------------------------------


@pytest.mark.parametrize("name", SELECTIONS)
def test_a_selection_gives_the_file_worked_out_by_hand_or_names_the_element_that_does_not_fit(name):
    _, words, expected = SELECTIONS[name]
    texts = selection_history(name)
    revisions, names = revisions_of(*({"x": text} for text in texts)), [f"r{number}" for number in range(len(texts))]
    entries, older = manifest_of(revisions)["changes"], {"x": texts[0]}
    enabled = selected(entries, names, "x", words)
    if expected.startswith("refused "):
        [misfit] = selected(entries, names, "x", expected.removeprefix("refused "))
        assert refusal_of(revisions, enabled, older) == ("elements_not_applicable", [misfit["id"]])
    else:
        assert state_of(revisions, enabled, older).get("x") == file_of_words(expected)
    # Without an element the state is the older one, with every element the newer one.
    assert state_of(revisions, [], older).get("x") == texts[0]
    assert state_of(revisions, entries, older).get("x") == texts[-1]


# The examples of ``contracts/v3/changes.md``: the file after each revision, the revisions whose elements are enabled,
# the file of the state, and the condition that decides.
WORKED_EXAMPLES = [
    ("`a b c`, `a B c`, `a B x c`", "2", "does not fit",
     "The compared lines of revision 2 are `B` and `c`. Revision 1 wrote `B` and is left out, so the state does not hold "
     "it."),
    ("the same", "1, 2", "`a B x c`", "Revision 1 is enabled, so the state holds `B` and `c` side by side."),
    ("none, `a b`, `a B`", "2", "does not fit",
     "Revision 1 adds the file and is left out, so the state has no file."),
    ("`p q`, `p q p q`, `P q p q`", "2", "does not fit",
     "Revision 1 is left out. It is open which `p q` it added, so each of the four lines counts as changed, and the state "
     "holds none of them."),
    ("`a b c`, `a B c`, `a b c`, `a X c`", "3", "`a X c`",
     "Revision 2 takes back revision 1. Both are left out, and the two files are the same again, so the state holds every "
     "line."),
    ("`a b c d`, `A b c d`, `A b c D`", "2", "`a b c D`",
     "The compared lines of revision 2 are `c`, `d`, and the end of the file. The state holds them; `A` is a line of "
     "context and is not compared."),
]


def test_the_tool_gives_the_result_of_each_example_of_the_pack():
    """The rows are read from the text and computed as they stand there."""
    section = (ROOT / "contracts" / "v3" / "changes.md").read_text("utf-8").split(
        "\n### Elements of several revisions\n")[1].split("\n## ")[0]
    lead, table = section.split("| File after each revision | Enabled | Result | Why |\n|---|---|---|---|\n")
    assert " ".join(lead.split()).endswith(
        "In the examples below a letter is a line. The first file is that of the older state, each further one is the file "
        "after the next revision, and each revision is one element. \"Enabled\" names the enabled elements by the numbers "
        "of their revisions, and \"does not fit\" stands for a run that is refused with `elements_not_applicable`.")
    rows = [tuple(line.removeprefix("| ").removesuffix(" |").split(" | ")) for line in
            table.split("\n\n")[0].splitlines()]
    assert rows == WORKED_EXAMPLES
    history: list[str] = []
    for after_each, enabled, result, _ in rows:
        if after_each != "the same":
            history = [NO_FILE if file == "none" else file.strip("`") for file in after_each.split(", ")]
        revisions = revisions_of(*(files(x=words) for words in history))
        entries, older = manifest_of(revisions)["changes"], files(x=history[0])
        assert [entry["realisation"]["revision"] for entry in entries] == [f"r{n}" for n in range(1, len(history))]
        chosen = [entries[int(number) - 1] for number in enabled.split(", ")]
        if result == "does not fit":
            assert refusal_of(revisions, chosen, older) == ("elements_not_applicable", [chosen[-1]["id"]]), after_each
        else:
            assert state_of(revisions, chosen, older) == files(x=result.strip("`")), after_each


# Two text files and the input data over four revisions; the second one changes a file without a class alone.
STATES = [files(rules_txt=rules, table_csv=table, points_csv=points, notes_txt=notes)
          for rules, table, points, notes in (
              ("a b c d e f g h i j k l m n", "p q r", "1 2 3", "old"),
              ("a B c d e f g h i j k l M n", "p q r", "1 2 3", "old"),
              ("a B c d e f g h i j k l M n", "p q r", "1 2 3", "new"),
              ("a B x c d e f g h i j k l M n", "p Q r", "1 two 3", "new"),
              ("a B x c d e f g h i j k M n", "p Q r s", "1 two 3", "new"))]
WITHOUT_CLASS = {"r2": ("notes.txt",)}
# Per file the enabled elements of it and what the file then is. The line x stands beside the changed line b, and the
# line l stood beside the changed line m, so these two elements need one of the first revision each.
BY_HAND = {
    "rules.txt": {
        "": "a b c d e f g h i j k l m n", "1": "a B c d e f g h i j k l m n", "1:2": "a b c d e f g h i j k l M n",
        "1 1:2": "a B c d e f g h i j k l M n", "1 3": "a B x c d e f g h i j k l m n",
        "1 1:2 3": "a B x c d e f g h i j k l M n", "1:2 4": "a b c d e f g h i j k M n",
        "1 1:2 4": "a B c d e f g h i j k M n", "1 1:2 3 4": "a B x c d e f g h i j k M n",
        "3": "refused 3", "4": "refused 4", "3 4": "refused 3", "1 4": "refused 4", "1:2 3": "refused 3",
        "1 3 4": "refused 4", "1:2 3 4": "refused 3"},
    "table.csv": {"": "p q r", "3": "p Q r", "4": "p q r s", "3 4": "p Q r s"},
    "points.csv": {"": "1 2 3", "3": "1 two 3"}}


def test_every_selection_of_a_history_gives_the_files_worked_out_by_hand():
    revisions, names = revisions_of(*STATES, left_out=WITHOUT_CLASS), ["r0", "r1", "r2", "r3", "r4"]
    entries = manifest_of(revisions)["changes"]
    older, newer, seen = STATES[0], STATES[-1], set()
    for chosen in product(*(texts.items() for texts in BY_HAND.values())):
        enabled = [entry for entry in entries if any(entry in selected(entries, names, path, words)
                                                     for path, (words, _) in zip(BY_HAND, chosen))]
        seen.add(tuple(entry["id"] for entry in enabled))
        rules = chosen[0][1]
        if rules.startswith("refused "):
            [misfit] = selected(entries, names, "rules.txt", rules.removeprefix("refused "))
            assert refusal_of(revisions, enabled, older) == ("elements_not_applicable", [misfit["id"]])
        else:
            assert state_of(revisions, enabled, older) == {
                **{path: file_of_words(words) for path, (_, words) in zip(BY_HAND, chosen)},
                "notes.txt": older["notes.txt"]}
    assert len(seen) == 2 ** len(entries) == 128
    # Every element gives the newer state on the paths split; without those of the input data it holds the older ones.
    assert state_of(revisions, entries, older) == {**newer, "notes.txt": older["notes.txt"]}
    without_data = [entry for entry in entries if entry["class"] != "data"]
    assert len(without_data) == 6
    assert state_of(revisions, without_data, older) == {**newer, **{name: older[name] for name in ("points.csv",
                                                                                                   "notes.txt")}}
    # They run on other input data as well, which stays.
    other = {**older, "points.csv": file_of_words("4 5")}
    assert state_of(revisions, without_data, other) == {**newer, "points.csv": other["points.csv"],
                                                        "notes.txt": older["notes.txt"]}


def test_an_element_made_on_the_file_of_the_state_gives_what_it_gives_in_a_manifest_of_its_revision():
    """A selection can lead to the very file that a later revision changed, whatever it leaves out. The elements of that
    revision then give the file that they give in the manifest of this revision alone, by the rule of 3.6. Every
    selection of each history worked out by hand."""
    compared = left_out = 0
    for name in SELECTIONS:
        texts = selection_history(name)
        revisions = revisions_of(*({"x": text} for text in texts))
        entries, older = manifest_of(revisions)["changes"], {"x": texts[0]}
        for chosen in product((False, True), repeat=len(entries)):
            enabled = list(compress(entries, chosen))
            if not enabled:
                continue
            revision = reader_of(revisions)(enabled[-1]["realisation"]["revision"])
            alone = [entry for entry in split(revision) if entry["id"] in [entry["id"] for entry in enabled]]
            try:
                state = state_of(revisions, enabled[:-len(alone)], older)
            except Rejection:
                continue
            if state.get("x") == revision.files[0].before:
                assert state_of(revisions, enabled, older) == state_of([revision], alone, state), (name, chosen)
                compared += 1
                left_out += len(enabled) - len(alone) < sum(
                    entry["realisation"]["revision"] < revision.revision for entry in entries)
    assert compared > 200 and left_out > 8, (compared, left_out)


# --- whole files and paths ----------------------------------------------------------------


@pytest.mark.parametrize("blocking, added", [("x", "x/y"), ("x/y", "x"), ("x/y/z", "x"), ("x", "x/y/z")])
def test_a_file_whose_place_a_deletion_left_out_would_free_does_not_fit(blocking, added):
    old, new = file_of_words("a b"), file_of_words("c")
    states = [{blocking: old}, {}, {added: new}]
    revisions = revisions_of(*states)
    deletion, addition = manifest_of(revisions)["changes"]
    assert addition["prerequisites"] == []  # the deletion is one of an earlier revision
    assert refusal_of(revisions, [addition], states[0]) == ("elements_not_applicable", [addition["id"]])
    assert state_of(revisions, [deletion], states[0]) == {}
    # The deletion stands first in the result, so that the place is free when the file is written.
    contents = subset_contents([deletion, addition], "git", reader_of(revisions), states[0].get)
    assert list(contents.items()) == [(blocking, None), (added, new)]
    # So it does when one revision holds both and they are enabled the other way round.
    revisions = revisions_of({blocking: old}, {added: new})
    deletion, addition = manifest_of(revisions)["changes"]
    contents = subset_contents([addition, deletion], "git", reader_of(revisions), states[0].get)
    assert list(contents.items()) == [(blocking, None), (added, new)]
    # A file that an enabled element has changed is in the way as well.
    revisions = revisions_of({blocking: old}, {blocking: new}, {}, {added: new})
    change, _, addition = manifest_of(revisions)["changes"]
    assert refusal_of(revisions, [change, addition], states[0]) == ("elements_not_applicable", [addition["id"]])


def test_a_deletion_of_the_same_revision_makes_room_as_in_a_manifest_of_one_revision():
    states = [{"x": file_of_words("a")}, {"x": file_of_words("b")}, {"x/y": file_of_words("c")}]
    revisions = revisions_of(*states)
    change, deletion, addition = manifest_of(revisions)["changes"]
    assert addition["prerequisites"] == [deletion["id"]]
    assert state_of(revisions, [change, deletion, addition], states[0]) == states[-1]
    assert state_of(revisions, [change, addition, deletion], states[0]) == states[-1]  # in whatever order they stand
    # The file to delete is not the one before the revision, as long as its change is left out.
    assert refusal_of(revisions, [deletion, addition], states[0]) == ("elements_not_applicable", [deletion["id"]])
    # A combination rule refuses the addition alone before an engine sees it; the element itself is refused as well.
    assert refusal_of(revisions, [change, addition], states[0]) == ("invalid_manifest", [addition["id"]])


def test_a_file_that_enabled_elements_add_and_delete_again_is_none_to_delete():
    revisions = revisions_of({"y": b"1\n"}, {"x": b"1\n"}, {"x": b"2\n", "y": b"1\n"}, {})
    entries, release = manifest_of(revisions)["changes"], {"y": b"1\n"}
    assert [entry["id"] for entry in entries] == ["r1:x:1", "r1:y:1", "r2:x:1", "r2:y:1", "r3:x:1", "r3:y:1"]
    x, y = ([entry for entry in entries if entry["realisation"]["path"] == path] for path in "xy")
    assert subset_contents(x, "git", reader_of(revisions), release.get) == {}
    assert subset_contents(y, "git", reader_of(revisions), release.get) == {"y": None}
    assert subset_contents(entries, "git", reader_of(revisions), release.get) == {"y": None}


def test_a_file_that_is_not_utf_8_is_replaced_only_when_the_state_holds_the_one_before():
    contents = [b"\xff one\n", b"\xff two\n", b"\xff one\n", b"\xff three\n"]
    states = [{"x": content} for content in contents]
    revisions = revisions_of(*states)
    first, back, last = manifest_of(revisions)["changes"]
    assert not any({"old", "new"} & set(entry["realisation"]) for entry in (first, back, last))
    assert refusal_of(revisions, [back], states[0]) == ("elements_not_applicable", [back["id"]])
    assert refusal_of(revisions, [first, last], states[0]) == ("elements_not_applicable", [last["id"]])
    for enabled, content in (([], b"one"), ([first], b"two"), ([first, back], b"one"), ([last], b"three"),
                             ([first, back, last], b"three")):
        assert state_of(revisions, enabled, states[0]) == {"x": b"\xff " + content + b"\n"}


def test_a_line_end_belongs_to_its_line():
    """A line that gets a line end, or another one, is a changed line; the last line may have none."""
    for texts, fits in (([b"a\nb\nc", b"a\nb\nc\nd", b"a\nB\nc\nd"], False),
                        ([b"a\nb\nc\nd", b"a\nb\nc\nd\ne", b"a\nB\nc\nd\ne"], True),
                        ([b"a\r\nb\r\nc\r\n", b"a\nb\nc\n", b"a\nB\nc\n"], False)):
        revisions = revisions_of(*({"x": text} for text in texts))
        entries, older = manifest_of(revisions)["changes"], {"x": texts[0]}
        assert state_of(revisions, entries, older) == {"x": texts[-1]}
        if fits:
            assert state_of(revisions, entries[-1:], older) == {"x": b"a\nB\nc\nd"}
        else:
            assert refusal_of(revisions, entries[-1:], older) == ("elements_not_applicable", [entries[-1]["id"]])


# --- what else the reader refuses ------------------------------------------------------------


def test_the_release_must_hold_the_older_file_on_every_path_of_the_span():
    """Also on a path of which no element is enabled; the message names the path, and the change ids the enabled
    elements of it. A file of the input data may be another one as long as no element of that file is enabled."""
    revisions, older = revisions_of(*STATES, left_out=WITHOUT_CLASS), STATES[0]
    entries = manifest_of(revisions)["changes"]
    rules = [entry for entry in entries if entry["realisation"]["path"] == "rules.txt"]
    table = [entry for entry in entries if entry["realisation"]["path"] == "table.csv"]
    points = [entry for entry in entries if entry["realisation"]["path"] == "points.csv"]
    for path, text in (("table.csv", "p q r t"), ("table.csv", "-"), ("points.csv", "1 2")):
        release = {**older, path: file_of_words(text)}
        for enabled, named in ((rules, []), (rules + table[:1], table[:1]), (rules + points, points)):
            enabled = sorted(enabled, key=entries.index)
            if path == "points.csv" and named != points:
                assert state_of(revisions, enabled, release)["points.csv"] == release["points.csv"]
                continue
            named = [entry["id"] for entry in named if entry["realisation"]["path"] == path]
            assert refusal_of(revisions, enabled, release) == ("invalid_manifest", named)
            with pytest.raises(Rejection, match=f"The file '{path}' of the base release is not"):
                state_of(revisions, enabled, release)
    # A file that no element touches may be another one.
    assert state_of(revisions, rules, {**older, "notes.txt": b"mine", "own.txt": b"mine"})["own.txt"] == b"mine"


def test_the_release_must_not_hold_a_file_that_the_span_adds():
    revisions = revisions_of(files(x="a"), files(x="b"), files(x="b", y="c"))
    change, addition = manifest_of(revisions)["changes"]
    release = files(x="a", y="d")
    for enabled, named in (([change], []), ([change, addition], [addition["id"]])):
        assert refusal_of(revisions, enabled, release) == ("invalid_manifest", named)
        with pytest.raises(Rejection, match="The file 'y' of the base release is not"):
            state_of(revisions, enabled, release)


def test_a_file_of_the_input_data_may_be_another_one_beside_an_enabled_element_of_a_second_one():
    older = files(points_csv="1 2 3", riders_csv="4 5 6")
    revisions = revisions_of(older, files(points_csv="1 two 3", riders_csv="4 five 6"))
    points, riders = manifest_of(revisions)["changes"]
    release = {**older, "riders.csv": file_of_words("7 8")}
    assert state_of(revisions, [points], release) == files(points_csv="1 two 3", riders_csv="7 8")
    assert refusal_of(revisions, [points, riders], release) == ("invalid_manifest", [riders["id"]])


def with_span(entry: dict, **members) -> dict:
    """``entry`` with other members of its span; without a member its span is removed."""
    span = {**entry["realisation"]["span"], **members} if members else None
    realisation = {name: value for name, value in {**entry["realisation"], "span": span}.items() if value is not None}
    return {**entry, "realisation": realisation}


def test_the_elements_name_one_span_and_stand_in_its_order():
    revisions, older = revisions_of(*STATES, left_out=WITHOUT_CLASS), STATES[0]
    entries = manifest_of(revisions)["changes"]
    ids = [entry["id"] for entry in entries]
    assert [entry["realisation"]["revision"] for entry in entries] == ["r1", "r1", "r3", "r3", "r3", "r4", "r4"]

    def refused(enabled: list[dict]) -> tuple[str, list[str]]:
        return refusal_of(revisions, enabled, older)

    # Not the same span in each: the elements named are those that differ from the first one with a span.
    assert refused([with_span(entries[0]), *entries[1:]]) == ("invalid_manifest", ids[:1])
    mixed = [entries[0], with_span(entries[1]), with_span(entries[2], to="r3")]
    assert refused(mixed) == ("invalid_manifest", ids[1:3])
    # Another source than the elements have, and ends that the history does not join.
    for members in ({"source": "folders"}, {"from": "r9"}, {"to": "r9"}, {"from": "r4", "to": "r1"}):
        assert refused([with_span(entry, **members) for entry in entries[:2]]) == ("invalid_manifest", ids[:2])
    # An element of a revision before the span or after it.
    assert refused([with_span(entry, **{"from": "r1"}) for entry in entries]) == ("invalid_manifest", ids[:2])
    assert refused([with_span(entry, to="r3") for entry in entries]) == ("invalid_manifest", ids[5:])
    # Another order than that of the history; every element that stands after one of a later revision is named.
    assert refused(entries[::-1]) == ("invalid_manifest", ids[4::-1])
    assert refused([entries[0], entries[5], entries[2], entries[6]]) == ("invalid_manifest", [ids[2]])
    # The order within one revision is not checked, as in a manifest of one revision.
    assert state_of(revisions, [entries[1], entries[0]], older) == state_of(revisions, entries[:2], older)
    # The first of these two hunks moves the lines of the second one.
    older, newer = files(x="a b c d e f g h i j k l m n o p"), files(x="a b c d E g h i j k l m n O n p")
    revisions = revisions_of(older, newer)
    first, second = manifest_of(revisions)["changes"]
    assert state_of(revisions, [second, first], older) == newer


@pytest.mark.parametrize("span", [
    None, "r0 r4", ["git", "r0", "r4"], {}, {"source": "git", "from": "r0"}, {"source": "git", "from": "r0", "to": 4},
    {"source": "git", "from": "r0", "to": "r4", "count": 4}], ids=repr)
def test_a_span_of_another_shape_is_a_fault_of_its_element(span):
    """The schema of 3.7 refuses it before a run; an engine may be given elements that no schema has seen."""
    revisions, older = revisions_of(*STATES, left_out=WITHOUT_CLASS), STATES[0]
    entries = manifest_of(revisions)["changes"]
    broken = {**entries[1], "realisation": {**entries[1]["realisation"], "span": span}}
    assert refusal_of(revisions, [entries[0], broken], older) == ("invalid_manifest", [entries[1]["id"]])


def test_a_fault_within_one_revision_is_refused_as_in_a_manifest_of_that_revision():
    """A line without a line end inside a file, two ranges in another order after the revision than before it, a range
    outside the file, a path the revision does not touch, a member no element has, and another source. An element
    written by hand on a line that the revision does not change is no fault, and changes nothing."""
    rows = [f"row {number}\n" for number in range(1, 41)]
    changed = [{5: "five\n", 30: "thirty\n"}.get(number, row) for number, row in enumerate(rows, start=1)] + ["last"]
    revisions = revisions_of(*({"x": "".join(lines).encode()} for lines in (rows, changed)))
    older = {"x": revisions[0].files[0].before}
    entries = manifest_of(revisions)["changes"]

    def altered(number: int, **members) -> dict:
        return {**entries[number], "realisation": {**entries[number]["realisation"], **members}}

    first, second = (entry["realisation"]["new"] for entry in entries[:2])
    inside, outside = {"start": 3, "count": 1}, {"start": 41, "count": 1}
    ids = [entry["id"] for entry in entries]
    for enabled, code, named in (
            ([altered(0, old=inside, new=outside)], "invalid_manifest", ids[:1]),
            ([altered(0, new=second), altered(1, new=first)], "invalid_manifest", ids[:2]),
            ([entries[0], altered(1, old=outside)], "invalid_manifest", ids[1:2]),
            ([altered(0, path="y"), entries[1]], "invalid_manifest", ids[:1]),
            ([entries[0], altered(1, lines="1-6")], "invalid_manifest", ids[1:2]),
            ([entries[0], altered(1, source="folders")], "unsupported_realisation", ids[1:2])):
        assert refusal_of(revisions, enabled, older) == (code, named)
        assert refusal_of(revisions, [with_span(entry) for entry in enabled], older) == (code, named)
    unchanged = altered(0, old=inside, new=inside)
    assert state_of(revisions, [unchanged], older) == state_of(revisions, [with_span(unchanged)], older) == older


def test_the_first_check_that_fails_gives_the_refusal():
    """The span, the revisions and their order, the elements against their revisions, the release, the fit: each
    selection breaks two neighbouring checks, and the earlier one answers."""
    revisions, older = revisions_of(*STATES, left_out=WITHOUT_CLASS), STATES[0]
    first, second, _, inserted, _, deleted, _ = manifest_of(revisions)["changes"]
    release = {**older, "table.csv": b"another table\n"}

    def lines_outside(entry: dict) -> dict:
        return {**entry, "realisation": {**entry["realisation"], "old": {"start": 90, "count": 9}}}

    def named(enabled: list[dict], release: dict, code: str = "invalid_manifest") -> list[str]:
        found, ids = refusal_of(revisions, enabled, release)
        assert found == code
        return ids

    assert named([deleted, with_span(first)], older) == [first["id"]]  # the span before the order
    assert named([deleted, lines_outside(first)], older) == [first["id"]]  # the order before the lines
    assert named([lines_outside(second)], release) == [second["id"]]  # the lines before the release
    assert named([inserted, lines_outside(deleted)], older) == [deleted["id"]]  # the lines before the fit
    assert named([inserted], release) == []  # the release before the fit
    # Of two elements that do not fit, the one of the earlier revision is named.
    assert named([inserted, deleted], older, "elements_not_applicable") == [inserted["id"]]


def test_an_engine_that_returns_a_revision_as_one_before_itself_breaks_the_run_off():
    revisions = revisions_of(*STATES, left_out=WITHOUT_CLASS)
    entries = manifest_of(revisions)["changes"]
    circle = [replace(revisions[0], before="r4"), *revisions[1:]]
    with pytest.raises(RuntimeError, match="returns the revision r4 as one before itself"):
        state_of(circle, entries, STATES[0])


def test_a_history_that_is_cut_off_is_no_fault_of_the_manifest():
    """The engine says so with a usage error, which passes, for elements with a span and without one."""
    revisions = revisions_of(files(x="a"), files(x="b"))
    [entry] = manifest_of(revisions)["changes"]
    error = UsageError("the history of the clone is cut off")

    def cut_off(name: str) -> RevisionFiles:
        raise error

    for enabled in (entry, with_span(entry)):
        with pytest.raises(UsageError) as caught:
            subset_contents([enabled], "git", cut_off, files(x="a").get)
        assert caught.value is error


# --- the comparison of two files, and random histories --------------------------------------------


@lru_cache(maxsize=4096)
def partners(before: tuple, after: tuple) -> tuple[list[set], list[set]]:
    """For each line of two files the numbers of the lines that the shortest comparisons pair it with in the other
    file, and ``None`` where one of them leaves the line out; from a walk through them all. A shortest comparison
    removes and adds the fewest lines, so it pairs the most."""
    @lru_cache(maxsize=None)
    def most(i: int, j: int) -> int:
        if i == len(before) or j == len(after):
            return 0
        return max(most(i + 1, j), most(i, j + 1), 1 + most(i + 1, j + 1) if before[i] == after[j] else 0)

    of_before, of_after = [set() for _ in before], [set() for _ in after]
    places, seen = [(0, 0)], {(0, 0)}
    for i, j in places:  # where a shortest comparison comes to, and every step that one can take from there
        steps = []
        if i < len(before) and most(i + 1, j) == most(i, j):
            of_before[i].add(None)
            steps.append((i + 1, j))
        if j < len(after) and most(i, j + 1) == most(i, j):
            of_after[j].add(None)
            steps.append((i, j + 1))
        if i < len(before) and j < len(after) and before[i] == after[j] and 1 + most(i + 1, j + 1) == most(i, j):
            of_before[i].add(j)
            of_after[j].add(i)
            steps.append((i + 1, j + 1))
        places += [step for step in steps if step not in seen]
        seen.update(steps)
    return of_before, of_after


def in_every_shortest_comparison(before: tuple, after: tuple) -> list[tuple[int, int]]:
    """The pairs of equal lines that every shortest comparison of two files holds."""
    of_before, _ = partners(before, after)
    return [(i, *others) for i, others in enumerate(of_before) if len(others) == 1 and None not in others]


def is_always_paired_elsewhere(before: tuple, after: tuple, i: int, j: int) -> bool:
    """Whether every shortest comparison of two files pairs the line ``i`` of the first one with another line than
    ``j``, or every one pairs the line ``j`` of the second one with another line than ``i``. It may be another one
    each time."""
    of_before, of_after = partners(before, after)
    return of_before[i].isdisjoint({j, None}) or of_after[j].isdisjoint({i, None})


def pairs_of_files() -> list[tuple[tuple, tuple]]:
    """Every pair of files of up to four lines with three texts, and longer ones with few texts."""
    small = [tuple(lines) for size in range(5) for lines in product((b"a", b"b", b"c"), repeat=size)]
    generator = random.Random(7)
    longer = [(before, tuple(generator.choice((line, line, line, b"a", b"b")) for line in before)
               + (b"a",) * generator.randrange(3))
              for before in (tuple(generator.choices((b"a", b"b", b"c", b"d"), k=generator.randrange(8, 24)))
                             for _ in range(300))]
    return [*product(small, small), *longer]


def test_an_unchanged_line_is_one_that_every_shortest_comparison_pairs():
    for before, after in pairs_of_files():
        unchanged = elements_module._Comparison(list(before), list(after)).unchanged
        assert unchanged == in_every_shortest_comparison(before, after)


def test_the_place_of_a_line_is_open_when_every_shortest_comparison_pairs_it_with_another_one():
    """Each line of the one file as the same line as each equal one of the other, among them lines that the
    comparisons pair with different ones."""
    found = Counter()
    for before, after in pairs_of_files():
        before, after = ((b"", *lines, b"") for lines in (before, after))
        of_before, of_after = partners(before, after)
        state, history = ([elements_module._Line(line) for line in lines] for lines in (before, after))
        for i, j in product(range(1, len(before) - 1), range(1, len(after) - 1)):
            if before[i] == after[j]:
                places = elements_module._Places(state, [*history[:j], state[i], *history[j + 1:]])
                expected = is_always_paired_elsewhere(before, after, i, j)
                assert places.is_open(state[i]) == expected, (before, after, i, j)
                found[expected, len(of_before[i]) > 1 and len(of_after[j]) > 1] += 1
    assert min(found[case] for case in product((False, True), repeat=2)) > 100, found


START, END = (-1, "start"), (-2, "end")


def by_the_terms(texts: list[list[str]], hunks: list[list[tuple]], chosen, given_back: bool) -> list[str] | None:
    """The file of a selection as the terms of the contract give it, ``None`` when a hunk does not fit.

    ``texts`` are the lines after each revision, ``hunks`` per revision the place, the number of the lines taken away,
    and the lines put in, ``chosen`` the enabled ones as pairs of a revision and a number. A line is a pair of a number
    and its text; the history and the state hold the same line where they hold the same pair. Without ``given_back``
    lines that left-out changes give back stay changed.
    """
    fresh = count()
    state = [START, *((next(fresh), text) for text in texts[0]), END]
    history = list(state)

    def words(file: list[tuple]) -> tuple[str, ...]:
        return tuple(text for _, text in file)

    def compared_with(lines: list[str]) -> list[tuple[int, int]]:
        return in_every_shortest_comparison(words(history), tuple(lines))

    for revision, own in enumerate(hunks, start=1):
        shift = 0
        # The two files as a whole may name another line for one that both hold: then its place is open.
        doubtful = [line for number, line in enumerate(history) if line in state and is_always_paired_elsewhere(
            words(state), words(history), state.index(line), number)]
        for number, (start, taken, new) in enumerate(own, start=1):
            if (revision, number) not in chosen:
                continue
            place = start + shift
            shift += len(new) - taken
            lines = [*words(history)]
            lines[place:place + taken] = new
            unchanged = compared_with(lines)
            changes = [(above, below) for above, below in pairwise(unchanged)
                       if below != (above[0] + 1, above[1] + 1)]
            if changes:
                (top, new_top), (bottom, new_bottom) = changes[0][0], changes[-1][1]
                compared = history[top:bottom + 1]
                places = [at for at in range(len(state)) if state[at:at + len(compared)] == compared]
                if not places or any(line in doubtful for line in compared):
                    return None
                own_lines = [(next(fresh), text) for text in lines[new_top + 1:new_bottom]]
                state[places[0] + 1:places[0] + len(compared) - 1] = own_lines
                history[top + 1:bottom] = own_lines
        after = ["start", *texts[revision], "end"]
        kept = {new: history[old] for old, new in compared_with(after)}
        history = [kept.get(number, (next(fresh), text)) for number, text in enumerate(after)]
        if given_back and [*words(state)] == after:
            history = list(state)
        elif given_back:
            for above, below in pairwise([number for number, line in enumerate(history) if line in state]):
                between = state[state.index(history[above]) + 1:state.index(history[below])]
                if [*words(between)] == after[above + 1:below]:
                    history[above + 1:below] = between
    return [*words(state[1:-1])]


def by_the_author(older: list[tuple], edits: list[list[tuple]], chosen) -> list[str] | None:
    """The file with the edits ``chosen``, each made at the lines its author made it at: those it takes away with the
    line above and the line below them. ``None`` when these lines do not stand side by side."""
    lines = list(older)
    for revision, own in enumerate(edits, start=1):
        for number, (above, removed, added, below) in enumerate(own, start=1):
            if (revision, number) in chosen:
                place = [above, *removed, below]
                at = next((at for at in range(len(lines)) if lines[at:at + len(place)] == place), None)
                if at is None:
                    return None
                lines[at + 1:at + 1 + len(removed)] = added
    return [text for _, text in lines[1:-1]]


def random_history(generator: random.Random) -> tuple[list[tuple], list[list[tuple]], list[list[str]]]:
    """The older file of an author, the edits of each revision, and the lines after each revision.

    A file has few distinct lines; every line that the author writes is a new one, whatever its text. A revision edits
    the lines above or below seven lines of their own, or both, or the one part of a file without these lines. Each
    edit removes and adds the fewest lines that lead to its text.
    """
    fresh, letters = count(), "pq" if generator.random() < 0.5 else "pqrs"

    def written(size: int) -> list[tuple]:
        return [(next(fresh), generator.choice(letters)) for _ in range(size)]

    middle = [(next(fresh), f"m{number}") for number in range(7)] if generator.random() < 0.5 else []
    parts = [written(generator.randrange(6)) for _ in range(2 if middle else 1)]

    def lines(parts: list[list[tuple]]) -> list[tuple]:
        return [START, *parts[0], *middle, *(parts[1] if middle else []), END]

    older, edits, texts = lines(parts), [], [[text for _, text in lines(parts)[1:-1]]]
    while len(edits) < 4:
        own = []
        for number, part in enumerate(parts):
            at = generator.randrange(len(part) + 1)
            removed = part[at:at + generator.randrange(3)]
            added = written(generator.randrange(3))
            if part and generator.random() < 0.3:  # a copy of a block
                first = generator.randrange(len(part))
                added = [(next(fresh), text) for _, text in part[first:first + generator.randrange(1, 4)]]
            edited = [*part[:at], *added, *part[at + len(removed):]]
            before, after = (tuple(text for _, text in lines) for lines in (part, edited))
            fewest = len(before) + len(after) - 2 * shared_lines(before, after)
            if before == after or len(removed) + len(added) != fewest or generator.random() < 0.3:
                continue
            around = lines(parts)
            place = around.index(part[at - 1]) if at else (0 if number == 0 else around.index(middle[-1]))
            own.append((around[place], removed, added, around[place + len(removed) + 1]))
            parts[number] = edited
        if own:
            edits.append(own)
            texts.append([text for _, text in lines(parts)[1:-1]])
    return older, edits, texts


def shared_lines(before: tuple, after: tuple) -> int:
    """How many lines a shortest comparison of two files pairs."""
    row = [0] * (len(after) + 1)
    for line in before:
        above, row = row, [0]
        for number, other in enumerate(after):
            row.append(above[number] + 1 if line == other else max(above[number + 1], row[number]))
    return row[-1]


def test_every_selection_of_a_random_history_gives_the_file_of_its_author():
    """A selection that runs gives the file its author gets from the same edits, and one runs exactly when the terms of
    the contract let it. Lines that left-out changes give back count as unchanged, though the author wrote new ones:
    such a selection is compared with the terms alone, and it runs only because of them."""
    generator, ran, refused, by_lines_given_back = random.Random(20261225), 0, 0, 0
    for _ in range(600):
        older, edits, texts = random_history(generator)
        contents = ["".join(f"{line}\n" for line in text).encode() for text in texts]
        revisions = revisions_of(*({"x": content} for content in contents))
        entries = manifest_of(revisions)["changes"]
        hunks = [[] for _ in edits]
        for entry in entries:
            old, new = entry["realisation"]["old"], entry["realisation"]["new"]
            revision = int(entry["realisation"]["revision"][1:])
            hunks[revision - 1].append((old["start"], old["count"], texts[revision][new["start"] - 1:][:new["count"]]))
        if [len(own) for own in hunks] != [len(own) for own in edits]:
            continue  # one hunk holds two edits, or two hunks one
        names = [(revision, number) for revision, own in enumerate(edits, start=1) for number in range(1, len(own) + 1)]
        for size in range(len(names) + 1):
            for chosen in combinations(names, size):
                enabled = [entry for entry, name in zip(entries, names) if name in chosen]
                try:
                    [lines] = state_of(revisions, enabled, {"x": contents[0]}).values()
                except Rejection as rejection:
                    assert rejection.code == "elements_not_applicable" and rejection.change_ids[0] in [
                        entry["id"] for entry in enabled]
                    lines = None
                expected = by_the_terms(texts, hunks, chosen, given_back=True)
                assert (lines if lines is None else lines.decode().split()) == expected, (texts, chosen)
                strict = by_the_terms(texts, hunks, chosen, given_back=False)
                if strict is not None:
                    assert strict == expected == by_the_author(older, edits, chosen), (texts, chosen)
                ran += expected is not None
                refused += expected is None
                by_lines_given_back += expected is not None and strict is None
    assert ran > 5000 and refused > 5000 and by_lines_given_back > 100, (ran, refused, by_lines_given_back)


def test_many_changes_of_a_long_file_are_put_together_line_by_line():
    """Every hundredth line changes, and later every line above one of these; the changes of every second hundred are
    enabled."""
    older = [f"row {number}\n" for number in range(20_000)]
    changed = [f"first {number}\n" if number % 100 == 50 else line for number, line in enumerate(older)]
    newer = [f"second {number}\n" if number % 100 == 49 else line for number, line in enumerate(changed)]
    contents = ["".join(lines).encode() for lines in (older, changed, newer)]
    revisions = revisions_of(*({"x": content} for content in contents))
    entries = manifest_of(revisions)["changes"]
    first, second = entries[:200], entries[200:]
    assert len(second) == 200
    expected = [newer[number] if number // 100 % 2 == 0 else line for number, line in enumerate(older)]
    assert state_of(revisions, first[::2] + second[::2], {"x": contents[0]}) == {"x": "".join(expected).encode()}
    assert refusal_of(revisions, first[::2] + second[:2], {"x": contents[0]}) == ("elements_not_applicable",
                                                                               [second[1]["id"]])


def test_long_files_are_compared_as_a_whole_only_for_a_change_that_reaches_through_them(monkeypatch):
    """The time of a comparison grows with the square of its lines. Fifteen changes left out put a blank line beside
    another one, and one moves a row to the end. Of the six later changes, all enabled, five stand between lines that
    the file holds once, and the last one stands above a blank line. Two comparisons of many lines are made: for the
    row that moves, and for the place of that blank line. The second one shows the place, so no lines are counted."""
    sizes, by_rows = [], elements_module._by_rows

    def watched(columns):
        sizes.append(len(columns))
        return by_rows(columns)

    states = [[f"row {number}\n" if number % 4 else "\n" for number in range(2_000)]]
    for number in range(15):
        at = states[-1].index(f"row {120 * number + 1}\n")
        states.append([*states[-1][:at], "\n", *states[-1][at:]])
    states.append([*(line for line in states[-1] if line != "row 1\n"), "row 1\n"])
    changed = {f"row {number}\n": f"changed {number}\n" for number in (202, 602, 1002, 1402, 1802, 803)}
    for row, other in changed.items():
        states.append([other if line == row else line for line in states[-1]])
    contents = ["".join(lines).encode() for lines in states]
    revisions = revisions_of(*({"x": content} for content in contents))
    enabled = manifest_of(revisions)["changes"][-6:]
    monkeypatch.setattr(elements_module, "_by_rows", watched)
    expected = "".join(changed.get(line, line) for line in states[0]).encode()
    assert state_of(revisions, enabled, {"x": contents[0]}) == {"x": expected}
    assert len(sizes) >= 34 and len([size for size in sizes if size > 20]) == 4, sizes  # two for each comparison


def test_the_comparison_of_long_files_needs_a_few_megabytes():
    """20,000 lines and the same ones in a random order take 10 MB. They would take 63 MB if every state of the
    comparison were kept, and 37 MB if the mask of every line were."""
    lines = [f"{number}\n".encode() for number in range(20_000)]
    mixed = random.Random(1).sample(lines, len(lines))
    tracemalloc.start()
    try:
        elements_module._Comparison(lines, mixed)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 20_000_000, peak


def test_a_file_of_many_lines_is_read_and_released():
    """The lines of a file hold each other in a chain, which must not end the process when it is released."""
    rows = [f"row {number}\n" for number in range(300_000)]
    contents = ["".join(lines).encode() for lines in (rows, ["added\n", *rows], ["added\n", *rows[:-1], "changed\n"])]
    revisions = revisions_of(*({"x": content} for content in contents))
    lines = {"start": len(rows) + 1, "count": 1}
    element = {"id": "last", "realisation": {
        "type": REVISION_ELEMENT, "source": "git", "revision": "r2", "path": "x", "old": lines, "new": lines,
        "span": {"source": "git", "from": "r0", "to": "r2"}}}
    assert state_of(revisions, [element], {"x": contents[0]}) == {"x": "".join([*rows[:-1], "changed\n"]).encode()}


# --- the manifest ----------------------------------------------------------------------------


def test_the_manifest_holds_the_elements_of_each_revision_in_the_order_of_the_history():
    revisions = revisions_of(*STATES, left_out=WITHOUT_CLASS)
    manifest = manifest_of(revisions)
    span = {"source": "git", "from": "r0", "to": "r4"}
    assert {name: value for name, value in manifest.items() if name != "changes"} == {
        "document": "change_manifest", "contract_version": "3.7", "stage": STAGE, "manifest_id": "elements-r0-r4",
        "base_release": "N"}
    assert [entry["id"] for entry in manifest["changes"]] == [
        "r1:rules.txt:1", "r1:rules.txt:2", "r3:points.csv:1", "r3:rules.txt:1", "r3:table.csv:1", "r4:rules.txt:1",
        "r4:table.csv:1"]
    alone = [entry for files in revisions for entry in split(files)]
    assert manifest["changes"] == [
        {**entry, "realisation": {**entry["realisation"], "span": span}} for entry in alone]
    assert "marked" not in json.dumps(manifest)


@pytest.mark.parametrize("states, left_out, path", [
    # The engine leaves out the first change, or the last one, or one between two that it splits.
    (["a b c", "a B c", "a B c d"], {"r1": ("x",)}, "x"),
    (["a b c", "a B c", "a B c d"], {"r2": ("x",)}, "x"),
    (["a b c", "a B c", "a B c d", "a B C d"], {"r2": ("x",)}, "x"),
    # The same, and the last element fits: only the comparison of the files finds the line that is missing.
    (["a b c d e f", "A b c d e f", "A b c d e F", "A B c d e F"], {"r2": ("x",)}, "x"),
    # The last element takes every line away, but it is made on the file with the change left out.
    (["a b", "a c", "a d", "-"], {"r2": ("x",)}, "x"),
])
def test_a_change_that_the_engine_leaves_out_beside_elements_of_the_path_is_a_usage_error(states, left_out, path):
    revisions = revisions_of(*(files(x=words) for words in states), left_out=left_out)
    with pytest.raises(UsageError, match=f"'{path}'"):
        manifest_of(revisions)


def test_a_change_left_out_that_another_one_takes_back_is_no_fault():
    """The engine leaves out the second revision and the third one, which restores the file the last one deletes."""
    revisions = revisions_of(*(files(x=words) for words in ("a b", "a c", "a d", "a c", "-")),
                             left_out={"r2": ("x",), "r3": ("x",)})
    assert [entry["id"] for entry in manifest_of(revisions)["changes"]] == ["r1:x:1", "r4:x:1"]


@pytest.mark.parametrize("blocking, added", [("x", "x/y"), ("x/y", "x")])
def test_an_added_file_in_the_place_of_a_path_left_out_earlier_is_a_usage_error(blocking, added):
    """No manifest of the command holds such an element; one written by hand finds its place taken."""
    states = [{blocking: b"1\n"}, {"other": b"1\n"}, {"other": b"1\n", added: b"2\n"}]
    revisions = revisions_of(*states, left_out={"r1": (blocking,)})
    with pytest.raises(UsageError, match=f"adds the file '{added}' in the place of '{blocking}'"):
        manifest_of(revisions)
    [addition] = split(revisions[1])
    addition["realisation"]["span"] = {"source": "git", "from": "r0", "to": "r2"}
    assert refusal_of(revisions, [addition], states[0]) == ("elements_not_applicable", [addition["id"]])


def test_the_file_before_the_first_revision_that_splits_a_path_stands_for_that_of_the_older_state():
    """A writer refuses such a span, since the engine names the path that ``r1`` leaves out and does not say what became
    of the file. An engine that is given the element all the same compares the release with the file before ``r2``."""
    states = [files(x=words) for words in ("a b", "a c", "a d")]
    revisions = revisions_of(*states, left_out={"r1": ("x",)})
    [entry] = split(revisions[1])
    entry["realisation"]["span"] = {"source": "git", "from": "r0", "to": "r2"}
    assert state_of(revisions, [entry], states[1]) == states[2]
    assert refusal_of(revisions, [entry], states[0]) == ("invalid_manifest", [entry["id"]])


def test_an_engine_whose_revisions_do_not_follow_each_other_breaks_the_command_off():
    first, second = revisions_of(files(x="a"), files(x="b"), files(x="c"))
    for revisions in ([first, replace(second, before="r9")], [first, replace(second, source="folders")], [second]):
        with pytest.raises(RuntimeError, match="another source or another revision before it"):
            build_span_manifest({"source": "git", "from": "r0", "to": "r2"}, revisions, STAGE, "N")
    twice = replace(second, files=second.files * 2)
    with pytest.raises(RuntimeError, match="returns a path of the revision r2 more than once"):
        build_span_manifest({"source": "git", "from": "r0", "to": "r2"}, [first, twice], STAGE, "N")


# --- the command ----------------------------------------------------------------------------------


class HistoryStub(StubEngine):
    """The stub engine on a history in memory, which it splits; it restores no state."""

    realisations = StubEngine.realisations | {REVISION_ELEMENT}

    def __init__(self, revisions: list[RevisionFiles]):
        super().__init__()
        self.revisions = revisions
        self.line = tuple((name, "", ()) for name in [revisions[0].before, *(files.revision for files in revisions)])

    def describe(self, stage, label, revision, options, repositories, input_revision=None):
        return {"label": label, "references": [{"kind": "release_folder", "value": revision}]}

    def revision_files(self, stage, revision, repositories):
        [found] = [files for files in self.revisions if files.revision == revision]
        return found


@pytest.fixture
def command(tmp_path, monkeypatch, capsys):
    """The command ``elements`` on a history: its exit status, its output and its errors, and the path of the manifest,
    which exists only after status 0."""
    def run(revisions: list[RevisionFiles], *options: str):
        monkeypatch.setattr("degelmann.deltarecon.__main__.engine", lambda workers: HistoryStub(revisions))
        output = tmp_path / "elements.json"
        output.unlink(missing_ok=True)
        status = main(["elements", *options, "--label", "N", "--output", str(output)])
        out, err = capsys.readouterr()
        assert output.exists() == (status == 0) and "marked" not in out + err
        return status, out, err, output
    return run


def test_the_command_names_both_ends_the_elements_and_what_each_revision_leaves_out(command):
    revisions = revisions_of(*STATES, left_out=WITHOUT_CLASS)
    status, out, _, output = command(revisions, "--older", "r0", "--newer", "r4")
    manifest = read_document(output, CHANGES_SCHEMA)
    assert status == 0 and manifest == manifest_of(revisions)
    assert out.splitlines()[:-1] == [
        "elements: 7 from 4 revisions after r0 up to r4", "state before: r0",
        "  r1:rules.txt:1 [code] rules.txt: lines 1 to 5 before, lines 1 to 5 after",
        "  r1:rules.txt:2 [code] rules.txt: lines 10 to 14 before, lines 10 to 14 after",
        "  r3:points.csv:1 [data] points.csv: lines 1 to 3 before, lines 1 to 3 after",
        "  r3:rules.txt:1 [code] rules.txt: lines 1 to 5 before, lines 1 to 6 after",
        "  r3:table.csv:1 [parameter] table.csv: lines 1 to 3 before, lines 1 to 3 after",
        "  r4:rules.txt:1 [code] rules.txt: lines 10 to 15 before, lines 10 to 14 after",
        "  r4:table.csv:1 [parameter] table.csv: lines 1 to 3 before, lines 1 to 4 after",
        "without an element: 1", "  r2", "left out: 1", "  r2: notes.txt"]
    assert out.splitlines()[-1].startswith("manifest: ")


def test_a_span_of_one_revision_names_its_ends_and_the_split_of_one_revision_does_not(command):
    revisions = revisions_of(*STATES, left_out=WITHOUT_CLASS)
    status, out, _, output = command(revisions, "--older", "r0", "--newer", "r1")
    assert status == 0 and out.splitlines()[0] == "elements: 2 from 1 revision after r0 up to r1"
    assert "\nwithout an element: none\nleft out: none\n" in out
    several = read_document(output, CHANGES_SCHEMA)
    status, _, _, output = command(revisions, "--revision", "r1")
    alone = read_document(output, CHANGES_SCHEMA)
    assert status == 0 and all("span" not in entry["realisation"] for entry in alone["changes"])
    for entry in several["changes"]:
        assert entry["realisation"].pop("span") == {"source": "git", "from": "r0", "to": "r1"}
    assert several == alone


def test_a_path_left_out_with_a_control_character_stands_in_one_line(command):
    states = [{"x": b"1\n"}, {"x": b"2\n", "two\nlines": b"1\n"}]
    revisions = revisions_of(*states, left_out={"r1": ("two\nlines",)})
    status, out, _, _ = command(revisions, "--older", "r0", "--newer", "r1")
    assert status == 0 and "\nleft out: 1\n  r1: 'two\\nlines'\n" in out


@pytest.mark.parametrize("options", [
    [], ["--older", "r0"], ["--newer", "r1"], ["--revision", "r1", "--older", "r0"],
    ["--revision", "r1", "--newer", "r1"], ["--revision", "r1", "--older", "r0", "--newer", "r1"],
    ["--revision", "", "--older", "", "--newer", ""]])
def test_the_command_takes_one_revision_or_both_ends(command, options):
    status, out, err, _ = command(revisions_of(*STATES, left_out=WITHOUT_CLASS), *options)
    assert (status, out) == (2, "") and err.startswith("error: elements splits one revision, named by --revision, or ")


def test_the_help_names_the_limits_of_the_elements_of_several_revisions(capsys):
    with pytest.raises(SystemExit) as ended:
        main(["elements", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert ended.value.code == 0
    for named in ("With --older and --newer one manifest holds the elements of every revision after the older one up "
                  "to the newer one", "may need an earlier one that it does not name as a prerequisite",
                  "the run is rejected with elements_not_applicable", "A moved file is one deleted and one added file",
                  "the engine leaves out a path before the first or after the last element of that path, or a path that "
                  "blocks the path of a file which an element of a later revision adds, also where only the mode of the "
                  "file changed."):
        assert named in text, named


@pytest.mark.parametrize("ends", [("r1", "r2"), ("r2", "r2"), ("r0", "r0")])
def test_a_span_without_an_element_writes_nothing(command, ends):
    status, out, err, _ = command(revisions_of(*STATES, left_out=WITHOUT_CLASS), "--older", ends[0], "--newer", ends[1])
    assert (status, out) == (2, "") and f"no revision after {ends[0]} up to {ends[1]} yields an element" in err


def test_a_span_that_does_not_lead_from_the_older_to_the_newer_revision_is_rejected(command):
    status, out, _, _ = command(revisions_of(*STATES, left_out=WITHOUT_CLASS), "--older", "r3", "--newer", "r1")
    assert status == 1 and out.startswith("elements: rejected\ndiagnostic: unrelated_revisions: ")


def test_a_revision_that_cannot_be_split_refuses_the_span_with_its_reason(command):
    states = [{"x": b"1\n"}, {"x": b"2\n"}, {"x": b"2\n", "two\nlines": b"1\n"}]
    status, out, err, _ = command(revisions_of(*states), "--older", "r0", "--newer", "r2")
    assert (status, out) == (2, "") and "the revision r2 cannot be split" in err and "control character" in err


def test_a_change_the_engine_leaves_out_beside_its_elements_writes_nothing(command):
    revisions = revisions_of(files(x="a"), files(x="b"), files(x="c"), left_out={"r1": ("x",)})
    status, out, err, _ = command(revisions, "--older", "r0", "--newer", "r2")
    assert (status, out) == (2, "") and "'x'" in err
