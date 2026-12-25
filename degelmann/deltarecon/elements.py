"""The elements of a revision: one revision split into changes that a run enables one by one.

An engine reads the files a revision changes, :class:`~degelmann.deltarecon.protocol.RevisionFiles`;
:func:`split` cuts them into elements, the change entries of a manifest on the state before the
revision, and :func:`subset_contents` gives the content of each file a set of enabled elements
touches. Both are the same for every engine and use no Git. :func:`changed_lines` gives the lines
each element takes away and puts in, from which an isolation reads its groups; its result holds
none of them. This module imports the standard library and :mod:`degelmann.deltarecon.protocol` alone, so
an engine can use it without loading the core.

An element is a change with a realisation of the type ``revision_element``::

    { "type": "revision_element", "source": "git", "revision": "9f2c...", "path": "pack/x.py",
      "old": { "start": 10, "count": 7 }, "new": { "start": 10, "count": 8 } }

It points into the revision and holds no line of it. ``old`` are lines of the file before the
revision and ``new`` lines of the file after it: the element puts the ``new`` lines in the place of
the ``old`` ones. ``start`` counts from 1; ``count`` is 0 only for an empty file, with ``start`` 1. A
line ends at a line feed only, and a carriage return belongs to its line. An element without the two
ranges stands for the whole file.

- An added file, a deleted file, and a file that is not UTF-8 on either side are one element each.
  Every other file has one element per hunk, with three context lines, as :mod:`difflib` cuts it;
  ``git diff`` may cut the same file at other lines.
- The elements stand in the order of their files by path, then of their lines. A deleted file that
  blocks the path of an added one (the file ``x`` and the file ``x/y``) stands before it, and the
  addition names it as a prerequisite.
- The id is ``<revision>:<path>:<number in the file>``, counted from 1. The same revision gives the
  same elements.

Elements of several revisions
-----------------------------
A manifest may hold the elements of every revision of a span: the revisions after an older state up to a
newer one. Each of its elements names the span beside its other members::

    "span": { "source": "git", "from": "41ab...", "to": "9f2c..." }

A run applies any set of them to the older state. A line that a later element was made on may then be
missing or stand elsewhere, because an earlier change is not enabled. The section "Elements of several
revisions" of ``contracts/v3/changes.md`` states the rule; here it is applied like this:

- The place of a hunk comes from the history of its file, never from a search for its text.
  :class:`_StateFile` leads the file of the history and the file of the state through the revisions side by
  side and knows which lines of both are one line.
- A line stays one line over a change that every shortest comparison of the file before and after the
  change pairs (:class:`_Comparison`). Where equal lines leave open which of them a change added or removed,
  each of them counts as changed.
- A hunk fits when the state holds its compared lines side by side: from the last unchanged line above its
  first change to the first unchanged line below its last one, where the start and the end of the file count
  as lines. Else the elements are refused with ``elements_not_applicable``, and no other place is looked for.
- Equal blocks can change places in several steps, each of which leaves no doubt. Where the history then leads a
  compared line to one of them and every shortest comparison of the two files as a whole to another one, be it a
  different one each time, the hunk does not fit either (:class:`_Places`).
"""
from __future__ import annotations

import io
import re
from collections import Counter
from difflib import SequenceMatcher
from functools import cached_property, lru_cache, reduce
from itertools import accumulate, islice, pairwise
from math import isqrt
from typing import Callable, Iterable, Iterator, NamedTuple

from .protocol import ChangedFile, Rejection, RevisionFiles, UsageError

REVISION_ELEMENT = "revision_element"
CONTEXT_LINES = 3
CONTROL_CHARACTER = re.compile(r"[\x00-\x1f]")  # what the schema of an id forbids
RANGES = ("old", "new")
SPAN = ("source", "from", "to")
NOT_APPLICABLE = "elements_not_applicable"


class Range(NamedTuple):
    """Lines of one side of a file: the first, counted from 1, and how many."""

    start: int
    count: int

    @property
    def end(self) -> int:
        """The number of lines up to the last one of the range."""
        return self.start - 1 + self.count

    def of(self, lines: list[bytes]) -> list[bytes]:
        return lines[self.start - 1:self.end]

    def fits(self, lines: list[bytes]) -> bool:
        """Whether the range names lines of a file of ``lines``; the one range of an empty file is empty."""
        if not lines:
            return self == (1, 0)
        return self.start >= 1 and self.count >= 1 and self.end <= len(lines)


def _lines(content: bytes) -> list[bytes]:
    """The lines of a file, each with its line feed, which the last one may lack."""
    return io.BytesIO(content).readlines()


def _is_text(content: bytes) -> bool:
    try:
        content.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _is_whole(file: ChangedFile) -> bool:
    """Whether the file is one element: added, deleted, or not UTF-8 on either side."""
    return file.before is None or file.after is None or not (_is_text(file.before) and _is_text(file.after))


def _block(path: str, other: str) -> bool:
    """Whether no folder can hold both files, because one is a folder in the path of the other."""
    return path.startswith(f"{other}/") or other.startswith(f"{path}/")


