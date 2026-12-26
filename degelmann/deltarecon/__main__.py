"""Command line of DeltaRecon. Start it from the root of this repository.

    git clone https://github.com/Degelmann-Solutions/delib-history repositories/delib-history
    uv run python -m degelmann.deltarecon request --revision fa368575a66d97c94e96dffc62b273ec95511b12 \\
        --label N --run-id run-n-full --output runs/n-full/request.json
    uv run python -m degelmann.deltarecon run runs/n-full/request.json
    uv run python -m degelmann.deltarecon replay runs/n-full/run-record.json
    uv run python -m degelmann.deltarecon regression runs/n-full/run-record.json --revision HEAD \\
        --output runs/regression-n
    uv run python -m degelmann.deltarecon derive runs/n-full/run-record.json \\
        runs/regression-n/run/run-record.json --output runs/changes.json
    uv run python -m degelmann.deltarecon walk runs/n-full/run-record.json \\
        runs/new-full/run-record.json --output runs/walk
    uv run python -m degelmann.deltarecon search runs/n-full/run-record.json \\
        runs/new-full/run-record.json --quantity Bruttobeitrag --periods 0-59 \\
        --walk runs/walk --output runs/search
    uv run python -m degelmann.deltarecon elements --revision 54b4bcac9cb6d2966da6860f485fbd05df6200cd \\
        --label before --output runs/elements.json
    uv run python -m degelmann.deltarecon elements --older fa368575a66d97c94e96dffc62b273ec95511b12 \\
        --newer 887b7181d22550eda2fb52fa1a6bd77376d4eb2e --label N --output runs/elements-of-the-history.json
    uv run python -m degelmann.deltarecon isolate runs/walk --revision 54b4bca --output runs/isolate
    uv run python -m degelmann.deltarecon model-points runs/n-full/run-record.json --output runs/n-full-points
    uv run python -m degelmann.deltarecon breakdown runs/regression-n/compare.run-record.json \\
        --output runs/regression-n.breakdown.json
    uv run python -m degelmann.deltarecon quickstart

``request`` writes a run request with the complete release identity the engine describes for
``--revision`` and the engine options, after the engine has checked that it can restore it.
How the revision is named is the engine's matter: the reference model reads a commit of the
local clone of its repository, named by a full or abbreviated hash, a branch, a tag, or
``HEAD``; an ancestry suffix such as ``HEAD~1`` is refused, and the request holds the full
hash. ``--engine-option KEY=VALUE`` (repeatable, each key once) passes an option to the
engine; the reference model takes only ``path=export|modelx``, the computation path the engine
version names, export by default. Another key or value, or a key given twice, is a usage error.
``--stage`` names the stage of the request; without it the request is of the engine's only
stage, and an engine that declares several needs it. A stage the engine does not declare is
rejected with ``unsupported_stage``, and nothing is written.
``--input-data-from RUN_RECORD`` takes the input data from a recorded run and everything else from
``--revision`` and the other options, so a revision without input data of its own can be requested
too. The record is that of a succeeded run of the same stage without enabled changes, also of a run
of some model points or of a target alone; that of state 0 of a walk folder serves. With ``--enable``
the option makes ``request`` read the manifest: an enabled change of the type ``revision`` is a usage
error, since the run would take its input data from that revision, and a manifest that breaks the JSON
profile, its version, or its schema is rejected.
``run`` writes
``response.json``, ``results.csv``, and ``run-record.json`` beside the request.

``run`` ends with the outcome ``error`` when the engine cannot restore or read the state
the request names, or when the projection of its model points breaks off with an error; the
response and the run record are written as for every outcome.

``replay`` repeats a recorded run in ``replay/`` beside the record, compares the recorded
and the repeated run, and writes ``replay-compare.request.json``,
``replay-compare.result.json``, ``replay-compare.deviations.csv`` when the runs are
compared, and ``replay-record.json``. A recorded run with the outcome ``error`` is
repeated and its response compared byte for byte, apart from ``contract_version`` and
``domain_reference`` for a run recorded under 2.0, 3.0, or 3.1 and apart from ``contract_version`` for
one recorded under 3.2, 3.3, 3.4, 3.5, or 3.6; nothing else is compared. The record must name one of the present
engine versions, and the replay repeats the run on the computation path it names. A run record written under
contract version 2.0, 3.0, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, or 3.7 is replayed; one written
under 1.0 is rejected with ``unsupported_version``.

``compare`` compares the two runs a compare request names and writes
``compare.result.json`` beside the request, ``compare.deviations.csv`` and
``signature-table.json`` when the outcome is ``compared``, and ``compare.run-record.json``
when the release identities of both runs can be read. A request that is not readable as a
compare request writes nothing.

``regression`` runs the revision ``--revision`` names, as the engine reads it (for the reference
model a commit), on the input data and the selection of
a recorded run, compares the recorded run with the new one, and prints "no deviation above
tolerance" or the deviating model points and the signature table. It writes everything
into the new folder ``--output``. For the reference model, ``--engine-option path=export|modelx``
chooses the computation path the engine version names, export by default. The recorded run may come
from another engine version; the new run uses the present engine on that path, and the output names both versions.
The record of a target-only run is rejected with ``target_only_record``, and nothing runs.

``derive`` reads the records of two succeeded runs without enabled changes, the older one
first, and writes the change manifest of the history between the revisions they name: one
change per revision on the main line, each with the change before it as its only
prerequisite. The same two records give the same bytes. The folder of ``--output`` must
exist. The record of a target-only run, revisions that are not on one main line, a revision
the clone does not hold, and records of two stages are rejected with their diagnostic code, and nothing is written.

``walk`` reads the same two records, derives the manifest, runs every state from the
older revision to the newer one on the selection of both records into the new folder
``--output``, checks state 0 against the older and the last state against the newer
record, and writes ``walk.result.json``: per revision and quantity whether the revision
contributes, the exact sum of the differences and of their absolute values, and the
signature row. It prints one line per step and every finding. A kind of reference the engine
can hold and that both records name alike is held at the older release for every state: the result
names it with ``not_shown``, the revisions that touch a path of its classes, and the command prints
``held: <kind>; the effect on it of <n> revisions is not shown`` (``1 revision``). Where the engine offers the
optional operation ``stage_classes``, the command asks it once, before the first run, which
revisions change a path the stage uses; each held kind then names in ``not_shown_for_stage`` the
revisions of ``not_shown`` that change such a path of its classes, also when there is none, and
its line ends with ``; <m> of them change a path the stage uses`` (``1 of them changes``). An
answer that names a revision outside the history, a class the history does not give for a
revision, or that has another form, and an engine that fails while it answers, are usage errors:
nothing runs and nothing is written. Records of different
selections, references that do not fit the history, and the refusals of ``derive`` are
rejected with their diagnostic code, and nothing is written.

``search`` reads the same two records and makes the same checks as ``walk``, but runs only
the states it needs: state 0 and the last state, checked against the two records, and then
the states that halve the history for a target into the new folder ``--output``. It holds the
kinds a walk holds, names and prints them as ``walk`` does, and asks an engine that offers
``stage_classes`` in the same way, before it reads its target or a walk folder. The target
is every coordinate, or the quantities ``--quantity NAME`` (repeatable) names in the periods
``--periods FIRST-LAST`` (inclusive, counted from the valuation date); a list that names every
quantity, without periods, is every coordinate. It writes ``search.result.json``: the contributions per
revision and quantity, with the signature row of each quantity it contributes to when there is no
target, the intervals judged, its runs, and the runs saved against a walk.
With ``--walk FOLDER``, a walk folder of the same two records, it copies the walk into
``walk/`` and names the contributions it missed. A search does not see contributions that
cancel within one interval. A walk that does not attribute every revision or does not fit the
search is refused with ``walk_not_attributed`` or ``walk_mismatch``, also a walk folder one of whose
states names a target, and one that names, in ``not_shown_for_stage`` of a held kind, other
revisions than the search does, and nothing is written; a walk folder written without that member,
or read on an engine that does not offer ``stage_classes``, fits when the held kinds agree in their
other members, and the search result names the member as the present engine gives it;
an unknown quantity or an empty period range is a usage error. ``--reuse-walk`` (with ``--walk``
only) takes every state the search needs from the copied walk instead of running it, with the
same findings, unless a run of the walk would not give the same response again, such as one that
ended with an error that passes, or, with ``--target-only``, a state of the walk did not succeed for
a reason outside the target; a reused state is no run, and the result and the run record name the
switch.
Together with ``--target-only`` it refuses a walk folder with a state that succeeded under contract
version 1.0 or 2.0 with ``unsupported_version``, since no target view of such a state is a document.
``--target-only`` (only with a narrowed target: ``--quantity`` for a proper subset of the
quantities, or ``--periods``) runs every inner state the search runs
itself on the target alone, without the model checks; state 0 and the last state stay full runs.
The comparison kept for a contribution is then on the target only: a full state, an end or a
reused walk state, is compared through its target view ``<state>.target/``, a derived response
and export that is no run. The result and the run record name the switch.

``elements`` splits the revision ``--revision`` names, as the engine reads it, into its elements
(a hunk of a file with three context lines, or a whole file that is added, deleted, or not UTF-8)
and writes them as a change manifest on the state before the revision, whose label is ``--label``;
a merge is split against its first parent. ``--stage`` is that of ``request``. It prints the state
before the revision, each element with its id, class, path, and line ranges, and the paths left
out, which have no class, are not used for the stage, or keep their bytes; it prints and stores no line of a file. The
same revision and label give the same bytes. The folder of ``--output`` must exist. Any subset of
the elements runs through ``request`` with the printed state before as ``--revision``, the same
``--label``, ``--manifest``, and ``--enable``, and then ``run``: without an element enabled the
state is the one before the revision, with every element the one after it on the paths split. An
element whose file in the release is not the file before the revision is rejected with
``invalid_manifest``. A revision without a state before it, or one the history does not hold, is
rejected with ``unknown_reference``; a revision that yields no element, a path with a control
character, an element that would add a file whose path is blocked by one left out, as ``x/y`` is by a
file ``x``, and an engine that does not offer the split are usage errors; nothing is written then.

With ``--older`` and ``--newer`` in the place of ``--revision``, ``elements`` splits every revision after the older
one up to the newer one, each as it is split alone, and writes all elements into one manifest on the older state, in
the order of the history; each element names both ends in its member ``span``. It prints the same, and besides the
number of the revisions, those that yield no element, and the revision of each path left out. Any selection of the
elements runs on the older revision in the same way, and with every element the state is the newer one on the paths
split. An element may need an earlier one that it does not name as a prerequisite: where the state does not hold the
lines a hunk was made on side by side, or equal lines leave open whether it does, the run is rejected with
``elements_not_applicable``, and the hunk is put in no other place. An older revision that does not lie on the main
line of the newer one is rejected with ``unrelated_revisions``. Usage errors are a span in which no revision yields an
element, one with a revision in which a path to split holds a control character or an element would add a file whose
path is blocked by one that the revision leaves out, and one whose elements together do not give a file of the newer
state, or are not sure to, because the engine leaves out a change of its path or an element adds a file whose path is
blocked by one that an earlier revision leaves out; the engine names such a path only, so a change of the file mode
alone counts as well.

``isolate`` reads a walk folder, as ``search --walk`` reads it, or a search folder, and searches the revision
``--revision`` names, by its full identifier or a prefix that names one revision of the folder's manifest, for a
set of its elements that alone reproduces the step of the walk or the contribution of the search that carries it,
and that no longer does without any one of its elements or any one of its groups, the elements over all files
that share an identifier. The elements are those ``elements`` cuts; ``ddmin`` searches them over the files, then
over the groups of the elements of one file that share an identifier, then over the elements; and then over the
groups of the selected elements over all files and over the elements of the groups it kept, in turn until a level
leaves nothing out. ``--order FILE`` names an order file, a document ``element_order`` of groups of element ids:
``ddmin`` then starts with its groups, in its order, the elements it does not name each a group of its own after
them, and the elements, and goes on in the same way; the file is copied as ``order.json``. An order file that
breaks the JSON profile, its version, or its schema is rejected with its diagnostic, one that names an id that is
no element of the revision, or one id twice, with
``invalid_order``. Each subset is a full run of the state before the revision on the selection and the
computation path of the folder's states, judged against the state after under the folder's tolerance profile,
on every coordinate of a walk or on the target of a search. The states before and after are taken from the
folder; a kind the folder holds is taken from the older record, and the elements of its classes are left out and
named. It writes into the new folder ``--output`` a copy of the folder in ``walk/`` or ``search/``,
``elements.json``, ``run-<n>/`` per subset run, the comparison of every subset run that succeeded with the state
after (under the switch ``target_only`` of a search on the target, a full run through its target view
``run-<n>.target/`` or ``<state>.target/``), ``wall-times.csv``, ``isolate.result.json``, and
``isolate.run-record.json``. It prints a summary line with the number of selected and of all elements and the
number of subset runs, then the walk or search id with the step or contribution and its revision, the number of
searched elements, the held kinds with the ids of the elements left out, the number of units of each level, each
run with its number of elements, its outcome, and whether it reproduces, the selected ids, the counts of the
runs, and the path of the result; neither what it prints nor the isolation result holds a line of a file or a
token the grouping read. The copies of the two records in the folder are refused as ``walk`` refuses its
records. A walk folder that does not fit is refused with ``walk_mismatch`` or ``walk_not_attributed``, a search
folder with ``search_mismatch``, a revision no step or contribution carries with ``revision_not_carried`` (a
revision inside an interval of a search whose ends agree on the target or that the search did not resolve and
every revision of a search that stopped among them), also a name that is no revision of the manifest, one carried
with others with ``several_revisions``, and a step that contributes to nothing with ``no_deviation``. A folder
that is neither a walk nor a search folder, an empty ``--revision``, a prefix of several revisions, an isolation
in which every element of the revision is of the classes of held kinds, a missing order file, and an engine that
does not split a revision are usage errors. Nothing is written then.

``model-points`` reads the record of a succeeded run and writes the model point tables of the state
the run read (the release, the enabled changes of every type, and the held kinds) into the new folder
``--output``: one CSV file per table, ``<table>.csv``, a copy of the run's response under the name its
record gives it, and ``model-points.json``, which names the copy with its SHA-256 in ``response``, and
each table, its file with its SHA-256, its columns with the kind the engine declares (``category``,
``number``, ``date``, or ``key``), and the key columns by which a further table links to the first.
A row that belongs to no model point of the run is left out when it breaks reader rule 21 or 22 of
``contracts/v3/run.md``: every row of an id that the first table repeats, a row of the first table
without an id, and a row with a number or a date that is none. The document names each such row in
``left_out`` by its table, its number among the rows the engine gives, counted from 1, the rules it
breaks, and the model point id of a row of the first table that has one; it has no such member when no
row is left out. The command prints per table the number of rows written and, when rows of it are left
out, their number.
A response named ``model-points.json`` or as the file of a table is a usage error.
A value is text as it stands in the source, but an engine may give a number in the reader grammar of
the number format when its decimal value stays the same, such as ``0.50`` for ``.50``. The model point
id is the one under which the run names the model point; an engine may build it from several values of
its source, under every contract version since 3.4. The command writes what the engine gives and does
not compare it with the source. An empty field is a missing value. The tables come from the optional
engine operation ``model_point_tables``; no model point is projected, and the release of any engine
version is read. The same record gives the same bytes.

``breakdown`` reads the record of a comparison with the outcome ``compared``, its result and its
deviation file, asks the engine for the model point tables of the states of both compared
responses, and writes the breakdown result to the new file ``--output`` in an existing folder: per
group of quantities that deviate for the same model points, the attributes of the older side by the
number of compared model points that have a value of the deviating ones (a category value, or a value
in the range of a number or a date, or no value when a deviating point has none), the fewest first;
an attribute every compared point has such a value of is left out. It also names the attributes whose
value differs between the two sides, where a column that is an attribute of two kinds on the two
sides counts as an attribute that each side has alone and so gives two entries, and a column that is
a key column on one side only is an attribute of the other side alone and gives one entry; and it
breaks the added and the removed model points down over the points of the newer and the older side.
``--attribute NAME`` adds, per group and per value of that attribute, the compared points, the
deviating ones, and per quantity the sum of right minus left over the deviation file. ``NAME`` is the
column name of an attribute, or its ``<table>.<column>``, which is needed when attributes of two
tables have the same column name; a key column is no attribute, named in either way. A name that is
the column name of an attribute and also the ``<table>.<column>`` of another one is read as the column
name, and a line after the breakdown names the column taken and the other reading. The command prints
the breakdown and states counts, values, and ranges only. From the tables of each side it leaves out
the rows that ``model-points`` leaves out for the run of that side, and it prints after the breakdown
one line with their number per side that has such rows; the breakdown result does not name them. The
same comparison gives the same bytes.

An engine that does not offer ``model_point_tables``, tables that break a rule (such as a table name
that is no lower-case identifier, columns, rows, or links that are not a tuple or a list, a link
that is no text, a column without a declared kind, a first column that is not a key, a model point
id of the run missing from the first table or held twice, a link column the first table lacks, a
number or date that is not one in a row of a model point of the run), the record of another
procedure, of a run that did not succeed, or of a comparison whose own outcome is not ``compared``, a
request, the response of a run, or a compare result that does not sit beside the record, and an
attribute that the older side does not have, such as a key column, or that two tables have and that is
given without its table are usage errors; a record or a document that breaks a reader rule is rejected
with its diagnostic, and so is a release that the engine does not find (``unknown_reference``).
``breakdown`` rejects among others a response the request names that is missing or altered
(``artifact_missing``, ``artifact_hash_mismatch``), a compare record whose release identities are not
those of the two compared responses, left and right in this order (``request_mismatch``), a listed
document or a response of another stage, the signature table included (``stage_mismatch``), a compare
result without the outcome ``compared`` or with another compare id than the request, or a deviation
file other than the result names (``result_mismatch``), a response that is not the succeeded run the
result names for its side (``response_mismatch``), and a deviating model point that not both
responses name (``uncompared_model_point``), found before the engine is asked for a table. Nothing
is written then.

``run``, ``replay``, ``regression``, ``walk``, ``search``, and ``isolate`` project the model points of each
state in ``--workers N`` worker processes, else as many as ``DELTARECON_WORKERS`` names, else
one per processor; ``N`` and the variable must be whole numbers of at least 1. Each worker
computes with single-threaded BLAS. The count is not recorded, and changes no byte of any
document as long as no worker process dies. ``request``, ``derive``, ``elements``, ``model-points``,
and ``breakdown`` project no point and do not read the variable.

``quickstart`` is the guided quick start: it runs ``request``, ``run``, ``regression``, ``derive``
and ``search`` of the quick start, without ``replay``, on the same two revisions in the new folder
``runs/quickstart-<UTC timestamp>/`` below the working directory: it changes into that folder and
back when it ends, and writes ``release-n/``, ``regression/`` (the run of N+1 in ``regression/run/``),
``changes.json`` and ``search/`` there. In four steps, the first ``request`` and ``run``, it explains
each step, shows its commands as they run from that folder, with every path relative to it, or
absolute where no relative path leads from it to the file, waits for Enter (not with ``--no-pause``),
and summarises the outcome from the files the step wrote. A command gets ``--repositories``, with the
clone folder, only when the demo is given ``--repositories`` or ``DELTARECON_REPOSITORIES`` names a
relative folder; otherwise the reference model of each command finds the clone itself. The search uses
the tolerance profile ``tolerance-bruttobeitrag.json``: the nearest
``profiles/tolerance-bruttobeitrag.json`` in the working directory or one of its parents, else the
wheel's copy when installed, else ``profiles/`` of the checkout; the regression compares exactly.
``--lang de|en`` chooses the language; without it the first non-empty one of ``LC_ALL``,
``LC_MESSAGES`` and ``LANG`` decides, else the locale of the system: German for a value that starts
with ``de`` or ``German``, else English. It exits with 0 when every step has its expected status,
1 when one has another (the demo prints the output of that step and stops), 2 when the folder
exists already, and 130 when it is interrupted.

``request``, ``run``, ``replay``, ``regression``, ``derive``, ``walk``, ``search``, ``elements``, ``isolate``,
``model-points``, and ``breakdown`` load the engine class ``--engine MODULE:CLASS`` names, else the one the environment
variable ``DELTARECON_ENGINE`` names, else
``degelmann.deltarecon.engines.reference_model:ReferenceModel``, the reference model.
``--engine-path DIR``, else the folder ``DELTARECON_ENGINE_PATH`` names, is
put on the import path before the class is loaded; the variable is read only when no ``--engine``
is given, so ``--engine`` alone decides the engine. An option wins over its variable, and an empty
variable counts as unset. The class is called with the worker count alone: with no argument when
the command is given no ``--workers``, so the engine takes its count from the environment itself,
with ``N`` for ``--workers N``, and with 1 for ``request``, ``derive``, ``elements``,
``model-points``, and ``breakdown``. A
selection that is not of the form ``MODULE:CLASS`` with an absolute module name, a module that is not found or whose
import raises ``ImportError`` or ``OSError``, an attribute the module does not hold or that is not a class, a
protocol or abstract class, a class that cannot be called with the worker count, and an engine path
that is not a folder are usage errors. ``compare`` and ``quickstart`` take no such option, and
``compare`` loads no engine. ``quickstart`` always computes with the reference model: it runs each
command with ``--engine`` and the reference model, which it does not show. ``replay``,
``regression``, ``walk``, ``search``, and ``isolate`` (for the copies of the two records in its folder) refuse,
before anything runs, a record whose response names
another domain reference than the engine declares for its stage with ``domain_reference_mismatch``,
and a record written before contract version 3.2, whose response names no domain reference, of a
stage other than ``liability_cashflow`` with ``unsupported_stage``. ``compare`` takes the stage, the
domain reference, and the quantities from the two responses and checks that they agree.
``regression``, and ``request`` with ``--input-data-from``, ask the engine for the input revision of
the recorded release identity, then describe the release of ``--revision`` with their engine options
and that input revision.

``compare`` takes its tolerance profile from the request. ``replay``, ``regression``,
``walk``, and ``search`` compare exactly unless ``--tolerance FILE`` names a tolerance profile: a JSON file in the
form of the ``tolerance`` member of a compare request. There is no default profile.

No command overwrites an existing file, and none writes into the clone or uses the network.
``--repositories DIR`` names the folder that holds what the engine restores a release from; without
it the engine looks the folder up itself (``Engine.repositories_folder``). The reference model reads
the clone from ``delib-history`` in the folder ``--repositories DIR`` names, else in the
folder the environment variable ``DELTARECON_REPOSITORIES`` names, else in the nearest folder
``repositories/`` that holds ``delib-history``, in the working directory or one of its parents, else
in ``repositories/`` in the working directory, where a missing clone is reported. A relative folder
is taken from the working directory. The run folders are
where ``--output`` or the path of a request or record names them, relative to the working
directory; neither the option nor the variable moves them. A command prints the path of a file it wrote
relative to the working directory, or absolute where no relative path leads to the file: on Windows from one
drive or share to another, and out of the folder a drive stands for (made with ``subst``, or mapped to a share).

Exit status: 0 for a succeeded run, a reproduced replay, a comparison or a regression run
without deviation, a written request, a written manifest, written model point tables, a written
breakdown, or a walk that attributes every
revision, also with findings of intermediate states, a search whose two ends ran and are
reproduced, also with missed contributions, or an isolation that selects a set; 1 for a failed or rejected
run or one that ends with an error, a replay that is not reproduced or is rejected, a
comparison or a regression run that
shows a deviation or a coverage difference, is incompatible, or is rejected, a
manifest that cannot be derived, a revision without a state before it, a split between two revisions that do not
lie on one line, a walk that is refused,
stops, or leaves a revision unattributed because state 0 or the last state does not run or is not reproduced, a
search that is refused or stops, an isolation that is refused (also for a folder whose copy of a record is
that of a target-only run, ``target_only_record``), a request or a split of a stage the engine does not declare,
a request, regression, or split whose revision, release, or clone the repositories do not
hold, ``model-points`` or ``breakdown`` given a record that is rejected, and ``request`` with
``--input-data-from`` given such a record or, with ``--enable``, such a manifest; 2 when the command cannot
start, for example because an output exists already, a file given to the command, a file it names, or a file of a
walk or search folder cannot be read (only the run record of the folder of an isolation gives the status 1: the
folder is refused with ``walk_mismatch`` or ``search_mismatch``), an engine option is not taken, a
request or a split names no ``--stage`` and the engine declares several stages, a request takes its input data
from a run that enabled a change or beside an enabled change of the type ``revision``, the revision to split, or every
revision of a span, yields no element, the elements of several revisions do not give the newer state, ``elements`` is
given neither one revision nor two ends, or both, the folder of an isolation is neither a walk nor a search folder, its
revision is empty or a prefix of several revisions, every element of the revision is of the classes of held kinds, or
its order file does not exist, the engine does not split a revision, the history of the clone is cut off, the engine
does not give model point tables or gives faulty ones, ``breakdown`` is given an attribute that the older side does not
have, such as a key column, or the engine gives a faulty answer of ``stage_classes`` to a walk or a search that holds a
kind.
"""
from __future__ import annotations

