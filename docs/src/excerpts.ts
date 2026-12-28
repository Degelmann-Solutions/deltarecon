// The code a page shows of the repository, as it stands at the tag of the
// release the documentation applies to (release.json): the excerpts, each
// with its file and its lines, and the number of lines of the files a page
// states the size of. Nothing here is read from Git at build time, so the
// build needs no clone; scripts/check-excerpts.mjs holds every excerpt and
// every number of the built pages against `git show v<release>:<file>`.
//
// An excerpt is copied, never typed:
//   git show v<release>:<file> | sed -n '<first>,<last>p'
// A backtick in the copied lines is then written ${'`'}, since the code
// stands in a template.
import type { Lang } from './site';

export interface Excerpt {
  /** The file, by its path in the repository. */
  file: string;
  /** The first and the last line shown, counted from 1. */
  first: number;
  last: number;
  /** The lines as they stand in the file, character for character. */
  code: string;
}

/**
 * The code between the first and the last line break of a template. A backtick
 * of the code, which would end the template, is written `${'`'}`.
 */
const lines = (text: TemplateStringsArray, ...ticks: string[]): string =>
  String.raw(text, ...ticks).replace(/^\n/, '').replace(/\n$/, '');

export const excerpts: Record<string, Excerpt> = {
  // How the session of the reference model answers the first two questions.
  'session-questions': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1002,
    last: 1007,
    code: lines`
    def model_point_ids(self) -> list[str]:
        with _readable_formula_errors():
            return [str(value) for value in self._points()[MODEL_POINT_ID_COLUMN]]

    def project(self, model_point_id: str) -> list[tuple[int, list[float]]]:
        return self._project_index(self._index(model_point_id))
`,
  },
  // The class of the reference model and its four statements about itself.
  'class-statements': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1129,
    last: 1137,
    code: lines`
class ReferenceModel:
    """The engine of the stage ${'`'}${'`'}liability_cashflow${'`'}${'`'}: modelx with the model ${'`'}${'`'}RLV_DE_S${'`'}${'`'},
    computed through its export or through modelx, as the engine version names."""

    # The stage of the domain reference of the pack, under the pair the pack reserves for it.
    stages = {STAGE: StageDeclaration(LIABILITY_CASHFLOW, tuple(STAGE_QUANTITIES[STAGE]))}
    realisations = frozenset({changes_contract.TEXT_PATCH, changes_contract.REVISION, REVISION_ELEMENT})
    determines = DETERMINED_KINDS
    holdable = {"input_data": frozenset({"data"})}  # the model point table, the class ${'`'}${'`'}data${'`'}${'`'}
`,
  },
  // How the reference model finds the folder of its histories.
  'repositories-folder': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 455,
    last: 461,
    code: lines`
    if repositories is not None:
        return Path(repositories)
    named = os.environ.get(REPOSITORIES_VARIABLE)
    if named:
        return Path(named)
    here = Path.cwd()
    return _repositories_upward(here) or here / REPOSITORIES_FOLDER
`,
  },
  // The check of a release: the clone and the files of its state.
  'locate-release': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1182,
    last: 1190,
    code: lines`
    def _locate(self, release: dict, repositories: Path) -> tuple[Path, dict[str, str]]:
        """The clone and the files of the release state: path and blob id.

        The files are those of the state commit, with the model point table of the
        input-data commit in place of its own.
        """
        revision, input_revision = parse_identity(release)
        clone = find_clone(repositories)
        return clone, self._files(clone, revision, input_revision)
`,
  },
  // The body of `describe`: options, the commit of the revision, the references.
  'describe-release': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1227,
    last: 1229,
    code: lines`
        path = path_option(options)
        commit = resolve_revision(revision, repositories)
        return {"label": label, "references": release_references(commit, input_revision, path)}
`,
  },
  // The part of `open` that restores the state into a scratch folder.
  'open-scratch': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1364,
    last: 1375,
    code: lines`
        with tempfile.TemporaryDirectory(prefix=SCRATCH_PREFIX) as scratch:
            state = Path(scratch) / CLONE_NAME
            state.mkdir()
            # The model point table of the input-data commit lies over the restored tree, and the
            # content the enabled elements give over both.
            export_tree(clone, files, state, changed)
            if patches:
                changes_contract.apply_changes(state, patches, manifest_dir)
            model = _read_model(state / PRODUCT_FOLDER)
            try:
                if path == "modelx":
                    yield ReferenceModelSession(model, workers=self.workers, state=state)
`,
  },
  // The quantities of the reference model, in domain order.
  'quantities': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 254,
    last: 265,
    code: lines`
QUANTITIES = (
    ("Anzahl Verträge", "policies", "pols_if", ("pols_if",)),
    ("Bruttobeitrag", "EUR", "prem_gross", ("prem_gross",)),
    ("Zahlbeitrag", "EUR", "premiums", ("premiums",)),
    ("Beitragsverrechnung", "EUR", "prem_rebate", ("prem_rebate",)),
    ("garantierte Todesfallleistung", "EUR", "claims_death", ("claims", "DEATH")),
    ("garantierter Rückkaufswert", "EUR", "claims_lapse", ("claims", "LAPSE")),
    ("garantierte Erlebensfallleistung", "EUR", "claims_maturity", ("claims", "MATURITY")),
    ("Kosten 2. Ordnung ohne Provisionen", "EUR", "expenses", ("expenses",)),
    ("Provisionen", "EUR", "commissions", ("commissions",)),
    ("Netto-Cashflow", "EUR", "net_cf", ("net_cf",)),
)
`,
  },
  // The end of `history`: each revision with its message and its classes.
  'history-revisions': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1251,
    last: 1257,
    code: lines`
        between = line[:line.index(old)][::-1]  # after the older commit, oldest first
        messages = log_messages(clone, between)
        revisions = []
        for parent, revision, message in zip([old] + between, between, messages):
            classes = {path_class(path) for path in touched_paths(clone, parent, revision)} - {None}
            revisions.append(Revision(revision, message, frozenset(classes)))
        return History(SOURCE, old, new, tuple(revisions))
`,
  },
  // `path_class`: the class of a path of the repository.
  'path-class': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 624,
    last: 633,
    code: lines`
def path_class(path: str) -> str | None:
    """The class of a path of the repository: ${'`'}${'`'}data${'`'}${'`'}, ${'`'}${'`'}parameter${'`'}${'`'}, ${'`'}${'`'}code${'`'}${'`'}, or none."""
    if path == MODEL_POINT_PATH:
        return "data"
    if path.startswith(f"{PRODUCT_FOLDER}/{MODEL_NAME}/"):
        return "code"
    folder, _, name = path.rpartition("/")
    if folder == PRODUCT_FOLDER and name.endswith(".csv"):
        return "parameter"
    return None
`,
  },
  // The body of `state_release`: the state after a revision.
  'state-release': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1214,
    last: 1218,
    code: lines`
        state, input_revision = recorded_identity(base)
        if revision is not None:
            state, input_revision = revision, (input_revision if "input_data" in hold else revision)
        return {"label": base["label"],
                "references": release_references(state, input_revision, release_path(base))}
`,
  },
  // The class is called with the worker count.
  'constructor': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1139,
    last: 1141,
    code: lines`
    def __init__(self, workers: int | None = None):
        """${'`'}${'`'}workers${'`'}${'`'} is the number of worker processes of a session, see :func:${'`'}worker_count${'`'}."""
        self.workers = worker_count(workers)
`,
  },
  // `input_revision` of the reference model.
  'input-revision': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1231,
    last: 1233,
    code: lines`
    def input_revision(self, release: dict) -> str:
        """The input-data revision of a recorded identity of any engine version, see :func:${'`'}recorded_identity${'`'}."""
        return recorded_identity(release)[1]
`,
  },
  // `resolve` of the reference model.
  'resolve-release': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1235,
    last: 1237,
    code: lines`
    def resolve(self, stage: str, release: dict, repositories: Path) -> None:
        # One stage: the run admits only a stage of ${'`'}${'`'}stages${'`'}${'`'}, so ${'`'}${'`'}stage${'`'}${'`'} selects nothing here.
        self._locate(release, repositories)
`,
  },
  // The two attributes of the session of the reference model.
  'session-attributes': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 943,
    last: 945,
    code: lines`
class ReferenceModelSession:
    time_basis = TIME_BASIS
    quantities = [(name, unit) for name, unit, _, _ in QUANTITIES]
`,
  },
  // `project_many` of the reference model.
  'project-many': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1009,
    last: 1015,
    code: lines`
    def project_many(self, model_point_ids: list[str]) -> list:
        """The outcome of each id in the given order: its periods or its :class:${'`'}ModelPointFailure${'`'}.

        The parent maps each id to its row; the workers project by row and return the periods
        or the message of a failure, so a message is the same on every worker count.
        """
        return self._project_rows(model_point_ids, "_project_index")
`,
  },
  // `project_target` of the reference model.
  'project-target': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1017,
    last: 1022,
    code: lines`
    def project_target(self, model_point_ids: list[str], quantities: list[str],
                       periods: tuple[int, int] | None) -> list:
        """The outcome of each id in the given order: the periods of its target window, with one value
        per name of ${'`'}${'`'}quantities${'`'}${'`'}, or its :class:${'`'}ModelPointFailure${'`'}; see "Target-only runs"."""
        return self._project_rows(model_point_ids, "_project_target_index", tuple(quantities),
                                  None if periods is None else tuple(periods))
`,
  },
  // The projection of one model point: results, checks, values per period.
  'project-index': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1077,
    last: 1098,
    code: lines`
    def _project_index(self, index: int) -> list[tuple[int, list[float]]]:
        """The periods of the point of row ${'`'}${'`'}index${'`'}${'`'}. Raises :class:${'`'}ModelPointFailure${'`'}."""
        with self._projection(index, "result_cf") as projection:
            try:
                frame = projection.result_cf()
            except Exception as exc:  # a modelx FormulaError wraps the cause
                raise ModelPointFailure(self._failure("result_cf", exc, projection, index)) from None
            problems = []
            for check in CHECKS:
                try:
                    if not bool(getattr(projection, check)()):
                        problems.append(f"{check} is false")
                except Exception as exc:
                    problems.append(self._failure(check, exc, projection, index))
            if problems:
                raise ModelPointFailure("; ".join(problems))
            try:
                columns = [[float(value) for value in frame[column]] for _, _, column, _ in QUANTITIES]
                periods = [int(period) for period in frame.index]
            except Exception as exc:
                raise _form_failure("result_cf", exc) from None
            return [(period, [column[row] for column in columns]) for row, period in enumerate(periods)]
`,
  },
  // The parameter inventory of the reference model.
  'parameters': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1104,
    last: 1126,
    code: lines`
    def _parameters(self) -> list[dict]:
        inventory: dict[str, dict] = {}

        def add(parameter: dict) -> None:
            if parameter["name"] in inventory:
                raise RuntimeError(f"two parameters of the model have the name {parameter['name']}")
            inventory[parameter["name"]] = parameter

        for space in (self._model.Projection, self._model.Data):
            for name, value in space.refs.items():
                if not name.startswith("_") and name not in NOT_A_PARAMETER and _is_scalar(value):
                    add({"name": name, "type": "scalar", "value": _plain(value)})
        for name in PARAMETER_TABLES:
            frame = getattr(self._model.Data, name)()
            value_columns = [str(c) for c in frame.columns if c not in NOT_A_VALUE_COLUMN]
            rows = []
            for key, values in zip(frame.index, frame[value_columns].itertuples(index=False, name=None)):
                key = list(key) if isinstance(key, tuple) else [key]
                rows.append({"key": [_plain(k) for k in key], "values": [_plain(v) for v in values]})
            add({"name": name, "type": "keyed_table",
                 "key_columns": [str(c) for c in frame.index.names],
                 "value_columns": value_columns, "rows": rows})
        return [inventory[name] for name in sorted(inventory)]
`,
  },
  // `open` refuses a revision of another history source first.
  'open-foreign': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1307,
    last: 1311,
    code: lines`
        foreign = [c["id"] for c in enabled
                   if c["realisation"]["type"] == changes_contract.REVISION and c["realisation"]["source"] != SOURCE]
        if foreign:
            raise Rejection("unsupported_realisation", f"The change {foreign[0]} is a revision of another history "
                            f"source than {SOURCE}, which the reference model cannot realise.", change_ids=foreign)
`,
  },
  // `open`: the files of the release, and the enabled changes by their kind.
  'open-revisions': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1312,
    last: 1317,
    code: lines`
        revision, input_revision = identity(release)
        clone = find_clone(repositories)
        files = self._files(clone, revision, input_revision)
        revisions = [c["realisation"]["revision"] for c in enabled
                     if c["realisation"]["type"] == changes_contract.REVISION]
        patches = [c for c in enabled if c["realisation"]["type"] == changes_contract.TEXT_PATCH]
`,
  },
  // `open`: the content the enabled elements give, and the files after the last enabled revision.
  'open-elements': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1319,
    last: 1331,
    code: lines`
        def base_content(name: str) -> bytes | None:
            return file_contents(clone, files, [name])[name] if name in files else None

        # The content of the files the enabled elements touch; empty without an element.
        changed = subset_contents(enabled, SOURCE, lambda name: self.revision_files(stage, name, repositories),
                                  base_content)
        if revisions:  # the state after the last enabled revision; the request's state is the base
            last = revisions[-1]
            try:
                files = self._files(clone, last, input_revision if "input_data" in hold else last)
            except Rejection as rejection:  # the request is accepted; the state cannot be restored
                raise RuntimeError(rejection.message) from None
        return clone, files, changed, patches
`,
  },
  // The kinds of the columns of the model point table, and its placeholders.
  'column-kinds': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 578,
    last: 588,
    code: lines`
COLUMN_KINDS = {
    "policy_id": "key", "point_id": "key",
    "sex": "category", "smoker": "category", "smoker2": "category", "premium_form": "category",
    "prem_freq": "category", "benefit_schedule_id": "category", "nvg_schedule_id": "category",
    "surplus_form": "category", "mort_table_id": "category", "lives": "category",
    "issue_age": "number", "issue_age2": "number", "sum_assured": "number", "policy_term": "number",
    "prem_term": "number", "rating_factor": "number", "duration_y": "number",
    "issue_date": "date",
}
# The placeholders of an absent second life, by column: given as missing values, as empty text.
PLACEHOLDERS = {"smoker2": "-", "issue_age2": "0"}
`,
  },
  // The end of `revision_files`: the changed files with their bytes on both sides.
  'revision-files': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1287,
    last: 1293,
    code: lines`
        before, after = read_tree(clone, parent), read_tree(clone, commit)
        touched = touched_paths(clone, parent, commit)
        split = [path for path in touched if path_class(path) is not None and before.get(path) != after.get(path)]
        old, new = (file_contents(clone, tree, [path for path in split if path in tree]) for tree in (before, after))
        return RevisionFiles(SOURCE, parent, commit,
                             tuple(ChangedFile(path, path_class(path), old.get(path), new.get(path)) for path in split),
                             tuple(path for path in touched if path not in split))
`,
  },
  // The body of `stage_classes`.
  'stage-classes': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1265,
    last: 1270,
    code: lines`
        history = self.history(older, newer, repositories)
        clone = find_clone(repositories)
        ids = [revision.id for revision in history.revisions]
        classes = {revision: changed_classes(clone, parent, revision)
                   for parent, revision in zip([history.older] + ids, ids)}
        return {revision: changed for revision, changed in classes.items() if changed}
`,
  },
};