def _blocking_deletions(added: ChangedFile, files: Iterable[ChangedFile]) -> list[ChangedFile]:
    """The deleted ones among ``files`` whose path must be gone before the file ``added`` can stand, by path."""
    return sorted((file for file in files if file.after is None and _block(added.path, file.path)),
                  key=lambda file: file.path)


# --- the split ------------------------------------------------------------------------


def _groups(before: list[bytes], after: list[bytes]) -> list[list[tuple[str, int, int, int, int]]]:
    """The opcodes of each hunk of the lines ``before`` and ``after``, with :data:`CONTEXT_LINES` lines of context."""
    return list(SequenceMatcher(None, before, after, autojunk=False).get_grouped_opcodes(CONTEXT_LINES))


def _hunks(before: bytes, after: bytes) -> list[tuple[Range, Range]]:
    """The old and the new lines of each hunk, with :data:`CONTEXT_LINES` lines of context."""
    return [(Range(group[0][1] + 1, group[-1][2] - group[0][1]), Range(group[0][3] + 1, group[-1][4] - group[0][3]))
            for group in _groups(_lines(before), _lines(after))]


def _refuse_path(path: str) -> None:
    """A path that stands in no id is a usage error."""
    if CONTROL_CHARACTER.search(path):
        raise UsageError(f"the revision changes the path {path!r}, which holds a control character; an id of a "
                         "change holds none, so the revision has no elements")
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        raise UsageError(f"the revision changes the path {path!r}, which is not UTF-8; an id of a change is, so "
                         "the revision has no elements") from None


def _in_order(files: RevisionFiles) -> list[ChangedFile]:
    """The files by path, each deletion that blocks an added file before that file.

    An added file blocked by a path that yields no element can stand in no subset state: the
    revision is refused with a usage error.
    """
    ordered: dict[str, ChangedFile] = {}
    for file in sorted(files.files, key=lambda file: file.path):
        if file.before is None:
            left = sorted(path for path in files.left_out if _block(file.path, path))
            if left:
                raise UsageError(f"the revision puts the file {file.path} in the place of {left[0]}, which is left "
                                 "out; no state before the revision with a part of its elements can hold the file")
            for deletion in _blocking_deletions(file, files.files):
                ordered.setdefault(deletion.path, deletion)
        ordered.setdefault(file.path, file)
    return list(ordered.values())


def _place(lines: Range) -> str:
    if lines.count == 0:
        return "no line"
    return f"line {lines.start}" if lines.count == 1 else f"lines {lines.start} to {lines.end}"


def split(files: RevisionFiles) -> list[dict]:
    """The elements of a revision as the change entries of a manifest, in manifest order.

    The list is empty when no file differs. Raises :class:`UsageError` for a path an id cannot hold
    and for an added file that a path left out blocks.
    """
    for file in files.files:
        _refuse_path(file.path)

    def identifier(path: str, number: int) -> str:
        return f"{files.revision}:{path}:{number}"

    entries = []
    for file in _in_order(files):
        if file.before == file.after:
            continue
        prerequisites: list[str] = []
        if file.before is None:
            parts = [("added", {})]
            prerequisites = [identifier(deletion.path, 1) for deletion in _blocking_deletions(file, files.files)]
        elif file.after is None:
            parts = [("deleted", {})]
        elif _is_whole(file):
            parts = [("replaced as a whole, because it is not UTF-8", {})]
        else:
            parts = [(f"{_place(old)} before, {_place(new)} after", {"old": old._asdict(), "new": new._asdict()})
                     for old, new in _hunks(file.before, file.after)]
        for number, (what, ranges) in enumerate(parts, start=1):
            entries.append({
                "id": identifier(file.path, number),
                "class": file.change_class,
                "description": f"{file.path}: {what}",  # never the log message, which may quote a line
                "prerequisites": prerequisites,
                "conflicts": [],
                "realisation": {"type": REVISION_ELEMENT, "source": files.source, "revision": files.revision,
                                "path": file.path, **ranges},
            })
    return entries


def split_span(span: dict[str, str], revisions: list[RevisionFiles]) -> list[dict]:
    """The elements of every revision of a span as the change entries of one manifest, in the order of the history:
    each as :func:`split` gives it for its revision alone, and with the member ``span``.

    ``revisions`` is what the revisions of the span change, the oldest first. Raises :class:`UsageError` when
    :func:`split` refuses one of them, and when all elements together are not sure to give a file they touch: the
    engine leaves out a change of the path before its first or after its last element, or, before the revision that
    adds the file, a change of a path that blocks its path. An engine names a path it leaves out and does not say what
    became of the file, so the name alone decides, also where only the mode of the file changed.
    """
    entries: list[dict] = []
    numbers: dict[str, list[int]] = {}  # per path the numbers of the revisions that have an element of it
    for number, files in enumerate(revisions):
        try:
            own = split(files)
        except UsageError as error:
            raise UsageError(f"the revision {files.revision} cannot be split: {error}") from None
        for entry in own:
            entries.append({**entry, "realisation": {**entry["realisation"], "span": dict(span)}})
            numbers.setdefault(entry["realisation"]["path"], []).append(number)
    left_out: dict[str, str] = {}  # the paths left out before a revision, each with the last one that leaves it out
    for number, files in enumerate(revisions):
        for path in files.left_out:
            if path in numbers and not numbers[path][0] < number < numbers[path][-1]:
                raise UsageError(f"the split leaves out what the revision {files.revision} changes in the file "
                                 f"{path!r}, of which the span has an element; all elements together are not sure to "
                                 f"give the file of the revision {span['to']}")
        for file in files.files:
            if file.before is None:
                blocking = sorted(path for path in left_out if _block(file.path, path))
                if blocking:
                    raise UsageError(f"the revision {files.revision} adds the file {file.path!r} in the place of "
                                     f"{blocking[0]!r}, which the split of the revision {left_out[blocking[0]]} leaves "
                                     "out; all elements together are not sure to have room for the file")
        left_out.update(dict.fromkeys(files.left_out, files.revision))
    return entries