import argparse
import inspect
import os
import sys
from collections import Counter
from pathlib import Path

from . import interruption, quickstart
from .attributes import breakdown, model_points, printable, render
from .documents import Rejection
from .compare import CompareResult, compare
from .derive import derive, derive_elements, derive_span
from .engine_selection import DEFAULT_ENGINE, ENGINE_PATH_VARIABLE, ENGINE_VARIABLE, engine_class
from .isolate import isolate
from .search import TARGET_ONLY, search
from .walk import NOT_SHOWN_FOR_STAGE, walk
from .regression import read_regression_input, regression
from .protocol import UsageError
from .replay import read_recorded_run, replay
from .run import run_request, write_request
from .signature import render_coverage, render_model_points, render_table
from .workers import WORKERS_VARIABLE, whole_number


# The ``--engine`` and ``--engine-path`` of the command ``main`` runs, ``None`` where it is not
# given; ``main`` sets them before it dispatches and resets them afterwards.
selection: tuple[str | None, str | None] = (None, None)


def engine(workers: int | None = None):
    """The engine the command selects: its class called with the worker count, or with no
    argument when the command is given none."""
    cls = engine_class(*selection)
    arguments = () if workers is None else (workers,)
    try:
        inspect.signature(cls).bind(*arguments)
    except TypeError:
        raise UsageError(f"the engine class {cls.__qualname__} cannot be called with "
                         f"{'no argument' if workers is None else 'the worker count'}; an engine class "
                         "takes the worker count as its one optional argument") from None
    except ValueError:  # no signature to inspect, as for some built-in classes; the call decides
        pass
    return cls(*arguments)


