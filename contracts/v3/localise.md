# Localise contract

Version 3 of the stage contracts, see [README.md](README.md). The localise
contract fixes procedures of the tool that are built on the run, the changes,
and the compare contracts: the walk, which attributes the deviation between two
recorded results to the revisions between them, and its document, the walk
result; the search, which finds the contributing revisions with fewer runs by
halving the history, and its document, the search result; and, since 3.5, the
isolation, which searches the elements of one revision that a step of a walk or
a contribution of a search carries for a set that alone reproduces it, and its
document, the isolation result.
It is no stage contract. No engine implements it; a walk, a search, and an
isolation run states only through the run contract, and an isolation takes the
elements of a revision as the writer of the
[revision-element profile](changes.md#revision-element-profile) cuts them. The
walk is the reference result; a search never replaces it, and an isolation names
which elements of one of its revisions carry a step or a contribution.

Schema: [schemas/localise.schema.json](schemas/localise.schema.json).

## Walk

A walk starts from two recorded results, the older and the newer one: the run
records of two runs that succeeded without an enabled change. It derives the
change manifest of the history between the revisions they name, see
[changes.md](changes.md#derived-manifest), and runs every state of that history.

- State 0 is the older release. State k is the state after the k-th change of
  the manifest, the revision k. State n, after the last revision, is the newer
  release. When both results name one revision, n is 0.
- Every state is one run of the run contract, with its own request, response,
  export, and run record. The request of state k names the release identity of
  the older result as the present engine records it, on the computation path of
  the older result (see [README.md](README.md#release-identity)), with the label
  of the older result, so that the base release of the manifest is the release
  of the request. Which path a record of another engine version names is the
  engine's matter.
  It enables the first k changes of the manifest, a prefix, see
  [changes.md](changes.md#revision-profile), and selects what both results
  select.
- The states run one after the other, in history order.

### Held and moving kinds

A revision determines some kinds of release reference, see `history.determines`
of the manifest. The walk treats each of them in one of two ways:

- A kind the engine can hold, and whose references are present and equal in both
  recorded results, is **held**: every state takes it from the older release.
  Both results were calculated on it, so the walk calculates every state on it as
  well, even when the history versions it. The request of every state after state
  0 names the held kinds in `changes.hold`, see
  [run.md](run.md#run-request).
- Every other determined kind **moves** with the states: state k takes it from
  revision k.

The walk does not show the effect of a revision on a held input. The walk result
names every held kind with the revisions of the classes that carry it, see
[Walk result](#walk-result). These revisions are read from the history alone:
every revision that touches a path of these classes, whether or not the stage
uses that path. Since 3.5 an engine may name, per revision, the classes of the
changed paths it uses for the stage; the walk result then also names, per held
kind, the revisions among them that change such a path of the kind's classes,
see [Before the first run](#before-the-first-run). Between two results of one
revision no revision lies, and the walk result then names no held kind.

Kinds that no revision determines are not attributed. Where they differ between
the two results they are named as the remainder, as in the derived manifest. An
engine version that differs is such a kind: every state runs on the present
engine, on the computation path of the older result, and the walk goes on.

### Before the first run

The walk checks, in this order, and refuses with the diagnostic named here.
Nothing runs and nothing is written:

1. Both records are records of full runs that succeeded without an enabled
   change, and pass the reader rules of [run.md](run.md#run-record). A record of
   a [target-only run](run.md#target-only-run), whose request names a target, is
   refused with `target_only_record`. The response of each record names the
   domain reference the engine declares for its stage, read under the
   [reader rule for documents of earlier versions](README.md#version-compatibility).
   A record whose response names another one is refused with
   `domain_reference_mismatch`; a record written before 3.2 of a stage other
   than `liability_cashflow`, whose response names none, with
   `unsupported_stage`. Any other record that does not fit is a
   fault of the input, not a diagnostic.
2. Both records name one stage. Otherwise `stage_mismatch`.
3. Both records hold the same selection: both full, or both the same set of
   model point ids. Otherwise `selection_mismatch`.
4. The manifest can be derived. Otherwise the diagnostic of the derivation, such
   as `unrelated_revisions` or `unknown_reference`.
5. For every kind that moves, the engine's identity of the state after the older
   revision names the same references of that kind as the older record, and its
   identity of the state after the newer revision, with the held kinds taken from
   the older release, the same as the newer record. Otherwise
   `reference_mismatch`. The walk compares references for equality only; what a
   reference names is the engine's matter.
6. The engine resolves the release identity of the requests, see rule 4 of
   [README.md](README.md#release-identity).

Since 3.5: a walk that holds a kind, on an engine that names per revision the
classes of the changed paths it uses for the stage, asks the engine for them
once, for the two recorded release identities, after these checks and before a
state runs or anything is written. A search asks in the same way, before it
reads its target or a walk folder. A walk and a search that hold no kind do not
ask. A walk and a search between two results of one revision do not ask either:
no revision lies between the two, so the result names no held kind, also where
both results name the same references of a kind the engine can hold. The answer
names revisions of the manifest only, and for each of them
classes of its `class` in the manifest only. A revision the answer does not name
changes no path the stage uses, and a path whose bytes stay the same, as after a
change of its mode alone, counts as unchanged, also where the manifest lists
its class for the revision. An answer that names another revision or another class,
or that has another form, and an engine that fails to answer, are faults of the
call, not diagnostics: nothing runs and nothing is written. A refusal of the
engine keeps its diagnostic, as in rule 4.

### Ends

State 0 must reproduce the older and state n the newer recorded result. The
recorded result is the left side, the state the right side, and the comparison
follows [compare.md](compare.md) under the tolerance profile of the walk; without
one it is exact. An end is reproduced when the comparison reports no deviation:
the outcome is `compared`, no coordinate deviates, and no coordinate is added or
removed.

- State 0 that does not run, or that does not reproduce the older result, stops
  the walk: no further state runs.
- State n that does not run, or that does not reproduce the newer result, ends
  the walk with a finding.
- When n is 0, state 0 is checked against both results.

### Steps

A step leads from one state that ran to the next state that ran, and carries the
revisions in between. Normally step k leads from state k-1 to state k and carries
revision k.

A state that ends `failed`, `rejected`, or `error` is a finding. The next state
that runs closes the step: a step from state k-1 to state k+1 carries revisions k
and k+1 together, and their contributions are one. When the last state does not
run, the revisions after the last state that ran are named as unattributed.

Each step compares its two states, the earlier one as the left side, under the
tolerance profile of the walk.

## Contribution

Per step and quantity, the walk states:

| Member | Meaning |
|---|---|
| `contributes` | Whether the step contributes to the quantity: a coordinate of the quantity deviates under the tolerance rule, or a coordinate is added or removed. It is true for every quantity of a step whose comparison has no outcome `compared`. |
| `sum` | The signed sum of `right - left` over every coordinate of the quantity in the two exports, both aligned on projection periods as in [compare.md](compare.md#alignment), a coordinate that one export lacks counted as 0. The pairing does not change the signed sum; it changes `absolute_sum` where the first period of a model point moves. |
| `absolute_sum` | The sum of the absolute values of the same differences. It shows effects that cancel within the step, and does not add up across steps. |
| `signature` | The row of the quantity in the signature table of the step, see [compare.md](compare.md#signature-table), when the step contributes and the row exists. |

- Both sums are computed exactly from the values of the two exports, as decimal
  values of binary64 numbers, and written once, rounded to the nearest binary64
  value. A tolerance does not change them: they cover every coordinate.
- A sum that does not fit a finite binary64 value is not written, and the finding
  `non_finite_difference` names the step and the quantity.
- A step that does not contribute to any quantity has no comparison of its own in
  the walk result. A step that contributes references its compare result and, for
  the outcome `compared`, its deviation file.

### Attribution order

A contribution belongs to the revision in history order. A revision whose effect a
later revision overrides keeps its own non-zero step, and the later revision
carries the step back. Where two revisions interact, the interaction lands on the
later one. Another order could attribute differently; the walk does not try one.

### Additivity

Because each state is compared with the state before it, the exact signed sums
of a quantity over all steps add up to the exact difference between state n and
state 0. When both ends are reproduced exactly, that is the deviation between the
two recorded results: the signed sums add up to it exactly as computed, and up to
the rounding of each written sum as written. With a tolerance profile, state 0 and
state n may differ from the recorded results within the tolerances, and the sums
add up to the difference of the two states.

### Stage step

Localising starts with the stage, then the revisions within it. Both records
name one stage, so the stage step is trivial: the walk runs in the stage both
records name, and `stage` of the walk result names it.

## Findings

| Code | Raised when | Then |
|---|---|---|
| `state_zero_not_reproduced` | State 0 does not reproduce the older recorded result. | The walk stops. The finding references the comparison. |
| `state_n_not_reproduced` | State n does not reproduce the newer recorded result. | The finding references the comparison. |
| `state_did_not_run` | A state ends `failed`, `rejected`, or `error`. | The finding holds the diagnostic of the run: its first diagnostic, or `model_point_failed` with the failing model points. Its revision is carried by the next state that runs. State 0 stops the walk. |
| `step_not_compared` | The comparison of a step has no outcome `compared`, for example `non_finite_difference`. | The sums are kept, every quantity contributes, and there is no signature row. The finding holds the diagnostic of the comparison and references it. |
| `non_finite_difference` | A sum does not fit a finite binary64 value. | The sum is not written. |

A walk **attributes every revision** when state 0 and state n ran and are
reproduced. Findings of intermediate states do not change that. Otherwise the
revisions it could not attribute are named in `unattributed`; when state 0 does
not run or is not reproduced, these are all of them.

## Walk result

```json
{
  "document": "walk_result",
  "contract_version": "3.7",
  "stage": "liability_cashflow",
  "walk_id": "walk-run-n-full-run-n1-full",
  "manifest": { "path": "changes.json", "sha256": "…" },
  "older": { "run_id": "run-n-full", "release_label": "N" },
  "newer": { "run_id": "run-n1-full", "release_label": "N+1" },
  "tolerance": { "per_quantity": {} },
  "held": [],
  "remainder": [],
  "ends": { "zero": { "state": 0, "outcome": "reproduced" }, "n": { "state": 4, "outcome": "reproduced" } },
  "states": [ { "state": 0, "run_id": "walk-run-n-full-run-n1-full-state-0", "outcome": "succeeded", "response": { "path": "state-00/response.json", "sha256": "…" }, "export": { "path": "state-00/results.csv", "sha256": "…" } } ],
  "steps": [ { "from_state": 0, "to_state": 1, "revisions": ["…"], "contributions": [ { "quantity": "Netto-Cashflow", "contributes": false, "sum": 0, "absolute_sum": 0 } ] } ],
  "unattributed": [],
  "totals": [ { "quantity": "Netto-Cashflow", "sum": -12.5 } ],
  "findings": []
}
```

The block is shortened: `"…"` stands for hashes and revisions, and the lists for
their full content. [examples/walk/](examples/walk/) holds the walk result of a walk over four revisions with the documents it references: the derived manifest, the response and export of every state with its copy of the manifest, and the compare results and deviation files of the steps that contribute. The requests, the run records, the copies of the recorded runs, and the run record of the walk are left out. [examples/walk-held/](examples/walk-held/) holds, cut in the same way, a walk that holds a kind, whose entry of `held` names three revisions in `not_shown` and two of them in `not_shown_for_stage`.

| Member | Meaning |
|---|---|
| `walk_id` | `walk-<older run id>-<newer run id>`, with the run ids of the two recorded requests. |
| `manifest` | The derived manifest, by artifact reference. |
| `older`, `newer` | The run id and the release label of each recorded result. |
| `tolerance` | The tolerance profile of the walk, in the form of [compare.md](compare.md#compare-request). It is empty without one. |
| `held` | Per held kind: `kind`, the `classes` of the paths that carry it as the engine declares them, and `not_shown`, the revisions of these classes, whose effect on that input the walk does not show: every revision of the manifest whose `class` names one of these classes, so every revision that touches a path of these classes, whether or not the stage uses that path. |
| `not_shown_for_stage` | Since 3.5, in an entry of `held`, after `not_shown`: the revisions of `not_shown` that change a path of the entry's `classes` the engine uses for the stage, as the engine names them, see [Before the first run](#before-the-first-run). The member is present exactly when the engine names them, also when it is empty, and absent on every other engine. A document of an earlier version does not hold it. |
| `remainder` | The remainder of the manifest: the kinds no revision determines that differ between the two results. |
| `ends` | `zero` and `n`: the state checked, and `reproduced`, `not_reproduced` with the comparison, or `not_run`. |
| `states` | Every state that was requested: its number, its revision (absent for state 0), its run id, the outcome of its run, its response, and for `succeeded` its export. |
| `steps` | Every step: `from_state`, `to_state`, the `revisions` it carries, the comparison when it contributes, and one contribution per quantity. |
| `unattributed` | The revisions the walk could not attribute. |
| `totals` | Per quantity the signed sum of `newer - older` over every coordinate of the two recorded exports, computed and written as a contribution. |
| `findings` | The findings, see [Findings](#findings). Each has a `code` and a `message`, and where they apply the `state`, the `revisions`, the `quantity`, the `diagnostic`, and the comparison (`compare`). |

The walk result references the manifest, the responses and exports of the
states, and the compare results with their deviation files. It references no run
record, so the same two records, the same tolerance profile or none, and the
same history give the same walk result, byte for byte, for a writer that writes
the same value in the same way and when every run gives the same response again:
an error can pass, see [run.md](run.md#error-outcome), and an engine may not
repeat its results exactly, see [compare.md](compare.md#replay-criterion).

Ids: a state run has the run id `<walk_id>-state-<k>`. A step is numbered by the
state it ends at; its comparison has the compare id `<walk_id>-step-<k>`. The
checks of the ends have `<walk_id>-state-<k>-check-older` and
`<walk_id>-state-<k>-check-newer`.

Orders:

- `states` and `steps` in history order; `revisions` of a step in history order.
- `contributions` and `totals` in the quantity order of the older recorded
  response, which is that of the domain reference.
- `held` by kind, by Unicode code point; `classes` in the order `data`,
  `parameter`, `code`; `not_shown`, `not_shown_for_stage`, and `unattributed` in
  history order.
- `remainder` as in the derived manifest.
- `findings` in the order the walk meets them: state 0 and its check, then state
  by state with its step, then the check of state n, then the totals.

Schema assertions: every member above is present, apart from
`not_shown_for_stage`, which an entry of `held` may hold in a document of `3.5`,
`3.6`, or `3.7` only; a state has an export exactly
when it succeeded, and a revision exactly when it is not state 0; an end has a
comparison exactly when it is not reproduced; a step carries at least one
revision, holds at least one contribution, and has a comparison exactly when one
of its contributions contributes.

## Run record of a walk

A walk writes a run record with the procedure type `walk`, see
[run.md](run.md#run-record). Its outcome is `attributed` when the walk attributes
every revision and `not_attributed` otherwise. A walk that is refused before the
first run writes no record. It lists the two recorded run records, as copied for
the walk, and the tolerance file when there is one, as inputs; the manifest, the
walk result, and every compare result the walk kept, as outputs; and the release
identities of the older and the newer result, in this order.

## Search

A search starts, as the walk does, from two recorded results, and needs no walk.
It derives the manifest of the history between them and runs only some of its
states, to find the revisions that contribute to a target with fewer runs than a
walk. Its inputs and its checks before the first run are those of the walk, see
[Before the first run](#before-the-first-run): two records, an optional tolerance
profile, the same refusals, and the same held and moving kinds. Every state it
runs is a state of the walk, run in the same way, with its own request,
response, export, and run record. The one exception: under the switch
`target_only` an inner state is run on the target alone, see
[Target-only inner states](#target-only-inner-states).

Known limit: the search does not see contributions that cancel within one
interval. Two revisions whose effects on the target cancel, such as a revision
and its revert, leave the two ends of an interval equal, and the search does not
divide that interval. Only the walk sees them.

### Target

The target is the set of coordinates a search judges: quantities of the older
recorded response and an inclusive range of periods. Without a quantity it holds
every quantity; without a range every period. A search without either covers
every coordinate. A list of quantities that names every quantity of the older
recorded response, without a range, narrows nothing: the search is the one
without a target, and its target is written in the same form.

Target periods are projection periods, counted from the valuation date, see
[domain/liability_cashflow.md](domain/liability_cashflow.md#time-basis) and
[compare.md](compare.md#alignment). On `policy_month` a range such as 0 to 59
thus means the first five projection years of every model point, new business
and business in force alike; on `valuation_year`, which is 1-based, the same five
projection years are 1 to 5. On a time basis whose origin is the valuation date
the projection periods are the periods of the export, as they are. On
`policy_month`, whose origin is the issue date of a model point, the projection
period of a coordinate (model point p, period t) of a run is t - s_p, where s_p
is the first period of p in the export of that same run. Each run, a recorded
run or a state, has its own offsets: a revision that moves the valuation month
of a model point does not move its target coordinates. A target with the
periods 0 to 2 thus judges a model point that starts at period 144 in the older
recorded export on its policy months 144 to 146 there, and on 156 to 158 in a
state in which it starts at period 156.

A quantity the older response does not declare, a range that is not
`FIRST-LAST` with integers 0 <= `FIRST` <= `LAST`, and a range in which neither
recorded export has a coordinate with a projection period inside it are faults of
the call: nothing runs and nothing is written.

Under a target, the search judges an interval on its two states **restricted to
the target**: both runs aligned on projection periods as in [compare.md](compare.md#alignment), the rows whose projection period lies in the target periods, the target quantities only, in the
quantity order of the response, and the entries of the tolerance profile for
those quantities. A failure outside the target, of a value or of its metadata,
cannot change the judgement. Without a target the judgement is that of the full
runs.

### Halving

State 0 and state n run first and are checked as the ends of a walk, see
[Ends](#ends). State 0 or state n that does not run, or that is not reproduced,
stops the search with a finding; when n is 0, state 0 is checked against both
results, and there is no interval.

The search then judges the interval from state 0 to state n for every quantity of
the target. An interval (a, b) is **judged** by comparing state a, the left side,
with state b under the tolerance profile, restricted to the target. It **differs**
for a quantity when a coordinate of the quantity deviates under the tolerance
rule or a coordinate within the target periods is added or removed, as
`contributes` of a walk step. A comparison without the outcome `compared`, for
example `non_finite_difference`, differs for every quantity it judges.

- An interval whose ends agree for a quantity is not divided further for it.
- An interval (a, b) with b - a > 1 that differs is split at m = (a + b) // 2.
  Both halves are judged for the quantities on which (a, b) differs, depth first
  in pre-order, the earlier half first. Each interval is judged once, for the
  quantities its parent passes on.
- A state runs at most once. A midpoint that does not run is replaced by the
  nearest state strictly inside the interval that runs, trying m + 1, m - 1,
  m + 2, and so on; a state that did not run stays known as such and is not
  requested again. When no inner state runs, the interval is one contribution of
  all its revisions together, as a carried step of the walk.
- An interval of one revision that differs is a contribution of that revision.
- An interval that differs for a quantity while neither of its halves differs for
  it gives the finding `interval_not_resolved` for that quantity. Nothing is
  attributed for it: each step inside is below the tolerance, and only their
  sum exceeds it.

A **contribution** of the search has the shape of a step of the walk, see
[Contribution](#contribution): the interval, the revisions it carries, its
comparison, and per quantity of the target `contributes`, the signed and the
absolute sum, written for every quantity of the target. `contributes` is true
for the quantities in `differs` of the interval: among the quantities the
interval is judged for, those its parent passes on, the ones for which its ends
differ. The sums run over the coordinates of the target only and are computed
exactly as in the walk on the restricted states. The comparison the search keeps
for a contribution is that of the two full states, as evidence; under the switch
`target_only` it is that of the two states on the target only, see
[Target-only inner states](#target-only-inner-states). Without a
target, a contribution holds for each quantity with `contributes` true its row
in the signature table of that comparison, when the row exists, and for a
quantity with `contributes` false no row, as a step of the walk. This holds also
for a quantity whose coordinates deviate within the interval while its parent did
not pass it on, for example because its effects cancel over the outer interval.
Under a target a
contribution holds no signature row. A
contribution whose judging comparison has no outcome `compared` gives the finding
`step_not_compared`.

The attribution order of the walk holds: a contribution belongs to the revision
in history order, and when interacting revisions change the target together, the
interaction lands on the later one.

### Runs saved

A walk requests every state, n + 1 runs. The search reports the states it
requested, including those that did not run, and the runs it saved: n + 1 less
its own runs. The runs saved are reported with and without a walk. A state taken
from the walk under the switch `reuse_walk` is not one of its own runs, see
[Reuse of the walk's states](#reuse-of-the-walks-states).

### Check against a walk

A search may be given a walk folder of the same two records. It then checks
itself against the walk and names the contributions it **missed**: per revision
and quantity of the target, the walk shows that the step carrying the revision
changes a target coordinate of that quantity, above tolerance or added or
removed, and no contribution of the search names that revision for that
quantity. A carried step of the walk counts for each revision it carries. Missed
contributions are a measurement, not a failure. A search that stops, because state 0
or state n does not run or is not reproduced, judges no interval and names no missed
contribution.

The check reads the state exports of the walk folder and compares each pair of
consecutive states that ran, a step of the walk, on the target's coordinates
under the tolerance of the walk, as an interval is judged; nothing runs for it.
It always recomputes from the exports; without a target it gives the
`contributes` flags of the walk.

Before anything runs, the search reads the walk folder under the
[reader rules of a walk folder](#reader-rules-of-a-walk-folder) and refuses:

- with `walk_not_attributed` when the walk did not attribute every revision;
- with `walk_mismatch` when the walk folder fails a reader rule, or when the walk
  names other records (by the byte hashes of its copies of the two run records),
  another tolerance profile, other held kinds, or a manifest that differs, byte
  for byte, from the one the search derives again, apart from a
  `contract_version` the reader reads (a walk folder written under 1.0, 2.0,
  3.0, 3.1, 3.2, 3.3, 3.4, 3.5, or 3.6 holds the manifest with `1.0`, `2.0`,
  `3.0`, `3.1`, `3.2`, `3.3`, `3.4`, `3.5`, or `3.6`), or when it fails the
  [environment rule](#same-environment).

The walk holds the same kinds as the search when the entries of `held` agree,
one by one, in `kind`, `classes`, and `not_shown`. Since 3.5
`not_shown_for_stage` is compared as well, but only for an entry that carries it
on both sides, in the walk result and in the search: there it names the same
revisions, otherwise `walk_mismatch`. A walk result without the member, written
on an engine that does not name these revisions or under an earlier version, is
a reference for a search on an engine that names them, and a walk result with
the member for a search on an engine that does not. The search result carries
the member as the present engine gives it, or not at all, whatever the walk
result holds; the copy of the walk keeps its bytes.

A refused search writes nothing.

### Reuse of the walk's states

A search checked against a walk may be asked, with the opt-in switch
`reuse_walk`, to take every state it needs from the walk instead of running it.
The switch needs a walk; without one it is a fault of the call, and nothing runs
and nothing is written. A walk the search refuses, see
[Check against a walk](#check-against-a-walk), is refused under the switch as
well, before anything runs.

Without `target_only` the switch changes no value when every run of the walk
would give the same response again. The environment rule, see
[Same environment](#same-environment), has established before anything runs that
every state of the walk ran on the request the search would send on the present
engine. A state of the walk is therefore the run the search would make, and
reading it instead of running it changes only who ran it. An error can pass, see
[run.md](run.md#error-outcome): a state that ended with `error` in the walk is
taken as it ended, also when a run of the search would succeed. With
[`target_only`](#target-only-inner-states) the search would run an inner state on
the target alone: one that did not succeed in the walk for a reason outside the
target, such as a model check that is false, is still taken as it ended, although
a run on the target would succeed.

A **reused** state is no run of the search. It is read from the copy of the walk
under `walk/` in the search folder: its request `request.json`, its response,
and, when it succeeded, its export, which must be the one the walk result names.
It gets no folder `state-<k>/` of the search and no request is sent for it. Its
entry in `states` keeps the walk's `run_id`, `outcome`, `response`, and `export`,
with paths into `walk/`, and carries `reused` with the value `true`. A reused
state that did not succeed in the walk is a state that did not run: it gives the
finding `state_did_not_run` with the diagnostic of the walk's response, and the
search goes on as for a state it ran that did not run, see
[Halving](#halving).

The halving, the checks of the ends, the intervals, the contributions and their
sums, the findings, and `missed` follow the same rules as without the switch.
The comparisons kept for a contribution or an end reference the reused responses
and run records under `walk/`. In `runs`, `search` counts only the states the
search ran itself and may be 0, `saved` is `walk` less `search`, and `reused`
counts the reused states. The search result and the run record of the search
name the switch in `switches`.

### Target-only inner states

A search with a narrowed target, a proper subset of the quantities or a range of
periods, may be asked, with the opt-in switch `target_only`, to run its inner
states on the target alone. Without a narrowed target the switch is a fault of
the call: nothing runs and nothing is written. The switch may be combined with
`reuse_walk`.

Under both switches a walk folder that holds a state that succeeded with a
response of 1.0 or 2.0 is refused with `unsupported_version`, once the
[check against a walk](#check-against-a-walk) has accepted the folder and
before a state is taken from it; a refused search writes nothing. The search
would take every state it needs from the walk and keep a state of a
contribution by its target view, see below, which carries `target`; a run
response of 1.0 or 2.0 has no such member, so no view of it is a document of
its version. The refusal does not depend on whether the search would keep a
comparison. With one of the two switches alone such a walk folder is read as
any other.

- Every state 0 < k < n the search runs itself is a
  [target-only run](run.md#target-only-run): its request carries the target of
  the search as `target`, `quantities` and, when a range was asked for,
  `periods`. The engine computes the target quantities in the target window of
  each model point and evaluates no model check, so a state whose model check is
  false still runs.
- State 0 and state n are full runs with every check, as without the switch, and
  are checked as the [ends](#ends). A state taken from the walk under
  `reuse_walk` stays as the walk ran it, a full run.
- The judgement of an interval is unchanged: both states restricted to the
  target, see [Target](#target). A target-only run is aligned on projection
  periods by its target, see [compare.md](compare.md#alignment), so a full state
  and a target-only state restricted to the target hold the same coordinates.
- The comparison kept for a contribution is on the target only. Its request
  carries the tolerance profile with the entries of the target quantities only.
  A side that is a target-only run is referenced by its response and run record.
  A side that is a full state, an end or a reused state, is referenced by its
  **target view**: the response and the export of the state restricted to the
  target, as a target-only run of the state returns them. The view repeats the
  members of the response of the state, its `run_id` included, carries `target`,
  and holds the target quantities, the target window of each model point in the
  periods of the time basis, and the rows of those windows; a point whose window
  is empty is left out. It is written once per state, into the folder
  `<state>.target/` at the root of the search folder, for example
  `state-00.target/`, with `response.json`, `results.csv`, and a copy of the
  manifest its change set names, the one that stands beside the response of the
  state. A change set that enables no change needs no manifest; when it names one,
  the view holds a copy only where that manifest stands beside the response of
  the state with its hash. The manifest of a state taken from a walk folder of an
  earlier version carries that version; the view repeats its hash, so it is this
  manifest that stands beside the view, and not the `changes.json` that the
  search writes at the root of its folder. A view is derived and is no
  run: it has no request and no run record, and the compare request names its
  response alone, so that comparison has no parameter diff.
- The checks of the ends stay comparisons of the full states.

The halving, the intervals, the contributions and their sums, the findings, and
`missed` follow the same rules as without the switch. `runs` counts the
target-only runs as runs of the search. The search result and the run record of
the search name the switch in `switches`.

### Reader rules of a walk folder

A walk folder is the folder a walk writes, see [Walk](#walk). A reader of a walk
folder applies these rules; a folder that breaks one is no reference:

- The run record `walk.run-record.json` passes the reader rules of
  [run.md](run.md#run-record), has the procedure type `walk`, and lists
  `walk.result.json` as its result, with its hash.
- The walk result `walk.result.json` passes its schema.
- `states` holds the numbers 0 to n, each once, in order, where n is the number
  of changes of the manifest. State k names revision k of the manifest and the
  run id `<walk_id>-state-<k>`, and `walk_id` is that of the two records.
- Every artifact the walk result, its run record, and the request and the run
  record of every state list exists with its hash, also through a referenced
  document, except the manifest of a change set that enables no change. No rule
  of this list asks for a file because such a manifest references it, directly
  or through a referenced document, or because a release reference names it, be
  it in a release identity or in `remainder`;
  [README.md](README.md#artifact-references-and-byte-hashes) tells which release
  references these are.
- The steps lead from each state that succeeded to the next one that succeeded
  and carry exactly the revisions between them.
- `ends` agree with the outcomes of state 0 and state n: an end that is
  reproduced belongs to a state that succeeded.
- No state's request `request.json`, in its state folder, names a target: a
  walk runs every state in full.
- The response of every state that succeeded names the domain reference of the
  two records, each read under the
  [reader rule for documents of earlier versions](README.md#version-compatibility).

The **state folder** of state k is the folder of its response in the walk
result. It holds the request `request.json`, the response, the export, and the
run record `run-record.json` of the state, and from state 1 on a copy of the
manifest.

### Reader rules of a search folder

Since 3.5. A search folder is the folder a search writes, see
[Search result](#search-result). An isolation reads one under these rules and
refuses a folder that breaks one with `search_mismatch`:

- The run record `search.run-record.json` passes the reader rules of
  [run.md](run.md#run-record), has the procedure type `search`, lists
  `search.result.json` as its result, with its hash, names the switches the
  search result names, and lists as `older_record` and `newer_record` the two
  copies the isolation read.
- The search result `search.result.json` passes its schema. Its `search_id` is
  that of the two records; it names the manifest derived again, byte for byte
  apart from a `contract_version` the reader reads, the tolerance profile, and
  the held kinds of the two records, compared in `kind`, `classes`, and
  `not_shown` alone; its target names quantities of the older
  recorded response, in their order.
- `states` holds each state at most once, in order, among the states 0 to n.
  State k names revision k of the manifest. A state the search ran itself has
  the run id `<search_id>-state-<k>` and its state folder in the search folder;
  a state it took from the walk under `reuse_walk` has the run id of the walk,
  `<walk_id>-state-<k>`, and its state folder below `walk/`.
- `ends` agree with the outcomes of state 0 and state n: an end that ran belongs
  to a state that succeeded.
- Every contribution leads from a state that succeeded to a later state that
  succeeded and carries exactly the revisions between them.
- Every artifact the search result, its run record, and the request and the run
  record of every state list exists with its hash, also through a referenced
  document, except the manifest of a change set that enables no change. No rule
  of this list asks for a file because such a manifest references it, directly
  or through a referenced document, or because a release reference names it, be
  it in a release identity or in `remainder`.
- The response of every state that succeeded names the domain reference of the
  two records, each read under the
  [reader rule for documents of earlier versions](README.md#version-compatibility).
- The search folder passes the [environment rule](#same-environment).

The state folder of a state of a search is the folder of its response in the
search result. It holds what the state folder of a walk holds.

### Same environment

A walk is a reference only for the engine it ran on. For every state k, the
search builds the request it would send itself on the present engine and
compares, as JSON values, its `release`, `changes.enabled`, `changes.hold`, and
`selection` with those of `request.json` in the state folder of state k, and
the `releases` of `run-record.json` in that folder with the release the present
engine records for the request. Both documents must pass their schemas. For
every state after state 0 the manifest the request references must equal, byte
for byte, the manifest the search derives again, apart from its
`contract_version`, so that the enabled revisions
are the same changes. Any difference, for example another engine version, is
`walk_mismatch`, before anything runs.

An isolation applies the rule to the states of a search folder as well: to every
state of its search result, the states the search took from the walk included,
with the request and the run record in its state folder. The request of an inner
state, 0 < k < n, that the search ran itself under the switch `target_only`
names the target of the search as `target`, and no other request names a
target. Any difference is `search_mismatch`, before anything runs.

### Findings of a search

A search has the findings of a walk, with these meanings, and one of its own:

| Code | Raised when | Then |
|---|---|---|
| `state_zero_not_reproduced`, `state_n_not_reproduced` | State 0 or state n does not reproduce its recorded result. | The search stops. The finding references the comparison. |
| `state_did_not_run` | A state ends `failed`, `rejected`, or `error`. | For state 0 or state n the search stops; for an inner state the nearest other state inside the interval that runs is used. The finding holds the diagnostic of the run, for a reused state that of the walk's run. |
| `step_not_compared` | The comparison that judges a contribution has no outcome `compared`. | Every quantity the interval judges differs. The finding holds the diagnostic and references the kept comparison. |
| `non_finite_difference` | A sum of a contribution does not fit a finite binary64 value. | The sum is not written. |
| `interval_not_resolved` | An interval differs for a quantity while neither half differs for it. | Nothing is attributed for that quantity. The finding names the interval by its revisions and its later state, and the quantity. |

## Search result

```json
{
  "document": "search_result",
  "contract_version": "3.7",
  "stage": "liability_cashflow",
  "search_id": "search-run-n-full-run-n1-full",
  "walk": { "walk_id": "walk-run-n-full-run-n1-full", "result": { "path": "walk/walk.result.json", "sha256": "…" } },
  "manifest": { "path": "changes.json", "sha256": "…" },
  "older": { "run_id": "run-n-full", "release_label": "N" },
  "newer": { "run_id": "run-n1-full", "release_label": "N+1" },
  "tolerance": { "per_quantity": {} },
  "held": [],
  "remainder": [],
  "ends": { "zero": { "state": 0, "outcome": "reproduced" }, "n": { "state": 4, "outcome": "reproduced" } },
  "states": [ { "state": 0, "run_id": "search-run-n-full-run-n1-full-state-0", "outcome": "succeeded", "response": { "path": "state-00/response.json", "sha256": "…" }, "export": { "path": "state-00/results.csv", "sha256": "…" } } ],
  "target": { "quantities": ["Netto-Cashflow"], "periods": { "first": 0, "last": 59 } },
  "intervals": [ { "from_state": 0, "to_state": 4, "revisions": ["…"], "differs": ["Netto-Cashflow"] } ],
  "contributions": [ { "from_state": 0, "to_state": 1, "revisions": ["…"], "compare": { "result": { "path": "interval-00-01.compare.result.json", "sha256": "…" } }, "contributions": [ { "quantity": "Netto-Cashflow", "contributes": true, "sum": -12.5, "absolute_sum": 12.5 } ] } ],
  "runs": { "walk": 5, "search": 4, "saved": 1 },
  "missed": [],
  "findings": []
}
```

The block is shortened as that of the walk result.
[examples/search/](examples/search/) holds the search result of a search over the
four revisions of the walk example for the target `Anzahl Verträge` in period 0,
checked against that walk, with the documents it references, the copied walk
result among them. As in the walk example, the requests, the run records, the
copies of the recorded runs, and the run record of the search are left out.

| Member | Meaning |
|---|---|
| `search_id` | `search-<older run id>-<newer run id>`. It does not name the target; one folder holds one search. |
| `switches` | The opt-in switches that were on, by name and in name order: `reuse_walk`, see [Reuse of the walk's states](#reuse-of-the-walks-states), and `target_only`, see [Target-only inner states](#target-only-inner-states). Absent when no switch was on. |
| `walk` | With a walk only: its `walk_id` and the copied walk result `walk/walk.result.json`, by artifact reference. |
| `manifest`, `older`, `newer`, `tolerance`, `held`, `remainder`, `ends` | As in the walk result, `held` with `not_shown_for_stage` where the engine of the search names the revisions that change a path the stage uses. |
| `states` | Every state the search requested, in the form of the walk result. Under `reuse_walk` every state it took from the walk, with `reused` true, the walk's run id, and paths into `walk/`. |
| `target` | `quantities`, in quantity order, and, when a range was asked for, `periods` with `first` and `last`, projection periods counted from the valuation date, see [Target](#target). |
| `intervals` | Every interval judged: `from_state`, `to_state`, the `revisions` between them, and `differs`: among the quantities the interval is judged for, those its parent passes on, the ones for which its ends differ. |
| `contributions` | Every contribution found, in the shape of a step of the walk. |
| `runs` | `walk`, the n + 1 states a walk requests; `search`, the states the search requested and ran itself; `saved`, the difference. With a walk, `walk` equals the number of its states. Under `reuse_walk` also `reused`, the states taken from the walk. |
| `missed` | With a walk only: the revisions and quantities the search missed, see [Check against a walk](#check-against-a-walk). |
| `findings` | The findings, see [Findings of a search](#findings-of-a-search), in the form of the walk result. |

The search folder holds, like a walk folder, `changes.json`, `older/`,
`newer/`, and `tolerance.json` when a file names the tolerance profile; one
folder `state-<k>/` per state run, and none for a reused state; under
`target_only` one folder `state-<k>.target/` per target view; at the root the comparisons it keeps,
`interval-<a>-<b>.compare.*` for a contribution and the checks of the ends as in
the walk; `search.result.json` and `search.run-record.json`. With a walk, the
folder `walk/` holds byte copies of `walk.result.json`, `walk.run-record.json`,
the request and the run record of every state, and every file any of them
references, directly or through a referenced document, in their relative layout,
so that every reference of the copied walk resolves inside the search folder,
with two exceptions. The artifact of a release reference in a release identity
or in `remainder` is not copied: `walk/` holds the file only where something
other than such a reference names it as well. The manifest of a change set that
enables no change, which a walk folder need not hold, is copied with every file
it references in turn, such an artifact again excepted, where the walk folder
holds them all, each with its hash, and is left out otherwise.

The search result references no run record, so the same two records, the same
target, the same tolerance profile or none, the same walk folder or none, the
same switches, and the same history give the same search result, byte for byte,
when every run gives the same response again.

Ids: a state run has the run id `<search_id>-state-<k>`; the comparison kept for
a contribution the compare id `<search_id>-interval-<a>-<b>`; the checks of the
ends `<search_id>-state-<k>-check-older` and `<search_id>-state-<k>-check-newer`.

Orders:

- `states` and `contributions` in history order; `revisions` in history order.
- `intervals` in the order judged.
- `quantities` of the target, `differs`, and the contributions of a contribution
  in the quantity order of the older recorded response.
- `missed` in history order, then in quantity order.
- `findings` in the order the search meets them.

Schema assertions: every member above is present, `walk` and `missed` exactly
together, `switches` optional; an entry of `held` may hold
`not_shown_for_stage` in a document of `3.5`, `3.6`, or `3.7` only; under
`reuse_walk`
`walk` and `runs.reused` are
present, and without it neither `runs.reused` nor a state with `reused` is; a
contribution has a comparison and contributes to at least one quantity; the
assertions of a state of the walk result hold apart from `reused`, which only a
search state under `reuse_walk` carries; the assertions of an end of the walk
result hold.

## Run record of a search

A search writes a run record with the procedure type `search`, see
[run.md](run.md#run-record). Its outcome is `searched` when both ends ran and are
reproduced, also with missed contributions, and `stopped` otherwise. A search
that is refused before the first run writes no record. It lists the two recorded
run records, as copied for the search, the tolerance file when there is one, and
the copied walk result when there is a walk, as inputs; the manifest, the search
result, and every compare result the search kept, as outputs; and the release
identities of the older and the newer result, in this order. Under `reuse_walk`
or `target_only` it names the switches that were on in `switches`, see
[run.md](run.md#run-record). A target view is no run and is not listed.

## Isolation

Since 3.5. The isolation, the search within a revision, starts from a step of a
walk or a contribution of a search that carries one revision and searches the
elements of that revision, see [changes.md](changes.md#revision-element-profile),
for a set that alone reproduces the step or the contribution and that no longer
reproduces without any one of its elements: a **1-minimal** set. Since 3.6 it no
longer reproduces without any one of its groups either, the elements over all
files that share an identifier, see [Delta debugging](#delta-debugging). It
selects among the elements as they are cut and names them by id: neither its
result nor what it prints holds a line of a file. The walk stays the reference
result.

### Input of an isolation

An isolation reads a walk folder, see
[Reader rules of a walk folder](#reader-rules-of-a-walk-folder), or a search
folder, see [Reader rules of a search folder](#reader-rules-of-a-search-folder),
and optionally an order file, a document `element_order`, see
[Element order](#element-order). It is given one revision: its full identifier,
or a prefix that names one revision of the manifest of the folder and no other.
An empty name is a fault of the call, found before the folder is read. A folder
that holds neither a walk result nor a search result, and a prefix of several
revisions, are faults of the call as well: nothing runs and nothing is written.
A walk folder or a search folder written under an earlier version the reader
reads is read as a search checked against a walk reads a walk folder: its change
manifests may differ from the manifest derived again in `contract_version` only.
The step or the contribution that carries the revision leads from the **state
before** the revision to the **state after** it. The isolation takes both states
from the folder; neither runs again.

### Before the first subset run

The isolation checks, in this order, and refuses with the diagnostic named here.
Nothing runs and nothing is written:

1. The copies of the two recorded runs in the folder, which the run record of
   the walk or the search lists as `older_record` and `newer_record`, pass the
   checks of [Before the first run](#before-the-first-run), with the tolerance
   file the record lists, and with their diagnostics. A run record that cannot
   be read, that does not list each copy once and a tolerance file at most once,
   or that lists a file the folder does not hold, is `walk_mismatch` for a walk
   folder and `search_mismatch` for a search folder.
2. A walk folder passes the reader rules of a walk folder and the
   [environment rule](#same-environment): otherwise `walk_not_attributed` or
   `walk_mismatch`, as for a search checked against a walk. A search folder
   passes the reader rules of a search folder and the environment rule:
   otherwise `search_mismatch`. The isolation does not ask the engine which
   revisions change a path the stage uses: of a held kind it compares `kind`,
   `classes`, and `not_shown` alone, in a walk folder and in a search folder,
   and reads a folder that holds `not_shown_for_stage` as one that does not.
3. A step of the walk or a contribution of the search carries the revision;
   otherwise `revision_not_carried`, also for a name that is no revision of the
   manifest. A search names no contribution for a revision inside an interval
   whose ends agree on its target, or that it did not resolve, see
   [Halving](#halving), nor for any revision when it stopped: no contribution
   carries such a revision. The step or the contribution carries no other
   revision; otherwise `several_revisions`. A step of a walk contributes to a
   quantity; otherwise `no_deviation`, since the state before already reproduces
   it. A contribution of a search always contributes.
4. The order file, when one is given, passes the JSON profile, its contract
   version, and its schema, with their diagnostics, see
   [README.md](README.md#diagnostics). A file that does not exist is a fault of
   the call.
5. The engine splits the revision into its elements against the revision before
   it on the main line, as the writer of the
   [revision-element profile](changes.md#revision-element-profile) does. An
   engine that does not split a revision is a fault of the call, and so are a
   revision that yields no element under the profile and an isolation in which
   every element of the revision is of the classes of held kinds, see
   [Subset runs](#subset-runs).
6. The order file names only elements of the revision, each once: an id that is
   no element of the revision, and an id named twice, in one group or in two,
   are `invalid_order`.
7. The engine resolves the release identity of the subset runs, see rule 4 of
   [README.md](README.md#release-identity).

### Subset runs

A **subset** is a set of the elements of the revision. Every subset the
isolation judges is one run of the run contract:

- Its request names the release identity of the state before the revision as the
  present engine records it: the state after the revision before it, or the
  older release when the step leads from state 0, on the computation path of the
  older result, with the held kinds taken from the older release, and with the
  label of the older result.
- It enables the elements of the subset, in manifest order, from the manifest of
  the elements of the revision, whose `base_release` is that label, and names
  nothing in `changes.hold`.
- It selects what the two recorded results select, and names no target: every
  subset run is a full run, also when the search ran its inner states on the
  target alone.

A kind the folder holds, see [Held and moving kinds](#held-and-moving-kinds), is
taken from the older release by the release identity of the request itself, as
every state of a walk or a search takes it; reader rule 12 of
[changes.md](changes.md#revision-profile) allows `changes.hold` only with an
enabled revision. The elements of the classes of held kinds are left out of
every subset and named in the result, so that reader rule 13 never meets a file
of those classes.

The run of subset n has the run id `<isolation_id>-run-<n>` and runs in the
folder `run-<n>` of the isolation, n written with at least three digits, for
example `run-001`, which holds a copy of the manifest of the elements.

### Judgement of a subset

A subset run that succeeded **reproduces** when it agrees with the state after:
compared under the tolerance profile of the folder, the subset run as the left
side and the state after as the right side, restricted to the target as an
interval of a search is judged, see [Halving](#halving), it differs for no
quantity of the target. The target of a walk is every coordinate; the target of a
search is its target, see [Target](#target), on which the search judged its
intervals. A state after that is a target-only run of the search is aligned by
its target, as an inner state of the search is judged.

- A subset run that ends `rejected` **does not apply**: for example an added file
  enabled without the deletion that blocks its path, which combination rule 8 of
  [changes.md](changes.md#combination-rules) refuses.
- A subset run that ends `failed` or `error` **fails in the core**: for example a
  part of the code that reads a name another element defines.
- Neither reproduces. Both are counted apart from the runs that succeeded.
- The empty subset is the state before: it does not reproduce, since the step
  or the contribution contributes. The full subset, every element that is not
  left out, is the state after: it reproduces. Neither runs.

Known limit: a state before or after that is an inner state the search ran
itself under the switch `target_only` is a target-only run. It computed only the
target quantities, in the target window of each model point, and evaluated no
model check. Every subset is a full run on the state before, so it may fail
where that state computed nothing: a model check, a quantity outside the target,
a period outside a target window, or a model point whose window is empty. The
full subset is taken as reproducing without a run, and the isolation does not
see such a failure of it. A check or a value that only a full run computes can
make every subset with some element fail in the core; the isolation then selects
every element, although the state it was given reproduces.

For every subset run that succeeded, the isolation keeps the comparison of the
subset run with the state after as evidence, at the root of the folder as
`run-<n>.compare.*`, with the compare id `<isolation_id>-run-<n>-check`, in the
way the folder keeps its own comparisons:

- From a walk folder, and from a search folder without the switch `target_only`,
  the comparison of the two full runs under the tolerance profile of the folder.
  The state after is named by its response and run record in the copy of the
  folder.
- From a search folder under the switch `target_only`, the comparison on the
  target only, with the tolerance profile restricted to the target quantities,
  as the search keeps the comparison of a contribution, see
  [Target-only inner states](#target-only-inner-states). The subset run, a full
  run, is named by its target view, written into `run-<n>.target/` at the root
  of the folder. A state after that is a target-only run is named by its response
  and run record in the copy; a state after that is a full run, an end or a
  state the search took from the walk, by its target view, written once into
  `<state>.target/` at the root of the folder, for example `state-02.target/`,
  with the state numbered as in the search folder. A view holds a copy of the
  manifest its change set names.

### Delta debugging

The isolation searches with `ddmin` as Zeller and Hildebrandt published it in
2002 ("Simplifying and Isolating Failure-Inducing Input", IEEE Transactions on
Software Engineering 28(2)), level by level, each time over a list of **units**,
sets of elements. A list of units is judged by the subset of their elements.
Each level starts from a list whose elements together reproduce, as ddmin(c, 2):

- A list c of one unit is returned.
- c is cut into n parts: part i, for i from 0 to n - 1, holds the units of c from
  position i·|c|/n up to position (i + 1)·|c|/n, both rounded down, the second
  one excluded.
- When a part reproduces, the parts judged in order, the search goes on with
  ddmin(part, 2).
- Otherwise, when a complement reproduces, c without one part, the complements
  judged in the order of their parts, with ddmin(complement, max(n - 1, 2)).
- Otherwise, when n < |c|, with ddmin(c, min(2n, |c|)).
- Otherwise c is returned.

Without an order file the search starts with three levels, each over the units
the level before kept:

1. **Files**: one unit per file, the searched elements of that file, the files
   in the order of their first element in the manifest. The level starts from
   every searched element, the full subset.
2. **Identifiers**: for the files the first level kept, the groups of the
   elements of one file that share an identifier, each a unit with its elements
   in manifest order, the units ordered by their first element.
3. **Elements**: every element of the groups the second level kept, each a unit
   of its own, in the order of their groups.

The groups follow a **token rule** that reads no grammar, so that it holds for a
file of any language. A token is a maximal run of ASCII letters,
digits, and `_` that starts with a letter or `_`, read as UTF-8 from the lines
an element takes away and the lines it puts in, without its context lines. An
element that stands for a whole file reads every line of its file, and one of a
file that is not UTF-8 none. An element **changes** a token that stands in its
added lines and not in its removed lines, or in its removed lines and not in its
added lines. Two elements **share an identifier** when one token is changed by
both. A group is a connected component of that relation: two elements stand in
one group when a chain of elements that share an identifier joins them. An
element that shares none stands alone. The second level forms the groups of each
file on its own, so none of them joins elements of two files. The isolation
reads the tokens; its result and what it prints name none of them.

With an order file the search starts with two levels instead:

1. **Groups of the order file**: each group of the file, in the order of the
   file, its elements in the order of the group. An element left out for held
   kinds is dropped from its group, and a group left empty is dropped. Every
   searched element the file does not name follows, each a group of its own, in
   manifest order. The level starts from every searched element, the full
   subset.
2. **Elements**: every element of the groups the first level kept, each a unit
   of its own, in the order of their groups.

The file gives the groups and the order; the isolation judges every subset
itself and accepts no other judgement.

Since 3.6 the search goes on from there, with an order file and without one.
Elements of which none can be left out alone may still go together: the places
at which a revision renames a parameter fail in the core one without the other,
and all of them together move no value. The elements selected so far are
therefore grouped once more by the token rule, now over all files, so that a
group may join elements of several files. When they form at least two groups, at
least one of which holds two elements or more, two levels take turns:

- **Groups of the selected elements**: each group a unit with its elements in
  manifest order, the units ordered by their first element.
- **Elements**: when the level before left a group out, every element of the
  groups it kept, each a unit of its own, in the order of their groups. The
  elements this level returns are grouped anew, since an element that went may
  have joined two groups.

The search ends with the first of these levels that leaves nothing out, or when
the selected elements form one group or each stand alone.

Each subset is judged once: the isolation keeps the outcome of every subset by
its set of elements, and a subset known before does not run again, at any level.
The empty and the full subset are known without a run. The **selected** set
holds the elements of the units the last level returns. When the search ends, the
isolation judges the selected set without each one of its elements and, since
3.6, without each one of its groups over all files, from the kept outcomes: the
levels have judged each of these subsets. The selected set reproduces, and
without any one of its elements or any one of its groups it no longer does.

Of a selected set of up to three elements the levels have judged every
combination, and none but the whole set reproduces: a level over the elements
ends only when no element alone reproduces and no set without one of them does.
Known limit: of more than three selected elements the isolation promises nothing
on any other combination. Several of them may still go together when the token
rule does not show them as a group of their own: when they share no token, or
when a common word, such as a keyword of the language, joins them to an element
that carries the deviation. Only a judgement of every combination would show that
none can be left out, and the isolation does not try them all.

## Isolation result

```json
{
  "document": "isolation_result",
  "contract_version": "3.7",
  "stage": "liability_cashflow",
  "isolation_id": "isolate-walk-run-n-run-n1-1",
  "walk": { "walk_id": "walk-run-n-run-n1", "result": { "path": "walk/walk.result.json", "sha256": "…" } },
  "step": { "from_state": 0, "to_state": 1, "revision": "909eeec…", "compare": { "result": { "path": "walk/step-01.compare.result.json", "sha256": "…" }, "deviations": { "path": "walk/step-01.compare.deviations.csv", "sha256": "…" } } },
  "tolerance": { "per_quantity": {} },
  "target": { "quantities": ["Anzahl Verträge", "Bruttobeitrag", "…"] },
  "manifest": { "path": "elements.json", "sha256": "…" },
  "held": [],
  "elements": ["909eeec…:risikolebensversicherung/RLV_DE_S/Projection/__init__.py:1", "909eeec…:risikolebensversicherung/RLV_DE_S/Projection/__init__.py:2"],
  "levels": [ { "units": [["909eeec…:…/__init__.py:1", "909eeec…:…/__init__.py:2"]] }, { "units": [["909eeec…:…/__init__.py:1", "909eeec…:…/__init__.py:2"]] }, { "units": [["909eeec…:…/__init__.py:1"], ["909eeec…:…/__init__.py:2"]] } ],
  "runs": [
    { "run": 1, "run_id": "isolate-walk-run-n-run-n1-1-run-1", "elements": ["909eeec…:…/__init__.py:1"], "outcome": "failed", "reproduces": false, "response": { "path": "run-001/response.json", "sha256": "…" } },
    { "run": 2, "run_id": "isolate-walk-run-n-run-n1-1-run-2", "elements": ["909eeec…:…/__init__.py:2"], "outcome": "succeeded", "reproduces": false, "response": { "path": "run-002/response.json", "sha256": "…" }, "compare": { "result": { "path": "run-002.compare.result.json", "sha256": "…" }, "deviations": { "path": "run-002.compare.deviations.csv", "sha256": "…" } } }
  ],
  "selected": ["909eeec…:…/__init__.py:1", "909eeec…:…/__init__.py:2"],
  "without": [ { "element": "909eeec…:…/__init__.py:1", "reproduces": false, "run": 2 }, { "element": "909eeec…:…/__init__.py:2", "reproduces": false, "run": 1 } ],
  "without_groups": [ { "elements": ["909eeec…:…/__init__.py:1", "909eeec…:…/__init__.py:2"], "reproduces": false } ],
  "counts": { "succeeded": 1, "does_not_apply": 0, "fails_in_core": 1 }
}
```

The block is shortened: `"…"` stands for hashes, the rest of a revision
identifier or a path, and further quantities.
[examples/isolate/](examples/isolate/) holds the isolation result of one
revision of a demonstration history, computed on two synthetic model points: the
revision adds a fixed charge to the premium in two elements of one file, and the
first reads the name the second defines, so both change that token and form one
group: the first two levels hold one unit each and run nothing. Alone the first
element fails in the core and the second does not reproduce, so both are
selected. They form one group over all files as well, so no further level
follows, and without that group the empty subset is left, which does not run.
The example holds the documents the result references, the copied
walk among them; the requests, the run records, the copies of the recorded runs,
and the wall times are left out.

| Member | Meaning |
|---|---|
| `isolation_id` | `isolate-<walk_id>-<k>` or `isolate-<search_id>-<k>`, where k is the state the step or the contribution leads to. |
| `walk` | From a walk folder: the `walk_id` of the walk and the copied walk result `walk/walk.result.json`, by artifact reference. |
| `search` | From a search folder: the `search_id` of the search and the copied search result `search/search.result.json`, by artifact reference. |
| `step` | The step or the contribution that carries the revision: `from_state`, `to_state`, the `revision`, and its comparison in the copy of the folder. |
| `tolerance` | The tolerance profile of the walk or the search, in the form of [compare.md](compare.md#compare-request). |
| `target` | The target the subsets are judged on, in the form of the target of a [search result](#search-result): for a walk every quantity of the older recorded response, without periods; for a search its target. |
| `manifest` | The manifest of the elements of the revision, `elements.json`, by artifact reference. |
| `order` | With an order file only: its copy `order.json`, by artifact reference. |
| `held` | Per kind the walk or the search holds: `kind`, the `classes` that carry it as the engine declares them, and the `elements` of these classes, which no subset holds. |
| `elements` | Every element of the revision: those searched, in the order of the units of the first level, then those left out, in manifest order. |
| `levels` | The levels of the search, files, identifiers, and elements, or with an order file its groups and elements, and since 3.6 after them the groups of the selected elements and the elements in turn, as far as the search went, each with the `units` it started from, each unit by the ids of its elements, in the order of the level. |
| `runs` | Every subset run, in run order: its number `run`, its `run_id`, the `elements` it enables, the `outcome` of its run, whether it `reproduces`, its `response`, and for the outcome `succeeded` its comparison with the state after, `compare`. |
| `selected` | The selected set, by element id. |
| `without` | Per selected element: the `element`, whether the selected set without it `reproduces`, and the `run` of that subset, absent for the empty subset. |
| `without_groups` | Optional, since 3.6: per group of the selected elements over all files, an element that shares no identifier being a group of its own: the `elements` of the group, whether the selected set without them `reproduces`, and the `run` of that subset, absent for the empty subset. An isolation always writes it; a document of 3.5 does not hold it. |
| `counts` | The subset runs that `succeeded`, those that do not apply, `does_not_apply`, and those that fail in the core, `fails_in_core`. |

The isolation result references the copied walk or search result, the manifest
of the elements, with an order file its copy `order.json`, the comparison of the
step or the contribution in the copy, the response of every subset run, and the
comparison of every subset run that succeeded. It references no run record and
holds no time, so the same folder, the same order file or none, the same
revision, and the same history give the same isolation result, byte for byte,
when every run gives the same response again.

Orders:

- `elements`: the searched elements in the order of the units of the first
  level, which is manifest order without an order file, then the elements left
  out, in manifest order.
- `levels` in the order of the search; the units of a level and the elements of
  a unit as the level orders them.
- `held` by kind, by Unicode code point; `classes` in the order `data`,
  `parameter`, `code`; their `elements` in manifest order.
- `runs` in the order they ran; the `elements` of a run, `selected`, and `without`
  in manifest order.
- `without_groups` by the first element of each group, and the `elements` of a
  group, in manifest order.

Schema assertions: every member above is present, but `order`, which only an
isolation given an order file holds, and `without_groups`, which a document of
3.6 or 3.7 may hold and one of 3.5 does not, and of `walk` and `search` exactly
one; `contract_version` is `3.5`, `3.6`, or `3.7`, and no other version;
`elements`, `selected`, the elements of a run, the `elements` of an entry of
`without_groups`, and every unit hold at least one id, and no id twice; `levels`
holds at least one level, a level at least one unit, and `without` and
`without_groups` at least one entry; a run has a comparison exactly when its
outcome is `succeeded`, and a run without that outcome does not reproduce. In a
document of 3.7 `reproduces` is `false` in every entry of `without` and in every
entry of `without_groups`, since the selected set no longer reproduces without
any one of its elements or any one of its groups; in a document of 3.5 or of 3.6
the schema admits `true` there.

## Element order

```json
{
  "document": "element_order",
  "contract_version": "3.7",
  "groups": [ ["909eeec…:…/__init__.py:2"], ["909eeec…:…/__init__.py:1"] ]
}
```

An order file gives an isolation groups and an order of the elements of one
revision, by element id, for example as an agent or a fixed rule proposes them;
another tool may write it. [examples/isolate/order.json](examples/isolate/order.json)
names the two elements of the example of an isolation in the reverse order, each
a group of its own.

| Member | Meaning |
|---|---|
| `groups` | The groups, in the order the isolation searches them, each a list of element ids in the order of the group. |

An isolation reads the file under the rules of [Before the first subset
run](#before-the-first-subset-run): it accepts only ids of the elements of the
revision, each once, and drops an element left out for held kinds; the file need
not name every element, see [Delta debugging](#delta-debugging). The file holds no
judgement: the isolation runs and judges every subset itself. Nor does it end the
search: since 3.6 the levels over the groups of the selected elements, which the
token rule forms and not the file, follow its levels.

Schema assertions: every member above is present, and no other; `contract_version`
is `3.5`, `3.6`, or `3.7`, and no other version; `groups` holds at least one
group, and a group at least one id.

## Run record of an isolation

An isolation writes a run record with the procedure type `isolate`, see
[run.md](run.md#run-record). Its outcome is `minimal`. An isolation that is
refused before the first subset run writes no record. It lists the copied walk
result as its input `walk_result`, or the copied search result as
`search_result`, and with an order file its copy as `element_order`; the
manifest of the elements as
`change_manifest`, the isolation result as `result`, every comparison it kept as
`compare_result`, and the wall times as `wall_times`, as outputs; and the release
identities of the older and the newer result, in this order.

The **wall times** are the file `wall-times.csv` at the root of the folder, under
the [CSV profile](README.md#csv-profile): the header `run_id,seconds`, then one
row per subset run in run order, with its run id and the seconds it took on a
monotonic clock, in the writer form of the [number format](README.md#number-format).
It is the only file of the isolation that holds a time, apart from the run
records of the folder with their `recorded_at`; the isolation result holds none.

The folder of an isolation holds `walk/`, byte copies of the walk folder as a
search checked against a walk copies it, see [Search result](#search-result), or
`search/`, byte copies of the search folder in the same way: `search.result.json`,
`search.run-record.json`, the request and the run record of every state, also of
a state it took from the walk, and every file any of them references, directly
or through a referenced document, in their relative layout, so that every
reference of the copy resolves inside the folder, with the same two exceptions.
It further holds
`elements.json`; with an order file its byte copy `order.json`; one folder
`run-<n>/` per subset run with its request, its copy of the manifest, its
response, its export when it succeeded, and its run record;
at the root the comparisons it kept, `run-<n>.compare.*`, and under the switch
`target_only` of a search the target views `run-<n>.target/` and
`<state>.target/`; `wall-times.csv`; `isolate.result.json` and
`isolate.run-record.json`. A target view is no run and is not listed in the run
record.
