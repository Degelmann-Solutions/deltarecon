# Domain references of the toy engine

The two stages of `toy_engine.py`. Both are on the time basis `projection_year`: period `t` is
the projection year `t`, and period 0 is the valuation year. A model point has a sum insured `S`,
an annual premium `P`, and a remaining term `n` in whole years; `q` is the scalar parameter
`rate`. A model point has the periods `t = 0 … n−1`. The values are toy values, not an actuarial
model.

## `deltarecon-examples/toy_premium`, version 1

- `policies` (unit `policies`, ≥ 0) in period `t`: `(1−q)^t`.
- `premium` (unit `EUR`, income positive) in period `t`: `P·(1−q)^t`.

## `deltarecon-examples/toy_claims`, version 1

- `expected_claims` (unit `EUR`, outgo positive) in period `t`: `S·q·(1−q)^t·f`.
  The factor `f` is 1 under the claims rule `plain` and 1.05 under `loaded`.

## History source `toy_folders`

The history of the toy engine is a folder, not a Git repository; its manifests and realisations
name the source `toy_folders`. Its main line is the order of the revisions in `history/log.json`,
oldest first: a revision follows the one listed before it. The engine realises revisions of this
source only.

## The files a stage uses

Both stages read all three files of a revision, `points.csv`, `parameters.csv` and `rules.json`.
A revision has the class of a file when the bytes of that file differ from the revision before it,
so every revision of a class changes a file that each stage uses. The engine says so through the
optional operation `stage_classes`, which gives for each revision of a history the classes the
history gives. A walk or a search that holds `input_data` therefore names the same revisions in
`not_shown` and in `not_shown_for_stage`, on either stage: those that change `points.csv`.