def state_engine(args):
    """The engine of a command that runs states. Without ``--workers`` the factory is called
    without an argument, and the engine takes its count from the environment."""
    return engine() if args.workers is None else engine(args.workers)


def worker_option(text: str) -> int:
    value = whole_number(text)
    if value is None:
        raise argparse.ArgumentTypeError(f"must be a whole number of at least 1, not {text!r}")
    return value


def encodable(text: str) -> str:
    """``text`` with a replacement for each character stdout cannot encode."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    return text.encode(encoding, "replace").decode(encoding, "replace")


def say(line: str) -> None:
    """Print a line whose text comes from a document or a history: what the command wrote stays
    written, so a character stdout cannot encode must not end it."""
    print(encodable(line))


def shown_path(path: Path) -> str:
    """The path a command prints for a file it wrote: relative to the working directory, or absolute where no
    relative path leads from there to the file. Every line that names such a file takes its path from here. An
    absolute path can hold names of folders that the relative one does not, so a character stdout cannot encode is
    replaced in it, as :func:`say` does."""
    try:
        return os.path.relpath(path)
    except ValueError:  # Windows: the working directory is named on another drive or share than the file
        return encodable(quickstart.relative_to(path, os.curdir))


def print_diagnostic(diagnostic: dict) -> None:
    say(f"diagnostic: {diagnostic['code']}: {diagnostic['message']}")
    for member, label in (("model_point_ids", "model points"), ("change_ids", "changes")):
        if diagnostic.get(member):
            say(f"  {label}: {', '.join(diagnostic[member])}")


def engine_option(text: str) -> tuple[str, str]:
    """One ``--engine-option key=value``: the pair of a non-empty key and its value."""
    key, equals, value = text.partition("=")
    if not equals or not key:
        raise argparse.ArgumentTypeError(f"must be of the form key=value with a non-empty key, not {text!r}")
    return key, value


def engine_options(pairs) -> dict[str, str]:
    """The engine options of a command by key, without loading an engine. Which keys and values
    an engine takes is the engine's matter; a key given twice is a usage error."""
    options: dict[str, str] = {}
    for key, value in pairs or ():
        if key in options:
            raise UsageError(f"the engine option {key!r} is given twice")
        options[key] = value
    return options