def changed_lines(files: RevisionFiles) -> dict[str, tuple[list[bytes], list[bytes]]]:
    """The lines each element of :func:`split` takes away and puts in, without its context lines, by element id:
    for a hunk the lines its opcodes replace, delete, and insert; for an element that stands for a whole file every
    line of the file before and after the revision, and none of a file that is not UTF-8. Only the caller reads
    them; no element and no isolation result holds a line."""
    changed = {}
    for file in _in_order(files):
        if file.before == file.after:
            continue
        if _is_whole(file):
            text = all(content is None or _is_text(content) for content in (file.before, file.after))
            removed, added = (_lines(content) if text and content is not None else [] for content in (file.before,
                                                                                                     file.after))
            changed[f"{files.revision}:{file.path}:1"] = (removed, added)
            continue
        before, after = _lines(file.before), _lines(file.after)
        for number, group in enumerate(_groups(before, after), start=1):
            removed = [line for tag, i1, i2, _, _ in group if tag != "equal" for line in before[i1:i2]]
            added = [line for tag, _, _, j1, j2 in group if tag != "equal" for line in after[j1:j2]]
            changed[f"{files.revision}:{file.path}:{number}"] = (removed, added)
    return changed


# --- the subset state -----------------------------------------------------------------


def _invalid(message: str, changes: Iterable[dict]) -> Rejection:
    return Rejection("invalid_manifest", message, change_ids=[change["id"] for change in changes])


def _read_range(value) -> Range | None:
    """The range a member of a realisation holds, ``None`` when it has not the form of one."""
    if isinstance(value, dict) and set(value) == {"start", "count"} and all(type(n) is int for n in value.values()):
        return Range(value["start"], value["count"])
    return None


def _unknown_member(member: str, change: dict) -> Rejection:
    return _invalid(f"The element holds the member {member!r}, which an element does not have.", [change])


def refuse_span(enabled: list[dict]) -> None:
    """Refuse an element with the member ``span`` in a manifest of an earlier contract version, in which it is a
    member as unknown as any other. The schema does so where it closes the element, since 3.4."""
    for change in enabled:
        if change["realisation"]["type"] == REVISION_ELEMENT and "span" in change["realisation"]:
            raise _unknown_member("span", change)


def _check_members(change: dict) -> None:
    """The realisation has every member of an element, of its type, and no other."""
    realisation = change["realisation"]
    for member in ("source", "revision", "path"):
        if not isinstance(realisation.get(member), str):
            raise _invalid(f"The element does not name its {member} as a string.", [change])
    ranges = [member for member in RANGES if member in realisation]
    if len(ranges) == 1:
        raise _invalid(f"The element names only the range {ranges[0]} of the two ranges old and new.", [change])
    for member in ranges:
        if _read_range(realisation[member]) is None:
            raise _invalid(f"The range {member} of the element does not hold start and count as whole numbers.",
                           [change])
    if "span" in realisation:
        span = realisation["span"]
        if not (isinstance(span, dict) and set(span) == set(SPAN) and all(isinstance(v, str) for v in span.values())):
            raise _invalid("The span of the element does not hold source, from, and to as strings.", [change])
    unknown = sorted(set(realisation) - {"type", "source", "revision", "path", "span", *RANGES})
    if unknown:
        raise _unknown_member(unknown[0], change)


def _check_elements(enabled: list[dict], source: str) -> None:
    """The enabled changes are elements, each with the members of one, of the history ``source``."""
    others = [change for change in enabled if change["realisation"]["type"] != REVISION_ELEMENT]
    if others:
        raise _invalid("Elements of a revision are enabled together with a change of another type.", others)
    for change in enabled:
        _check_members(change)
    foreign = [change for change in enabled if change["realisation"]["source"] != source]
    if foreign:
        raise Rejection("unsupported_realisation", f"The change {foreign[0]['id']} is an element of another history "
                        f"source than {source}, which the engine cannot realise.",
                        change_ids=[change["id"] for change in foreign])


