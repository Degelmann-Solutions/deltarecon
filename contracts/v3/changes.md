# Changes contract

Version 3 of the stage contracts, see [README.md](README.md). The changes
contract fixes how the differences between two releases of a stage are listed as
individually switchable changes, and which combinations a run may enable.

Schema: [schemas/changes.schema.json](schemas/changes.schema.json).

## Change manifest

A change manifest lists the changes that can be applied on top of one base release:

```json
{
  "document": "change_manifest",
  "contract_version": "3.7",
  "stage": "liability_cashflow",
  "manifest_id": "changes-n-to-n1",
  "base_release": "N",
  "changes": [ ]
}
```

| Member | Meaning |
|---|---|
| `manifest_id` | The identifier of the manifest. It is opaque. |
| `base_release` | The label of the release the changes apply to. |
| `changes` | The change entries, in application order. |

A manifest is written by an author or derived from a revision history, see
[Derived manifest](#derived-manifest). A derived manifest carries the further
member `history`.

The base release with no change enabled is the old release. Every combination
of changes that the combination rules allow is a release state a run can be
asked for. The elements of several revisions are the exception: a combination of
them may not fit and is then refused, see
[Elements of several revisions](#elements-of-several-revisions). The manifest
does not single out one of the states: the caller names the combination that is
the new release by enabling it in the run request.

## Change entry

```json
{
  "id": "chg-claim-expense-rule",
  "class": "code",
  "description": "Read the claim expense per death from the parameter claim_expense instead of the constant 250.",
  "prerequisites": ["chg-claim-expense-parameter"],
  "conflicts": [],
  "realisation": { "type": "text_patch", "format": "unified_diff", "artifact": { "path": "patches/chg-claim-expense-rule.patch", "sha256": "…" } }
}
```

| Member | Meaning |
|---|---|
| `id` | The identifier of the change. It is opaque and unique within the manifest. |
| `class` | `data`, `parameter`, or `code`: what the change alters, as one value or as a list of distinct values. In an authored manifest the author declares it. In a derived manifest it follows from the paths the revision touches, by a mapping the engine declares. |
| `description` | What the change does, for a person. |
| `prerequisites` | The ids of the changes that must be enabled with this one. |
| `conflicts` | The ids of the changes that must not be enabled with this one. |
| `realisation` | How the engine applies the change, see below. |

Classes:

| Class | Alters |
|---|---|
| `data` | Input data of the stage, for example a model point record. |
| `parameter` | A parameter of the parameter inventory, see [compare.md](compare.md#parameter-model). |
| `code` | The calculation logic of the stage. |

A change with a list of classes alters all of them. `"code"` and `["code"]`
say the same. The order of the list carries no meaning to a reader.

Schema assertions: every member is present; `prerequisites` and `conflicts` may
be empty and hold no id twice; a list in `class` holds no class twice. A
manifest without the member `history` holds at least one change, none of its
changes has an empty list in `class`, and none is realised as a `revision`. For a manifest with `history`, see
[Derived manifest](#derived-manifest).

Manifest rules, checked by every reader of a manifest. A manifest that breaks
one is rejected with `invalid_manifest`:

1. No two changes have the same id.
2. Every id in `prerequisites` and `conflicts` is the id of another change of
   the same manifest. A change names itself in neither list.
3. No id is in both lists of one change.
4. Every prerequisite of a change stands before that change in `changes`. This
   also excludes cycles.
5. No change conflicts with one of its own prerequisites, directly or through
   their prerequisites.

## Combination rules

A run request enables a set of changes by id, see [run.md](run.md#run-request).
The engine accepts the set only if all of these hold:

6. Every enabled id is the id of a change in the referenced manifest. Otherwise
   the engine rejects with `unknown_change`.
7. The stage of the manifest is the stage of the request; otherwise the engine
   rejects with `stage_mismatch`. `base_release` is the label of the release in
   the request; otherwise the engine rejects with `invalid_manifest`.
8. **Prerequisites.** For every enabled change, all its prerequisites are
   enabled. Otherwise the engine rejects with `unmet_prerequisite`.
9. **Conflicts.** No enabled change names another enabled change in
   `conflicts`. A conflict holds in both directions, whichever of the two changes
   declares it. Otherwise the engine rejects with `change_conflict`.
10. **Order.** The engine applies the enabled changes in the order of the
    manifest. The order of the ids in the request carries no meaning. For
    changes of the type `revision` the engine applies nothing in sequence: it
    restores the state after the last enabled revision in that order, see
    [Revision profile](#revision-profile).
11. The engine can realise every enabled change. Otherwise it rejects with
    `unsupported_realisation`.

A rejected combination is not run, in whole or in part. The diagnostic names the
changes concerned in `change_ids`.

The empty set is always valid and needs no manifest.

Two changes that the manifest declares neither prerequisite nor conflicting are
independent: each must be applicable with and without the other, and the result
must not depend on which was applied first. The author of the manifest is
responsible for this. Where it does not hold, the author declares a prerequisite
or a conflict. The elements of several revisions are the exception: an element
may need an earlier one that it does not name, and the engine refuses a
selection that does not fit, see
[Elements of several revisions](#elements-of-several-revisions).

If an engine can switch changes only in bundles, a bundle is one change entry.
The analysis then cannot separate the changes inside a bundle.

## Realisation

The realisation says how an engine applies the change. It is a typed, extensible
member: `type` names the realisation type, and the other members depend on it.

- Version 3 defines three types. `text_patch`, described below, is the reference
  profile. `revision` realises a change as one revision of a versioned model
  state, see [Revision profile](#revision-profile). `revision_element`, since
  3.4, realises a change as a part of one revision, see
  [Revision-element profile](#revision-element-profile). No engine is required
  to support any of them.
- An engine with another mechanism declares its own type name and its own
  members, for example a named switch inside the engine:

  ```json
  { "type": "engine_switch", "switch": "RC-2041" }
  ```

  The schema accepts any type name that matches `^[a-z][a-z0-9_]*$`, with any
  further members. Only the types `text_patch` and `revision`, and in a
  document of 3.4, 3.5, 3.6, or 3.7 the type `revision_element`, have a closed
  shape. A document of 3.0 to 3.3 keeps `revision_element` open, as a type an
  engine declares.
- A realisation member that points to a stored file uses an artifact reference
  with a byte hash, see [README.md](README.md#artifact-references-and-byte-hashes).
- Everything outside `realisation` is engine-neutral. A reader that cannot apply
  a change can still read its id, class, description, prerequisites, and conflicts.

## Text-patch reference profile

The type `text_patch` realises a change as one patch file against a release that
is stored as text files in a folder.

```json
{ "type": "text_patch", "format": "unified_diff", "artifact": { "path": "patches/chg-lapse-year-1-down.patch", "sha256": "…" } }
```

```
--- lapse_table.csv
+++ lapse_table.csv
@@ -1,5 +1,5 @@
 policy_year,lapse_rate
-1,0.06
+1,0.05
 2,0.04
 3,0.04
 4,0.03
```

- `format` is `unified_diff`, the only format of version 3.
- The patch file is UTF-8 with line feeds. It may change several files.
- File names in the patch headers are relative to the root folder of the
  release, with forward slashes, and are used as written.
- A patch only changes existing text files. It creates, deletes, and renames none.
- The enabled patches are applied in manifest order to a copy of the base
  release. The base release itself is never altered.
- A hunk applies only where its context lines and removed lines match exactly.
  A shifted line number is allowed; an inexact match is not. If a hunk of an
  enabled patch does not apply, the engine rejects the request with
  `invalid_manifest` and runs nothing.
- The class of a text patch is the declared class. A patch to a data file is a
  `data` change, a patch to a parameter table a `parameter` change, and a patch
  to calculation logic a `code` change. One change has one class; a patch that
  would need two is split into two changes linked by a prerequisite.

## Revision profile

The type `revision` realises a change as one revision of a versioned model
state. The engine restores the state after that revision itself.

```json
{ "type": "revision", "source": "git", "revision": "9f2c41d07b6e5a3c8d1f0e2b4a6c8e0f1a3b5c7d" }
```

- `source` names the kind of history: a lower-case identifier (a lower-case
  letter, then lower-case letters, digits, and underscores). The pack defines
  `git`, whose main line is the chain of first parents, see
  [Derived manifest](#derived-manifest). An engine that names another source
  defines that source and the main line of its history. A writer of 3.0, 3.1,
  or 3.2 writes only `git`.
- `source` is a descriptive statement for a reader without the engine: it says
  how the identifiers of `revision`, and of `from` and `to` in `history`, are
  read and which main-line rule applied. Only the engine interprets it; the
  core checks only that a manifest names one source throughout.
- `revision` is the full identifier of the revision in that history. It is
  opaque to every reader but the engine.
- An engine realises revisions of its own source only. An enabled revision
  whose `source` is not the engine's is a change the engine cannot realise:
  it rejects with `unsupported_realisation` by rule 11.
- A change of this type stands only in a manifest with `history`, see
  [Derived manifest](#derived-manifest). There each change names the change
  before it as its only prerequisite, so by rule 8 a change of this type is
  enabled only together with all changes before it: the enabled set is a prefix
  of the manifest. A set that skips a revision is rejected with
  `unmet_prerequisite`. Revisions and text patches never stand in one manifest.
- The state of a prefix is the state after its last revision. The state of the
  empty prefix is the base release, the release of the request.
- The engine applies nothing in sequence; it restores the last revision.
- A revision is never split. It carries every class it touches, so `class` may
  be a list. In a derived manifest a revision that touches nothing the engine
  maps to a class has the empty list. The parts of one revision are changes of
  the type `revision_element`, see
  [Revision-element profile](#revision-element-profile).

A revision fixes the kinds of release reference the engine declares in
`determines`, see [Derived manifest](#derived-manifest). By default the state
of a prefix takes all of them from its last revision. The request may name
kinds in `changes.hold`, see [run.md](run.md#run-request): the engine then takes
these kinds from the release of the request instead, and the effect of the
revisions on them is not part of the state. An engine declares which kinds it
can hold. The walk of [localise.md](localise.md#held-and-moving-kinds) holds an
input both results were calculated on.

Reader rule for the engine, after the combination rules:

12. **Held kinds.** Every kind in `changes.hold` is a kind the engine can hold,
    and at least one change of the type `revision` is enabled. Otherwise the
    engine rejects with `invalid_hold`.

Schema assertions: the realisation holds `type`, `source`, and `revision` and
no other member; a manifest without `history` holds no change of this type.

## Derived manifest

A manifest can be derived from the history between two revisions instead of
being written by an author. The two revisions are those of two results: the
release identities of two run records name them. Neither result may be that of
a [target-only run](run.md#target-only-run), whose request names a target: such
a record is refused with `target_only_record`, and no manifest is derived.

```json
{
  "document": "change_manifest",
  "contract_version": "3.7",
  "stage": "liability_cashflow",
  "manifest_id": "history-41ab…-9f2c…",
  "base_release": "N",
  "history": {
    "source": "git",
    "from": "41ab…",
    "to": "9f2c…",
    "determines": ["code_state", "input_data", "parameter_set"],
    "remainder": [
      {
        "kind": "engine_version",
        "from": [ { "kind": "engine_version", "value": "12.4.1" } ],
        "to": [ { "kind": "engine_version", "value": "12.5.0" } ]
      }
    ]
  },
  "changes": [ "…" ]
}
```

The block leaves the change entries out: `"…"` stands for one entry per
revision after `41ab…` up to `9f2c…`. `changes` is empty only when `from` and
`to` are one revision.

The changes:

- The main line is that of the source of `history`.
- The older revision must lie on the main line of the newer one. Otherwise the
  manifest cannot be derived and the reader reports `unrelated_revisions`. This
  also holds when the two revisions are given in the wrong order.
- The changes are the revisions on the main line after the older revision, up
  to and including the newer one, in the order of the history. The older
  revision itself is the base release and is no change.
- In a history of the source `git` the main line of a revision is the chain of
  first parents. A branch that was merged is one change: the merge. The
  analysis cannot separate the revisions inside it. A revision that is an
  ancestor of the newer one only through a merged branch does not lie on its
  main line.
- In a history of another source the engine that names it defines the main
  line.
- Each change names the change before it as its only prerequisite; the first
  names none. `conflicts` is empty. By rule 8 the enabled set of a run is then a
  prefix of the manifest.
- `id` is the identifier of the revision and `description` its log message,
  whole and without the line breaks at its end. A message that is empty is
  replaced by the identifier, and bytes that are not UTF-8 by U+FFFD. The
  message is the author's claim, not a finding.
- `realisation` has the type `revision`, with the `source` of `history` and the
  identifier of the revision.
- `class` is always a list, in the order `data`, `parameter`, `code`. It holds
  the class of every path the revision adds, removes, or alters against the
  revision before it on the main line; for a merge that is its first parent. A
  file that is moved counts with its old and its new path. The engine declares
  the mapping from paths to classes.
- When both results name one revision, the manifest holds no change.
- `base_release` is the label of the release of the older result.
- `manifest_id` is `history-<from>-<to>`, with the two identifiers of
  `history` in full.

A reader of a manifest with `history` checks the chain as well as rules 1 to 5:
each change names the change before it as its only prerequisite and the first
names none; the realisation of each change names its own `id` and the `source`
of `history`; the last change is the revision `to`; and the manifest holds no
change only when `from` and `to` are one revision. A manifest that breaks one
of these is rejected with `invalid_manifest`.

The member `history`:

| Member | Meaning |
|---|---|
| `source` | The kind of history, as in the revision profile: `git`, or a source the engine names and whose main line it defines. |
| `from` | The identifier of the older revision. |
| `to` | The identifier of the newer revision. |
| `determines` | The kinds of release reference a revision fixes, ordered by name. The engine declares them. References of other kinds come from the caller and stay the same for every state. |
| `remainder` | The kinds of release reference that a revision does not fix and that differ between the two results, ordered by kind. They are named, not attributed. |

An entry of `remainder` holds `kind`, `from`, and `to`. `from` lists the
complete references of that kind in the release identity of the older result
and `to` those of the newer one, each ordered by `value`, then by the byte
hash of the artifact, then by the path of the artifact; a reference without an
artifact stands before one with the same value. A list is empty when the identity holds no reference of
the kind. A kind is in the remainder when no revision fixes it and the two
lists differ.

A writer yields the same manifest for the same two results, byte for byte: it
orders every list as stated here and writes no timestamp and no path. The
changes depend on the two revisions alone. `base_release` and `remainder` come
from the two results.

A caller may supply several sets of references that a revision does not fix,
each valid from a named revision. The revision at the boundary and the change
of the set are one change. Version 3 allows this and does not yet fix its
form: no member of a manifest names such a set or the revision it is valid
from, and no reference implementation exists.

There is no document for a manifest that cannot be derived. The reader reports
the diagnostic. Beside `unrelated_revisions`, two results that name different
stages are refused with `stage_mismatch`, and a revision that the history at
hand does not hold with `unknown_reference`.

Schema assertions for a manifest with `history`: `changes` may be empty; every
change has a list in `class`, at most one prerequisite, no conflict, and a
realisation of the type `revision`; `determines` holds no kind twice.

## Revision-element profile

The type `revision_element`, defined since 3.4, realises a change as a part of
one revision of a versioned model state: one hunk of a file, or a whole file.
The engine applies the enabled parts to the files of the release of the
request. Under 3.3 an engine could declare the type as one of its own; 3.4 fixes
its members and its behaviour as described here.

```json
{ "type": "revision_element", "source": "git", "revision": "9f2c41d07b6e5a3c8d1f0e2b4a6c8e0f1a3b5c7d", "path": "pack/rules.txt", "old": { "start": 10, "count": 7 }, "new": { "start": 10, "count": 8 } }
```

- `source` and `revision` name the revision as in the
  [revision profile](#revision-profile); `revision` is its full identifier.
- `path` is the path of the file, relative to the root of the history, with
  forward slashes.
- `old` names lines of the file before the revision and `new` lines of the file
  after it: the element puts the `new` lines in the place of the `old` ones.
  `start` counts from 1; `count` is 0 only for an empty file, with `start` 1. A
  line ends at a line feed only; a carriage return belongs to its line.
- An element without `old` and `new` stands for the whole file: the file after
  the revision, or its absence when the revision deletes it.
- `span`, since 3.7, stands in every element of a manifest that holds the
  elements of several revisions, see
  [Elements of several revisions](#elements-of-several-revisions). What follows
  here is a manifest of one revision, whose elements have no `span`.
- An element points into the revision and holds no line of it. The engine reads
  the lines from the history.

The elements of a revision. A writer splits one revision into its elements
against the revision before it on the main line, for a merge of `git` its first
parent, and writes them as an authored manifest on the state before the
revision:

- Only the files the engine uses for the stage are split, each with the class
  of its path; a path without a class, and a file whose bytes the revision keeps,
  has no element. A file that is moved is one deleted and one added file.
- An added file, a deleted file, and a file that is not UTF-8 before or after
  the revision are one element each. Every other file has one element per hunk,
  with three lines of context. How the lines are matched is the writer's; one
  writer cuts the same revision in the same way, and another tool may cut a file
  at other lines.
- The elements stand in the order of their files by path, the whole paths,
  `/` included, compared by Unicode code point as the engine gives them,
  without normalization or case folding, and the elements of one file in the
  order of their lines. A deleted file whose path blocks an added one, the file
  `x` and the file `x/y`, stands before it: when its path comes after that of
  the added file, it stands directly before the added file, several such by
  path. The element that adds the file names it as its prerequisite. No element
  names a conflict.
- Each element has one class, that of its path, and a `description` that names
  its path and lines; it quotes no line and no log message. The writer names an
  element `<revision>:<path>:<number in the file>`, counted from 1; the id is
  opaque to a reader, as every id.
- `base_release` is the label of the state before the revision. All elements
  together give the files after the revision, byte for byte.

The state of a set of enabled elements is the release of the request with the
enabled elements applied to its files: the content of a file an element touches
is the file before the revision with the `new` lines of each enabled hunk in
the place of its `old` lines, or the whole file after the revision; every other
file is that of the release. Without an element enabled the state is the
release, the state before the revision; with every element it has the files of
the revision on the paths split.

Reader rule for the engine, after the combination rules:

13. **Elements.** The engine rejects with `unsupported_realisation` an enabled
    element of another history source than its own, and with
    `invalid_manifest`: an element enabled together with a change of another
    type, or with an element of another revision; a member that is missing, of
    another type, or unknown; a revision the history does not hold by its full
    identifier; a path the revision does not touch or that has no element; an
    element that names lines of a file that is one element, or none of a file
    cut into hunks; two enabled elements of a file that is one element; a range
    outside its file, or two ranges of one file that overlap or stand in another
    order before the revision than after it; enabled elements that would put a
    line without a line end inside a file, not at its end; an added file whose
    blocking deletion is not enabled; and a file that is not, in the release of
    the request, the file before the revision. Nothing runs. The rule applies
    when an element is enabled. A run that enables no change is the run of the
    release itself, and nothing compares that release with the state the
    manifest was written on. For elements with a `span` three of these
    conditions differ: that all are of one revision, that a file is the one
    before it, and which deletion an added file needs. Further ones apply, see
    [Elements of several revisions](#elements-of-several-revisions).

Schema assertions for a document of 3.4, 3.5, 3.6, or 3.7: the realisation holds
`type`, `source`, `revision`, and `path`, and `old` and `new` together or
neither; each range holds `start`, at least 1, and `count`, at least 0; in a
document of 3.7 the realisation may hold `span`, with `source`, `from`, and
`to`; no other member. A document of 3.0 to 3.3 keeps the open form, so a minor
version narrows nothing: a manifest of elements written under 3.3 is read and
run under 3.4, 3.5, 3.6, and 3.7 as before. In such a document `span` is an
unknown member, which rule 13 refuses.

### Elements of several revisions

Since 3.7 a manifest may hold the elements of several revisions, those of a
span: the revisions on the main line after an older one, up to and including a
newer one. A run can enable any selection of them on the older state; one that
holds an element that does not fit is refused. Each element names the span in
its realisation:

```json
{ "type": "revision_element", "source": "git", "revision": "9f2c41d07b6e5a3c8d1f0e2b4a6c8e0f1a3b5c7d", "path": "pack/rules.txt", "old": { "start": 10, "count": 7 }, "new": { "start": 10, "count": 8 }, "span": { "source": "git", "from": "41ab…", "to": "c07d…" } }
```

- `span` names the source of the history, the older revision `from`, and the
  newer revision `to`, as `history` does in a
  [derived manifest](#derived-manifest), both revisions by their full
  identifiers. Every element of the manifest holds the same three values,
  because an engine is given the enabled elements alone.
- An element without `span` belongs to a manifest of one revision, and
  everything above applies to it as before. A span may consist of one revision.

A writer splits each revision of the span as it splits that revision alone and
writes all elements into one authored manifest on the older state:

- The older revision lies on the main line of the newer one. Otherwise there is
  no manifest, and the writer reports `unrelated_revisions`.
- The elements stand in the order of their revisions in the history, those of
  one revision in the order stated above. An element names only deletions of its
  own revision as prerequisites. A revision without an element is passed over. A
  span without any element has no manifest. Nor has one with a revision that
  cannot be split, because a path to split can stand in no id, as one with a
  control character, or because an element would add a file whose path is
  blocked by one that the split leaves out.
- `base_release` is the label of the older state.
- All elements together give the file of the newer state on every path they
  touch, byte for byte. A writer refuses a span where they do not. Known limit:
  an engine names a path that it leaves out of the split of a revision and does
  not say what became of the file. So a writer also refuses a span in which a
  revision leaves out a path before the first or after the last element of that
  path, and one in which an element adds a file whose path is blocked by one
  that an earlier revision leaves out, although only the mode of that file may
  have changed.

The state of a selection is the release of the request with the enabled elements
applied to its files, in the order of the manifest. On every path that an
element of the span touches, the release holds the file of the older state. Only
a file of the input data may be another one, as long as no element of that file
is enabled: with every element but those of the class `data` enabled, the state
is the newer one on the paths split, with the input data of the request.

A selection leaves changes out, so a later hunk may have been made on lines that
the state does not have, or has elsewhere. Its place comes from the history of
its file, never from a search for its text. In each file that an enabled element
touches, the engine follows two files through the revisions of the span: the
**file of the history**, as the revisions leave it, and the **file of the
state**, which the enabled elements alone change. At the older state they are
one file, line for line. The terms:

- **Left out** is what a revision of the span changes and no enabled element
  brings, whether or not the manifest lists it. What one revision leaves out in
  one file is one change, made after the enabled hunks of that revision. Where
  the engine leaves the path out of the split of the revisions between two that
  have an element of the file, all that they did to it is one change as well,
  made at the last of them.
- A line is **unchanged** over a change when every shortest comparison of the
  file before and after the change pairs it with the same line of the other
  file. A shortest comparison removes and adds the fewest lines; two lines are
  equal when their bytes are, line end included. Every other line is
  **changed**. Where equal lines leave open which of them a change added or
  removed, each of them is therefore changed. The start and the end of a file
  count as unchanged lines, and a file that is not there counts as one without a
  line.
- The state **holds** a line of the file of the history until a change left out
  changes it. A line that an enabled element puts in is one line in both files.
  The start and the end of the file are two lines that the state always holds.
- Changes left out can **give lines back**. The two files are compared for this
  after every revision, also after one that leaves nothing out. Take two lines
  of the file of the history that the state holds, with no such line between
  them. When the lines between the two are the same in both files, the state
  holds these lines again. When the two files are the same as a whole, whether
  or not lines came back in this way, they are one file again, line for line:
  the state holds every line at its place, even if the history has led it to
  another of several equal blocks. Lines given back only in part stay changed.
- The **compared lines** of a hunk are the lines of the file of the history from
  the last unchanged line above the first change of the hunk to the first
  unchanged line below its last change, both included. The enabled hunks of a
  revision are applied one after the other, in the order of their lines, and the
  change of a hunk is the difference that it makes to the file in which those
  above it are applied. So the compared lines reach from one line before the
  change to one line after it, equal lines between two changes included, and
  further only where equal lines leave the change open, then also beyond the
  lines that the hunk names. For a change at the start or the end of a file that
  start or end is the outermost compared line. The other lines of context are
  not compared.

An enabled element **fits** under these conditions:

- A hunk fits when the state has the file and holds the compared lines of the
  hunk side by side. So it does not fit when a change left out of an earlier
  revision changed one of them, or when such a change deleted a line between two
  of them, which the state still has. In both files the lines that the hunk
  leaves between the first and the last compared line take the place of those
  that stood there. Every other line of the state stays as it is, also a line of
  context that a change left out has altered.
- A hunk does not fit either when the place of one of its compared lines is
  open. Equal blocks can change places over several changes left out, none of
  which leaves a doubt by itself, until the history and the two files as a whole
  name different places. The place of a line is open when every shortest
  comparison of the two files, as they stand before the revision, pairs the line
  in the file of the state with another line of the file of the history, or when
  every one pairs the line in the file of the history with another line of the
  file of the state. It need not be the same line each time: the comparisons may
  leave open which of several equal lines it is. A comparison that leaves the
  line without a partner does not pair it with another line.
- An element that stands for a whole file fits when the file of the state is the
  file before the revision, byte for byte, or when there is none on either side.
  Both files are then the file after the revision, line for line.
- An added file also needs its place: after the enabled deletions of its own
  revision no file of the state stands at a folder of its path or below its path.
  Below its path only the paths that a revision of the span changes count, since
  the older state holds no other file there.

An enabled element that does not fit is refused with `elements_not_applicable`,
also when equal lines stand elsewhere in the file. For example, one revision
copies the block of a product in a parameter file, and a later one changes a rate
in the copy. Without the copy the later element does not fit, although the
original holds the same lines. Where the copy stands directly below its original,
a later change in the original does not fit either, since the file leaves open
which of the two blocks was added.

In the examples below a letter is a line. The first file is that of the older
state, each further one is the file after the next revision, and each revision
is one element. "Enabled" names the enabled elements by the numbers of their
revisions, and "does not fit" stands for a run that is refused with
`elements_not_applicable`.

| File after each revision | Enabled | Result | Why |
|---|---|---|---|
| `a b c`, `a B c`, `a B x c` | 2 | does not fit | The compared lines of revision 2 are `B` and `c`. Revision 1 wrote `B` and is left out, so the state does not hold it. |
| the same | 1, 2 | `a B x c` | Revision 1 is enabled, so the state holds `B` and `c` side by side. |
| none, `a b`, `a B` | 2 | does not fit | Revision 1 adds the file and is left out, so the state has no file. |
| `p q`, `p q p q`, `P q p q` | 2 | does not fit | Revision 1 is left out. It is open which `p q` it added, so each of the four lines counts as changed, and the state holds none of them. |
| `a b c`, `a B c`, `a b c`, `a X c` | 3 | `a X c` | Revision 2 takes back revision 1. Both are left out, and the two files are the same again, so the state holds every line. |
| `a b c d`, `A b c d`, `A b c D` | 2 | `a b c D` | The compared lines of revision 2 are `c`, `d`, and the end of the file. The state holds them; `A` is a line of context and is not compared. |

For elements with a `span` rule 13 is checked in this order, and the first fault
is reported, with `invalid_manifest` where no other code is named:

- Only elements are enabled, and each has the members of an element, of their
  types, and no other. Its `source` is that of the engine; otherwise the engine
  rejects with `unsupported_realisation`.
- Every enabled element names the same span, with the `source` of the elements.
- The span leads from `to` back to `from`, each time by the revision before on
  the main line, and names both by their full identifiers.
- Every enabled element is of a revision of the span, and the elements stand in
  the order of these revisions.
- Every enabled element matches its own revision in all that rule 13 asks of an
  element of one revision: its path, whether it is a hunk or the only element of
  a whole file, its ranges, no line without a line end inside a file, and the
  enabled deletion that makes room for an added file. Without a deletion of the
  same revision rule 8 has refused the selection before, with
  `unmet_prerequisite`. Where the split leaves such a deletion out, it has no
  element, and the last check decides, by the place of the added file.
- The release of the request holds the file of the older state on every path
  that an element of the span touches, enabled or not. Where an earlier revision
  of the span leaves the path out, the file before the first revision that
  splits it stands for that one, since the engine does not say what became of
  the file. A path whose elements are all of the class `data` is not compared
  when none of them is enabled.
- Every enabled element fits, in the order in which they are applied; otherwise
  the engine rejects with `elements_not_applicable`.

The diagnostic names in `change_ids` an enabled change that is at fault. That of
another release names the path in its message, and the enabled elements of that
path where there are any. No diagnostic quotes a line of a file. Nothing runs.

What a selection says:

- **Dependence.** An element may need an earlier one that it does not name as a
  prerequisite: one that wrote a line it was made on or beside, one that deleted
  a line between or beside the lines it was made on, one that changed a file it
  stands for as a whole, one that added its file, one that freed its path, or one
  of which equal lines leave open whether it did. Which ones it needs depends on
  the rest of the selection, since a change and its reversal can be left out
  together.
- **Not reproduced.** No command of the tool searches selections of the elements
  of several revisions: an isolation searches those of one revision. For a
  program that does, a selection whose run ends `rejected` counts as not
  reproducing the state it is asked to reproduce. `elements_not_applicable` and
  `unmet_prerequisite` speak of this selection alone, and another one may run.
  `invalid_manifest` speaks of the manifest or of the release of the request,
  which has to be put right before another selection says anything. In two cases
  both may be right, and another selection may run all the same: an element is
  enabled together with a change of another type, or an element of a file of the
  input data is enabled and the release of the request holds another version of
  that file than the older state.
- **Moved files.** A file that is moved is one deleted and one added file. The
  added one is the whole file as the move left it, so it brings every earlier
  change of the old path with it. A selection can thus name the move where an
  earlier change is the cause.