def command_request(args) -> int:
    output = Path(args.output).resolve()
    if output.exists():  # before a record is read, which reads the results of the run as well
        raise UsageError(f"{output} exists already; no file is overwritten")
    options = engine_options(args.engine_option)
    # One worker: a request projects no point, so DELTARECON_WORKERS does not concern it.
    selected = engine(1)
    repositories = selected.repositories_folder(args.repositories)
    try:  # the request names a release only if a run would accept it; nothing is written otherwise
        # An empty value names no record either: it must not count as the absent option.
        recorded = (None if args.input_data_from is None
                    else read_recorded_run(Path(args.input_data_from), selected.stages))
        output = write_request(selected, output, stage=args.stage, label=args.label,
                               revision=args.revision, options=options, run_id=args.run_id,
                               subset=args.subset, enable=args.enable,
                               manifest=Path(args.manifest) if args.manifest else None,
                               repositories=repositories, recorded=recorded)
    except Rejection as rejection:
        print("request: rejected")
        print_diagnostic(rejection.diagnostic())
        return 1
    print(f"request: {shown_path(output)}")
    return 0


def command_run(args) -> int:
    result = run_request(Path(args.request), state_engine(args), args.repositories)
    print(f"outcome: {result.outcome}")
    for diagnostic in result.response.get("diagnostics", []):
        print_diagnostic(diagnostic)
    for failure in result.response.get("failed_model_points", []):
        print(f"failed: model point {failure['model_point_id']}: {failure['message']}")
    if result.outcome == "succeeded":
        print(f"model points: {len(result.response['model_points'])}")
        print(f"export rows: {result.response['export']['data_rows']}")
        print(f"export sha256: {result.response['export']['artifact']['sha256']}")
    for label, path in (("response", result.response_path), ("export", result.export_path),
                        ("run record", result.record_path)):
        if path is not None:
            print(f"{label}: {shown_path(path)}")
    return 0 if result.outcome == "succeeded" else 1


