# Stage contracts, version 3

A valuation process chain is a sequence of stages. This pack describes one stage
by three contracts that any calculation engine can implement:

| Contract | File | What it fixes |
|---|---|---|
| Run | [run.md](run.md) | How a caller asks an engine to run a stage for a release, what the engine returns, and the model point tables of the state a run read. |
| Changes | [changes.md](changes.md) | How the changes between two releases are listed, which combinations may be enabled, and how the list is derived from a revision history. |
| Compare | [compare.md](compare.md) | How the results and the parameters of two runs are compared, how the deviations are condensed into a signature table, and how they are broken down by the attributes of the model points. |

A fourth file, [localise.md](localise.md), is no stage contract: no engine
implements it. It fixes procedures of the tool built on run, changes, and
compare: the walk over every state between two recorded results, and its walk
result, which attributes the deviation to revisions per quantity; the search,
which halves the history for a target with fewer runs, and its search result,
which states what it found, what it saved, and, checked against a walk, what it
missed; and, since 3.5, the isolation, which searches the elements of one
revision a walk step or a search contribution carries for a set that reproduces
it and from which no single element and, since 3.6, no group of them that shares
an identifier can be left out, and its isolation result.

A domain reference per stage names the quantities, their units and signs, and the
time basis. This pack publishes the one of `liability_cashflow`,
[domain/liability_cashflow.md](domain/liability_cashflow.md); an engine names the
domain reference of every other stage it declares, see [Stage identifier](#stage-identifier).

The pack stands alone. It prescribes messages and files, not an implementation.
The schemas under [schemas/](schemas/) state what a document must look like. The
text states what a reader must check beyond that. The examples under
[examples/](examples/) show both, and [examples/index.json](examples/index.json)
names every example, its expected outcome, and the rule it shows.

Each contract file separates two kinds of statement:

- **Schema assertions** hold for a single document and are checked by its schema.
- **Reader rules** need more than one document, an export file, or stored bytes.
  A schema cannot express them. They are numbered, and a reader must apply them.

## Vocabulary

- **Engine:** the system that calculates a stage, together with any layer that
  turns its native input and output into the documents and exports of this
  pack. Such a layer may rename columns, reshape an export, compute byte
  hashes, and write the response and the run record. Conformance is judged on
  the documents and exports, not on which part of the system writes them.
- **Caller:** the party that sends a request to an engine and reads the response.
- **Reader:** whoever consumes a document or an export. Callers and engines are both readers.
- **Stage:** one step of the process chain, named by a stage identifier.
- **Domain reference:** the text that defines what the results of a stage mean:
  its quantities, their units and signs, and its time basis. A run response
  names it by an identifier and a version, see [Stage identifier](#stage-identifier).
- **Release:** one version of a stage: its input data, parameters, code, and engine.
- **Model point:** the smallest result unit an engine exports for a stage. It is a
  single insurance contract, an aggregated contract record, or an output group.
  The contracts do not prescribe which.
- **Model point id:** the public identifier of a model point. It is an opaque
  string. Two runs refer to the same model point when the strings are equal,
  code point by code point.
- **Time basis:** the declared meaning of the time coordinate. It belongs to the
  domain reference of a stage.
- **Period:** an integer index on the time basis.
- **Projection period:** a period counted from the valuation date of its run. On
  a time basis whose origin is the issue date, `policy_month`, it is the period
  less the first exported period of the model point in that run; on every other
  basis it is the period. Comparisons pair values by projection period and write
  projection periods, see [compare.md](compare.md#alignment).
- **Quantity:** a named result value, with a unit, defined in the domain reference.
- **Coordinate:** a triple of model point id, period, and quantity. A result has
  one finite number per coordinate.
- **Change:** one switchable difference between two releases.
- **Revision:** one state of a versioned history, named by an identifier of that history.
- **Export:** the file that holds the results of a run, one row per model point and period.
- **Deviation file:** the file that lists the deviating coordinates of one comparison, one row per coordinate.
- **Run record:** the document that makes one execution of a procedure reproducible and auditable.
- **Document:** a JSON text defined by this pack. The member `document` names its type.

## Stage identifier

A stage identifier is a lower-case name that matches `^[a-z][a-z0-9_]*$`. Version 3
defines one stage with a domain reference of this pack, and an engine may declare
further stages:

| Stage identifier | Domain reference |
|---|---|
| `liability_cashflow` | [domain/liability_cashflow.md](domain/liability_cashflow.md), named `{ "id": "liability_cashflow", "version": "3" }` |
| any other identifier an engine declares | the domain reference the engine names for it |

An engine declares the stages it supports, and for each a domain reference. A run
response names that reference in the member `domain_reference`, see
[run.md](run.md#run-response):

```json
"domain_reference": { "id": "liability_cashflow", "version": "3" }
```

- `id` and `version` are opaque, non-empty strings. Two domain references are the
  same when their `id` values are equal and their `version` values are equal,
  code point by code point.
- The pair `liability_cashflow`, `3` is reserved for the domain reference of
  `liability_cashflow` that this pack publishes,
  [domain/liability_cashflow.md](domain/liability_cashflow.md). Its `version`
  changes only when that text changes meaning, which a minor version of the
  contracts cannot do.
- An engine names the domain reference of a stage of its own with an `id` of its
  own. It should qualify the `id` with a prefix of its own, for example
  `acme/lapse_cashflow`, so that two engines do not name two texts by one `id`. It
  changes `version` when the text changes meaning.
- A reader need not resolve a domain reference: it compares references for
  equality. That the quantities of a response are those of its domain reference
  is the run's obligation, rule 7 of [run.md](run.md#result-completeness).

Every document carries the members `stage` and `contract_version`, with two
exceptions: a rejected run response omits `stage` when the request it answers
exposes none, see [run.md](run.md#rejection), and an
[element order](localise.md#element-order), since 3.5, has no member `stage`. An
export file has no place for them; it is read only together with the run
response that references it, and that response carries both.

Reader rules:

1. A reader rejects a document whose stage it does not support, with
   `unsupported_stage`. An engine supports the stages it declares. A reader that
   reads no engine, such as a comparison, supports a stage whose run responses
   name a domain reference; for a response written before 3.2 see the
   [reader rule for documents of earlier versions](#version-compatibility).
2. A run response names the stage of its request, and a change manifest names
   the stage of the request that references it. Otherwise the reader rejects
   with `stage_mismatch`. A response with another `run_id` than its request is
   rejected with `request_mismatch`, see [run.md](run.md#result-completeness).
   For the stages of a comparison, see [compare.md](compare.md#compatibility).

## Version compatibility

The contract version is the string `3.7`: a major and a minor number.

- A minor version adds optional members, new document types, new diagnostic
  codes, or new registered names. It removes and redefines nothing.
- A major version may change anything.
- A reader accepts exactly the versions it implements. It rejects every other
  version with `unsupported_version` and does not guess. It checks the version
  before it applies a schema. The schemas in this pack accept `3.0`, `3.1`,
  `3.2`, `3.3`, `3.4`, `3.5`, `3.6`, and `3.7`, and they are closed: a member
  they do not name is an error. The two document types of 3.4,
  `model_point_tables` and `breakdown_result`, accept `3.4`, `3.5`, `3.6`, and
  `3.7` and no other version; the two document types of 3.5, `isolation_result`
  and `element_order`, accept `3.5`, `3.6`, and `3.7` and no other version.
- The path of this pack, `contracts/v3/`, names the major version. Version 1.0
  stays published unchanged under [`contracts/v1/`](../v1/README.md), and
  version 2.0 under [`contracts/v2/`](../v2/README.md).

Reader rule for documents of versions 1.0, 2.0, 3.0, 3.1, 3.2, 3.3, 3.4, 3.5,
and 3.6:

- A reader of version 3.7 also reads documents of versions 1.0, 2.0, 3.0, 3.1,
  3.2, 3.3, 3.4, 3.5, and 3.6. It checks each document against the schemas of its
  own version: a 1.0 document against the schemas under
  [`../v1/schemas/`](../v1/schemas/), a 2.0 document against the schemas under
  [`../v2/schemas/`](../v2/schemas/), a 3.0, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, or 3.7
  document against the schemas of this pack. A schema fault in a 1.0 or 2.0
  document is a fault against the schema of its version.
- A run request and a compare request of version 1.0, 2.0, 3.0, 3.1, 3.2, 3.3,
  3.4, 3.5, or 3.6 are accepted. Every document a 3.7 writer produces in answer,
  and every other document it writes, carries `3.7`, but for a
  [target view](localise.md#target-only-inner-states): it repeats the members
  of the response of its state, `contract_version` among them, so the view of
  a state whose response carries 3.0, 3.1, 3.2, 3.3, 3.4, 3.5, or 3.6, one that
  a search reuses from a walk folder or that an isolation takes from a search
  folder, carries that version. The manifest beside a view is a copy of the one
  that response names and keeps its version as well.
- A run response of version 1.0, 2.0, 3.0, or 3.1 has no member
  `domain_reference`. A reader reads one of the stage `liability_cashflow` as
  naming `{ "id": "liability_cashflow", "version": "3" }`, the domain reference
  of this pack: its quantities, units, signs, and time bases are unchanged since
  1.0. One of any other stage names no domain reference: a comparison, a
  replay, a walk, a search, a regression, and an isolation refuse it with
  `unsupported_stage`, before a state runs.
- A run record of version 1.0, 2.0, 3.0, 3.1, 3.2, 3.3, 3.4, 3.5, or 3.6, with
  the documents it lists, serves as input to every procedure that reads recorded
  runs, except the replay: a replay repeats only runs recorded under 2.0, 3.0,
  3.1, 3.2, 3.3, 3.4, 3.5, 3.6, or 3.7 and rejects a 1.0 run record with
  `unsupported_version`. For a run recorded with the outcome `error`, the
  recorded and the repeated response may differ in these members only: under
  2.0, 3.0, or 3.1 in `contract_version` and `domain_reference`; under 3.2,
  3.3, 3.4, 3.5, or 3.6 in `contract_version` only; see
  [compare.md](compare.md#replay-criterion). The
  model point tables of a run and the breakdown of a comparison are written
  for a run or a comparison recorded under any of these versions.
- A walk folder written under 1.0, 2.0, 3.0, 3.1, 3.2, 3.3, 3.4, 3.5, or 3.6 is a
  reference for a search, and is read by an isolation, when it passes the reader
  rules of a walk folder, see
  [localise.md](localise.md#reader-rules-of-a-walk-folder); its change
  manifests may differ from the manifest derived again in `contract_version`
  only. A search folder written under 1.0, 2.0, 3.0, 3.1, 3.2, 3.3, 3.4, 3.5, or
  3.6 is read by an isolation in the same way when it passes the reader rules of a
  search folder, see
  [localise.md](localise.md#reader-rules-of-a-search-folder). A search under
  both switches, `reuse_walk` and `target_only`, refuses a walk folder with a
  state that succeeded under 1.0 or 2.0 with `unsupported_version`, see
  [localise.md](localise.md#target-only-inner-states); with one of the two
  switches alone it reads the folder.
- A change manifest of 3.0 to 3.3 holds a realisation of the type
  `revision_element` in the open form of a type an engine declares; a reader
  of 3.4, 3.5, 3.6, or 3.7 reads and runs it as before, see
  [changes.md](changes.md#revision-element-profile). A change manifest of 3.4,
  one of 3.5, one of 3.6, and one of 3.7 hold it in the same closed shape, but
  that 3.7 admits the member `span` of the elements of several revisions.

### Changes from 3.6

Version 3.7 is a minor version. It lets a run apply any selection of the
elements of several revisions, as long as each element of the selection fits,
and it gives a run whose calculation breaks off with an error the outcome
`error`. It also settles open rules of the model point tables and of the
breakdown. Further changes concern the manifest beside a target view, the
manifest of a change set that enables no change, the artifact of a release
reference, the entries of an isolation result, and an artifact path that names a
drive.

The elements of several revisions, see
[changes.md](changes.md#elements-of-several-revisions):

- One change manifest may hold the elements of every revision between two
  states, in the order of the history, on the older state. A run can enable any
  selection of them. The new section of `changes.md` states what such a manifest
  holds, how the place of a hunk follows from the history of its file when
  earlier changes are left out, when an element fits, the order of the checks,
  and what a selection says. Up to 3.6 a run applied elements of one revision
  alone.
- The member `span` of a `revision_element`: the source of the history and its
  older and newer revision, in every element of such a manifest. An element
  without it belongs to a manifest of one revision, to which rule 13 applies
  unchanged; elements of two revisions without `span` are refused as before. The
  rule now also says when it applies, namely when an element is enabled, that a
  run that enables no change is the run of the release itself, and that two
  enabled elements of a file that is one element are refused; all this held
  before.
- The diagnostic `elements_not_applicable`, see [Diagnostics](#diagnostics): the
  manifest is sound, and an enabled element does not fit, because a change of an
  earlier revision is not enabled or equal lines leave open where it belongs. A
  release that differs from the older state on a path that is compared, and
  elements in another order than the history, give `invalid_manifest`.
- Two sentences of the [combination rules](changes.md#combination-rules) and of
  the [change manifest](changes.md#change-manifest) name the exception: a
  combination of such elements that the rules allow can still be refused, and an
  element may need an earlier one that it does not name as a prerequisite.
- `unrelated_revisions` also covers two states whose elements are asked for and
  whose revisions do not lie on one main line.
- The [order](#deterministic-ordering) of the elements of several revisions, and
  the row `revision-elements` of the [behaviour matrix](#behaviour-matrix), which
  names them. An isolation still searches the elements of one revision.
- The example
  [reference/changes.elements.span.json](examples/reference/changes.elements.span.json).
  The capability "Elements of a revision" of the
  [capability map](#capability-map) names the new section and this example.

A run whose calculation breaks off with an error ends with the outcome `error`,
and a walk, a search, and an isolation treat it as every run with that outcome:

- The outcome `error`, see [run.md](run.md#error-outcome), also covers an error
  the engine raises while it calculates the selected model points, other than its
  report that it cannot calculate one of them, which gives `failed` as before. Up
  to 3.6 `run.md` named the outcome only for a state that cannot be restored or
  read, and the contract had no diagnostic for such an error.
- Such an error decides the outcome also when a model point has failed before it;
  the response then names no failed model point.
- The diagnostic `state_not_calculated` of such a run, see
  [Diagnostics](#diagnostics). Its message follows the rule of the message of
  `state_not_readable`, whose definition is unchanged; an error while the engine
  closes the state after the calculation gives `state_not_readable`, as before,
  unless an error or a rejection has ended the run already.
- The rule of that message says what it promises, see
  [run.md](run.md#error-outcome): the two folders are written as `<scratch>` and
  `<repositories>` where their absolute path names them, as given or with every
  link resolved, any other path may stand in it as the error words it, and a
  character that UTF-8 cannot encode is written as the six characters of its
  escape. Up to 3.6 it promised a message without a path of one machine.
- A folder whose name begins with that of the repositories and goes on with a
  letter, a digit, or an underscore, also after hyphens or a full stop, keeps
  its name in such a message: `repos-old` or `repos.bak` beside `repos`. On
  Windows the two folders are also found where a file error doubles every
  backslash. Up to 3.6 neither held, so a run recorded under 3.6 with the
  outcome `error` and such a message is not reproduced.
- A rejected run returns no result, see [run.md](run.md#rejection). An engine may
  find only while it calculates the selected model points that it does not accept
  the request; what it has calculated by then is not returned. Up to 3.6 `run.md`
  said that a rejected run has calculated nothing. The outcome and its documents
  are unchanged.
- The rules of the walk, the search, and the isolation are unchanged and cover such
  a run as every one that ends `error`: a state is the finding `state_did_not_run`,
  and the next state that runs carries its revision; a subset of elements fails in
  the core. So is the replay criterion: a succeeded run whose repetition ends so is
  not reproduced.
- An error can pass, and an engine may not repeat its results exactly. So the
  same inputs give the same walk, search, or isolation result, byte for byte,
  when every run gives the same response again, and the switch `reuse_walk`,
  without `target_only`, changes no value when every run of the walk would give
  the same response again. Up to 3.6 `localise.md` named no such condition, and
  among the inputs it left out the tolerance profile of a walk and of a search
  and the target of a search. It now also names what the two switches do
  together, which is unchanged: a state that did not succeed in the walk for a
  reason outside the target is taken as it ended, although a run on the target
  would succeed.
- The example
  [negative/state-not-calculated/](examples/negative/state-not-calculated/). The
  row `engine-error` of the [behaviour matrix](#behaviour-matrix) names the
  calculation, and so does the description of the outcome in `run.schema.json`.

The [model point tables](run.md#model-point-tables) and the
[breakdown](compare.md#breakdown-result):

- An engine may give a number of a `number` column in the reader grammar of the
  [number format](#number-format) instead of its text in the source, when the
  decimal value stays the same: `0.50` for `.50`. Up to 3.6 it gave the text of
  the source, which reader rule 22 does not admit when the source writes a
  number in another form. That grammar and the rule for every other value are
  unchanged.
- The model point id is the one under which the run names the model point, and
  an engine may build it from several values of its source. This is no new rule:
  `run.md` now says what holds for every version since 3.4, because reader rule
  21 asks the first table for every model point id of the response. Up to 3.6 it
  called every value the text of its source and did not name the id as an
  exception.
- `run.md` names the way to break a comparison down by the values of a key: a
  second column, a `category` that holds these values once more, directly behind
  its key column, see also [Deterministic ordering](#deterministic-ordering). A
  key column is no attribute, as before. Up to 3.6 the contract named neither
  the way nor the place of such a column.
- The schema refuses two equal entries of `left_out` in a document of 3.7. In a
  document of 3.5 or of 3.6 it admits them, as before, although `run.md` has
  asked for one entry per row since 3.5. A reader may compare the entries by a
  key instead of in pairs, as `run.md` now says.
- A quoted field of a model point table may hold a carriage return, which
  belongs to the value, see [CSV profile](#csv-profile). Up to 3.6 the profile
  did not say so; the tool has written such a field in this way since 3.4. Since
  a value may hold a line break, `run.md` now says that each further row of such
  a table, and not each further line, has one field per column.
- An export and a deviation file hold no carriage return, and a reader rejects
  one that does with `export_format`. Up to 3.6 the profile did not say so
  either; the tool has rejected such a file since 1.0.
- A date of a model point table lies in the years 0001 to 9999, and the
  Gregorian calendar holds for all of them. Up to 3.6 `run.md` named neither;
  the tool has read dates in this way since 3.4.
- A breakdown takes values only from rows that belong to a model point of the
  response of their side. Up to 3.6 `compare.md` said that the rows of further
  model points are not read, which does not hold for a row of a further table
  that one of them shares with a model point of the response. The breakdown is
  unchanged.
- A breakdown takes every number that the reader grammar admits by its decimal
  value. The tool of 3.4, 3.5, and 3.6 ended the breakdown of a table with a
  number such as `1e-99999999999999999999` with an error that is no diagnostic.

The [search](localise.md#search) and the [isolation](localise.md#isolation):

- The manifest beside a [target view](localise.md#target-only-inner-states) is a
  copy of the one beside the response of the state, so it has the hash that the
  view names. Up to 3.6 `localise.md` spoke of a copy of `changes.json`, and the
  tool wrote the manifest that the search derives. Beside the view of a state
  taken from a walk folder of an earlier version it had another hash than the view
  names, since the two manifests differ in `contract_version`. No other file of a
  search folder changes. An isolation copied the right manifest before.
- A reader of a [walk folder](localise.md#reader-rules-of-a-walk-folder) or of a
  [search folder](localise.md#reader-rules-of-a-search-folder) does not ask for
  the manifest of a change set that enables no change, nor for a file because
  this manifest references it, also in a folder of an earlier version. Such a
  set needs no manifest, but a recorded run may name one, and a walk and a
  search copy the run without it. Up to 3.6 the rules named no exception, and
  the tool refused a folder without one of these files with `walk_mismatch` or
  `search_mismatch`, also one that it had written itself. The manifest of a
  change set that enables a change is asked for as before. A copy of a folder
  holds a manifest that is not asked for, as up to 3.6, where the folder holds it
  with every file it references in turn, each with its hash, and a target view
  holds it only where it stands beside the response of the state with its hash.
  Otherwise both leave it out.
- A reader of a walk folder or of a search folder passes over every
  [release reference](#release-identity) in a release identity or in `remainder`
  as well and does not ask for its artifact, also in a folder of an earlier
  version. A walk and a search copy a recorded run without this file. Up to 3.6
  the rules named no exception. The tool passed over the references of a release
  identity, but asked for the artifacts of those that a `remainder` repeats, and
  refused such a folder with `walk_mismatch` or `search_mismatch`, although it
  had written the folder itself. A copy of a folder holds such a file only where
  something other than such a reference names it as well, and a manifest that is
  not asked for is copied without it; up to 3.6 a copy also held a file that a
  `remainder` names.
  [Artifact references and byte hashes](#artifact-references-and-byte-hashes)
  now names this exception and that of the manifest, and tells which members
  hold such references, also in a realisation of a type that an engine declares.
  There the tool of 3.6 passed over `release` and `releases` as well, and it
  asked for every file that a `remainder` names.
- The rule on the artifacts of a
  [walk folder](localise.md#reader-rules-of-a-walk-folder) now also covers those
  that the run record of the walk and the request and the run record of every
  state list, directly or through a referenced document, as the rule of a search
  folder does. Up to 3.6 it covered only those of the walk result and of the
  documents it references, so no rule of the list asked for the request, the
  response, or the export of the two recorded runs, for the hash of a state's
  request, or for the manifest of a rejected state. The tool has asked for all
  of this since 1.0, so nothing that it reads or refuses changes.
- The schema refuses an [isolation result](localise.md#isolation-result) of 3.7
  with an entry of `without` or of `without_groups` whose `reproduces` is `true`:
  the selected set would still reproduce without that element or without that
  group. An isolation writes no such entry, so its result is unchanged. In a
  document of 3.5 or of 3.6 the schema admits one, as before.

The [artifact references](#artifact-references-and-byte-hashes):

- A path that the operating system of the reader takes for one with a drive, as
  Windows takes `D:x.json`, counts as the path of a missing file and is rejected
  with `artifact_missing`, in a document of every version. A path has been
  relative to the directory of its document since 1.0. Up to 3.6 the contract did
  not name this case, and the tool looked for the file on that drive. On a system
  that takes `D:x.json` for the name of a file the file is read as before.

The [stage identifier](#stage-identifier), the [JSON profile](#json-profile),
and the [deterministic ordering](#deterministic-ordering):

- These sections now name the following facts, which they left out up to 3.6: an
  element order has no member `stage`; no string holds a surrogate code point
  without its pair; order carries meaning also in the `diagnostics` of a run
  response, in `key`, `old`, and `new` of a row entry of a parameter diff, in
  the `releases` of the run record of a walk, a search, and an isolation, in the
  `groups` of an element order and the ids of a group, and in the `levels` of an
  isolation result; and a reader rule may ask for the order in which the tool
  writes a list. All this held before, so neither a document nor the tool
  changes.

The schemas:

- `common.schema.json`: `contract_version` is `3.0`, `3.1`, `3.2`, `3.3`,
  `3.4`, `3.5`, `3.6`, or `3.7`. `run.schema.json` and `compare.schema.json`: the
  document types `model_point_tables` and `breakdown_result` accept `3.4`, `3.5`,
  `3.6`, and `3.7`. `run.schema.json` refuses two equal entries of `left_out` in
  a document of `3.7` alone.
  `changes.schema.json`: the closed shape of `revision_element`
  applies to a change manifest of 3.4, of 3.5, of 3.6, and of 3.7, and admits the
  optional member `span` in a document of `3.7` alone.
  `localise.schema.json`: the document types `isolation_result` and
  `element_order` accept `3.5`, `3.6`, and `3.7`, an `isolation_result` admits the
  optional member `without_groups` in a document of `3.6` and of `3.7` and refuses
  an entry of `without` and one of `without_groups` whose `reproduces` is `true`
  in a document of `3.7` alone, and a `walk_result` and a `search_result` admit
  the member `not_shown_for_stage` of a held kind in a document of `3.5`, of
  `3.6`, and of `3.7`.

A 3.7 reader reads every document written under 3.6 as before, except one with a
path that its operating system takes for one with a drive. It also reads a walk
folder and a search folder that a 3.6 reader refuses only because of the
manifest of a change set that enables no change, of a file that this manifest
references, or of the artifact of a release reference in a release identity or
in `remainder`. The replay of a run recorded under 3.6 with the outcome `error`
writes its repeated response under 3.7; for the run to be reproduced the two
responses may differ in `contract_version` only. The examples of this pack keep
the version they carry, `3.0`, `3.5`, or `3.6`, and stay valid; the new ones
carry `3.7`. A reader of 3.6 rejects a 3.7 document with `unsupported_version`,
since a reader accepts exactly the versions it implements.

### Changes from 3.5

Version 3.6 is a minor version. It lets an isolation leave out elements that only
run together, and adds the member of its result that states the outcome without
each group of the selected elements:

- The levels of an isolation, see [localise.md](localise.md#delta-debugging).
  After the levels of 3.5, with an order file and without one, the selected
  elements are grouped once more by the token rule, now over all files, and
  `ddmin` runs over these groups and over the elements of the groups it kept, in
  turn until a level leaves nothing out. The selected set of 3.5 no longer
  reproduced without any one of its elements, but several of them that only run
  together, such as the places of a parameter renamed in two files, could still
  be left out together. The selected set of 3.6 no longer reproduces without any
  one of these groups either. Where the further levels leave nothing out, the
  selected elements are those of 3.5. The text now also states that of up to three
  selected elements every combination has been judged, as under 3.5. Known limit:
  of more than three the isolation promises nothing on any other combination.
- The optional member `without_groups` of an
  [isolation result](localise.md#isolation-result), which a document of 3.5 does
  not hold: per group of the selected elements over all files its elements,
  whether the selected set without them reproduces, and the run of that subset. An
  isolation always writes it. The `levels` of a document of 3.6 may go on after
  those of 3.5.
- An isolation reads an order file of 3.5 as before; the further levels follow
  its two levels as well.
- The order of `without_groups`: by the first element of each group, and the
  elements of a group, in manifest order, see
  [Deterministic ordering](#deterministic-ordering).
- The example [isolate/](examples/isolate/), which the tool computed again under
  3.6 with the member, and its order file. The row `isolate` of the
  [behaviour matrix](#behaviour-matrix) names the further levels.
- `common.schema.json`: `contract_version` is `3.0`, `3.1`, `3.2`, `3.3`,
  `3.4`, `3.5`, or `3.6`. `run.schema.json` and `compare.schema.json`: the
  document types `model_point_tables` and `breakdown_result` accept `3.4`,
  `3.5`, and `3.6`. `changes.schema.json`: the closed shape of
  `revision_element` applies to a change manifest of 3.4, of 3.5, and of 3.6.
  `localise.schema.json`: the document types `isolation_result` and
  `element_order` accept `3.5` and `3.6`, an `isolation_result` admits the
  optional member `without_groups` in a document of `3.6` alone, and a
  `walk_result` and a
  `search_result` admit the member `not_shown_for_stage` of a held kind in a
  document of `3.5` and of `3.6`.

A 3.6 reader reads every document written under 3.5 as before. The replay of a
run recorded under 3.5 with the outcome `error` writes its repeated response
under 3.6; the two responses may differ in `contract_version` only. The examples
of this pack keep the version they carry, `3.0` or `3.5`, and stay valid, apart
from the example of an isolation with its order file, which carries `3.6`. A
reader of 3.5 rejects a 3.6 document with `unsupported_version`, since a reader
accepts exactly the versions it implements.

### Changes from 3.4

Version 3.5 is a minor version. It corrects the text of 3.4 where it departs
from what the tool writes and reads, adds the optional member `response` of a
document of model point tables with reader rule 23 of
[run.md](run.md#model-point-tables), adds the optional member `left_out` of the
same document, which names the rows its writer leaves out, adds reader rules 14
to 16 of a breakdown with three diagnostic codes, of which `response_mismatch`
also serves rule 23, adds the examples that the diagnostic
`invalid_model_point_table` and the revision-element profile lacked, adds the
optional member `not_shown_for_stage` of a held kind of a walk result and of a
search result, which names the revisions that change a path the stage uses,
with an example, and adds
the isolation, the search within a revision, with two document types, a
procedure type, and five diagnostic codes of its own:

- The [isolation](localise.md#isolation): a step of a walk or a contribution of
  a search that carries one revision, read from a walk folder under the
  [reader rules of a walk folder](localise.md#reader-rules-of-a-walk-folder), or
  from a search folder under the new
  [reader rules of a search folder](localise.md#reader-rules-of-a-search-folder),
  and under the [environment rule](localise.md#same-environment), which an
  isolation applies to the states of a search, is searched with `ddmin`
  over the elements of that revision, as the revision-element profile cuts them,
  for a set that alone reproduces the step or the contribution on its target
  under the tolerance profile of the folder, every coordinate for a walk, and
  that no longer reproduces without any one of its elements. The search runs
  in three levels: over the files, over the groups of the elements of one file
  that share an identifier, read by a token rule without a grammar, and over the
  elements. Each subset is a full run of the state before the revision, which
  holds held kinds from the older release by its release identity, without
  `changes.hold`; the elements of the classes of held kinds are left out and
  named. A run that ends `rejected` does not apply, one that ends `failed` or
  `error` fails in the core, and both are counted apart. The states before and
  after the revision are taken from the folder and do not run. The comparison of
  a subset run with the state after is kept as the folder keeps its comparisons:
  under the switch `target_only` of a search on the target, a full run named by
  its target view. Known limit, see
  [localise.md](localise.md#judgement-of-a-subset): where the state before or
  after the revision is a target-only run of the search, a subset may fail
  where that state computed nothing; such a failure of the full subset, which
  does not run, is not seen, and the isolation may then select every element.
- The document type `isolation_result`, see
  [localise.md](localise.md#isolation-result), with its definition in
  `localise.schema.json`; it accepts `3.5` alone. It names the elements by id,
  the units of each level of the search, every subset run with its outcome and,
  for a run that succeeded, its comparison with the state after, the selected
  set, and the outcome of the selected set without each of its elements. It
  holds no time and references no run record.
- The document type `element_order`, see
  [localise.md](localise.md#element-order), with its definition in
  `localise.schema.json`; it accepts `3.5` alone. An order file gives an
  isolation groups and an order of the elements by id: the search then runs in
  two levels, over its groups and over the elements, the elements it does not
  name each a group of its own after them, and an element left out for held
  kinds dropped. The isolation accepts only ids of the revision, each once, and
  judges every subset itself; the result references the copy `order.json`.
- The procedure type `isolate` of the [run record](run.md#run-record), with the
  outcome `minimal`, the input roles `walk_result` or `search_result`, and
  `element_order` with an order file, and the output roles
  `change_manifest`, `result`, `compare_result`, and `wall_times`, the new file
  `wall-times.csv` with the wall time of every subset run, see
  [localise.md](localise.md#run-record-of-an-isolation).
- The diagnostics `revision_not_carried`, `several_revisions`, `no_deviation`,
  `search_mismatch`, and `invalid_order`. An isolation is refused before the
  first subset run: with `revision_not_carried` when no step or contribution
  carries the revision, for a name that is no revision of the manifest, for a
  revision inside an interval of a search whose ends agree on the target or
  that the search did not resolve, and for every revision of a search that
  stopped; with `several_revisions` when the step or the contribution carries
  more than one revision; with `no_deviation` when a step contributes to no
  quantity; with `search_mismatch` when the search folder fails a reader rule of
  a search folder or the environment rule; and with `invalid_order` when the
  order file names an id that is no element of the revision, or one id twice. An
  order file that fails its schema is `schema_violation`. A walk folder the
  isolation reads is refused with `walk_not_attributed` and `walk_mismatch`, as
  a walk folder a search is checked against.
- The diagnostics of earlier versions that an isolation gives as well: it
  applies the checks [before the first run](localise.md#before-the-first-run)
  to the copies of the two recorded runs in the folder, with their diagnostics,
  see rule 1 of [localise.md](localise.md#before-the-first-subset-run). An
  isolation is so refused with `target_only_record` when a copy is the record
  of a target-only run, with `domain_reference_mismatch` when a copy names
  another domain reference than the engine declares for its stage, with
  `unsupported_stage` when the response of a copy names no domain reference,
  and with the diagnostics of the walk for selections, references, and the
  derivation. The rows of `target_only_record` and `domain_reference_mismatch`
  under [Diagnostics](#diagnostics) name the isolation, and so does the
  [reader rule for documents of earlier versions](#version-compatibility) for
  `unsupported_stage`.
- An isolation reads a walk folder and a search folder written under 1.0, 2.0,
  3.0, 3.1, 3.2, 3.3, or 3.4, see
  [Version compatibility](#version-compatibility) and
  [localise.md](localise.md#input-of-an-isolation): as for a walk folder a
  search is checked against, the change manifests of the folder may differ from
  the manifest derived again in `contract_version` only.
- The contract version of a target view, see
  [Version compatibility](#version-compatibility): a view repeats the
  `contract_version` of the response of its state, so the view of a state
  whose response carries 3.0, 3.1, 3.2, 3.3, or 3.4 carries that version and
  not `3.5`. 3.4 said that every document its writer writes carries `3.4`,
  which the view of a state that a search reuses from a walk folder written
  under 3.0, 3.1, 3.2, or 3.3 contradicts. The tool of 3.4 already wrote that
  view under the version of the response; the view an isolation writes of a
  state it takes from a search folder is the same case, new with 3.5.
- A search under both switches, `reuse_walk` and `target_only`, refuses a walk
  folder with a state that succeeded under 1.0 or 2.0 with
  `unsupported_version`, see
  [localise.md](localise.md#target-only-inner-states) and the row of the code
  under [Diagnostics](#diagnostics): the target view of such a state would be
  a run response of 1.0 or 2.0 with the member `target`, which these versions
  do not admit. 3.4 named no such case. The tool of 3.4 ended such a search
  with an error that is no diagnostic when it kept the comparison of a
  contribution, and wrote a search result when it kept none; a search of 3.5
  is refused in both cases.
- The order of an isolation result: the searched elements in the order of the
  units of the first level, then those left out in manifest order; the levels
  in the order of the search; the held kinds by name; the runs in the order
  they ran; the elements of a run, the selected set, and `without` in manifest
  order, see [Deterministic ordering](#deterministic-ordering).
- The example [isolate/](examples/isolate/) and the order file
  [isolate/order.json](examples/isolate/order.json), with the row `isolate` of
  the [behaviour matrix](#behaviour-matrix) and the capability "Isolation" of
  the [capability map](#capability-map).

- Reader rules 14 to 16 of [compare.md](compare.md#breakdown-result) and their
  diagnostics `result_mismatch`, `response_mismatch`, and
  `uncompared_model_point`: beyond rules 15 to 17 of
  [run.md](run.md#run-record) and rules 8 to 13 of
  [compare.md](compare.md#deviation-file), a reader of a breakdown checks the
  compare result and the deviation file the record lists, the two responses
  the compare request names, and the model points of the deviation file. 3.4
  stated no reader rule for these faults. The tool of 3.4 rejected every one
  of them with `request_mismatch`, and it checked the deviating model points
  only after it had asked the engine for the model point tables. Under 3.5
  each fault gets the code of its rule, a response of another stage gets
  `stage_mismatch` under rule 15, and the deviating model points are checked
  before a table is read. A record whose release identities are not those of
  the two responses keeps `request_mismatch`, by rule 17 of
  [run.md](run.md#run-record).
- The order of the reader rules, see [Diagnostics](#diagnostics): the numbered
  order of the contract, unless the contract states another order for them.
  3.4 said the numbered order alone, and none of its contracts stated another
  one. Since 3.5 two do: [run.md](run.md#model-point-tables) applies rule 23
  after rule 18 and before rules 19 to 22, and
  [compare.md](compare.md#breakdown-result) states the order of the rules of a
  breakdown, rule 14 before rules 8 to 13.
- `differing` of a [breakdown result](compare.md#breakdown-result): in a
  document of 3.5 an attribute is its table, its column name, and its kind, so
  a column that is an attribute of two kinds on the two runs gives two
  entries, one with the `side` `left` and one with the `side` `right`; a key
  column is no attribute, so a column that is a key column on one run only is
  an attribute of the other run alone and gives one entry. 3.4 named an
  attribute by its table and column name and left a change of kind open; a
  breakdown result of 3.4 keeps that meaning. An entry keeps its members, and
  for a column of one kind on both sides nothing changes.
- The `detail` and the lines of `added` and `removed` of a breakdown result,
  which 3.4 left open: of several texts of one decimal value among the
  compared points, a `detail` entry carries the least by code point; the
  entries of a `number` stand by decimal value, of a `date` by date, and of a
  `category` by code point; the lines of `added` and `removed` take all model
  points of that side's response in the place of the compared points.
- The optional member `response` of a document of model point tables: the run
  response, or a copy of it beside the document, by artifact reference with its
  byte hash, so that reader rule 21 of [run.md](run.md#model-point-tables) can
  be applied from the document; rule 18 checks its file, and the new reader
  rule 23 ties it to the document: the response it names has the `stage` of
  the document, otherwise `stage_mismatch`, and the outcome `succeeded` and the
  `run_id`, `release`, and `changes` of the document, otherwise
  `response_mismatch`. A document of 3.4 does not hold it. `release` and
  `changes` stay relative to the folder in which the run stored its response,
  and so do the artifact references the response itself holds, such as those
  of its release, its export, and the manifest of its `changes`: they do not
  resolve beside a copy of it.
- The optional member `left_out` of a document of model point tables, and the
  rows its writer leaves out, see [run.md](run.md#model-point-tables): a row
  that belongs to no model point of the run's response is not written when it
  breaks reader rule 21 or 22, that is, every row of a model point id that the
  first table repeats, a row of the first table without an id, and a row with a
  number or a date that is none. `left_out` names each such row by its table, its
  number among the rows the engine gives, the rules it breaks, and the model
  point id of a row of the first table that has one. A document whose writer left
  out no row does not hold it, nor does a document of 3.4. 3.4 let a writer write
  the document only when every row passed the two rules, so a run whose tables
  held such a row had no document: neither a subset run that left the model
  point of the row out, nor a full run whose tables held such a row of no model
  point. A run with such a fault in a row of one of its model points still has
  none. No reader rule is added or changed for the member, none checks it beyond
  its schema, and the tables of the document pass rules 19 to 22 as before. A
  breakdown reads the tables of each compared state without these rows; the
  breakdown result has no member for them.
- An example of the member `left_out`,
  [model-points-left-out/](examples/model-points-left-out/), a case of the row
  `model-point-tables` of the [behaviour matrix](#behaviour-matrix), which states
  the rows the writer leaves out, and of the capability "Model point tables" of
  the [capability map](#capability-map).
- The order of the entries of `left_out`: in the order of the tables, then by
  the number of the row, see [Deterministic ordering](#deterministic-ordering).
- The order of the columns of a model point table: in the first table the
  model point id column first, then the other columns in the order of the
  source, see [Deterministic ordering](#deterministic-ordering). 3.4 said the
  order of the source alone, which a source whose model point id column does
  not stand first contradicts.
- [Changes from 3.3](#changes-from-33) lists the exception of `release` and
  `changes` of a document of model point tables from the rule of artifact
  paths, which 3.4 stated under
  [Artifact references](#artifact-references-and-byte-hashes) alone.
- A rejected example of model point tables,
  [negative/invalid-model-point-table/](examples/negative/invalid-model-point-table/),
  whose further table names no link and so breaks reader rule 19 of
  [run.md](run.md#model-point-tables), with the diagnostic
  `invalid_model_point_table`. [run.md](run.md#model-point-tables) states that
  no command of the tool reads a document of model point tables, so none gives
  that diagnostic.
- An example of the [revision-element profile](changes.md#revision-element-profile),
  [reference/changes.elements.json](examples/reference/changes.elements.json),
  a change manifest of 3.5, with the row `revision-elements` of the
  [behaviour matrix](#behaviour-matrix) and the capability "Elements of a
  revision" of the [capability map](#capability-map).
- The order of the elements of a revision, in the
  [revision-element profile](changes.md#revision-element-profile) and under
  [Deterministic ordering](#deterministic-ordering): the whole paths are
  compared by Unicode code point, without normalization or case folding, and a
  deleted file that blocks an added one and comes after it stands directly
  before the added file. 3.4 left both open. The tool of 3.4 already wrote this
  order, so every manifest of elements it wrote keeps it. No reader rule checks
  the order beyond rule 4 of [changes.md](changes.md#change-entry), a
  prerequisite before the change that names it.
- The revisions `not_shown` of a held kind of a
  [walk result](localise.md#walk-result) and of a search result are read from
  the history alone: every revision of the manifest whose `class` names a class
  that carries the kind, so every revision that touches a path of these
  classes, whether or not the stage uses that path. 3.4 said "the revisions of
  these classes" and left open that a revision which changes nothing the stage
  reads is among them. `not_shown` keeps its content.
- Between two results of one revision a walk result and a search result name
  no held kind, see [localise.md](localise.md#held-and-moving-kinds): no
  revision lies between the two. 3.4 said "the walk result names every held
  kind" without a condition, which a walk between two results of one revision
  contradicts where the references of a kind the engine can hold are present
  and equal in both. The tool of 3.4 already wrote `held` empty there, so every
  result it wrote keeps its content.
- The optional member `not_shown_for_stage` of an entry of `held` of a walk
  result and of a search result, after `not_shown`: the revisions of `not_shown`
  that change a path of the entry's classes the engine uses for the stage, in
  history order. An engine may name, per revision, the classes of the changed
  paths it uses for a stage, where a path whose bytes stay the same counts as
  unchanged. The member is present exactly when the engine names them, also
  when it is empty, and absent on every other engine; a document of an earlier
  version does not hold it. A walk result and a search result on an engine that
  does not name them, and those of a walk and a search that hold no kind, hold
  no new member. Neither do those of a walk and a search between two results of
  one revision, which name no held kind.
- When the engine is asked for these classes, see
  [localise.md](localise.md#before-the-first-run): once, by a walk or a search
  that holds a kind, after the checks before the first run and before a state
  runs or anything is written, a search before it reads its target or a walk
  folder. A walk and a search between two results of one revision do not ask:
  no revision lies between the two, and the result names no held kind. An
  answer that names a revision outside the manifest, or for a
  revision a class the manifest does not list for it, or that has another form,
  and an engine that fails to answer, are faults of the call, not diagnostics:
  nothing runs and nothing is written. No diagnostic code is added.
- The held kinds of a search checked against a walk, see
  [localise.md](localise.md#check-against-a-walk): the entries of `held` agree
  in `kind`, `classes`, and `not_shown`, as before, and in
  `not_shown_for_stage` where both the walk result and the search carry it;
  where they name other revisions the search is refused with `walk_mismatch`.
  A walk result without the member is a reference for a search on an engine
  that names these revisions, and the other way round; the search result
  carries the member as the present engine gives it.
- An isolation does not ask the engine for these classes and compares `kind`,
  `classes`, and `not_shown` of a held kind alone, see rule 2 of
  [localise.md](localise.md#before-the-first-subset-run) and the
  [reader rules of a search folder](localise.md#reader-rules-of-a-search-folder):
  it reads a walk folder and a search folder with the member as one without it.
  The isolation result is unchanged.
- An example of the member, [walk-held/](examples/walk-held/), a walk that
  holds a kind: a case of the row `walk` of the
  [behaviour matrix](#behaviour-matrix), which states the member, as the row
  `search` does, and of the capability "Walk" of the
  [capability map](#capability-map). The row of `walk_mismatch` under
  [Diagnostics](#diagnostics) names the member.
- The order of `not_shown` and `not_shown_for_stage`: in history order, see
  [Deterministic ordering](#deterministic-ordering), which named the held kinds
  alone.
- `common.schema.json`: `contract_version` is `3.0`, `3.1`, `3.2`, `3.3`,
  `3.4`, or `3.5`. `run.schema.json` and `compare.schema.json`: the document
  types `model_point_tables` and `breakdown_result` accept `3.4` and `3.5`.
  `run.schema.json`: the optional members `response` and `left_out` of
  `model_point_tables`, which a document of 3.4 does not hold, and the definition
  `left_out_row` of an entry of `left_out`.
  `changes.schema.json`: the closed shape of `revision_element` applies to a
  change manifest of 3.4 and of 3.5. `localise.schema.json`: the definitions
  `isolation_result` and `element_order`, which accept `3.5` alone, with the
  two values of `document` that name them and the definitions `element_ids`
  and `isolation_run`, which an `isolation_result` uses, and the
  optional member `not_shown_for_stage` of the definition `held`, which a
  `walk_result` and a `search_result` admit in a document of `3.5` alone.

A 3.5 reader reads every document written under 3.4 as before, with one
exception: a breakdown rejects the faults of rules 14 to 16 of
[compare.md](compare.md#breakdown-result) in a comparison recorded under 3.4
with their own codes, where the tool of 3.4 gave `request_mismatch`. The
replay of a run recorded under 3.4 with the outcome `error` writes its repeated
response under 3.5; the two responses may differ in `contract_version` only.
The examples of this pack carry `3.0` and stay valid, apart from the examples
of the two document types of 3.4, the manifest of elements, the example of
an isolation with its order file, and the example of a walk that holds a kind,
which carry `3.5`. A reader of 3.4 rejects a 3.5 document with `unsupported_version`, since
a reader accepts exactly the versions it implements.

### Changes from 3.3

Version 3.4 is a minor version. It adds two document types and defines the
realisation type `revision_element`, which engines could declare under 3.3:

- The model point tables of a run, the document type `model_point_tables`: the
  tables in which the state a run read holds what it knows about its model
  points, each a CSV file whose columns carry a kind, `category`, `number`,
  `date`, or `key`, and the key columns by which a further table links to the
  first one, whose first column holds the model point id. A value is text as
  it stands in the source, and an empty field is the missing value. An engine
  may give the tables; no engine is required to. See
  [run.md](run.md#model-point-tables).
- The breakdown result, the document type `breakdown_result`: a compare result
  with the outcome `compared` and its deviation file broken down by the
  attributes of the model points of the two compared runs. Per group of
  quantities that deviate for the same model points it names the attributes of
  the left run with the values of the deviating points and the number of
  compared points that have such a value, the fewest first; it names the
  attributes whose value differs between the two runs, and breaks the added and
  the removed model points down in the same way. It states counts, values, and
  ranges and names no cause. See [compare.md](compare.md#breakdown-result).
- Both types carry `3.4` only: their schemas accept no other version. They are
  written for runs and comparisons recorded under every version a reader of
  3.4 reads.
- The realisation type `revision_element`: a part of one revision, one hunk of
  a file or a whole file, that the engine applies to the files of the release
  of the request. 3.4 fixes its members, the split of a revision into its
  elements, the state of a set of enabled elements, and reader rule 13 of
  [changes.md](changes.md#revision-element-profile). Its shape is closed in a
  document of 3.4; a document of 3.0 to 3.3 keeps the open form of a type an
  engine declares, so a minor version narrows nothing, and a manifest of
  elements written under 3.3 is read and run as before.
- The diagnostic `invalid_model_point_table`: a document of model point tables
  whose tables break reader rules 19 to 22 of [run.md](run.md#model-point-tables).
- The CSV profile admits an empty field in the file of a model point table, as
  the missing value; an export and a deviation file still hold none.
- A document of model point tables repeats `release` and `changes` of the run
  response unchanged, and their paths stay relative to the folder of the
  response: an exception to the rule that a path is relative to the folder of
  the document that carries it, see
  [Artifact references](#artifact-references-and-byte-hashes).
- `common.schema.json`: `contract_version` is `3.0`, `3.1`, `3.2`, `3.3`, or
  `3.4`. `run.schema.json`: the definition `model_point_tables`.
  `compare.schema.json`: the definition `breakdown_result`.
  `changes.schema.json`: the definition `revision_element`, which a change
  manifest of 3.4 applies to every realisation of that type. No other schema
  changes.

Nothing else changes: no member of an earlier document type is added, the
compare result and the signature table are unchanged, and a 3.4 reader reads
every document written under 3.3 as before. The replay of a run recorded under
3.3 with the outcome `error` writes its repeated response under 3.4; the two
responses may differ in `contract_version` only. The examples of this pack carry
`3.0` and stay valid, apart from the two examples of the new types, which carry
`3.4`. A reader of 3.3 rejects a 3.4 document with `unsupported_version`, since
a reader accepts exactly the versions it implements.

### Changes from 3.2

Version 3.3 is a minor version. It opens the history source of the revision
profile the way 3.2 opened the stage table:

- `source`, in a realisation of the type `revision` and in the member `history`
  of a derived manifest, is a lower-case identifier: a lower-case letter, then
  lower-case letters, digits, and underscores, as a stage identifier. Under 3.2
  it was `git` alone. See [changes.md](changes.md#revision-profile).
- The pack defines `git`: its main line is the chain of first parents, and a
  merged branch is one change. An engine that names another source defines that
  source and the main line of its history, which a derived manifest follows,
  see [changes.md](changes.md#derived-manifest). The pack keeps no list of
  further sources.
- `source` is a descriptive statement for a reader without the engine: it says
  how the identifiers of `from`, `to`, and `revision` are read and which
  main-line rule applied. Only the engine interprets it; the core checks only
  that a manifest names one source throughout.
- An engine realises revisions of its own source only. An enabled revision
  whose `source` is not the engine's is a change the engine cannot realise: the
  engine rejects the request with `unsupported_realisation` by rule 11 of
  [changes.md](changes.md#combination-rules), and nothing runs. No diagnostic
  code is added.
- `common.schema.json`: `contract_version` is `3.0`, `3.1`, `3.2`, or `3.3`.
  `changes.schema.json`: `history_source` is the lower-case-identifier pattern.
  One pattern holds for every version 3 document: a 3.0, 3.1, or 3.2 document
  that names another source than `git` is not refused by the schema, but a
  writer of these versions writes only `git`. No other schema changes.

Nothing else changes: no member is added, no diagnostic code is added, the
compare result and the signature table are unchanged. A 3.3 reader reads every
document written under 3.2 as before. The replay of a run recorded under 3.2 with the outcome `error`
writes its repeated response under 3.3; the two responses may differ in
`contract_version` only. The examples of this pack carry `3.0` and stay valid.
A reader of 3.2 rejects a 3.3 document with `unsupported_version`, since a
reader accepts exactly the versions it implements.

### Changes from 3.1

Version 3.2 is a minor version. It opens the stage table for stages an engine
declares, adds one optional member of the run response and one diagnostic code,
and lets a comparison take the quantities of a stage from the two responses it
reads:

- The stage table: a stage is `liability_cashflow`, with the domain reference of
  this pack, or any stage an engine declares, with a domain reference the engine
  names. A stage is supported when the engine declares it. See
  [Stage identifier](#stage-identifier).
- The member `domain_reference` of the run response, an object of `id` and
  `version`: every response that carries the `stage` of a stage the engine
  declares carries it, right after `stage`, with the outcome `succeeded`,
  `failed`, `error`, or `rejected`; a rejection with `unsupported_stage` omits
  it. The pair `liability_cashflow`, `3` is reserved for the domain reference
  this pack publishes. See [run.md](run.md#run-response).
- A response without the member, as every response written under 1.0 to 3.1:
  of the stage `liability_cashflow` it is read as naming
  `{ "id": "liability_cashflow", "version": "3" }`, so the records of earlier
  versions and the runs of 3.2 compare; of any other stage a comparison, a
  replay, a walk, a search, and a regression refuse it with
  `unsupported_stage`, before a state runs. See the
  [reader rule for documents of earlier versions](#version-compatibility).
- The diagnostic `domain_reference_mismatch`: two compared responses that name
  different domain references, by any difference in `id` or `version`, are
  `incompatible`, a second sentence of rule 2 of
  [compare.md](compare.md#compatibility). A walk, a search, a regression, and a
  replay refuse a record whose domain reference differs from the one the engine
  declares for its stage, before a state runs, see
  [localise.md](localise.md#before-the-first-run) and the
  [reader rules of a walk folder](localise.md#reader-rules-of-a-walk-folder).
- Rule 4 of [compare.md](compare.md#compatibility): both responses declare the
  same quantity names in the same order. Under 3.1 rule 7 fixed the order on
  both sides; now the comparison checks it, and two runs whose names stand in
  different orders are `incompatible` with `quantity_mismatch`.
- Rule 7 of [run.md](run.md#result-completeness) is the run's obligation against
  its engine's declaration of the stage. A comparison and a replay check the
  names of a response against no list of their own, for `liability_cashflow`
  too; they reject a name declared twice. So a response that declares a name
  outside the domain reference of its stage, which a 3.1 reader rejected in a
  comparison with `quantity_mismatch`, is no longer rejected by a comparison: it
  is compared when the other response declares the same names in the same
  order.
- A derivation, which compares nothing, reads the record of every stage the
  engine declares, also one written before 3.2 that names no domain reference,
  where a 3.1 reader of the tool refused one of a stage other than
  `liability_cashflow` with `unsupported_stage`.
- A comparison refuses no stage by a list of its own: a compare request that
  names another stage than its two responses is `incompatible` with
  `stage_mismatch` under rule 2, where a 3.1 reader rejected a stage outside
  its list with `unsupported_stage`.
- The compare result and the signature table carry no domain reference. They
  name the stage and the quantities as before; the domain reference is that of
  both compared responses.
- `common.schema.json`: `contract_version` is `3.0`, `3.1`, or `3.2`, and the
  definition `domain_reference`. `run.schema.json`: the optional member
  `domain_reference` of the responses `succeeded`, `failed`, `error`, and
  `rejected`; a rejected response that carries it carries `stage`. No other
  schema changes.
- The replay of a run recorded under 2.0, 3.0, or 3.1 with the outcome `error`:
  its repeated response is written under 3.2 and names the domain reference, so
  the byte comparison of the two responses ignores `contract_version` and
  `domain_reference`, see [compare.md](compare.md#replay-criterion).

A 3.2 reader reads every document written under 3.1 as before, apart from the
checks of a comparison named above. The examples of this pack carry `3.0`: they
are 3.0 documents, name no domain reference, and stay valid. A reader of 3.1
rejects a 3.2 document with `unsupported_version`, since a reader accepts
exactly the versions it implements.

### Changes from 3.0

Version 3.1 is a minor version. It adds one diagnostic code and one reader rule
of a walk folder, extends the replay criterion of a run that ended with an error
to runs recorded under 3.0, and removes nothing:

- The diagnostic `target_only_record`: a regression, a derivation, a walk, and
  a search take the records of full runs, and refuse the record of a
  target-only run, a run whose request names a target, before anything runs and
  before anything is written. Such a record holds no full result: compared
  with a full state it showed coordinates as added or removed, or an end as not
  reproduced. See [localise.md](localise.md#before-the-first-run) and
  [changes.md](changes.md#derived-manifest). The replay of a target-only run is
  unchanged.
- A reader rule of a walk folder: no state's request names a target. A walk
  runs every state in full, so a folder with a target-only state fails the
  reader rules, and a search checked against it refuses it with
  `walk_mismatch`, see [localise.md](localise.md#reader-rules-of-a-walk-folder).
- `common.schema.json`: `contract_version` is `3.0` or `3.1`. No other schema
  changes.
- The replay of a run recorded under 3.0 with the outcome `error`: its repeated
  response is written under 3.1, so the byte comparison of the two responses
  ignores `contract_version`, as for a run recorded under 2.0.

A 3.1 reader reads every document written under 3.0 as before; a 3.0 record of
a target-only run is refused as input of the four procedures above, like a 3.1
one. The examples of this pack carry `3.0`: they are 3.0 documents and stay
valid. A reader of 3.0 rejects a 3.1 document with `unsupported_version`, since
a reader accepts exactly the versions it implements.

### Changes from 2.0

Version 3.0 changes the versions a reader accepts, adds computation paths to
the release identity, aligns every comparison on projection periods, and adds
the opt-in switches `reuse_walk` and `target_only` of the search and the
target-only run they rest on. A document written without a
switch and without a target differs from 2.0 in `contract_version` and, for a comparison on
`policy_month`, in its period numbering only, as long as no model point's first
exported period moves between the compared runs; where one moves, the pairing
of values changes as described below.
The schemas change for the switches and the target alone: they gain optional members, a search
under `reuse_walk` may report 0 runs of its own, the search result ties these
members to the switch, and a target-only run may export no model point, as listed below.

What changes in the versions a reader accepts:

- The replay of a run recorded under 2.0 with the outcome `error`: its repeated
  response is written under 3.0, so the byte comparison of the two responses
  ignores `contract_version`.
- A reader of 3.0 also reads documents of 1.0 and 2.0, under the
  [reader rule for documents of versions 1.0 and 2.0](#version-compatibility).
  A reader of 2.0 rejects a 3.0 document with `unsupported_version`, as its
  pack states.
- A walk folder written under 2.0 is a reference for a search, as a walk folder
  written under 1.0 already was under 2.0.

What the alignment on projection periods changes:

- On `policy_month`, whose origin is the issue date, a comparison puts each run
  on projection periods first: coordinate (p, t) becomes (p, t - s_p), where s_p
  is the first exported period of p in that run, see
  [compare.md](compare.md#alignment). Under 2.0 values were paired by policy
  month, so a model point whose first exported period moved between the two runs
  paired values of different projection periods and showed added and removed
  coordinates. The field names and the schemas do not change: `period`,
  `first_period`, and `last_period` of compare results, deviation files, and
  signature tables, and the sums of walk steps and search contributions, now
  rest on projection periods. Run responses, exports, and run requests keep
  policy months. On every other time basis nothing changes.
- The target of a search counts each model point from its first exported period
  in each run, recorded run or state, and no longer from the older recorded
  export alone, see [localise.md](localise.md#target).

What computation paths add:

- An engine may offer several computation paths for one release, each named by
  its own `engine_version` value, see [Release identity](#release-identity). The
  request chooses the path, and a run never falls back to another one. A state
  of a walk or a search names the release identity of the older result on the
  computation path of the older result, see [localise.md](localise.md#walk).

What the switch `reuse_walk` adds:

- A search checked against a walk may take every state it needs from the walk
  instead of running it, see
  [localise.md](localise.md#reuse-of-the-walks-states). A reused state is no
  run and is named as such.
- `localise.schema.json`: the search result has the optional member `switches`;
  under `reuse_walk` it requires `walk` and `runs.reused`, and `runs.search` may
  be 0; without the switch `runs.search` is at least 1, as before, and neither
  `runs.reused` nor a state with `reused` is allowed. A state of the search
  result may carry `reused` (`true`), in the new definition `search_state`; the
  walk's `state` is `search_state` without `reused`.
- `run-record.schema.json`: the run record has the optional member `switches`.

What the target-only run and the switch `target_only` add:

- A run request may carry `target`: quantities and, optionally, a range of
  projection periods. The engine then computes the target quantities in the
  target window of each model point and evaluates no model check; a model point
  without a period in its window is left out. Every response that repeats the
  request repeats `target`, and rule 6 compares it. See
  [run.md](run.md#target-only-run). A comparison aligns a target-only run by its
  first target period, see [compare.md](compare.md#alignment).
- Under the switch `target_only` a search with a narrowed target runs its inner
  states as target-only runs, keeps the comparison of a contribution on the
  target only, and compares a full state through its target view, see
  [localise.md](localise.md#target-only-inner-states).
- `common.schema.json`: the definitions `quantity_name` and `target`, moved from
  `localise.schema.json`, which references them. `run.schema.json`: the request
  and the responses `succeeded`, `failed`, and `error` have the optional member
  `target`; a succeeded response with `target` may have an empty `model_points`
  and `export.data_rows` 0. `localise.schema.json` and `run-record.schema.json`:
  `switches` may name `target_only`.

The 2.0 pack: [README](../v2/README.md), [run](../v2/run.md),
[changes](../v2/changes.md), [compare](../v2/compare.md),
[localise](../v2/localise.md), and
[domain reference](../v2/domain/liability_cashflow.md).

### Changes from 1.0

What version 2.0 changed from 1.0 is stated in
[Changes from 1.0](../v2/README.md#changes-from-10) of the 2.0 pack.

## Serialization

Messages, change manifests, signature tables, walk results, search results, isolation results,
element orders, model point tables documents, breakdown results, and run records are JSON. Result exports, deviation
files, the files of model point tables, and the wall times of an isolation are CSV.

### JSON profile

- A document is one JSON text as defined by [RFC 8259](https://datatracker.ietf.org/doc/html/rfc8259),
  encoded in UTF-8 without a byte order mark.
- The top-level value is an object. Its member `document` names the document type.
- Member names within one object are unique. A reader rejects a repeated name
  with `duplicate_member`. It does not pick one of the values.
- Numbers are finite. They are read as IEEE 754 binary64 values. JSON has no
  text for a non-finite number, and a reader rejects any extension that adds one
  with `invalid_json`. It rejects in the same way a number that is too large for
  a finite binary64 value, such as `1e999`.
- No string holds a surrogate code point without its pair, not as an escape
  either; a reader rejects one with `invalid_json`.
- A reader rejects a document that violates its schema with `schema_violation`.
- There is no canonical JSON form. White space and member order carry no meaning.
  Equality of results is judged by the compare contract, never by comparing JSON text.

The schemas are [JSON Schema 2020-12](https://json-schema.org/draft/2020-12/json-schema-validation).
They reference each other by file name only and need no network access.

| Document type | Schema |
|---|---|
| `run_request`, `run_response`, `model_point_tables` | [schemas/run.schema.json](schemas/run.schema.json) |
| `change_manifest`, authored or derived from a revision history | [schemas/changes.schema.json](schemas/changes.schema.json) |
| `compare_request`, `compare_result`, `signature_table`, `breakdown_result` | [schemas/compare.schema.json](schemas/compare.schema.json) |
| `walk_result`, `search_result`, `isolation_result`, `element_order` | [schemas/localise.schema.json](schemas/localise.schema.json) |
| `run_record` | [schemas/run-record.schema.json](schemas/run-record.schema.json) |
| shared shapes | [schemas/common.schema.json](schemas/common.schema.json) |

### CSV profile

- An export and a deviation file are CSV files as defined by [RFC 4180](https://datatracker.ietf.org/doc/html/rfc4180),
  with these choices fixed: UTF-8 without a byte order mark, a comma as the
  separator, a line feed as the line end, and a line feed after the last row.
- The first row is the header. Every later row has as many fields as the header.
- A field is quoted only when it contains a comma, a double quote, or a line
  break, which is a line feed or a carriage return. A double quote inside a
  quoted field is doubled.
- A quoted field of a model point table may hold a carriage return, which
  belongs to the value. An export and a deviation file hold none: a reader
  rejects one that does with `export_format`.
- No field is empty. The file of a model point table, since 3.4, is the one
  exception: there an empty field is the missing value, see
  [run.md](run.md#model-point-tables); a row of one empty field is written
  `""`, so that it is no empty line.

### Number format

The number format is strict for a writer and tolerant for a reader.

**Writer grammar.** A writer writes every number of an export and of a
deviation file as decimal text in this form:

- It matches `-?(0|[1-9][0-9]*)(\.[0-9]*[1-9])?(e-?[1-9][0-9]*)?`. The decimal mark
  is a point. There is no thousands separator, no plus sign, no leading zero, no
  trailing zero after the point, and no locale variant.
- Zero is written `0` and in no other way: not `-0`, and not with an exponent.
- Its digits are the shortest that read back to the same binary64 value. `0.1` is
  in writer form; `0.10000000000000001` is not.
- A writer may use the exponent form or the positional form. `1e-7` and
  `0.0000001` are both in writer form.
- A writer writes a period index as an integer that matches `0|-?[1-9][0-9]*`.

**Reader grammar.** A reader accepts every finite decimal number with a point as
the decimal mark:

- It matches `-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?`: an optional minus sign,
  digits, an optional fraction, and an optional exponent with `e` or `E` and an
  optional sign.
- Leading zeros, trailing zeros, a plus sign in the exponent, digits beyond the
  shortest form, and `-0` are accepted. `007`, `1.50`, `1E+7`, and `-0` are read
  as 7, 1.5, 10000000, and 0.
- The text is read as the nearest binary64 value.
- A reader accepts a period index that matches `-?[0-9]+`.

A reader rejects everything else:

- Text for a non-finite value, such as `NaN`, `inf`, or `Infinity`, with any
  sign and in any case, is rejected with `non_finite_value`.
- A decimal comma, a thousands separator, a leading plus sign, hexadecimal
  text, a point without digits on both sides, an empty field, and a number too
  large for a finite binary64 value are rejected with `number_format`.

The exports and deviation files in this pack are in writer form.

## Release identity

A release is identified by a label and a set of opaque references:

```json
{
  "label": "2026Q3",
  "references": [
    { "kind": "input_data", "value": "portfolio extract 2026-09-30, run group 17" },
    { "kind": "parameter_set", "value": "assumption set 2026Q3 revision 4" },
    { "kind": "code_state", "value": "workspace revision 8841" },
    { "kind": "engine_version", "value": "12.4.1" }
  ]
}
```

- `label` is the caller's name for the release.
- Each reference has a `kind` and a `value`. The value is opaque: only the caller
  and the engine know how to resolve it.
- Version 3 registers four kinds: `input_data`, `parameter_set`, `code_state`, and
  `engine_version`. Other kinds are allowed. A release may hold several
  references of one kind. A derived change manifest that names a kind in its
  remainder lists all references of that kind, see
  [changes.md](changes.md#derived-manifest).
- The caller supplies the references. The engine runs the state they name and
  returns them unchanged. The run record stores them unchanged.
- The set should name the complete state: input data, parameters, own code, and
  engine version. What the references leave out cannot be restored later.
- An engine may offer several computation paths for one release, each with its
  own `engine_version` value. The request chooses the path by the value it
  names, and a run never falls back to another path: a path that cannot compute
  the state ends the run with the outcome `error`, see
  [run.md](run.md#error-outcome).

Reader rules:

3. Two release identities are equal when their labels are equal and their
   references are equal as sets. The order of the references carries no meaning.
4. An engine that cannot resolve a reference rejects the request with `unknown_reference`.

## Artifact references and byte hashes

An artifact is a file. A document references it by a relative path and the
SHA-256 of its exact stored bytes, in lower-case hexadecimal:

```json
{ "path": "release/model_points.csv", "sha256": "…64 hexadecimal digits…" }
```

- The path is relative to the directory of the document that carries the
  reference. It uses forward slashes and has no `.` or `..` segment.
- A response and a run record repeat the release identity and the manifest
  reference of the request unchanged, paths included. The documents of one run
  or one comparison that repeat a reference are therefore stored in one
  directory, so that each path resolves to the same file from each of them.
- An exception, since 3.4: a document of model point tables repeats `release`
  and `changes` of the run response unchanged, and their paths stay relative to
  the folder in which the run stored its response, which need not be the folder
  of the document; they are no artifacts of that document. Since 3.5 its member
  `response` names the response, or a copy of it beside the document, as an
  artifact of its own. See [run.md](run.md#model-point-tables).
- Another exception: in the folders of a walk, a search, and an isolation, these
  paths need not lead to their file, and there may be none, or another one: that
  of the artifact of a release reference in a release identity or in
  `remainder`, that of the manifest of a change set that enables no change, and
  those of the files that such a manifest references, directly or through a
  referenced document. The documents and copies there repeat these references
  unchanged, as a recorded result, the engine, the request of a state, or such a
  manifest names them. A reader of a walk folder or of a search folder does not
  ask for a file because of such a reference, see
  [localise.md](localise.md#reader-rules-of-a-walk-folder). Which release
  references are meant is told by the member that holds them, also in a
  [realisation](changes.md#realisation) of a type that an engine declares:
  everything in a member `release` or `releases`, and in a member `remainder`
  that is a list of objects with exactly the members `kind`, `from`, and `to`,
  counts as such, and nothing else does.
- A byte hash is required only where a reference points to an artifact stored as
  a file. Exports, change manifests, patch files, and the documents listed in a
  run record are such files and always carry a hash.
- A release reference carries the member `artifact` only when it points to a
  stored file. Without that member it carries no hash. An engine that cannot hash
  its own state still conforms: its release identity is made of opaque
  references alone.
- A hash covers stored bytes and nothing else. It does not say that two results
  are equal; the compare contract does.

Reader rules:

5. Before using an artifact, a reader checks that the file exists and that its
   bytes have the stated hash. A missing file is rejected with `artifact_missing`,
   a different hash with `artifact_hash_mismatch`. There is no partial acceptance.
   A path that the operating system of the reader takes for one with a drive, as
   Windows takes `D:x.json`, names no file of the directory, also when the
   directory lies on that drive. It counts as the path of a missing file: the
   reader rejects it with `artifact_missing` and asks for no file under it. On a
   system that takes `D:x.json` for the name of a file it names that file.

## Deterministic ordering

A writer orders its output as follows, so that the same content gives the same file:

- Export rows: by model point id, then by period. Model point ids are ordered by
  Unicode code point; periods numerically.
- Export columns: `model_point_id`, `period`, then the exported quantities in the order of
  the domain reference.
- Lists of model points and period ranges: in the same order.
- Rows of a deviation file: by model point id, then by period; the rows of one
  model point and period follow the order of `quantities` of the compare result.
- Rows of a signature table: in the order of the member `quantities` of the
  compare result it is derived from.
- Parameter inventories and parameter diffs: by parameter name, by Unicode code
  point. Rows of a keyed table: by key, element by element; numbers numerically,
  strings by Unicode code point.
- Changes in a manifest: in application order. This order has a meaning, see
  [changes.md](changes.md#combination-rules).
- In a derived manifest: the classes of a change in the order `data`,
  `parameter`, `code`; `determines` by name and `remainder` by kind, both by
  Unicode code point; the references of a remainder entry by `value`, by
  Unicode code point, then by the byte hash of the artifact, then by the path
  of the artifact, a reference without an artifact first. See [changes.md](changes.md#derived-manifest).
- In a manifest of the elements of a revision, whose order is its application
  order: the elements by the path of their file, the whole paths compared by
  Unicode code point, without normalization or case folding; a deleted file
  whose path blocks an added one and comes after it stands directly before the
  added file, several such by path; the elements of one file by their lines.
  See [changes.md](changes.md#revision-element-profile).
- In a manifest of the elements of several revisions, whose order is its
  application order as well: the revisions in the order of the history, the older
  one first, and the elements of each revision as in a manifest of that revision
  alone. See [changes.md](changes.md#elements-of-several-revisions).
- In a walk result: states, steps, and the revisions of a step in history order;
  contributions and totals in quantity order; the held kinds by name, the
  revisions of `not_shown` and of `not_shown_for_stage` of each in history
  order; findings in
  the order the walk meets them. See [localise.md](localise.md#walk-result).
- In a search result: states and contributions in history order; intervals in
  the order judged; the target quantities and the contributions of a
  contribution in quantity order; missed contributions in history order, then
  quantity order; findings in the order the search meets them. See
  [localise.md](localise.md#search-result).
- In an isolation result: the searched elements in the order of the units of
  the first level, then those left out in manifest order; the levels in the
  order of the search, the units of a level and the elements of a unit as the
  level orders them; the held kinds by name, their elements
  in manifest order; the runs in the order they ran; the elements of a run, the
  selected set, and `without` in manifest order; `without_groups` by the first
  element of each group, and the elements of a group, in manifest order. See
  [localise.md](localise.md#isolation-result).
- In a model point tables document: the tables, the first one first; in the
  first table the model point id column first, then its other columns in the
  order of its source; the columns of a further table, and the rows of every
  table, in the order of its source; in every table, since 3.7, a second column
  with the values of a key directly behind its key column; the entries of
  `left_out` in the order of the tables, then by `row`, and the `rules` of an
  entry by number. See [run.md](run.md#model-point-tables).
- In a breakdown result: groups by the number of deviating model points, the
  largest first, then by the position of their first quantity; the quantities
  of a group in quantity order; lines by the number of model points, the
  smallest first, then in column order; the values of a line by Unicode code
  point; `differing` in the column order of the left run, then of the right
  one; the entries of a `detail` by value (a `number` by decimal value, a
  `date` by date, a `category` by Unicode code point), the missing value last;
  its sums in quantity order. See [compare.md](compare.md#breakdown-result).

Order carries meaning in these places only:

- `changes` of a manifest: the application order.
- `quantities` of a response or a compare result: the order of the export columns.
- `diagnostics` of a run response: a comparison takes its code from the first
  entry, and a finding of a walk or a search its diagnostic.
- `key_columns` and `value_columns` of a keyed table, `key` and `values` of its
  rows, and `key`, `old`, and `new` of a row entry of a parameter diff: each
  element belongs to the column at the same position.
- `releases` of the run record of a comparison: the left release, then the right
  one; of a walk, a search, and an isolation: the older release, then the newer
  one.
- `groups` of an element order, and the ids of a group: the order in which an
  isolation searches them.
- `levels` of an isolation result: the order of the search. An entry has no
  name, so its place alone tells which level it is.
- `tables` of a model point tables document: the first entry is the table whose
  first column holds the model point ids.
- `columns` of a table of a model point tables document: each entry belongs to
  the column of the CSV file at the same position.

A reader relies on no other order: not on the order of export rows, of
references, of enabled change ids, or of any other list. A reader rule may still
ask for the order in which the tool writes a list and refuse a document with
another one: for example rule 12 of the
[deviation file](compare.md#deviation-file), the
[check against a walk](localise.md#check-against-a-walk), the reader rules of a
[walk folder](localise.md#reader-rules-of-a-walk-folder) and of a
[search folder](localise.md#reader-rules-of-a-search-folder), and the
[environment rule](localise.md#same-environment).

## Diagnostics

A rejection, an incompatibility, and a run with the outcome `error` each carry
at least one diagnostic. A failed run names its failing model points instead and
has no `diagnostics` member; its code, `model_point_failed`, is implied by the
outcome.

```json
{ "code": "unknown_model_point", "message": "The release holds no model point with this id.", "model_point_ids": ["MP-9999"] }
```

A reader checks in this order: the JSON profile, the contract version, the
schema, and then the reader rules in the numbered order of the contract, unless
the contract states another order for them, as
[run.md](run.md#model-point-tables) does for rule 23 and
[compare.md](compare.md#breakdown-result) for the rules of a breakdown. For the
elements of several revisions
[changes.md](changes.md#elements-of-several-revisions) states the order within
rule 13. A rule of this file applies at the point where a contract rule refers
to it. When several rules are broken, the reader reports at least the diagnostic
of the first broken rule in that order.

`code` is one of the names below. `message` is free text for a person.
`model_point_ids` and `change_ids` name the subjects where there are any.

| Code | Raised when |
|---|---|
| `invalid_json` | The text is not JSON under the JSON profile. |
| `duplicate_member` | An object repeats a member name. |
| `schema_violation` | A document violates its schema. An empty or duplicate selection, a negative tolerance, a missing tolerance profile, and a rounding or a bound above zero without a derivation are cases of it, and so is a target whose first period lies after its last. |
| `unsupported_version` | The contract version is not one the reader implements, or a replay is asked for a run record of version 1.0, or a search under both switches, `reuse_walk` and `target_only`, is given a walk folder with a state that succeeded under 1.0 or 2.0. |
| `unsupported_stage` | The reader does not support the stage: the engine does not declare it, or a response of it names no domain reference. |
| `stage_mismatch` | Documents that belong together name different stages. |
| `domain_reference_mismatch` | Two compared runs name different domain references, or a walk, a search, a regression, or a replay is asked for a record whose domain reference differs from the one the engine declares for its stage, or an isolation reads a folder whose copy of a record is such a record; then nothing runs. |
| `request_mismatch` | A response does not repeat the run id, release identity, change set, or selection of its request, or a run record holds other release identities than the documents it lists. |
| `inconsistent_response` | A response contradicts itself: a model point is listed twice, a period range is reversed, or the stated row count does not fit the ranges. |
| `unknown_reference` | The engine cannot resolve a release reference. |
| `artifact_missing` | A referenced file does not exist, or the operating system of the reader takes its path for one with a drive. |
| `artifact_hash_mismatch` | A referenced file has another hash than stated. |
| `unknown_model_point` | A selection names a model point the release does not hold. |
| `unknown_change` | A change id is not in the manifest. |
| `invalid_inventory` | A parameter inventory repeats a name or a key, or a row does not fit its columns. |
| `invalid_manifest` | A manifest breaks a manifest rule of the changes contract. |
| `unmet_prerequisite` | An enabled change lacks an enabled prerequisite. |
| `elements_not_applicable` | An enabled element of a manifest over several revisions does not fit the state of the selection: a change of an earlier revision that is not enabled wrote a line the element was made on or beside, deleted a line between or beside the lines it was made on, changed a file the element stands for as a whole, added its file, or freed its path, or equal lines leave open whether it did. See [changes.md](changes.md#elements-of-several-revisions). |
| `change_conflict` | Two enabled changes conflict. |
| `unsupported_realisation` | The engine cannot realise a change of this realisation type. |
| `unrelated_revisions` | A change manifest cannot be derived, or the elements of the revisions between two states not be written: the older revision does not lie on the main line of the newer one. |
| `model_point_failed` | The engine could not calculate a model point. Implied by the outcome `failed`. |
| `no_model_point` | The engine has accepted the request and the state it restored holds no model point. Outcome `error`. |
| `invalid_model_point_id` | The engine has accepted the request and the state yields a model point id that the schema of an id forbids. Outcome `error`. |
| `state_not_readable` | The engine has accepted the request and cannot restore or read the state. Outcome `error`. |
| `state_not_calculated` | The engine has accepted the request and read the state, and an error ends the calculation of the selected model points, other than the engine's report that it cannot calculate one of them. Outcome `error`. |
| `number_format` | A number in an export cannot be read under the reader grammar of the number format. |
| `non_finite_value` | A value is not a finite number. |
| `export_format` | An export or a deviation file violates the CSV profile or has the wrong header, or the rows of a deviation file stand in another order than stated. |
| `duplicate_coordinate` | An export repeats a model point and period, or a deviation file repeats a coordinate. |
| `missing_coordinate` | A declared or requested coordinate is absent from the result. |
| `unrequested_coordinate` | A result holds a coordinate that was not requested or not declared. |
| `unit_mismatch` | Two runs declare different units for a quantity. |
| `time_basis_mismatch` | Two runs declare different time bases. |
| `quantity_mismatch` | A run declares a quantity name that the domain reference of its stage does not define, a name twice, or the names in another order than the domain reference; or two compared runs declare different quantity names, or the same names in different orders. |
| `unknown_quantity` | A compare request sets a tolerance for a quantity that the two runs do not declare, a deviation file names a quantity that its compare result does not declare, or the target of a run request names a quantity the engine does not declare. |
| `target_not_supported` | The engine cannot compute the target of a run request: it runs no target-only run. |
| `invalid_model_point_table` | A document of model point tables names a table or a column twice, a further table without a link, a link the first table lacks, or a first column that is no key, or a file of it has another header, a row with another number of fields, a model point id missing or twice, or a number or a date that is none. |
| `non_finite_difference` | The difference of the right and the left value of a common coordinate is not a finite number. |
| `result_mismatch` | A breakdown is asked for the record of a comparison that lists a compare result without the outcome `compared` or with another compare id than its compare request, or another deviation file than that result names. Nothing is written. |
| `response_mismatch` | A breakdown is asked for a comparison whose compare request names a response that is not that of a succeeded run, or that names another run id than the compare result names for its side; nothing is written. Or, by rule 23 of [run.md](run.md#model-point-tables), which no command of the tool applies, a document of model point tables names in `response` a response that is not that of a succeeded run, or whose `run_id`, `release`, or `changes` are not those of the document. |
| `uncompared_model_point` | A breakdown is asked for a comparison whose deviation file names a model point that not both compared responses name. Nothing is written. |
| `not_a_deviation` | A row of a deviation file does not deviate by the tolerance rule of its compare result: its values are equal or differ within the tolerance. |
| `invalid_hold` | A request holds a kind the engine cannot hold, or holds a kind while no change of the type `revision` is enabled. |
| `selection_mismatch` | A walk is asked for two recorded results with different selections. Nothing runs. |
| `reference_mismatch` | A walk is asked for two recorded results whose moving references do not fit the history: the base revision does not name what the older result names, or the last revision not what the newer one names. Nothing runs. |
| `walk_not_attributed` | A search is checked against a walk that does not attribute every revision, or an isolation reads one. Nothing runs. |
| `target_only_record` | A regression, a derivation, a walk, or a search is asked for the record of a target-only run, a run whose request names a target, or an isolation reads a folder whose copy of a record is such a record. Nothing runs. |
| `walk_mismatch` | A search is checked against a walk folder that fails the reader rules of a walk folder, among them a state whose request names a target or whose response names another domain reference than the two records, or whose walk names other records, another tolerance profile, other held kinds, for a held kind other revisions in `not_shown_for_stage` than the search where both name them, another manifest, or ran its states on another request or engine than the search would use; or an isolation reads such a walk folder, or one whose run record does not list the copies of the two recorded runs. Nothing runs. |
| `revision_not_carried` | An isolation is asked for a revision that no step of its walk or contribution of its search carries, also a name that is no revision of the manifest, a revision inside an interval of the search whose ends agree on the target or that the search did not resolve, and every revision of a search that stopped. Nothing runs. |
| `several_revisions` | An isolation is asked for a revision whose step or contribution carries more than one revision. Nothing runs. |
| `no_deviation` | An isolation is asked for a revision whose step contributes to no quantity: the state before the revision already reproduces it. Nothing runs. |
| `invalid_order` | An isolation is given an order file that names an id that is no element of its revision, or one id twice, in one group or in two. Nothing runs. |
| `search_mismatch` | An isolation reads a search folder that fails the reader rules of a search folder or the environment rule: an artifact they ask for missing or altered, a state that does not name its revision, run id, or folder, a contribution that does not lead from a state that succeeded to a later one, a state that ran on another request, engine, or target than the isolation would use, or a search of other records, another manifest, tolerance profile, or held kinds. Nothing runs. |

A walk and a search report what they find in their result, not as a diagnostic:
the findings `state_zero_not_reproduced`, `state_n_not_reproduced`,
`state_did_not_run`, `step_not_compared`, and `non_finite_difference`, see
[localise.md](localise.md#findings), and for a search also
`interval_not_resolved`, see [localise.md](localise.md#findings-of-a-search).
Selections, references, and the derivation are refused for a search and for an
isolation with the diagnostics of the walk.

## Behaviour matrix

The matrix lists the behaviour the contracts require. The row identifiers appear
in [examples/index.json](examples/index.json) as `matrix_rows`.

| Row | Input or state | Required behaviour | Specified in |
|---|---|---|---|
| `complete-run` | Full or subset request with release identity and enabled change set; complete response and record | Accept. Stage, selection, quantities, units, and time basis agree. | [run.md](run.md#result-completeness) |
| `malformed-input` | Empty or duplicate selection, unknown model point id, unsupported version, duplicate member names or coordinates, non-finite value | Reject with the diagnostic of the table above. | [run.md](run.md#selection), [JSON profile](#json-profile), [number format](#number-format) |
| `opaque-release-identity` | Release identity made only of opaque references without byte hashes | Accept. | [Release identity](#release-identity) |
| `inconsistent-result` | Wrong stage; unrequested or missing result coordinates; for a reference that carries a byte hash, a missing artifact or a wrong hash | Reject. There is no successful partial result. | [run.md](run.md#result-completeness), [artifact references](#artifact-references-and-byte-hashes) |
| `model-point-failure` | One model point fails in the engine | The run outcome is `failed` and names the failing points. | [run.md](run.md#failure-outcome) |
| `engine-error` | The engine has accepted the request and cannot restore, read, or calculate the state, or the state holds no model point or a forbidden id | The run outcome is `error` with its diagnostic. Response and run record are written; there is no export. | [run.md](run.md#error-outcome) |
| `incompatible-compare` | Compare with different units, time basis, or domain references | Outcome `incompatible`. There is no comparison result. | [compare.md](compare.md#compatibility) |
| `coverage-difference` | Compare with different selections, or different period ranges for a model point | Added and removed coordinates are reported separately and never replaced by zero. | [compare.md](compare.md#coverage-differences) |
| `tolerance-boundary` | A value exactly at the tolerance boundary | Not a deviation. The inequality is strict. | [compare.md](compare.md#tolerance-rule) |
| `non-finite-difference` | Two finite values whose difference is not finite | The comparison is `rejected` with `non_finite_difference` and names the model points. There is no deviation file and no signature table. | [compare.md](compare.md#tolerance-rule) |
| `deviation-file` | A deviation file with a row that does not deviate by the tolerance rule (equal values or a difference within tolerance), a quantity the result does not declare, or a repeated coordinate | Reject with the diagnostic of the rule. | [compare.md](compare.md#deviation-file) |
| `parameter-diff` | Parameter added, removed, or changed | One typed entry per parameter with the old and the new value. | [compare.md](compare.md#parameter-diff) |
| `signature-table` | A compare result with the outcome `compared` | One row per stage and quantity that deviates, in quantity order, derived from the result and its deviation file alone. The same result and file give the same table; without deviation the table has no row. | [compare.md](compare.md#signature-table) |
| `change-combination` | Enabled changes with an unmet prerequisite or a conflict; a set of revisions that is no prefix; a change of the type `revision` in a manifest without `history`; a held kind the engine cannot hold; an enabled revision whose source is not the engine's | Reject the combination, or the manifest with `schema_violation`; a revision of a foreign source with `unsupported_realisation`. | [changes.md](changes.md#combination-rules), [changes.md](changes.md#revision-profile) |
| `walk` | Two recorded results of one selection whose revisions lie on one main line | Every state from the older to the newer revision runs; state 0 and state n are checked against the two results; per revision and quantity the walk result states whether it contributes, the signed and the absolute sum of the differences, and the signature row. A state that does not run is a finding and its revisions are carried by the next state that runs. The signed sums add up to the difference of state n and state 0. A kind both results name alike and the engine can hold is held at the older release: the walk result names it with the revisions whose effect on it is not shown and, where the engine names per revision the classes of the changed paths it uses for the stage, with those among them that change such a path of the kind's classes. Between two results of one revision the walk result names no held kind. Different selections give `selection_mismatch`, references that do not fit the history `reference_mismatch`, the record of a target-only run `target_only_record`, and nothing runs. | [localise.md](localise.md#walk) |
| `search` | Two recorded results as for a walk, a target of quantities and periods, and optionally a walk folder of the same two records | State 0 and state n run and are checked as the ends of a walk; the history is halved for the target, and only the states needed run. An interval whose ends agree on the target is not divided; an interval of one revision that differs is a contribution in the shape of a walk step; an interval that differs while neither half does gives `interval_not_resolved`. The result states the intervals judged, the contributions, and the runs of both arms with the runs saved, and names the held kinds as a walk result does; checked against a walk, it names the contributions it missed. A walk that does not attribute every revision gives `walk_not_attributed`, one that does not fit `walk_mismatch`, also one with a state whose request names a target, the record of a target-only run `target_only_record`, and nothing runs. Contributions that cancel within one interval are not seen. | [localise.md](localise.md#search) |
| `derived-manifest` | Two results whose release identities name two revisions of one history | One change per revision on the main line after the older revision, in history order, each with the change before it as its only prerequisite; the references no revision fixes and that differ are named as the remainder. The same two results give the same manifest. Revisions that are not on one main line give `unrelated_revisions`, the record of a target-only run `target_only_record`, and no manifest. | [changes.md](changes.md#derived-manifest) |
| `model-point-tables` | The model point tables of the state a run read | One CSV file per table and one document that names each file with its hash, its columns with their kinds, and its links. The first column of the first table is a key that holds every model point id of the run once; an empty field is the missing value. The writer leaves out every row that belongs to no model point of the run and breaks reader rule 21 or 22: each row of an id that the first table repeats, a row of the first table without an id, and a row with a number or a date that is none. The document, of 3.5, 3.6, or 3.7, names each row left out in `left_out` by its table, its number among the rows the engine gives, the rules it breaks, and, for a row of the first table that has one, its model point id. When a row of a model point of the run breaks one of these rules, no document is written. In a document, a table or column named twice, a further table without a link, a link the first table lacks, a missing or repeated id, or a number or date that is none gives `invalid_model_point_table`; in a document of 3.5, 3.6, or 3.7, a `response` that names a response of another stage than the document gives `stage_mismatch`, and one that names a response other than the succeeded run whose `run_id`, `release`, and `changes` the document repeats gives `response_mismatch`. | [run.md](run.md#model-point-tables) |
| `revision-elements` | A change manifest of the elements of one revision, or of several revisions of a span, and a set of its elements enabled in a run request | One change per element, a hunk of a file or a whole file, realised as a `revision_element` that names the revision, the path, and the lines before and after it and holds no line of the file; the elements stand in the order of their paths, compared by Unicode code point, a deleted file that blocks an added one before it, then of their lines. Over several revisions they stand in the order of the revisions first, and each names the span. An older revision that does not lie on the main line of the newer one gives `unrelated_revisions` and no manifest. The state of an enabled set is the release of the request with the enabled elements applied to its files, each hunk at the place that the history of its file gives. An element of another history source gives `unsupported_realisation`, a faulty element `invalid_manifest`, an element that does not fit because a change of an earlier revision is not enabled `elements_not_applicable`, and in a manifest of 3.4, 3.5, 3.6, or 3.7 a realisation of the wrong shape `schema_violation`; nothing runs. | [changes.md](changes.md#revision-element-profile), [changes.md](changes.md#elements-of-several-revisions) |
| `isolate` | A walk folder or a search folder, and a revision that a step of the walk or a contribution of the search carries alone and that contributes | The elements of the revision, as the revision-element profile cuts them, are searched with `ddmin`, over the files, then over the groups of the elements of one file that share an identifier by the token rule, then over the elements, and then, until a level leaves nothing out, over the groups of the selected elements over all files and over the elements in turn, for a set that alone reproduces the step or the contribution under the tolerance profile of the folder, on every coordinate for a walk and on the target for a search, and does not without any one of its elements or any one of its groups over all files. Each subset is a full run of the state before the revision with the held kinds of the folder taken from the older release; the elements of the classes of held kinds are left out and named. The states before and after the revision are taken from the folder; the empty and the full subset do not run, and no subset runs twice. A run that ends `rejected` does not apply, one that ends `failed` or `error` fails in the core; neither reproduces, and both are counted apart. The result names every element by id, every subset run with its outcome and, when it succeeded, its comparison with the state after, the selected set, and the outcome of the selected set without each of its elements and without each of its groups over all files. Of up to three selected elements every combination has been judged; of more, nothing is promised on any other combination. A step or a contribution that carries several revisions gives `several_revisions`, a step that contributes to nothing `no_deviation`, a revision no step or contribution carries `revision_not_carried`, a walk folder that does not fit `walk_mismatch` or `walk_not_attributed`, a search folder that does not fit `search_mismatch`, and nothing runs. An order file gives the groups and the order of the first level instead of the files and the identifiers, and the levels over the groups over all files follow it as well; one that names an unknown id or an id twice gives `invalid_order`. Where the state before or after the revision is a target-only run of the search, a subset may fail where that state computed nothing; such a failure of the full subset, which does not run, is not seen, and the isolation may then select every element. | [localise.md](localise.md#isolation) |
| `breakdown` | A compare result with the outcome `compared`, its deviation file, and the model point tables of both compared runs | Per group of quantities that deviate for the same model points, a line per attribute of the left run that confines them, with the values or the range of the deviating points and the number of compared points with such a value, the fewest first; the attributes whose values differ between the runs; the added and the removed points as groups of their own. Counts, values, and ranges only, no cause. A record or a document that breaks a reader rule is rejected with its diagnostic, among them `request_mismatch`, `stage_mismatch`, `result_mismatch`, `response_mismatch`, and `uncompared_model_point`, and no breakdown is written. | [compare.md](compare.md#breakdown-result) |

## Capability map

Twelve capabilities must be implementable from this pack alone. Each is specified
by the sections named here and shown by at least one example.

| Capability | Specified in | Example cases in `examples/index.json` |
|---|---|---|
| Stage identity | [Stage identifier](#stage-identifier); [run.md, Run request](run.md#run-request); [domain/liability_cashflow.md, Stage](domain/liability_cashflow.md#stage) | `full-run`, `wrong-stage` |
| Subset runs | [run.md, Selection](run.md#selection); [run.md, Result completeness](run.md#result-completeness); [domain/liability_cashflow.md, Selection independence](domain/liability_cashflow.md#selection-independence) | `subset-run`, `empty-selection`, `duplicate-selection`, `unknown-model-point`, `unrequested-coordinate` |
| Per-model-point export | [run.md, Per-model-point export](run.md#per-model-point-export); [CSV profile](#csv-profile); [Number format](#number-format); [domain/liability_cashflow.md, Quantities](domain/liability_cashflow.md#quantities) | `csv-export`, `opaque-identity`, `missing-coordinate`, `duplicate-coordinate`, `non-finite-value` |
| Parameter diff | [compare.md, Parameter model](compare.md#parameter-model); [compare.md, Parameter diff](compare.md#parameter-diff); [run.md, Run record](run.md#run-record) | `compare-result`, `run-record` |
| Signature table | [compare.md, Compare result](compare.md#compare-result); [compare.md, Deviation file](compare.md#deviation-file); [compare.md, Signature table](compare.md#signature-table); [Deterministic ordering](#deterministic-ordering) | `signature-table`, `signature-table-tie`, `signature-table-empty`, `compare-result` |
| Derived manifest | [changes.md, Revision profile](changes.md#revision-profile); [changes.md, Derived manifest](changes.md#derived-manifest); [Release identity](#release-identity); [Deterministic ordering](#deterministic-ordering) | `derived-manifest`, `change-manifest` |
| Walk | [localise.md, Walk](localise.md#walk); [localise.md, Contribution](localise.md#contribution); [localise.md, Walk result](localise.md#walk-result); [changes.md, Revision profile](changes.md#revision-profile) | `walk-result`, `walk-held`, `authored-revision` |
| Search | [localise.md, Search](localise.md#search); [localise.md, Reader rules of a walk folder](localise.md#reader-rules-of-a-walk-folder); [localise.md, Search result](localise.md#search-result) | `search-result` |
| Model point tables | [run.md, Model point tables](run.md#model-point-tables); [CSV profile](#csv-profile); [Number format](#number-format) | `model-point-tables`, `model-points-left-out`, `invalid-model-point-table` |
| Breakdown | [compare.md, Breakdown result](compare.md#breakdown-result); [run.md, Model point tables](run.md#model-point-tables); [Deterministic ordering](#deterministic-ordering) | `breakdown-result` |
| Elements of a revision | [changes.md, Revision-element profile](changes.md#revision-element-profile); [changes.md, Elements of several revisions](changes.md#elements-of-several-revisions); [changes.md, Combination rules](changes.md#combination-rules); [Deterministic ordering](#deterministic-ordering) | `element-manifest`, `element-manifest-span` |
| Isolation | [localise.md, Isolation](localise.md#isolation); [localise.md, Reader rules of a search folder](localise.md#reader-rules-of-a-search-folder); [localise.md, Isolation result](localise.md#isolation-result); [localise.md, Element order](localise.md#element-order); [localise.md, Run record of an isolation](localise.md#run-record-of-an-isolation); [changes.md, Revision-element profile](changes.md#revision-element-profile) | `isolation-result`, `element-order` |

## Examples

The example values are synthetic, built to show the rules, with two exceptions.
The tool wrote the example of a walk that holds a kind,
[examples/walk-held/](examples/walk-held/), on a test engine of two stages with
four synthetic model points, so its values come from the runs of its states.
The values of the example of an isolation, [examples/isolate/](examples/isolate/),
come from a calculation as well, since a subset of the elements of a revision is judged
by its run. No example comes from a real portfolio. The tool computed the
example of an isolation with the engine it is published with, on one revision of that engine's
demonstration history and two of its model points, which are synthetic. Only the
value of the reference `engine_version` was set to the neutral
`engine build 2026.12 export` in place of the engine's own while it ran, so that
every hash holds. Everything else stands as the engine and the history gave it:
the release references, which name the repository of the history and its commits
by their hashes; the model point ids; the paths of the files of the model in the
element ids and descriptions; the log message of the revision, with its trailer,
in the copied manifests; and the messages of the two model points that failed in
a subset run.

| Folder | Content |
|---|---|
| [examples/reference/](examples/reference/) | One bundle: a change manifest with text patches, a full run, a subset run with enabled changes, their exports and run records, and a comparison of the two runs with its deviation file and signature table. Beside it `changes.derived.json`, a change manifest derived from a revision history; it stands for itself and no run of the bundle enables it. Since 3.4 also the model point tables of the full run, `full-run.model-points.json` with the file of its one table, and the breakdown of the comparison by the attribute `sex`, `compare.breakdown.json`; both carry `3.5`, and the model point tables name the response `full-run.response.json` in their member `response`, with its hash. Since 3.5 also `changes.elements.json`, a change manifest of the elements of the second revision of `changes.derived.json`, which carries `3.5`; it stands for itself as well. Since 3.7 also `changes.elements.span.json`, a change manifest of the elements of the first three revisions of `changes.derived.json` on the older state, which carries `3.7` and stands for itself too. |
| [examples/opaque-identity/](examples/opaque-identity/) | A run whose release identity has no byte hash, whose time basis is the valuation year, whose model points are output groups, and which exports six of the eleven quantities. |
| [examples/signature-table/](examples/signature-table/) | A comparison of two runs whose signature table shows a tie, a row with both directions, and several model points. |
| [examples/signature-empty/](examples/signature-empty/) | A comparison of a run with itself: a deviation file with the header alone and a signature table without rows. |
| [examples/walk/](examples/walk/) | A walk over the four revisions of `reference/changes.derived.json`: the walk result, the derived manifest, the response and export of every state, and the compare results and deviation files of the steps that contribute. |
| [examples/walk-held/](examples/walk-held/) | A walk over four revisions that holds the kind `input_data`, since both recorded results name the same input data: three revisions touch a path of the class `data`, and two of them change data the stage uses. The walk result, whose held kind names the three in `not_shown` and the two in `not_shown_for_stage`, the derived manifest, the response and export of every state with its copy of the manifest, and the compare result and deviation file of the one step that contributes. The requests, the run records, and the copies of the recorded runs are left out, as in [examples/walk/](examples/walk/). Documents of version 3.5. |
| [examples/search/](examples/search/) | A search over the same four revisions for the target `Anzahl Verträge` in period 0, checked against the walk of [examples/walk/](examples/walk/): the search result, the derived manifest, the response and export of every state it ran, the compare result and deviation file of its contribution, and the walk result with the documents it references, copied into `walk/`. |
| [examples/isolate/](examples/isolate/) | An isolation of one revision of a demonstration history on two synthetic model points, whose two elements of one file reproduce the step of the walk only together: the isolation result, the manifest of the elements, the response of every subset run with its copy of the manifest and, for the one that succeeded, its export, the comparison of that run with the state after, and the walk result with the documents it references, copied into `walk/`; beside it `order.json`, an order file of the two elements, which stands for itself. Documents of version 3.6. |
| [examples/model-points-left-out/](examples/model-points-left-out/) | The model point tables of a subset run whose engine gives rows that the writer leaves out, two tables of a release named by opaque references: the document, whose member `left_out` names the five rows, and the files of the two tables without them. No run of this pack holds these tables, so the document names no `response`. A document of version 3.5. |
| [examples/negative/](examples/negative/) | One folder per case that must be rejected, that fails, that ends with an error, or that is incompatible. The documents of `state-not-calculated` are of version 3.7. |

`examples/index.json` lists every case with these members:

| Member | Meaning |
|---|---|
| `id` | Name of the case. |
| `expected` | `accept`, `reject`, `failed` (a run whose outcome is failed), `error` (a run whose outcome is error), or `incompatible` (a comparison without a result). |
| `level` | For `reject` only. `schema`: the file named in `failing` violates its schema. `parse`: it violates the JSON profile. `export_format`: a reader cannot read it under the CSV profile or the reader grammar of the number format. `semantic`: every file is well formed and a reader rule is broken. |
| `diagnostic` | The diagnostic code the case leads to. |
| `matrix_rows` | The rows of the behaviour matrix the case shows. |
| `rules` | The sections that specify the behaviour. |
| `shows` | What to look at. |
| `documents`, `exports` | The files of the case, with the schema of each document. `exports` holds the exports and the deviation files. |
| `tables` | Optional. The files of model point tables of the case. |