def _with_hunks(file: ChangedFile, changes: list[dict]) -> bytes:
    """The content of ``file`` before the revision with the new lines of ``changes`` in their places."""
    before, after = _lines(file.before), _lines(file.after)
    places = []
    for change in changes:
        old, new = (_read_range(change["realisation"][member]) for member in RANGES)
        if not (old.fits(before) and new.fits(after)):
            raise _invalid(f"A range of the element lies outside the file {file.path}.", [change])
        places.append((old, new, change))
    places.sort(key=lambda place: place[:2])
    for (old, new, change), (next_old, next_new, next_change) in zip(places, places[1:]):
        if next_old.start <= old.end or next_new.start <= new.end:
            raise _invalid(f"The ranges of two elements of the file {file.path} overlap or stand in another order "
                           "before the revision than after it.", [change, next_change])
    result, position = [], 0
    for old, new, _ in places:
        result += before[position:old.start - 1] + new.of(after)
        position = old.end
    result += before[position:]
    if any(not line.endswith(b"\n") for line in result[:-1]):
        raise _invalid(f"A line without a line end would stand inside the file {file.path}.", changes)
    return b"".join(result)


def _content(file: ChangedFile, changes: list[dict]) -> bytes | None:
    """The content of ``file`` with the elements ``changes`` enabled, ``None`` when they delete it."""
    whole = [change for change in changes if "old" not in change["realisation"]]
    if not whole:
        if _is_whole(file):
            raise _invalid(f"The element names lines of the file {file.path}, which the revision adds or deletes or "
                           "which is not UTF-8, so that it is one element.", changes)
        return _with_hunks(file, changes)
    if len(changes) > 1:
        raise _invalid(f"An element stands for the whole file {file.path}, and another one for the file too.", changes)
    if not _is_whole(file):
        raise _invalid(f"The element names no lines of the file {file.path}, which the split of the revision cuts "
                       "into hunks.", changes)
    return file.after


def _by_file(files: RevisionFiles, enabled: list[dict]) -> Iterator[tuple[ChangedFile, list[dict], bytes | None]]:
    """Each file that the enabled elements of the revision touch, with these elements and with the content they give
    the file before the revision. Raises a :class:`Rejection` for an element that does not match the revision."""
    by_path = {file.path: file for file in files.files}
    changes_of: dict[str, list[dict]] = {}
    for change in enabled:
        path = change["realisation"]["path"]
        if path not in by_path:
            reason = "leaves out" if path in files.left_out else "does not touch"
            raise _invalid(f"The element names the path {path!r}, which the split of the revision {reason}.", [change])
        changes_of.setdefault(path, []).append(change)
    for path, changes in changes_of.items():
        file = by_path[path]
        content = _content(file, changes)
        if file.before is None:
            absent = [f.path for f in _blocking_deletions(file, files.files) if f.path not in changes_of]
            if absent:
                raise _invalid(f"The element adds the file {path}, but no enabled element deletes {absent[0]}, which "
                               "stands in its place.", changes)
        yield file, changes, content


def subset_contents(enabled: list[dict], source: str, files_of: Callable[[str], RevisionFiles],
                    read_base: Callable[[str], bytes | None]) -> dict[str, bytes | None]:
    """The content of each file the enabled elements touch, by path; ``None`` for a file they delete.

    ``enabled`` are the enabled changes of a run in application order; without an element among them
    the result is empty. ``source`` is the kind of history of the engine, ``files_of`` gives the
    :class:`RevisionFiles` of a revision for the stage of the run, and ``read_base`` the content of a
    path in the base release that the run computes from, ``None`` for a path that is no file of it, also
    when it is a folder: the path of an added file can be one, and with a span the folders above that
    path are asked for too. Every other file of the state is that of the base release. ``None`` stands
    only for a file that the base release holds: the path of a file that enabled elements add and delete
    again is left out. Nothing is written.

    The elements are all of one revision, or each names the span of a manifest over several revisions;
    ``files_of`` is then asked for every revision of the span.

    Raises a :class:`Rejection` that names the changes concerned: with ``unsupported_realisation``
    for an element of another history source, else with ``invalid_manifest``: when a change of
    another type or, without a span, elements of two revisions are enabled, when a member of an
    element is missing, of another type, or unknown, when the history does not hold the revision by
    its full identifier, when the revision does not touch the path or leaves it out, when an element
    names lines of a file that is one element, or none of a file cut into hunks, when two elements
    name a file that is one element, when a range lies outside its file or two ranges overlap, when a
    deletion of the same revision that blocks an added file is not enabled, and when the file in the
    base release is not the file before the revision.

    With a span the last condition reads: a file in the base release is not that of the older state, on any
    path an element of the span touches, but for a file of the input data without an enabled element. Further
    conditions with ``invalid_manifest`` are: the elements do not all name the same span, it does not lead from the
    older to the newer revision, an element is of a revision outside it, or the elements stand in another order than
    their revisions. An element that does not fit because a change of an earlier revision is not enabled is refused
    with ``elements_not_applicable``.

    A :class:`UsageError` of ``files_of`` passes: the history at hand is cut off.
    """
    if not any(change["realisation"]["type"] == REVISION_ELEMENT for change in enabled):
        return {}
    _check_elements(enabled, source)
    if any("span" in change["realisation"] for change in enabled):
        return _span_contents(enabled, source, files_of, read_base)
    revision = enabled[0]["realisation"]["revision"]
    others = [change for change in enabled if change["realisation"]["revision"] != revision]
    if others:
        raise _invalid(f"The enabled elements are of more than one revision; the first is of {revision}.", others)
    try:
        files = files_of(revision)
    except Rejection as rejection:
        raise _invalid(f"The files of the revision {revision} cannot be read: {rejection.message}", enabled) from None
    if files.revision != revision:
        raise _invalid(f"The elements name the revision {revision!r}, not its full identifier {files.revision}.",
                       enabled)
    contents = {}
    for file, changes, content in _by_file(files, enabled):
        if read_base(file.path) != file.before:
            raise _invalid(f"The file {file.path} of the base release is not the file before the revision "
                           f"{files.before}: the elements apply to that state only.", changes)
        contents[file.path] = content
    return contents