def command_replay(args) -> int:
    try:
        result = replay(Path(args.run_record), state_engine(args), args.repositories, args.tolerance)
    except Rejection as rejection:
        print("replay: rejected")
        print_diagnostic(rejection.diagnostic())
        return 1
    compared = result.compare_result
    print(f"replay: {result.outcome}")
    if compared is None:  # a recorded run with the outcome error: its response is compared byte for byte
        same = "the same" if result.outcome == "reproduced_exactly" else "another"
        print(f"the recorded run has ended with an error; the repeated run writes {same} response")
        print(f"response: {shown_path(result.response_path)}")
        print(f"replay record: {shown_path(result.record_path)}")
        return 0 if result.outcome.startswith("reproduced_") else 1
    if compared["outcome"] == "compared":
        print(f"deviating coordinates: {len(result.comparison.deviations)}")
        if compared["added"] or compared["removed"]:
            print(f"coverage: {len(compared['added'])} added and {len(compared['removed'])} removed "
                  "period ranges")
    else:
        print(f"comparison: {compared['outcome']}")
        for diagnostic in compared["diagnostics"]:
            print_diagnostic(diagnostic)
    print(f"compare request: {shown_path(result.compare_request_path)}")
    print(f"compare result: {shown_path(result.compare_result_path)}")
    if result.comparison.deviations_path is not None:
        print(f"deviation file: {shown_path(result.comparison.deviations_path)}")
    print(f"replay record: {shown_path(result.record_path)}")
    return 0 if result.outcome.startswith("reproduced_") else 1


def print_comparison(command: str, compared: CompareResult) -> int:
    """Print what a comparison found. Return the exit status: 0 only for "no deviation".

    The signature table comes before the line per deviating model point: the list grows
    with the portfolio, the table does not.
    """
    result = compared.result
    listed: list[str] = []
    if compared.no_deviation:
        print(f"{command}: no deviation above tolerance")
    elif result["outcome"] == "compared":
        print(f"{command}: {len(compared.deviations)} deviating coordinates in "
              f"{len(result['deviating_model_points'])} model points, {len(result['added'])} added and "
              f"{len(result['removed'])} removed period ranges")
        print(f"stage: {result['stage']}")
        listed = render_model_points(result, compared.deviations) + render_coverage(result)
    else:
        print(f"{command}: {result['outcome']}")
        for diagnostic in result["diagnostics"]:
            print_diagnostic(diagnostic)
    if "engine_version" in result:
        print(f"engine version: left {result['engine_version']['left']}, "
              f"right {result['engine_version']['right']}")
    if compared.table is not None:
        for line in render_table(compared.table):
            print(line)
    for line in listed:
        print(line)
    for label, path in (("compare result", compared.result_path), ("deviation file", compared.deviations_path),
                        ("signature table", compared.signature_path), ("compare record", compared.record_path)):
        if path is not None:
            print(f"{label}: {shown_path(path)}")
    return 0 if compared.no_deviation else 1


def command_compare(args) -> int:
    try:
        compared = compare(Path(args.request))
    except Rejection as rejection:  # the request is not readable as a compare request
        print("compare: rejected")
        print_diagnostic(rejection.diagnostic())
        return 1
    return print_comparison("compare", compared)


def command_regression(args) -> int:
    output = Path(args.output).resolve()
    if output.exists():
        raise UsageError(f"{output} exists already; a regression run overwrites no file")
    # A key given twice is refused before the engine loads; the engine checks keys and values in describe.
    options = engine_options(args.engine_option)
    states = state_engine(args)
    repositories = states.repositories_folder(args.repositories)
    try:
        recorded = read_regression_input(Path(args.run_record), states.stages)
    except Rejection as rejection:
        print("regression: rejected")
        print_diagnostic(rejection.diagnostic())
        return 1
    try:
        # The newer revision is the state; the input data stays that of the recorded run. The
        # recorded run may come from another engine version or path; the new run uses this
        # engine with the engine options of the command line. Nothing is written.
        input_revision = states.input_revision(recorded.record["releases"][0])
        described = states.describe(recorded.request["stage"], args.label, args.revision, options,
                                    repositories, input_revision)
    except Rejection as rejection:  # nothing is written
        print("regression: rejected")
        print_diagnostic(rejection.diagnostic())
        return 1
    release = {"label": args.label, "references": described["references"]}
    result = regression(recorded, release, output, states, repositories, args.tolerance)
    if result.comparison is None:
        print(f"regression: the run of the revision has the outcome {result.run.outcome}; nothing is compared")
        for diagnostic in result.run.response.get("diagnostics", []):
            print_diagnostic(diagnostic)
        for failure in result.run.response.get("failed_model_points", []):
            print(f"failed: model point {failure['model_point_id']}: {failure['message']}")
        print(f"response: {shown_path(result.run.response_path)}")
        return 1
    return print_comparison("regression", result.comparison)


def command_derive(args) -> int:
    try:
        # One worker: a derivation projects no point, so DELTARECON_WORKERS does not concern it.
        result = derive(Path(args.older_record), Path(args.newer_record), Path(args.output), engine(1),
                        args.repositories)
    except Rejection as rejection:  # nothing is written
        print("derive: rejected")
        print_diagnostic(rejection.diagnostic())
        return 1
    history = result.manifest["history"]
    print(f"derive: {len(result.manifest['changes'])} changes from {history['from']} to {history['to']}")
    for change in result.manifest["changes"]:
        say(f"  {change['id']} [{', '.join(change['class']) or 'no class'}] "
            f"{change['description'].splitlines()[0]}")
    kinds = [entry["kind"] for entry in history["remainder"]]
    print(f"remainder: {', '.join(kinds) if kinds else 'none'}")
    print(f"manifest: {shown_path(result.manifest_path)}")
    return 0


