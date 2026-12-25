# Run contract

Version 3 of the stage contracts, see [README.md](README.md). The run contract
fixes how a caller asks an engine to run one stage for one release, what the
engine returns, how the results are exported, and what the run record holds.
Since 3.4 it also fixes how the [model point tables](#model-point-tables) of
the state a run read are written.

Schemas: [schemas/run.schema.json](schemas/run.schema.json) and
[schemas/run-record.schema.json](schemas/run-record.schema.json).

## Run request

```json
{
  "document": "run_request",
  "contract_version": "3.7",
  "stage": "liability_cashflow",
  "run_id": "run-n-subset-changes",
  "release": { "label": "N", "references": [ { "kind": "engine_version", "value": "engine build 2026.09" } ] },
  "changes": {
    "enabled": ["chg-lapse-year-1-down"],
    "manifest": { "path": "changes.json", "sha256": "…" }
  },
  "selection": { "mode": "subset", "model_point_ids": ["MP-0001", "MP-0002"] }
}
```

| Member | Meaning |
|---|---|
| `stage` | The stage to run, see [README.md](README.md#stage-identifier). |
| `run_id` | The caller's identifier of this run. It is opaque. It names the request: what is to be calculated. Two executions of one request share it; each execution is named by the `record_id` of its [run record](#run-record). |
| `release` | The release identity, see [README.md](README.md#release-identity). |
| `changes.enabled` | The ids of the changes to apply on top of the release. An empty list runs the release as it is. |
| `changes.manifest` | The change manifest the ids refer to, see [changes.md](changes.md). Required when a change is enabled. |
| `changes.hold` | Optional. The kinds of release reference the engine takes from `release` while changes of the type `revision` are enabled, see [changes.md](changes.md#revision-profile). Without it nothing is held. |
| `selection` | The model points to run, see below. |
| `target` | Optional. The quantities and projection periods of a [target-only run](#target-only-run). |

A request without `target` asks for all quantities the engine exports for the
stage, for every period of every selected model point. Which quantities these
are is the engine's declaration in the response, see rule 7. A request with
`target` asks for the target alone, see [Target-only run](#target-only-run).

Schema assertions: all members above but `changes.hold` and `target` are
present; `contract_version` is `3.0`, `3.1`, `3.2`, `3.3`, `3.4`, `3.5`, `3.6`, or
`3.7`; the references are not empty; the enabled ids are distinct; the manifest is
present when a change is enabled; `changes.hold`, when present, names at least
one kind and no kind twice; `target`, when present, names at least one quantity
and no quantity twice, and its `periods`, when present, hold `first` and `last`,
two integers of at least 0.

Reader rules for the engine:

1. Check the stage and the artifact references as stated in [README.md](README.md#stage-identifier)
   and [README.md](README.md#artifact-references-and-byte-hashes).
2. Check the enabled changes against the manifest as stated in
   [changes.md](changes.md#combination-rules).
3. Check the selection as stated below.
4. If any check fails, answer with a rejection and run nothing.

## Selection

A selection is full or a subset:

```json
{ "mode": "full" }
```

```json
{ "mode": "subset", "model_point_ids": ["MP-0001", "MP-0002"] }
```

- `full` selects every model point the release holds after the enabled changes
  are applied.
- `subset` selects exactly the model points named. Whether a subset run returns
  the same values for a model point as a full run of the same release and
  change set is declared by the domain reference of the stage. Where it declares
  that results depend on the selection, a result is valid only for its own
  selection.

Schema assertions: a subset names at least one model point id, and no id twice.
An empty or a duplicate selection is a schema violation.

Reader rules for the engine:

5. Every selected model point id exists in the release after the enabled changes
   are applied. Otherwise the engine rejects the whole request with
   `unknown_model_point` and names the unknown ids. It does not run the others.

## Target-only run

A request may name a target. The run is then a target-only run: the engine
computes the target and nothing else.

```json
"target": { "quantities": ["Bruttobeitrag"], "periods": { "first": 0, "last": 59 } }
```

| Member | Meaning |
|---|---|
| `target.quantities` | The quantities to compute, by name. |
| `target.periods` | Optional. The first and the last projection period to compute, both inclusive. Projection period 0 is the valuation date of a model point, see [domain/liability_cashflow.md](domain/liability_cashflow.md#time-basis). Without it every period of a model point is computed. |

Reader rules for the engine:

- With the schema assertions, before the stage and the release are checked: a
  target whose `periods.first` is greater than its `periods.last` is rejected
  with `schema_violation`.
- After rule 5, first: every target quantity is a quantity the engine declares
  for the stage. Otherwise the engine rejects the request with
  `unknown_quantity`.
- After rule 5, then: an engine that cannot compute a target rejects the request
  with `target_not_supported`.

What a target-only run computes:

- The quantities of the response are the target quantities, in the order the
  engine declares them.
- The export holds, per model point p, its target window: the periods a run
  without a target exports for p whose projection period, see
  [compare.md](compare.md#alignment), lies from `first` to `last`; without
  `periods` every one of them. The values are those a run without a target
  exports for these coordinates. On a time basis whose origin is the issue
  date, such as `policy_month`, with s_p the period of the valuation date of p,
  the first period a run without a target exports for p, and e_p its last
  period, the window is s_p + `first` to the lesser of s_p + `last` and e_p.
- A model point whose window is empty, for example because s_p + `first` is
  greater than e_p, is not computed. It is absent from `model_points` and from the export.
  `model_points` may then be empty and `export.data_rows` 0, with an export that
  holds the header alone. The schema allows this only for a response that
  carries `target`.
- The engine evaluates no model check. A model point fails only when a value of
  its target window cannot be calculated or is not a finite number.
- Every response that repeats the members of the request, `succeeded`,
  `failed`, and `error`, also repeats `target`, unchanged.

On a time basis whose origin is the issue date a target window starts at
s_p + `first` and is never clipped there, so a reader finds the valuation date
of a point of a target-only run as its first exported period less `first`, see
[compare.md](compare.md#alignment). The run record of
a target-only run is that of every run.

## Run response

A response has one of four outcomes.

| Outcome | Meaning | Carries |
|---|---|---|
| `succeeded` | Every selected model point was calculated. | The export and its description. |
| `failed` | The engine accepted the request and at least one model point could not be calculated. | The failing model points. No export. |
| `error` | The engine accepted the request, but it could not restore, read, or calculate the state the request names. | Diagnostics. No export. |
| `rejected` | The engine did not accept the request. It returns no result. | Diagnostics. No export. |

A response with the outcome `succeeded`:

```json
{
  "document": "run_response",
  "contract_version": "3.7",
  "stage": "liability_cashflow",
  "domain_reference": { "id": "liability_cashflow", "version": "3" },
  "run_id": "run-n-subset-changes",
  "outcome": "succeeded",
  "release": { "label": "N", "references": [ { "kind": "engine_version", "value": "engine build 2026.09" } ] },
  "changes": { "enabled": ["chg-lapse-year-1-down"], "manifest": { "path": "changes.json", "sha256": "…" } },
  "selection": { "mode": "subset", "model_point_ids": ["MP-0001", "MP-0002"] },
  "time_basis": { "id": "policy_month" },
  "quantities": [ { "name": "Anzahl Verträge", "unit": "policies" }, { "name": "Bruttobeitrag", "unit": "EUR" } ],
  "model_points": [
    { "model_point_id": "MP-0001", "first_period": 0, "last_period": 2 },
    { "model_point_id": "MP-0002", "first_period": 144, "last_period": 146 }
  ],
  "export": { "artifact": { "path": "subset-run.results.csv", "sha256": "…" }, "data_rows": 6 }
}
```

| Member | Meaning |
|---|---|
| `stage`, `run_id`, `release`, `changes`, `selection` | Repeated from the request, unchanged. |
| `domain_reference` | The domain reference the engine declares for the stage, see [README.md](README.md#stage-identifier). It follows `stage`. Every response that carries the `stage` of a stage the engine declares carries it, whatever its outcome. |
| `target` | Repeated from the request, unchanged, when the request carries it. |
| `time_basis` | The declared time basis, by the identifier of the domain reference. |
| `quantities` | The quantities the engine exports, with their units, in export column order. |
| `model_points` | Every exported model point with its first and last period, both inclusive. |
| `export.artifact` | The export file, with its byte hash. |
| `export.data_rows` | The number of rows of the export, without the header. |

## Per-model-point export

The export is one CSV file under the [CSV profile](README.md#csv-profile).

```
model_point_id,period,Anzahl Verträge,Bruttobeitrag,Zahlbeitrag,Beitragsverrechnung,garantierte Todesfallleistung,garantierter Rückkaufswert,garantierte Erlebensfallleistung,Kosten 2. Ordnung ohne Provisionen,Provisionen,Netto-Cashflow
MP-0001,0,1,1200,800,400,20,0,0,100,300,380
MP-0001,1,0.995,0,0,0,30,0,0,2.5,0,-32.5
MP-0002,144,1,100,70,30,40,0,0,3,0.7,26.3
```

- The header is `model_point_id`, `period`, and then the quantity names in the
  order of `quantities` in the response.
- Each row holds one model point and one period, and one number per quantity.
  The key of a row is the pair of model point id and period.
- `model_point_id` is the opaque string, quoted where the CSV profile requires it.
- `period` is an integer. A writer writes periods and quantity values in the
  writer form of the [number format](README.md#number-format).
- Rows are ordered by model point id and then by period, see
  [README.md](README.md#deterministic-ordering).
- The export holds results only. Units, the time basis, the stage, and the
  contract version are in the response that references it.

## Result completeness

A caller accepts a response with the outcome `succeeded` only as a whole.

Reader rules for the caller:

6. The response repeats the stage, run id, release identity, change set, and
   selection of the request, and its `target` when the request carries one; a
   response that carries a `target` the request does not is a difference. A
   different stage is rejected with `stage_mismatch`, any other difference with
   `request_mismatch`.
7. Every declared quantity name is a name the domain reference that the
   response names defines, no name is declared twice, and the names stand in
   the order of that domain reference. An engine may export a subset of the
   quantities, with at least one. Otherwise the caller rejects with
   `quantity_mismatch`. The rule is the run's obligation against its engine's
   declaration of the stage: a caller that holds the quantities of the domain
   reference applies it in full; a caller that does not, such as a comparison,
   checks that no name is declared twice, and the compare contract checks that
   two runs declare the same names in the same order. The time basis
   identifier and the units are the run's own declaration and are not checked
   here; the compare contract checks that two runs agree on them.
8. The export file exists and has the stated hash, see
   [README.md](README.md#artifact-references-and-byte-hashes).
9. The export can be read under the CSV profile and the reader grammar of the
   number format, and its header matches `quantities`. Otherwise the caller rejects with `export_format`,
   `number_format`, or `non_finite_value`.
10. For a subset selection, `model_points` names exactly the selected ids. An id
    that was selected and is absent is rejected with `missing_coordinate`; an id
    that was not selected with `unrequested_coordinate`. For a full selection,
    the engine names every model point the release holds after the enabled
    changes are applied. The documents do not list the model points of a
    release, so a caller can detect an omission in a full run only if it knows
    that set from another source; it then applies the same two diagnostics.
    Under `target` a selected model point without a period in its target window
    is absent and is not `missing_coordinate`.
11. No model point id occurs twice in `model_points`, and `first_period` is not
    greater than `last_period`. Otherwise the caller rejects with
    `inconsistent_response`.
12. The export holds exactly one row for every period from `first_period` to
    `last_period` of every model point in `model_points`, and no other row. A
    repeated key is rejected with `duplicate_coordinate`, an absent row with
    `missing_coordinate`, a further row with `unrequested_coordinate`. Under
    `target` the range of a model point is its target window, every period of
    it; with `periods` a range of more than `last` - `first` + 1 periods holds
    rows outside the window and is rejected with `unrequested_coordinate`.
13. `export.data_rows` equals the number of rows the ranges in `model_points`
    add up to: under `target` the number of periods of every target window in
    `model_points`, which may be 0. Otherwise the caller rejects with `inconsistent_response`.
14. If any rule fails, the caller rejects the whole result. It keeps no rows of
    it: there is no successful partial result.

## Failure outcome

If the engine cannot calculate a selected model point, the run has failed:

```json
{
  "document": "run_response",
  "contract_version": "3.7",
  "stage": "liability_cashflow",
  "domain_reference": { "id": "liability_cashflow", "version": "3" },
  "run_id": "run-failed-run",
  "outcome": "failed",
  "release": { "label": "N", "references": [ { "kind": "code_state", "value": "revision 1047" } ] },
  "changes": { "enabled": [] },
  "selection": { "mode": "full" },
  "failed_model_points": [ { "model_point_id": "MP-0002", "message": "No lapse rate for policy year 13." } ]
}
```

- The response repeats the members of the request as a succeeded response
  does and names the `domain_reference` of the stage after `stage`.
- The outcome is `failed`, and `failed_model_points` names every failing model
  point the engine found, with a message for a person. A failed response has no
  `diagnostics` member; the code `model_point_failed` is implied by the outcome.
- A failed response carries no export. Results of the model points that did not
  fail are not returned.
- An engine may stop at the first failing model point or go on to find them all.
  It names at least one. When it goes on and an error ends the calculation, the
  outcome is `error`, see [Error outcome](#error-outcome).

## Error outcome

If the engine has accepted the request but cannot restore, read, or calculate the
state the request names, the run ends with the outcome `error`:

```json
{
  "document": "run_response",
  "contract_version": "3.7",
  "stage": "liability_cashflow",
  "domain_reference": { "id": "liability_cashflow", "version": "3" },
  "run_id": "run-n-full",
  "outcome": "error",
  "release": { "label": "N", "references": [ { "kind": "code_state", "value": "revision 1047" } ] },
  "changes": { "enabled": [] },
  "selection": { "mode": "full" },
  "diagnostics": [ { "code": "no_model_point", "message": "The release state holds no model point." } ]
}
```

- The response repeats `stage`, `run_id`, `release`, `changes`, `selection`,
  and `target` when present of the request, and names the `domain_reference` of
  the stage, as a failed response does, and carries `diagnostics` in place
  of `failed_model_points`. It carries no export.
- `diagnostics` holds one entry with one of four codes:

| Code | Raised when |
|---|---|
| `no_model_point` | The state holds no model point. A subset selection is checked first: an id the state does not hold gives `unknown_model_point` and a rejection. |
| `invalid_model_point_id` | The state yields a model point id that the schema of an id forbids: an empty string or one with a control character. It is checked before the export is written. The id cannot be named in `model_point_ids`; the message describes it. |
| `state_not_readable` | Anything else goes wrong while the engine restores the state, applies the enabled changes, or reads the model points, the parameters, the quantities, or the time basis. |
| `state_not_calculated` | Since 3.7: the engine has read the state, and an error ends the calculation of the selected model points, other than the engine's report that it cannot calculate one of them: for example, the process that calculates them ends. |

An error while the engine closes the state after the calculation gives
`state_not_readable`, as before 3.7: for example, the folder the state was
restored to cannot be removed. Such an error decides the outcome also when a
model point has failed. When an error or a rejection has ended the run already,
that one decides, and an error while the state is closed changes nothing.

- The message of `state_not_readable` and of `state_not_calculated` is the kind of
  error and the last line of its own message, `<kind>: <last line>`; an error with
  an empty message gives `<kind>` alone.
- Where this message names one of two folders by its absolute path, as given or
  with every link in it resolved, the folder the state was restored to is
  written as `<scratch>`, and the folder that holds what the engine restores a
  release from as `<repositories>`, also where a file error on Windows doubles
  every backslash of the path. So a repeated run that ends with the same error
  writes the same message, also with other folders, as long as such a path names
  them. Any other path, a relative one included, may stand in it as the error
  words it; so may one of the two folders when the error writes its name with
  escapes of its own, such as `\xa0` for a no-break space.
- A character that UTF-8 cannot encode is written in this message as the six
  characters of its escape, such as `\udce9`: the backslash belongs to the
  message, so JSON writes it as `\\udce9`.
- A model point the engine reports as one it cannot calculate still gives
  `failed`, and a request the engine does not accept still gives `rejected`.
  `error` is for a state that was accepted and cannot be read, or whose
  calculation breaks off with any other error, also one that arises at a single
  model point. That error decides the outcome also when a model point has failed
  before it, and the response then names no failed model point.
- An error can pass: for example, the system ends a process for want of memory. A
  repeated run of the same state can then succeed. A walk, a search, and an
  isolation repeat no run. Their result names the outcome of every run, and
  repeated on the same inputs they can give another result; an isolation may have
  kept an element it could leave out.
- The example [negative/state-not-calculated/](examples/negative/state-not-calculated/)
  shows a response with the code `state_not_calculated`.

## Rejection

If the engine does not accept a request, it answers with the outcome `rejected`:

```json
{
  "document": "run_response",
  "contract_version": "3.7",
  "stage": "liability_cashflow",
  "domain_reference": { "id": "liability_cashflow", "version": "3" },
  "run_id": "run-unknown-model-point",
  "outcome": "rejected",
  "diagnostics": [
    { "code": "unknown_model_point", "message": "The release holds no model point with this id.", "model_point_ids": ["MP-9999"] }
  ]
}
```

- `stage` and `run_id` are repeated from the request where they can be read. A
  request that is not JSON, or that lacks them, leaves nothing to repeat.
- `domain_reference` follows `stage` when the engine declares the stage. A
  rejection with `unsupported_stage`, of a stage the engine does not declare,
  omits it.
- Schema assertions: `document`, `contract_version`, `outcome`, and
  `diagnostics` are present; `stage`, `domain_reference`, and `run_id` are
  optional; `domain_reference` is present only with `stage`.
- `diagnostics` holds at least one entry with a code from
  [README.md](README.md#diagnostics).
- A rejected run returns no result and exports nothing. The engine checks a
  request by the reader rules above before it calculates anything. When it finds
  only later, for example while it calculates the selected model points, that it
  does not accept the request, it still answers with a rejection, and what it has
  calculated by then is not returned.

## Run record

A run record makes one run of a procedure reproducible and auditable. It is one
envelope for every deterministic procedure, not only for a stage run:

```json
{
  "document": "run_record",
  "contract_version": "3.7",
  "stage": "liability_cashflow",
  "record_id": "record-6f1c2d3e-4a5b-4c6d-8e7f-0a1b2c3d4e5f",
  "procedure": { "type": "run" },
  "outcome": "succeeded",
  "recorded_at": "2026-10-03T09:00:00Z",
  "inputs": [ { "role": "request", "artifact": { "path": "full-run.request.json", "sha256": "…" } } ],
  "releases": [ { "label": "N", "references": [ { "kind": "engine_version", "value": "engine build 2026.09" } ] } ],
  "parameters": [ { "name": "valuation_rate", "type": "scalar", "value": 0.01 } ],
  "outputs": [
    { "role": "response", "artifact": { "path": "full-run.response.json", "sha256": "…" } },
    { "role": "export", "artifact": { "path": "full-run.results.csv", "sha256": "…" } }
  ]
}
```

| Member | Meaning |
|---|---|
| `record_id` | The identifier of this execution of the procedure: `record-` followed by a random UUID of version 4 in lower-case hexadecimal, as in the example. The writer generates it anew for every execution of every procedure and never repeats it. |
| `procedure.type` | The procedure that ran. Version 3 registers `run`, `compare`, `walk`, and `search`, see [localise.md](localise.md#run-record-of-a-walk) and [localise.md](localise.md#run-record-of-a-search), and since 3.5 `isolate`, see [localise.md](localise.md#run-record-of-an-isolation). Other procedures use their own type name. |
| `switches` | Optional: the opt-in switches that were on for the procedure, by name and in name order; absent when none was on. Version 3 registers `reuse_walk` and `target_only` of the search, see [localise.md](localise.md#reuse-of-the-walks-states) and [localise.md](localise.md#target-only-inner-states). |
| `outcome` | The outcome the procedure reported. |
| `recorded_at` | Optional time of recording, in UTC. It is information only and is never compared. |
| `inputs` | The documents handed to the procedure, each with a role and a byte hash. |
| `releases` | The release identities the caller supplied, unchanged. A run has one; a comparison has the left and the right one, in this order; a walk, a search, and an isolation the older and the newer one. |
| `parameters` | The parameter inventory of the run, see [compare.md](compare.md#parameter-model). It is empty for a procedure that evaluates no model, for a rejected run, and for a run with the outcome `error` whose engine could not read the inventory. |
| `outputs` | The documents and exports the procedure produced, each with a role and a byte hash. |

Registered roles:

| Procedure | Inputs | Outputs |
|---|---|---|
| `run` | `request`, and `change_manifest` when a change is enabled and the manifest has passed its artifact check; for the outcome `error` the check is made also when the engine failed before it | `response`, and `export` when the run succeeded |
| `compare` | `request` | `result`, and `deviations` and `signature_table` when the outcome is `compared` |
| `walk` | `older_record` and `newer_record`, and `tolerance` when a file names the tolerance profile | `change_manifest`, `result`, and one `compare_result` per comparison the walk kept |
| `search` | `older_record` and `newer_record`, `tolerance` when a file names the tolerance profile, and `walk_result`, the copied walk result, when the search is checked against a walk | `change_manifest`, `result`, and one `compare_result` per comparison the search kept |
| `isolate` | `walk_result`, the copied walk result, or `search_result`, the copied search result, and `element_order`, the copied order file, when one is given | `change_manifest`, the manifest of the elements, `result`, one `compare_result` per comparison the isolation kept, and `wall_times`, the wall times of its subset runs |

Rules:

- Inputs and outputs are stored files, so each carries a byte hash. The
  artifacts of the registered roles are always listed. Any other artifact that
  a listed document references, such as a patch file of the manifest or the
  responses of a compare request, is covered through the hash of that document
  and is not listed.
- The inventory holds every parameter the run used, after the enabled changes
  were applied. It is what the parameter diff compares.
- The record stores what the caller supplied. If the engine does not record its
  own state, reproducibility rests on the caller's references.
- The record is written for every outcome, also for a failed run and for a run
  with the outcome `error`.
- `record_id` names one execution, `run_id` one request. Only a run record
  carries the identity of an execution. The identifier that a repetition with
  the same inputs receives anew is the `record_id`, not the `run_id`. When the
  engine repeats its own results, two executions of one request therefore write the same bytes in every
  other document, with one exception: a document
  that references a run record by its byte hash, such as a compare request that
  names the record of a run, differs with that record. Their run records differ
  in `record_id`, `recorded_at`, and the hash of a listed document that
  references a run record by its hash.
- The record of a comparison holds the release identities of both compared
  runs. A comparison that is rejected before both identities can be read writes
  its compare result alone and no record.

Reader rules:

15. Every artifact of the record exists and has the stated hash. Otherwise the
    reader rejects with `artifact_missing` or `artifact_hash_mismatch`.
16. The stage of the record and the stage of the documents it lists are the
    same. Otherwise the reader rejects with `stage_mismatch`.
17. The release identities equal those of the listed request or, for a
    comparison, those of the two compared runs. Otherwise the reader rejects
    with `request_mismatch`.

A run is reproduced when the criterion in [compare.md](compare.md#replay-criterion)
holds: exactly, at the decimal places the replay states, or within the tolerances it states. This version specifies the criterion and the record. It does not specify
a replay procedure.

## Model point tables

A run reads a state: the release of its request with the enabled changes of
every type applied and the held kinds taken from the release. The model point
tables of that state are the tables in which it holds what it knows about its
model points, such as a contract record, a location, or an account, as the
engine reads them. An engine may give them; no engine is required to, and a run
neither writes nor reads them. The document `model_point_tables`, a type since
version 3.4, lists them for one run:

```json
{
  "document": "model_point_tables",
  "contract_version": "3.7",
  "stage": "liability_cashflow",
  "run_id": "run-n-full",
  "response": { "path": "response.json", "sha256": "…" },
  "release": { "label": "N", "references": [ { "kind": "engine_version", "value": "engine build 2026.09" } ] },
  "changes": { "enabled": [] },
  "tables": [
    {
      "name": "model_points",
      "data": { "path": "model_points.csv", "sha256": "…" },
      "columns": [ { "name": "model_point_id", "kind": "key" }, { "name": "issue_age", "kind": "number" }, { "name": "sex", "kind": "category" } ],
      "links": []
    },
    {
      "name": "riders",
      "data": { "path": "riders.csv", "sha256": "…" },
      "columns": [ { "name": "model_point_id", "kind": "key" }, { "name": "rider", "kind": "key" }, { "name": "start_date", "kind": "date" } ],
      "links": ["model_point_id"]
    }
  ],
  "left_out": [
    { "table": "riders", "row": 3, "rules": [22] }
  ]
}
```

| Member | Meaning |
|---|---|
| `stage`, `run_id`, `release`, `changes` | Those of the run response, unchanged. They name the state. An artifact reference they hold is relative to the folder in which the run stored its response, as there, also when `response` names a copy of the response in another folder; it is no artifact of this document. |
| `response` | Optional, since 3.5: the run response, by artifact reference with its byte hash, relative to the folder of this document. It names the response or a copy of it, byte for byte, which a writer may store beside the document. The artifact references the response itself holds, such as those of its release, its export, and the manifest of its `changes`, stay relative to the folder in which the run stored the response and do not resolve beside a copy. A document of 3.4 does not hold it. |
| `tables` | The tables, the first one first. |
| `name` | The name of a table: a lower-case identifier, unique within the document. |
| `data` | The CSV file of the table, by artifact reference with its byte hash. |
| `columns` | The columns of the file, in its order, each with its name and kind. |
| `links` | The key columns by which the rows of a further table belong to the model points. Empty for the first table. |
| `left_out` | Optional, since 3.5: the rows the writer left out of the files, one entry per row, in the order of `tables`, then by `row`. It holds at least one entry: a document whose writer left out no row does not hold the member. A document of 3.4 does not hold it. |
| `table` | In an entry of `left_out`: the `name` of the table the row is a row of. |
| `row` | In an entry of `left_out`: the number of the row among the rows the engine gives for that table, counted from 1. The rows left out count, the header does not, so it is not the number of a line of the file. |
| `rules` | In an entry of `left_out`: the numbers of the reader rules below that the row breaks, `[21]`, `[22]`, or `[21, 22]`. |
| `model_point_id` | In an entry of `left_out`, only for a row of the first table that holds a model point id: that id, as the engine gives it. It is any text that is not empty, also one that cannot name a model point of a run, such as one with a control character. |

A column has one of four kinds:

| Kind | Values |
|---|---|
| `category` | Text. Two values are the same when their texts are equal, code point by code point. |
| `number` | A decimal number under the reader grammar of the [number format](README.md#number-format). Two values are compared by their decimal values, so `30` and `30.0` are the same value; the text stands as the engine gives it. |
| `date` | A date of the Gregorian calendar, which holds here for all years from 0001 to 9999, written `YYYY-MM-DD`. |
| `key` | Text that names a row or links rows. A key column is never an attribute. |

Every column that is not a key is an attribute of the model points. Which kind
a column has, and which values of a source are placeholders of an absent value,
is the engine's statement per table.

Since a key column is no attribute, a comparison is not broken down by it. The
way to break one down by the values of a key is a second column that the engine
gives: a `category` that holds these values once more. It has a name of its own,
and every row holds the same text in both columns. Since 3.7 it stands directly
behind its key column. A document does not mark such a column, so no command of
the tool checks its place or its texts.

The file of a table follows the [CSV profile](README.md#csv-profile) with one
exception: a field may be empty. An empty field is the missing value, which is
a value of its own. The header is the column names, in the order of
`columns`; each further row has one field per column.

Every value is text as it stands in the source the engine reads, with three
exceptions. Where the source holds a placeholder of an absent value, the engine
gives the missing value. Since 3.7 an engine may give a number of a `number`
column in the reader grammar of the [number format](README.md#number-format)
instead of its text in the source, when the decimal value stays the same: `0.50`
for `.50`, or `0` for a zero with a space behind it. The reader grammar is
unchanged, so reader rule 22 does not admit `.50` itself. The model point id is
the one under which the run names the model point. An engine may build it from
several values of its source, such as a folder, a location, and a factor. This
holds for every version since 3.4. Every other value stays the text of its
source. No command of the tool reads the source itself, so none compares with it
a value, the order of the columns, or the order of the rows that an engine
gives.

The columns stand in the order of the source, but in the first table the model
point id column stands first, and a second column with the values of a key
stands directly behind its key column. The rows stand in the order of the
source, without those the writer leaves out.

- The first column of the first table is a key column that holds the model
  point id. Each id stands in one row, and every model point of the run's
  response has its row. The table may hold more model points, such as those a
  subset run left out.
- A further table names in `links` key columns that the first table also has.
  A row of it belongs to every model point whose row of the first table holds
  the same values in these columns; a row with the missing value in one of them
  belongs to none. A model point may have several rows of a further table, or
  none.

The rows of the run's points are the rows of the first table whose id is a model
point of the run's response, and the rows of a further table that belong to such
a model point. Every other row lies outside the run's points: a row of a model
point the run does not hold, such as one a subset run left out, and a row that
belongs to no model point. Since 3.5 a writer leaves out the rows outside the
run's points that break reader rule 21 or 22 below:

- every row of a model point id that the first table holds more than once;
- a row of the first table without a model point id;
- a row of any table with a value of a `number` or a `date` column that rule 22
  does not admit.

It names each of them in `left_out` and writes every other row as the engine
gives it. A row of a further table that breaks neither rule is written also when
the row of the first table it belongs to is left out; it then belongs to no
model point of the document, unless another row of the first table, one that is
written, holds the same values in the columns of `links`. A row of the run's
points is never left out: when one breaks rule 21 or 22, or a model point of the
run's response has no row of the first table, the writer writes no document.

Schema assertions: all members above but `response`, `left_out`, and the
`model_point_id` of an entry of `left_out` are present; `contract_version` is
`3.4`, `3.5`, `3.6`, or `3.7`, and no other version; a document of 3.4 holds neither
`response` nor `left_out`; `tables` holds at least one table, and a table at least one
column; a name is a lower-case identifier; a kind is one of the four; `links`
names no column twice; `left_out` holds at least one entry, whose `table` is a
lower-case identifier, whose `row` is an integer from 1, whose `rules` are one
of the three lists above, and which has no further member; two equal entries of
`left_out` are refused in a document of 3.7 and admitted in one of 3.5 or of
3.6. Where an implementation of JSON Schema compares the entries in pairs, its
time grows with the square of their number; a reader may compare them by a key
instead, under the equality of JSON Schema.

Reader rules:

18. Every `data` file, and the file `response` names when the document holds
    it, exists and has the stated hash, see
    [README.md](README.md#artifact-references-and-byte-hashes).
19. No two tables have the same name, and no table names a column twice. The
    first table names no link, and its first column is a key column. A further
    table names at least one link, and every column it names in `links` is a
    key column of it and of the first table.
20. Each file can be read under the CSV profile with the exception above, its
    header is the names of `columns` in their order, and every row has one
    field per column.
21. The first column of the first table holds no missing value and no id twice.
    Read together with the response of the run, the one `response` names when
    the document holds it, it holds every model point id of the response.
22. Every value of a `number` column is the missing value or a number under the
    reader grammar of the number format, and every value of a `date` column is
    the missing value or a calendar date `YYYY-MM-DD` of the years 0001 to 9999.
23. Since 3.5: when the document holds `response`, the response it names is a
    run response of the `stage` of the document with the outcome `succeeded`,
    and its `run_id`, `release`, and `changes` are those of the document.

A reader applies rule 23 after rule 18 and before rules 19 to 22, since rule 21
reads the response. It rejects a document that breaks rule 18 with
`artifact_missing` or `artifact_hash_mismatch`; one that breaks rule 23 with
`stage_mismatch` when the response names another stage, which it checks first,
and otherwise with `response_mismatch`; and one that breaks rules 19 to 22 with
`invalid_model_point_table`. A writer writes the document only when its tables
pass them, and it takes `response` and the members the document repeats from
one response, so that rule 23 holds. No command of the tool reads a document of
model point tables, so none applies rules 18 to 23 to one or gives
`invalid_model_point_table`: before it writes the document, the tool applies
rules 19 and 20 to the whole tables an engine gives and rules 21 and 22 to the
rows of the run's points, and it leaves out the other rows that break rule 21 or
22. A [breakdown](compare.md#breakdown-result) asks the engine for
the tables of each compared state, checks them in the same way against the
response of that state, and reads them without the rows it leaves out; its
result does not name these rows. No reader rule checks `left_out` beyond its
schema: a reader does not see the rows the engine gave, so it cannot tell
whether the list is complete. The accepted example
[model-points-left-out/](examples/model-points-left-out/) holds `left_out`. The
rejected example
[negative/invalid-model-point-table/](examples/negative/invalid-model-point-table/)
breaks rule 19. The document holds no time and no generated identifier, so the
same response and the same state give the same files. A
[breakdown result](compare.md#breakdown-result) reads the tables of the states
of two compared runs.