# --- the comparison of two files ------------------------------------------------------


def _by_rows(columns: list[bytes]) -> tuple[int, Callable[[int, bytes], int]]:
    """The comparison of some rows with ``columns``, one row after the other: the state before the first row, and the
    function that gives the state after one more.

    The bit ``j`` of a state is 0 where the longest common part of the rows so far and the columns up to ``j``
    is longer than without the column ``j`` (the bit-parallel form of the usual table).
    """
    places: dict[bytes, list[int]] = {}
    for j, line in enumerate(columns):
        places.setdefault(line, []).append(j)
    full = (1 << len(columns)) - 1

    @lru_cache(maxsize=1024)
    def mask(line: bytes) -> int:
        return sum(1 << j for j in places.get(line, ()))

    def grown(state: int, line: bytes) -> int:
        same = state & mask(line)
        return (state + same | state - same) & full

    return full, grown


def _shared(rows: list[bytes], columns: list[bytes]) -> int:
    """How many lines a shortest comparison of ``rows`` with ``columns`` pairs."""
    full, grown = _by_rows(columns)
    return (full ^ reduce(grown, rows, full)).bit_count()


def _outer_pairs(rows: list[bytes], columns: list[bytes]) -> Iterator[tuple[int, int]]:
    """The pairs of one shortest comparison of ``rows`` with ``columns``: of the one that, read from the end, leaves
    out a line of ``columns`` before a line of ``rows`` wherever the two are open.

    Every ``step``-th state is kept and those between are worked out a second time, so a large file whose lines are
    sorted anew needs a few megabytes and not the square of its lines.
    """
    full, grown = _by_rows(columns)
    step = isqrt(len(rows)) + 1
    kept = list(islice(accumulate(rows, grown, initial=full), 0, None, step))
    j = len(columns)
    for number in reversed(range(len(kept))):
        first = number * step
        states = list(accumulate(rows[first:first + step], grown, initial=kept[number]))
        for i in range(first + len(states) - 1, first, -1):  # ``i`` rows and ``j`` columns are left
            j = (~states[i - first] & (1 << j) - 1).bit_length()  # without the columns the common part does not need
            if j and rows[i - 1] == columns[j - 1]:
                j -= 1
                yield i - 1, j


class _Comparison:
    """The shortest comparisons of two files: those that remove and add the fewest lines, so they pair the most.

    They are paths through one grid that lie between two outer ones. ``outer`` are these two, each as its pairs of a
    line of ``before`` and one of ``after``, by their numbers. ``unchanged`` are the lines that the change from the
    one file to the other leaves unchanged, in their order: those that every shortest comparison pairs. What both
    outer ones pair, every one pairs.
    """

    def __init__(self, before: list[bytes], after: list[bytes]):
        self.before, self.after = before, after
        common = set(before) & set(after)  # a line that stands in one file only is in no pair
        rows, columns = ([number for number, line in enumerate(lines) if line in common] for lines in (before, after))
        old, new = [before[number] for number in rows], [after[number] for number in columns]
        if old == new:
            self.outer = (set(zip(rows, columns)),) * 2
        else:
            self.outer = ({(rows[i], columns[j]) for i, j in _outer_pairs(old, new)},
                          {(rows[i], columns[j]) for j, i in _outer_pairs(new, old)})
        self.unchanged = sorted(self.outer[0] & self.outer[1])

    @cached_property
    def paired(self) -> tuple[set[int], set[int]]:
        """The lines of ``before`` and those of ``after`` that both outer comparisons pair, with whatever line."""
        return tuple(set.intersection(*({pair[side] for pair in pairs} for pairs in self.outer)) for side in (0, 1))

    def pairs_elsewhere(self, i: int, j: int) -> bool:
        """Whether every shortest comparison pairs the line ``i`` of ``before`` with another line than the equal line
        ``j`` of ``after``, or every one pairs the line ``j`` with another line than the line ``i``. It need not be the
        same line each time.

        The outer comparisons settle it when one of them pairs the two, or when each of the two lines is left out by
        one of them. Otherwise one between them may still pair the two or leave a line out: it does when as many lines
        can be paired in this way.
        """
        rows, columns = self.paired
        if any((i, j) in pairs for pairs in self.outer) or i not in rows and j not in columns:
            return False
        before, after, most = self.before, self.after, len(self.outer[0])
        if _shared(before[:i], after[:j]) + 1 + _shared(before[i + 1:], after[j + 1:]) == most:
            return False
        return (i in rows and _shared(before[:i] + before[i + 1:], after) < most
                or j in columns and _shared(before, after[:j] + after[j + 1:]) < most)