def command_elements(args) -> int:
    several = args.older is not None
    if several != (args.newer is not None) or several == (args.revision is not None):
        raise UsageError("elements splits one revision, named by --revision, or every revision after one up to "
                         "another, named by --older and --newer together")
    try:
        # One worker: the split projects no point, so DELTARECON_WORKERS does not concern it.
        if several:
            result = derive_span(engine(1), Path(args.output), stage=args.stage, label=args.label,
                                 older=args.older, newer=args.newer, repositories=args.repositories)
        else:
            result = derive_elements(engine(1), Path(args.output), stage=args.stage, label=args.label,
                                     revision=args.revision, repositories=args.repositories)
    except Rejection as rejection:  # nothing is written
        print("elements: rejected")
        print_diagnostic(rejection.diagnostic())
        return 1
    changes = result.manifest["changes"]
    # No id holds a path left out, so such a path may hold a control character, which would start another line.
    if several:
        older, newer, revisions = result.span["from"], result.span["to"], result.revisions
        say(f"elements: {len(changes)} from {len(revisions)} revision{'' if len(revisions) == 1 else 's'} after "
            f"{older} up to {newer}")
        named = {change["realisation"]["revision"] for change in changes}
        without = [files.revision for files in revisions if files.revision not in named]
        left_out = [f"{files.revision}: {printable(path)}" for files in revisions for path in files.left_out]
    else:
        older, without = result.files.before, None
        say(f"elements: {len(changes)} of {result.files.revision}")
        left_out = [printable(path) for path in result.files.left_out]
    say(f"state before: {older}")
    for change in changes:
        say(f"  {change['id']} [{change['class']}] {change['description']}")
    if without is not None:
        say(f"without an element: {len(without) or 'none'}")
        for revision in without:
            say(f"  {revision}")
    say(f"left out: {len(left_out) or 'none'}")
    for line in left_out:
        say(f"  {line}")
    print(f"manifest: {shown_path(result.manifest_path)}")
    return 0


def command_model_points(args) -> int:
    try:
        # One worker: the tables are read, no model point is projected.
        result = model_points(Path(args.run_record), Path(args.output), engine(1), args.repositories)
    except Rejection as rejection:  # nothing is written
        print("model-points: rejected")
        print_diagnostic(rejection.diagnostic())
        return 1
    document = result.document
    tables = document["tables"]
    left_out = Counter(entry["table"] for entry in document.get("left_out", ()))
    say(f"model-points: {len(tables)} table{'' if len(tables) == 1 else 's'} of the run {document['run_id']}")
    for table in tables:
        name = table["name"]
        left = f", {left_out[name]} left out" if left_out[name] else ""
        links = f", linked by {', '.join(table['links'])}" if table["links"] else ""
        say(f"  {name}: {result.rows[name]} rows{left}, {len(table['columns'])} columns{links}")
    print(f"model point tables: {shown_path(result.document_path)}")
    return 0


def command_breakdown(args) -> int:
    try:
        # One worker: the tables are read, no model point is projected.
        result = breakdown(Path(args.compare_record), Path(args.output), engine(1), args.repositories,
                           args.attribute)
    except Rejection as rejection:  # nothing is written
        print("breakdown: rejected")
        print_diagnostic(rejection.diagnostic())
        return 1
    for line in render(result.document, result.name, result.other_reading):
        say(line)
    for side, count in result.left_out.items():
        if count:
            say(f"model point tables of the {side} side: {count} row{'' if count == 1 else 's'} left out")
    print(f"breakdown: {shown_path(result.path)}")
    return 0


def _number(value) -> str:
    return "not finite" if value is None else f"{value:.12g}"


def held_line(held: dict) -> str:
    """The line of a held kind of a walk or a search result, which counts one revision in the singular; where the
    engine named the revisions that change a path the stage uses, the line ends with their count."""
    hidden = len(held["not_shown"])
    counted = "1 revision" if hidden == 1 else f"{hidden} revisions"
    line = f"held: {held['kind']}; the effect on it of {counted} is not shown"
    if NOT_SHOWN_FOR_STAGE in held:
        count = len(held[NOT_SHOWN_FOR_STAGE])
        line += f"; {count} of them {'changes' if count == 1 else 'change'} a path the stage uses"
    return line


def command_walk(args) -> int:
    try:
        done = walk(Path(args.older_record), Path(args.newer_record), Path(args.output), state_engine(args),
                    args.repositories, args.tolerance)
    except Rejection as rejection:  # refused before the first run; nothing is written
        print("walk: rejected")
        print_diagnostic(rejection.diagnostic())
        return 1
    result = done.result
    say(f"walk: {'every revision attributed' if done.attributed else 'not every revision attributed'}; "
        f"{len(result['states'])} states run, {len(result['steps'])} steps")
    ends = result["ends"]
    say(f"state {ends['zero']['state']} against the older record: {ends['zero']['outcome'].replace('_', ' ')}")
    say(f"state {ends['n']['state']} against the newer record: {ends['n']['outcome'].replace('_', ' ')}")
    for held in result["held"]:
        say(held_line(held))
    kinds = [entry["kind"] for entry in result["remainder"]]
    say(f"remainder: {', '.join(kinds) if kinds else 'none'}")
    for step in result["steps"]:
        say(f"step {step['from_state']} to {step['to_state']}: {', '.join(step['revisions'])}")
        contributing = [c for c in step["contributions"] if c["contributes"]]
        if not contributing:
            say("  no contribution")
        for contribution in contributing:
            say(f"  {contribution['quantity']}: sum {_number(contribution.get('sum'))}, "
                f"absolute sum {_number(contribution.get('absolute_sum'))}")
    for finding in result["findings"]:
        where = f" (state {finding['state']})" if "state" in finding else ""
        say(f"finding: {finding['code']}{where}: {finding['message']}")
        if "diagnostic" in finding:
            say(f"  diagnostic: {finding['diagnostic']['code']}: {finding['diagnostic']['message']}")
    if result["unattributed"]:
        say(f"unattributed: {', '.join(result['unattributed'])}")
    say(f"walk result: {shown_path(done.result_path)}")
    return 0 if done.attributed else 1


def command_search(args) -> int:
    # The switches are checked here under their flags; search keeps its own checks for library callers.
    if args.reuse_walk and not args.walk:
        raise UsageError("the switch --reuse-walk takes the states from a walk folder and needs --walk")
    if args.target_only and not args.quantity and args.periods is None:
        raise UsageError("the switch --target-only runs the inner states on the target and needs a target "
                         "narrowed by --quantity or --periods")
    try:
        done = search(Path(args.older_record), Path(args.newer_record), Path(args.output), state_engine(args),
                      args.repositories, args.tolerance, args.quantity, args.periods,
                      Path(args.walk) if args.walk else None, args.reuse_walk, args.target_only)
    except Rejection as rejection:  # refused before the first run; nothing is written
        print("search: rejected")
        print_diagnostic(rejection.diagnostic())
        return 1
    result = done.result
    runs = result["runs"]
    reused = f"{runs['reused']} reused from the walk, " if "reused" in runs else ""
    say(f"search: {'searched' if done.searched else 'stopped'}; {runs['search']} states run, {reused}"
        f"{runs['walk']} for a walk, {runs['saved']} saved")
    ends = result["ends"]
    say(f"state {ends['zero']['state']} against the older record: {ends['zero']['outcome'].replace('_', ' ')}")
    say(f"state {ends['n']['state']} against the newer record: {ends['n']['outcome'].replace('_', ' ')}")
    target = result["target"]
    periods = target.get("periods")
    say(f"target: {', '.join(target['quantities'])}"
        + (f"; periods {periods['first']} to {periods['last']}" if periods else "; every period"))
    if TARGET_ONLY in result.get("switches", []):
        ends_run = {ends["zero"]["state"], ends["n"]["state"]}
        inner = [entry for entry in result["states"] if not entry.get("reused") and entry["state"] not in ends_run]
        if inner:
            say("inner states: run on the target only, without the model checks")
        elif "reused" in runs:
            say("inner states: none run on the target; every inner state was taken from the walk")
        else:
            say("inner states: none run on the target")
    for held in result["held"]:
        say(held_line(held))
    say(f"intervals judged: {len(result['intervals'])}")
    for entry in result["contributions"]:
        say(f"contribution from state {entry['from_state']} to {entry['to_state']}: {', '.join(entry['revisions'])}")
        for contribution in entry["contributions"]:
            if contribution["contributes"]:
                say(f"  {contribution['quantity']}: sum {_number(contribution.get('sum'))}, "
                    f"absolute sum {_number(contribution.get('absolute_sum'))}")
    if not result["contributions"]:
        say("no contribution found")
    for finding in result["findings"]:
        where = f" (state {finding['state']})" if "state" in finding else ""
        say(f"finding: {finding['code']}{where}: {finding['message']}")
        if "diagnostic" in finding:
            say(f"  diagnostic: {finding['diagnostic']['code']}: {finding['diagnostic']['message']}")
    if "missed" in result:
        say(f"checked against the walk {result['walk']['walk_id']}: {len(result['missed'])} missed")
        for entry in result["missed"]:
            say(f"  missed: {entry['revision']} {entry['quantity']}")
    say(f"search result: {shown_path(done.result_path)}")
    return 0 if done.searched else 1


