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
"""
from __future__ import annotations

import io
import re
from difflib import SequenceMatcher
from typing import Callable, Iterable, NamedTuple

from .protocol import ChangedFile, Rejection, RevisionFiles, UsageError

REVISION_ELEMENT = "revision_element"
CONTEXT_LINES = 3
CONTROL_CHARACTER = re.compile(r"[\x00-\x1f]")  # what the schema of an id forbids
RANGES = ("old", "new")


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
    unknown = sorted(set(realisation) - {"type", "source", "revision", "path", *RANGES})
    if unknown:
        raise _invalid(f"The element holds the member {unknown[0]!r}, which an element does not have.", [change])


def _one_revision(enabled: list[dict], source: str) -> str:
    """The revision the enabled changes are elements of, all of one revision of the history ``source``."""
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
    revision = enabled[0]["realisation"]["revision"]
    others = [change for change in enabled if change["realisation"]["revision"] != revision]
    if others:
        raise _invalid(f"The enabled elements are of more than one revision; the first is of {revision}.", others)
    return revision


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


def subset_contents(enabled: list[dict], source: str, files_of: Callable[[str], RevisionFiles],
                    read_base: Callable[[str], bytes | None]) -> dict[str, bytes | None]:
    """The content of each file the enabled elements touch, by path; ``None`` for a file they delete.

    ``enabled`` are the enabled changes of a run in application order; without an element among them
    the result is empty. ``source`` is the kind of history of the engine, ``files_of`` gives the
    :class:`RevisionFiles` of a revision for the stage of the run, and ``read_base`` the content of a
    path in the base release that the run computes from, ``None`` when the release has no such file.
    Every other file of the state is that of the base release. Nothing is written.

    Raises a :class:`Rejection` that names the changes concerned: with ``unsupported_realisation``
    for an element of another history source, else with ``invalid_manifest``: when a change of
    another type or elements of two revisions are enabled, when a member of an element is missing,
    of another type, or unknown, when the history does not hold the revision by its full
    identifier, when the revision does not touch the path or leaves it out, when an element names
    lines of a file that is one element, or none of a file cut into hunks, when a range lies
    outside its file or two ranges overlap, when a deletion that blocks an added file is not enabled,
    and when the file in the base release is not the file before the revision. A :class:`UsageError`
    of ``files_of`` passes: the history at hand is cut off.
    """
    if not any(change["realisation"]["type"] == REVISION_ELEMENT for change in enabled):
        return {}
    revision = _one_revision(enabled, source)
    try:
        files = files_of(revision)
    except Rejection as rejection:
        raise _invalid(f"The files of the revision {revision} cannot be read: {rejection.message}", enabled) from None
    if files.revision != revision:
        raise _invalid(f"The elements name the revision {revision!r}, not its full identifier {files.revision}.",
                       enabled)
    by_path = {file.path: file for file in files.files}
    changes_of: dict[str, list[dict]] = {}
    for change in enabled:
        path = change["realisation"]["path"]
        if path not in by_path:
            reason = "leaves out" if path in files.left_out else "does not touch"
            raise _invalid(f"The element names the path {path!r}, which the split of the revision {reason}.", [change])
        changes_of.setdefault(path, []).append(change)
    contents = {}
    for path, changes in changes_of.items():
        file = by_path[path]
        contents[path] = _content(file, changes)
        if file.before is None:
            absent = [f.path for f in _blocking_deletions(file, files.files) if f.path not in changes_of]
            if absent:
                raise _invalid(f"The element adds the file {path}, but no enabled element deletes {absent[0]}, which "
                               "stands in its place.", changes)
        if read_base(path) != file.before:
            raise _invalid(f"The file {path} of the base release is not the file before the revision {files.before}: "
                           "the elements apply to that state only.", changes)
    return contents