def _difference(before: list[bytes], after: list[bytes]) -> tuple[int, int, list[bytes]]:
    """The difference of two files as one hunk without lines around it: the number of its first line, how many lines
    it takes away, and the lines it puts in."""
    size = min(len(before), len(after))
    above = next((number for number in range(size) if before[number] != after[number]), size)
    below = next((number for number in range(size - above) if before[-1 - number] != after[-1 - number]), size - above)
    return above, len(before) - above - below, after[above:len(after) - below]


# --- the state of elements of several revisions ------------------------------------------


class _Line:
    """A line of a file. When the file of the history and that of the state hold the same line, it is one object in
    both. ``next`` is the line after it in the state, ``None`` when the state does not hold the line."""

    __slots__ = ("text", "next")

    def __init__(self, text: bytes):
        self.text = text
        self.next: _Line | None = None


def _join(lines: list[_Line]) -> None:
    """The state holds the lines side by side."""
    for line, following in pairwise(lines):
        line.next = following


def _texts(lines: list[_Line]) -> list[bytes]:
    return [line.text for line in lines]


def _framed(content: bytes | None) -> list[bytes]:
    """The lines of a file between two empty ones that stand for its start and its end; no line of a file is empty."""
    return [b"", *_lines(content or b""), b""]


def _compare(lines: list[_Line], start: int, count: int, new: list[bytes]) -> tuple[int, _Comparison]:
    """Compare the file ``lines``, with its start and its end, with the file that has the lines ``new`` in the place of
    ``count`` of its lines, the first of which has the number ``start``. Only a window around this place is compared:
    the result is the number of its first line and its comparison.

    When the first and the last line of the window are unchanged, every shortest comparison of the two files pairs
    each line outside the window with the one at its place, and inside it is one of the window. A comparison that
    pairs the line above the window with a line in it has to do without the pair of the two first lines, which every
    shortest one holds; so for the line below, and then for the lines further out. The window of the whole file ends
    with the start and the end of the file, so the search for one comes to an end.
    """
    width = isqrt(count + len(new)) + 1  # a wide window for a long hunk, which is then seldom compared twice
    while True:
        top, bottom = max(start - width, 0), min(start + count + width, len(lines))
        before = _texts(lines[top:bottom])
        comparison = _Comparison(before, before[:start - top] + new + before[start - top + count:])
        unchanged = comparison.unchanged
        if unchanged and unchanged[0] == (0, 0) and unchanged[-1] == (len(before) - 1, len(comparison.after) - 1):
            return top, comparison
        width *= 2


class _Places:
    """The places of the lines before a revision, in the file of the state and in that of the history, each with its
    start and its end: which of them are open."""

    def __init__(self, state: list[_Line], history: list[_Line]):
        self.state = state
        numbers = {line: number for number, line in enumerate(state)}
        self.numbers = {line: (numbers[line], number) for number, line in enumerate(history) if line in numbers}
        before, after = _texts(state), _texts(history)
        self.times = Counter(before + after)
        self.difference = _difference(before, after)

    @cached_property
    def comparison(self) -> tuple[int, _Comparison]:
        return _compare(self.state, *self.difference)

    def is_open(self, line: _Line) -> bool:
        """Whether every shortest comparison of the two files pairs the line in the file of the state with another line
        of the file of the history, or every one the line in the file of the history with another line of the file of
        the state. It need not be the same line each time.

        Most lines need no comparison. A line that a hunk of the revision has put in stands in neither file. A text
        that stands once in each file is paired with itself or not at all. A line above every difference or below
        every one, at the same place in both files, is paired with itself by one of the comparisons.
        """
        if line not in self.numbers or self.times[line.text] == 2:
            return False
        (old, new), (start, count, lines) = self.numbers[line], self.difference
        if old == new < start or old - count == new - len(lines) >= start:
            return False
        top, comparison = self.comparison
        if min(old, new) < top or old - top >= len(comparison.before) or new - top >= len(comparison.after):
            return True  # a line outside the window is always paired with the one at its place, which is another one
        return comparison.pairs_elsewhere(old - top, new - top)