OUTCOME_WORDS = {"succeeded": "succeeded", "rejected": "does not apply", "failed": "fails in the core",
                 "error": "fails in the core"}


def command_isolate(args) -> int:
    try:
        done = isolate(Path(args.folder), args.revision, Path(args.output), state_engine(args), args.repositories,
                       Path(args.order) if args.order is not None else None)
    except Rejection as rejection:  # refused before the first run; nothing is written
        print("isolate: rejected")
        print_diagnostic(rejection.diagnostic())
        return 1
    result = done.result
    step = result["step"]
    # Ids only: an element id names its revision, its path, and its number, and no line of a file.
    elements, subsets = len(result["elements"]), len(result["runs"])
    say(f"isolate: {len(result['selected'])} of {elements} element{'' if elements == 1 else 's'} selected; "
        f"{subsets} subset{'' if subsets == 1 else 's'} run")
    procedure, part = ("walk", "step") if "walk" in result else ("search", "contribution")
    say(f"{procedure} {result[procedure][f'{procedure}_id']}, {part} from state {step['from_state']} to state "
        f"{step['to_state']}: {step['revision']}")
    left_out = sum(len(entry["elements"]) for entry in result["held"])
    say(f"elements: {elements - left_out} searched")
    for entry in result["held"]:
        count = len(entry["elements"])
        say(f"held: {entry['kind']}; {count} element{'' if count == 1 else 's'} left out")
        for element in entry["elements"]:
            say(f"  {element}")
    for number, level in enumerate(result["levels"], start=1):
        count = len(level["units"])
        say(f"level {number}: {count} unit{'' if count == 1 else 's'}")
    for entry in result["runs"]:
        count = len(entry["elements"])
        say(f"run {entry['run']}: {count} element{'' if count == 1 else 's'}, {OUTCOME_WORDS[entry['outcome']]}, "
            f"{'reproduces' if entry['reproduces'] else 'does not reproduce'}")
    say("selected:")
    for element in result["selected"]:
        say(f"  {element}")
    succeeded, unfit, failing = (result["counts"][name] for name in ("succeeded", "does_not_apply", "fails_in_core"))
    say(f"runs: {succeeded} succeeded, {unfit} do{'es' if unfit == 1 else ''} not apply, "
        f"{failing} fail{'s' if failing == 1 else ''} in the core")
    say(f"isolation result: {shown_path(done.result_path)}")
    return 0