/**
 * The signature of each member of the protocol, as it stands at the tag: the
 * lines of the file, without the indentation they share. The member card
 * (components/Member.astro) shows it; scripts/check-excerpts.mjs holds it
 * against the tag like an excerpt. The optional operations, two of a session
 * and three of an engine, have no line of their own in the protocol, which
 * describes them in a comment: their signature is that of the reference
 * model.
 */
export const signatures: Record<string, Excerpt> = {
  'Engine.stages': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 349,
    last: 349,
    code: lines`
stages: Mapping[str, StageDeclaration]
`,
  },
  'Engine.realisations': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 350,
    last: 350,
    code: lines`
realisations: frozenset[str]  # the realisation types of a change the engine can apply
`,
  },
  'Engine.determines': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 351,
    last: 351,
    code: lines`
determines: frozenset[str]    # the kinds of release reference one revision fixes
`,
  },
  'Engine.holdable': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 354,
    last: 354,
    code: lines`
holdable: Mapping[str, frozenset[str]]
`,
  },
  'Engine.repositories_folder': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 356,
    last: 356,
    code: lines`
def repositories_folder(self, given: Path | str | None) -> Path:
`,
  },
  'Engine.resolve': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 364,
    last: 364,
    code: lines`
def resolve(self, stage: str, release: dict, repositories: Path) -> None:
`,
  },
  'Engine.describe': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 376,
    last: 377,
    code: lines`
def describe(self, stage: str, label: str, revision: str, options: Mapping[str, str], repositories: Path,
             input_revision: str | None = None) -> dict:
`,
  },
  'Engine.input_revision': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 393,
    last: 393,
    code: lines`
def input_revision(self, release: dict) -> str:
`,
  },
  'Engine.open': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 402,
    last: 403,
    code: lines`
def open(self, stage: str, release: dict, enabled: list[dict], manifest_dir: Path | None,
         repositories: Path, hold: frozenset[str] = frozenset()) -> ContextManager[Session]:
`,
  },
  'Engine.history': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 446,
    last: 446,
    code: lines`
def history(self, older: dict, newer: dict, repositories: Path) -> History:
`,
  },
  'Engine.state_release': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 468,
    last: 469,
    code: lines`
def state_release(self, base: dict, revision: str | None, hold: frozenset[str],
                  repositories: Path) -> dict:
`,
  },
  'Engine.model_point_tables': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1333,
    last: 1334,
    code: lines`
def model_point_tables(self, stage: str, release: dict, enabled: list[dict], manifest_dir: Path | None,
                       repositories: Path, hold=frozenset()) -> tuple[ModelPointTable, ...]:
`,
  },
  'Engine.revision_files': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1272,
    last: 1272,
    code: lines`
def revision_files(self, stage: str, revision: str, repositories: Path) -> RevisionFiles:
`,
  },
  'Engine.stage_classes': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1259,
    last: 1259,
    code: lines`
def stage_classes(self, stage: str, older: dict, newer: dict, repositories: Path) -> dict[str, frozenset[str]]:
`,
  },
  'Session.time_basis': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 156,
    last: 156,
    code: lines`
time_basis: str
`,
  },
  'Session.quantities': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 157,
    last: 157,
    code: lines`
quantities: list[tuple[str, str]]  # name and unit, in export column order
`,
  },
  'Session.model_point_ids': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 159,
    last: 159,
    code: lines`
def model_point_ids(self) -> list[str]:
`,
  },
  'Session.project': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 162,
    last: 162,
    code: lines`
def project(self, model_point_id: str) -> list[tuple[int, list[float]]]:
`,
  },
  'Session.parameters': {
    file: 'degelmann/deltarecon/protocol.py',
    first: 187,
    last: 187,
    code: lines`
def parameters(self) -> list[dict]:
`,
  },
  'Session.project_many': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1009,
    last: 1009,
    code: lines`
def project_many(self, model_point_ids: list[str]) -> list:
`,
  },
  'Session.project_target': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1017,
    last: 1018,
    code: lines`
def project_target(self, model_point_ids: list[str], quantities: list[str],
                   periods: tuple[int, int] | None) -> list:
`,
  },
  'constructor': {
    file: 'degelmann/deltarecon/engines/reference_model.py',
    first: 1139,
    last: 1139,
    code: lines`
def __init__(self, workers: int | None = None):
`,
  },
};