class _StateFile:
    """A file as the history holds it after one change after the other, and as the state holds it beside.

    ``lines`` is the file of the history with its start and its end. The state is the chain that ``next`` leads
    through, from the start to the end, which is its own ``next``; it is no chain when the state holds no such file.
    """

    def __init__(self, content: bytes | None):
        self.hold(content)

    def hold(self, content: bytes | None) -> None:
        """The history and the state both hold the file ``content``, or no such file."""
        self.lines = [_Line(text) for text in _framed(content)]
        if content is not None:
            _join(self.lines)
            self.lines[-1].next = self.lines[-1]

    @property
    def state(self) -> list[_Line]:
        """The lines of the file of the state with its start and its end, none when the state holds no such file."""
        lines, line = [], self.lines[0]
        while line.next is not None:
            lines.append(line)
            if line.next is line:
                break
            line = line.next
        return lines

    @property
    def content(self) -> bytes | None:
        """The file of the state, ``None`` when it holds none."""
        state = self.state
        return b"".join(line.text for line in state) if state else None

    def leave_out(self, content: bytes | None) -> None:
        """The history goes on to the file ``content``, and the state stays.

        An unchanged line is still the line it was; every other one is a line the state does not hold. Where the
        history has again, between two lines that the state holds too, every line that the state holds there, the
        changes left out have given these lines back, and they count as unchanged. So does every line, at its place,
        when the two files are the same as a whole, also when only an enabled hunk has made them so.
        """
        before, after, state = _texts(self.lines), _framed(content), self.state
        if _texts(state) == after:
            self.lines = state
            return
        if before == after:
            return
        top, comparison = _compare(self.lines, *_difference(before, after))
        lines = [_Line(text) for text in comparison.after]
        for old, new in comparison.unchanged:
            lines[new] = self.lines[top + old]
        lines = [*self.lines[:top], *lines, *self.lines[top + len(comparison.before):]]
        places = {line: number for number, line in enumerate(state)}
        for above, below in pairwise([number for number, line in enumerate(lines) if line in places]):
            if below - above > 1:
                between = state[places[lines[above]] + 1:places[lines[below]]]
                if _texts(between) == after[above + 1:below]:
                    lines[above + 1:below] = between
        self.lines = lines

    def put(self, start: int, count: int, new: list[bytes], places: _Places) -> bool:
        """Put the lines ``new`` in the place of ``count`` lines of the history, the first of which has the number
        ``start``, in the history and in the state. ``False``, and nothing is changed, when the state does not hold
        the compared lines side by side or when the place of one of them is open. ``places`` are those before the
        revision.
        """
        top, comparison = _compare(self.lines, start, count, new)
        gaps = [(above, below) for above, below in pairwise(comparison.unchanged)
                if (below[0] - above[0], below[1] - above[1]) != (1, 1)]
        if not gaps:
            return True  # the new lines are those that stand there
        (old_above, new_above), (old_below, new_below) = gaps[0][0], gaps[-1][1]
        compared = self.lines[top + old_above:top + old_below + 1]
        if any(line.next is not following for line, following in pairwise(compared)):
            return False
        if any(map(places.is_open, compared)):
            return False
        lines = [_Line(text) for text in comparison.after[new_above + 1:new_below]]
        _join([compared[0], *lines, compared[-1]])
        self.lines[top + old_above + 1:top + old_below] = lines
        return True


def _span_of(enabled: list[dict], source: str) -> dict[str, str]:
    """The span that all enabled elements name."""
    span = next(change["realisation"]["span"] for change in enabled if "span" in change["realisation"])
    others = [change for change in enabled if change["realisation"].get("span") != span]
    if others:
        raise _invalid("The enabled elements do not all name the same span.", others)
    if span["source"] != source:
        raise _invalid(f"The span names the history source {span['source']!r}, the elements name {source}.", enabled)
    return span


def _revisions(span: dict[str, str], enabled: list[dict],
               files_of: Callable[[str], RevisionFiles]) -> dict[str, RevisionFiles]:
    """What each revision of the span changes, by its identifier, in the order of the history. It is read from the
    newer end back to the older one, each revision naming the one before it."""
    revisions: dict[str, RevisionFiles] = {}
    name = span["to"]
    while name != span["from"]:
        if name in revisions:
            raise RuntimeError(f"the engine returns the revision {name} as one before itself")
        try:
            files = files_of(name)
        except Rejection as rejection:
            raise _invalid(f"The span does not lead from the revision {span['from']!r} to {span['to']!r}: "
                           f"{rejection.message}", enabled) from None
        if files.revision != name:
            raise _invalid(f"The span names the revision {name!r}, not its full identifier {files.revision}.", enabled)
        revisions[name] = files
        name = files.before
    return dict(reversed(revisions.items()))


def _check_order(span: dict[str, str], enabled: list[dict], revisions: Iterable[str]) -> None:
    """The enabled elements are of revisions of the span and stand in the order of the history."""
    places = {revision: number for number, revision in enumerate(revisions)}
    outside = [change for change in enabled if change["realisation"]["revision"] not in places]
    if outside:
        raise _invalid(f"The revision {outside[0]['realisation']['revision']!r} of the element does not stand in the "
                       f"span, after {span['from']} up to {span['to']}.", outside)
    numbers = [places[change["realisation"]["revision"]] for change in enabled]
    late = [change for change, number, latest in zip(enabled, numbers, accumulate(numbers, max)) if number < latest]
    if late:
        raise _invalid("The element stands after one of a later revision; the elements of a span stand in the order "
                       "of the history.", late)