def command_quickstart(args) -> int:
    return quickstart.quickstart(args.lang or quickstart.system_language(), not args.no_pause, args.repositories,
                                 command=main)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="deltarecon", description="Run and compare releases through the stage contracts.")
    commands = parser.add_subparsers(dest="command", required=True)

    request = commands.add_parser("request", help="write a run request with the complete release identity")
    request.add_argument("--revision", required=True, metavar="REVISION",
                         help="the release, a name the engine reads; for the reference model a commit of the "
                              "clone of its repository, named by a full or abbreviated hash, a branch, a tag, "
                              "or HEAD (no suffix such as HEAD~1)")
    request.add_argument("--input-data-from", metavar="RUN_RECORD",
                         help="take the input data from this recorded run and everything else from --revision: the "
                              "record of a succeeded run of the same stage without enabled changes, also of a run of "
                              "some model points or of a target alone; not together with an enabled change of the "
                              "type revision")
    request.add_argument("--stage", help="the stage of the request, one the engine declares "
                                         "(default: the engine's only stage)")
    request.add_argument("--label", required=True, help="label of the release, for example N")
    request.add_argument("--run-id", required=True)
    request.add_argument("--output", required=True, help="path of the request to write")
    request.add_argument("--subset", nargs="+", default=[], metavar="MODEL_POINT_ID",
                         help="model point ids to run; without it the run is full")
    request.add_argument("--enable", nargs="+", default=[], metavar="CHANGE_ID",
                         help="ids of the changes to enable")
    request.add_argument("--manifest", help="change manifest, in the folder of the request or below it")
    request.set_defaults(handler=command_request)

    run = commands.add_parser("run", help="run a request and write response, export, and run record")
    run.add_argument("request")
    run.set_defaults(handler=command_run)

    again = commands.add_parser("replay", help="repeat a recorded run and state whether it is reproduced")
    again.add_argument("run_record")
    again.set_defaults(handler=command_replay)

    comparison = commands.add_parser("compare", help="compare the two runs a compare request names")
    comparison.add_argument("request")
    comparison.set_defaults(handler=command_compare)

    regress = commands.add_parser("regression", help="check a recorded run against a newer revision")
    regress.add_argument("run_record", help="the record of a succeeded full run without enabled changes")
    regress.add_argument("--revision", required=True, metavar="REVISION",
                         help="the newer release, a name the engine reads; for the reference model a commit "
                              "of the clone of its repository, named by a full or abbreviated hash, a branch, "
                              "a tag, or HEAD (no suffix such as HEAD~1)")
    regress.add_argument("--output", required=True, help="the folder to write; it must not exist")
    regress.add_argument("--label", default="regression",
                         help="label of the release that is run (default: regression)")
    regress.set_defaults(handler=command_regression)

    history = commands.add_parser("derive", help="derive the change manifest of the history between two "
                                                 "recorded runs")
    history.add_argument("older_record", help="the record of a succeeded full run without enabled changes")
    history.add_argument("newer_record", help="the record of such a run of a newer revision")
    history.add_argument("--output", required=True,
                         help="path of the manifest to write; its folder must exist")
    history.set_defaults(handler=command_derive)

    splitter = commands.add_parser("elements", help="split one revision, or every revision between two states, into "
                                                    "elements and write them as one change manifest on the older state",
                                   description="Split one revision into its elements, each a hunk of a file or a whole "
                                   "file, and write them as a change manifest on the state before it; a run enables any "
                                   "set of them. With --older and --newer one manifest holds the elements of every "
                                   "revision after the older one up to the newer one, in the order of the history, on "
                                   "the older state. An element of such a manifest may need an earlier one that it does "
                                   "not name as a prerequisite: when the state of a selection does not hold the lines "
                                   "the element was made on side by side, or leaves open which lines they are, the run "
                                   "is rejected with elements_not_applicable. A moved file is one deleted and one added "
                                   "file, and the added one brings the earlier changes of the old path with it. Two "
                                   "revisions are refused when all elements together are not sure to give the files of "
                                   "the newer one: the engine leaves out a path before the first or after the last "
                                   "element of that path, or a path that blocks the path of a file which an element of "
                                   "a later revision adds, also where only the mode of the file changed.")
    splitter.add_argument("--revision", metavar="REVISION",
                          help="the revision to split, a name the engine reads; for the reference model a commit "
                               "of the clone of its repository, named by a full or abbreviated hash, a branch, "
                               "a tag, or HEAD (no suffix such as HEAD~1); either this option or --older and --newer")
    splitter.add_argument("--older", metavar="REVISION",
                          help="the state to start from, named like --revision: every revision after it is split, up "
                               "to that of --newer; the older one itself is not; only together with --newer")
    splitter.add_argument("--newer", metavar="REVISION",
                          help="the last revision to split, named like --revision; the older one must lie on its main "
                               "line; only together with --older")
    splitter.add_argument("--label", required=True,
                          help="label of the state before the revision, or of the older state, the base release of the "
                               "manifest; a request that enables elements names that state with the same label")
    splitter.add_argument("--stage", help="the stage of the manifest, one the engine declares "
                                          "(default: the engine's only stage)")
    splitter.add_argument("--output", required=True,
                          help="path of the manifest to write; its folder must exist")
    splitter.set_defaults(handler=command_elements)

    tabler = commands.add_parser("model-points", help="write the model point tables of the state of a recorded run",
                                 description="Write the model point tables of the state of a recorded run, as the "
                                 "engine gives them: one CSV file per table, a copy of the response of the run, and "
                                 "model-points.json, which names them. A value is text as it stands in the source, but "
                                 "an engine may give a number in the reader grammar of the contract when its decimal "
                                 "value stays the same, such as 0.50 for .50. The model point id is the one under "
                                 "which the run names the model point; an engine may build it from several values of "
                                 "its source, under every contract version since 3.4. An empty field is a missing "
                                 "value. The command does not compare what the engine gives with the source.")
    tabler.add_argument("run_record", help="the record of a succeeded run")
    tabler.add_argument("--output", required=True, help="the folder to write; it must not exist")
    tabler.set_defaults(handler=command_model_points)

    breaker = commands.add_parser("breakdown", help="break a comparison down by the attributes of its model points")
    breaker.add_argument("compare_record", help="the record of a comparison with the outcome compared")
    breaker.add_argument("--output", required=True,
                         help="path of the breakdown result to write; its folder must exist")
    breaker.add_argument("--attribute", metavar="NAME",
                         help="an attribute of the older side, by its column name or as TABLE.COLUMN, but no key "
                              "column: per value of it the model points, the deviating ones, and per quantity the sum "
                              "of right minus left; a name that is the column name of one attribute and TABLE.COLUMN "
                              "of another is taken as the column name, and a line says so")
    breaker.set_defaults(handler=command_breakdown)

    stepper = commands.add_parser("walk", help="run every state between two recorded runs and attribute "
                                               "the deviation to revisions")
    stepper.add_argument("older_record", help="the record of a succeeded full run without enabled changes")
    stepper.add_argument("newer_record", help="the record of such a run of a newer revision, on the same selection")
    stepper.add_argument("--output", required=True, help="the folder to write; it must not exist")
    stepper.set_defaults(handler=command_walk)

    halver = commands.add_parser("search", help="halve the history between two recorded runs for a target "
                                               "and check it against a walk")
    halver.add_argument("older_record", help="the record of a succeeded full run without enabled changes")
    halver.add_argument("newer_record", help="the record of such a run of a newer revision, on the same selection")
    halver.add_argument("--output", required=True, help="the folder to write; it must not exist")
    halver.add_argument("--quantity", action="append", default=[], metavar="NAME",
                        help="a quantity of the target; repeatable; without it every quantity")
    halver.add_argument("--periods", metavar="FIRST-LAST",
                        help="the periods of the target, inclusive, counted from the valuation date; "
                             "without it every period")
    halver.add_argument("--walk", metavar="FOLDER",
                        help="a walk folder of the same two records to check the search against")
    halver.add_argument("--reuse-walk", action="store_true",
                        help="take every state from the walk folder instead of running it; needs --walk")
    halver.add_argument("--target-only", action="store_true",
                        help="run every inner state on the target alone, without the model checks; "
                             "needs a narrowed target: --quantity for a proper subset of the quantities, or --periods")
    halver.set_defaults(handler=command_search)

    isolator = commands.add_parser("isolate", help="search one revision of a walk step or a search contribution for "
                                                   "a set of its elements that reproduces it, from which no single "
                                                   "element and no group that shares an identifier can be left out")
    isolator.add_argument("folder", help="a walk folder or a search folder")
    isolator.add_argument("--revision", required=True, metavar="REVISION",
                          help="the revision, by its full identifier or a prefix that names one revision of the "
                               "manifest of the folder")
    isolator.add_argument("--order", metavar="FILE",
                          help="an order file, a document element_order: groups of the elements of the revision by "
                               "id, which the search takes as its first level in their order; without it the files, "
                               "then the groups of the elements of one file that share an identifier; either way the "
                               "search goes on over the groups of the selected elements over all files")
    isolator.add_argument("--output", required=True, help="the folder to write; it must not exist")
    isolator.set_defaults(handler=command_isolate)

    guided = commands.add_parser("quickstart", help="the guided quick start: run and explain the quick start "
                                                    "step by step")
    guided.add_argument("--no-pause", action="store_true", help="do not wait for Enter before each step")
    guided.add_argument("--lang", choices=("de", "en"),
                        help="the language of the texts (default: the language of the system)")
    guided.set_defaults(handler=command_quickstart)

    for command in (again, regress, stepper, halver):
        command.add_argument("--tolerance", metavar="FILE",
                             help="tolerance profile, JSON in the form of the tolerance member of a "
                                  "compare request; without it the comparison is exact")

    for command in (run, again, regress, stepper, halver, isolator):
        command.add_argument("--workers", type=worker_option, metavar="N",
                             help="the number of worker processes that project the model points of a "
                                  f"state (default: {WORKERS_VARIABLE}, else one per processor)")

    for command in (request, run, again, regress, history, splitter, tabler, breaker, stepper, halver, isolator):
        command.add_argument("--engine", metavar="MODULE:CLASS",
                             help="the engine class to load (default: the one "
                                  f"{ENGINE_VARIABLE} names, else the reference model)")
        command.add_argument("--engine-path", metavar="DIR",
                             help="a folder to put on the import path before the engine is loaded "
                                  f"(default: the folder {ENGINE_PATH_VARIABLE} names, read only without --engine)")

    for command in (request, regress):
        # Parsed into pairs here; the engine checks keys and values, so parsing loads no engine.
        command.add_argument("--engine-option", type=engine_option, action="append", default=[],
                             metavar="KEY=VALUE",
                             help="an option of the engine; repeatable, each key once. The reference model "
                                  "takes path=export|modelx, the computation path the engine version of the "
                                  "release names: export, through the modelx export of the model (default), "
                                  "or modelx, through modelx itself; a run never falls back to the other")

    for command in (request, run, again, regress, history, splitter, tabler, breaker, stepper, halver, isolator,
                    guided):
        command.add_argument("--repositories", metavar="DIR",
                             help="folder that holds what the engine restores a release from; for the "
                                  "reference model, the folder that holds the clone of the reference model "
                                  "repository (default: the folder DELTARECON_REPOSITORIES names, else the nearest "
                                  "repositories/ that holds the clone, in the working directory or one of its "
                                  "parents)")

    args = parser.parse_args(argv)
    global selection
    previous, selection = selection, (getattr(args, "engine", None), getattr(args, "engine_path", None))
    try:
        with interruption.noted():
            return args.handler(args)
    except (UsageError, FileExistsError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    finally:
        selection = previous


if __name__ == "__main__":
    sys.exit(main())