/** The files a page states the size of. */
export const files = {
  /** The connection of the reference model. */
  connection: 'degelmann/deltarecon/engines/reference_model.py',
  /** The protocol between DeltaRecon and an engine. */
  protocol: 'degelmann/deltarecon/protocol.py',
} as const;

/** The number of lines of each such file at the tag. */
const lineCounts: Record<string, number> = {
  [files.connection]: 1387,
  [files.protocol]: 520,
};

/** What is wrong with an excerpt of the register, one sentence per fault. */
export function excerptFaults(excerpt: Excerpt): string[] {
  const faults: string[] = [];
  if (!Number.isInteger(excerpt.first) || !Number.isInteger(excerpt.last) || excerpt.first < 1 || excerpt.last < excerpt.first) {
    faults.push(`its lines ${excerpt.first} to ${excerpt.last} are no range`);
    return faults;
  }
  const held = excerpt.code.split('\n').length;
  const named = excerpt.last - excerpt.first + 1;
  if (held !== named) faults.push(`it holds ${held} lines and names ${named} (${excerpt.first} to ${excerpt.last})`);
  return faults;
}

/** The number of lines of a file at the tag; throws for a file without one. */
export function lineCount(file: string): number {
  const count = lineCounts[file];
  if (count === undefined) throw new Error(`no number of lines for "${file}" (src/excerpts.ts)`);
  return count;
}

/** A number as the language writes it: 1,170 in English, 1.170 in German. */
export function inWords(count: number, lang: Lang): string {
  return String(count).replace(/\B(?=(\d{3})+$)/g, lang === 'de' ? '.' : ',');
}