def _older_files(span: dict[str, str], enabled: list[dict], revisions: Iterable[RevisionFiles],
                 read_base: Callable[[str], bytes | None]) -> dict[str, bytes | None]:
    """The content of each file of the older state that an element of the span touches, enabled or not, once the base
    release holds the same ones.

    A file of the input data may be another one as long as no element of that file is enabled.
    """
    changes_of: dict[str, list[dict]] = {}
    for change in enabled:
        changes_of.setdefault(change["realisation"]["path"], []).append(change)
    older: dict[str, bytes | None] = {}
    classes: dict[str, set[str]] = {}
    for files in revisions:
        for file in files.files:
            older.setdefault(file.path, file.before)
            if file.before != file.after or file.path in changes_of:
                classes.setdefault(file.path, set()).add(file.change_class)
    for path in sorted(classes):
        if (path in changes_of or classes[path] != {"data"}) and read_base(path) != older[path]:
            raise _invalid(f"The file {path!r} of the base release is not that of the revision {span['from']}: the "
                           "elements of the span apply to that state only.", changes_of.get(path, []))
    return older


def _misfit(change: dict, reason: str) -> Rejection:
    return Rejection(NOT_APPLICABLE, "The element does not fit, because a change of an earlier revision is not "
                     f"enabled: {reason}", change_ids=[change["id"]])


def _apply(revision: str, file: ChangedFile, changes: list[dict], state_file: _StateFile) -> None:
    """Apply the enabled elements of one file of a revision to the file of the state, in the order of their lines."""
    if "old" not in changes[0]["realisation"]:
        if state_file.content != file.before:
            raise _misfit(changes[0], f"the file {file.path!r} is not the one before the revision {revision}, for "
                          "which the element stands as a whole.")
        state_file.hold(file.after)
        return
    after, shift = _lines(file.after), 0
    hunks = [(*(_read_range(change["realisation"][member]) for member in RANGES), change) for change in changes]
    hunks.sort(key=lambda hunk: hunk[:2])
    if state_file.content is None:
        raise _misfit(hunks[0][2], f"there is no file {file.path!r}, of which the revision {revision} changes lines.")
    places = _Places(state_file.state, state_file.lines)
    for old, new, change in hunks:
        if not state_file.put(old.start + shift, old.count, new.of(after), places):
            raise _misfit(change, f"in the file {file.path!r} it changed a line that the revision {revision} changes, "
                          "or one beside it, or equal lines leave open whether it did.")
        shift += new.count - old.count


def _span_contents(enabled: list[dict], source: str, files_of: Callable[[str], RevisionFiles],
                   read_base: Callable[[str], bytes | None]) -> dict[str, bytes | None]:
    """The result of :func:`subset_contents` for elements that name a span.

    The checks stand in the order of ``contracts/v3/changes.md``: the span, its revisions and the order of the
    elements, each element against its own revision, the base release, and last whether each element fits.
    """
    span = _span_of(enabled, source)
    revisions = _revisions(span, enabled, files_of)
    _check_order(span, enabled, revisions)
    changes_of: dict[str, list[dict]] = {}
    for change in enabled:
        changes_of.setdefault(change["realisation"]["revision"], []).append(change)
    touched = {revision: [(file, changes) for file, changes, _ in _by_file(revisions[revision], own)]
               for revision, own in changes_of.items()}
    older = _older_files(span, enabled, revisions.values(), read_base)

    paths = dict.fromkeys(change["realisation"]["path"] for change in enabled)
    state = {path: _StateFile(older[path]) for path in paths}
    named = {path for files in revisions.values() for path in (*files.left_out, *(f.path for f in files.files))}

    def blocking(path: str, deleted: set[str]) -> str | None:
        """A file of the state in the place of the file ``path``: at a folder of the path or below the path. The
        deletions of the same revision that block the path and that the split holds are enabled, and what they delete
        is out of the way."""
        folders = path.split("/")[:-1]
        others = {"/".join(folders[:depth]) for depth in range(1, len(folders) + 1)}
        others |= {other for other in named if other.startswith(f"{path}/")}
        return next((other for other in sorted(others - deleted)
                     if (state[other].content if other in state else read_base(other)) is not None), None)

    for revision, files in revisions.items():
        own_files = [file for file in files.files if file.path in state]
        for file in own_files:
            state[file.path].leave_out(file.before)  # a change since the file was last read that has no element
        for file, changes in touched.get(revision, []):
            _apply(revision, file, changes, state[file.path])
            if file.before is None:
                other = blocking(file.path, {f.path for f in files.files if f.after is None})
                if other is not None:
                    raise _misfit(changes[0], f"the file {other!r} stands in the place of the file {file.path!r}, "
                                  f"which the revision {revision} adds.")
        for file in own_files:
            state[file.path].leave_out(file.after)
    contents = {path: state_file.content for path, state_file in state.items()}
    # A deleted file stands first, so that its place is free for an added one; what neither state holds is left out.
    return {path: contents[path] for path in sorted(contents, key=lambda path: contents[path] is not None)
            if contents[path] is not None or older[path] is not None}
