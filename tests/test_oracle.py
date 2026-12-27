"""The reproduction oracle: the two published run requests of the reference walk and the SHA-256 of its
walk result and of every signature table it writes, under contract version 3.7, and the archives of the
oracle of 2026-10-22, published under contract version 2.0, of the oracle of 2026-10-27, published under
contract version 3.0, of the oracle of 2026-10-28, published under contract version 3.1, of the oracle of
2026-11-10, published under contract version 3.3, of the oracle of 2026-12-17, published under contract
version 3.4, of the oracle of 2026-12-21, published under contract version 3.5, and of the oracle of
2026-12-22, published under contract version 3.6.

The reference walk runs from the start commit of the reference chain of ``delib-history``, which
holds release N on the fixed model, to the newer revision: 32 commits on the main line. The archived
oracle walked the earlier chain from release N to ``ab5dc79``, whose first 32 commits the new chain
repeats one by one on the fixed model; its last three commits changed no result.

The fast tests check the published files: the renewed requests are those of the 3.6 archive with contract
version 3.7, and those of the 2.0 archive with contract version 3.7, the engine version of the export path
under Python 3.14.9, and the two ends of the new chain in place of release N and ``ab5dc79``, and the
archived files stay well formed. The published sums list the files of every archive in its order, each
with a new digest. One fast test checks, on a small folder of its own, the set-back that the checks
against the 3.6, the 3.5, the 3.4, and the 3.3 archive, described below, use; another checks, on files
that match no archive, that these checks and those against the older archives leave no archive out; a
third walks the stub history of the tests twice, written under 3.7 and under 3.3, and checks that the walk
result and every signature table of the first, set back, are the files of the second. A further fast test
ties the oracle to the writer: the published version and the version of both published requests are the
contract version the tool writes, so a change of that version renews the oracle in the same pull request.
The reproduction runs both requests and the walk on all 350 model points, and is skipped unless it is
asked for: ``DELTARECON_ORACLE=1``. Besides the published hashes it checks every listed file against the
3.6, the 3.5, the 3.4, and the 3.3 archive and every signature table against the three older archives.
Against the 3.6 archive each listed file, the walk result included, with its contract version set back to
``3.6`` and every SHA-256 it references recomputed from the documents so set back, hashes to the archived
digest: 3.7 changes nothing else in the documents of the walk. Against the 3.5, the 3.4, and the 3.3
archive each listed file, set back to ``3.5``, ``3.4``, or ``3.3`` in the same way, hashes to the archived
digest: no version after 3.3 changes anything else in the documents of the walk. Against the 3.1 and the
3.0 archive each table, with its contract version set back to ``3.1`` or ``3.0``, hashes to the archived
digest: no version after 3.0 changes a value or a period of a signature table. The 2.0 tables were built
under 2.0, which paired values by policy month; the present tables carry projection periods. So each table
is rebuilt in policy months from the deviation file of its step: every row's period gets back the first
exported period of its model point in the step's left state export, the table is derived again from the
rows, and its contract version is set back to the archived ``2.0``. The rebuilt table hashes to the
archived digest: the tables are the archived ones, field for field, apart from ``contract_version`` and
the period numbering. The rebuild assumes that left and right offsets agree for every deviating model
point; a hash that matches proves it, since a moved offset would have paired other values under 2.0. This
holds across the move to the new chain because the fixes keep every result bit for bit, so state k of the
new chain gives the bits of state k of the earlier chain, and the step numbers, run ids and labels are
unchanged; a signature table names no revision. The walk results of the three older archives are not
compared, because their responses differ from the present ones in more than the contract version: they
name no domain reference, and the 2.0 walk result also names the revisions of the earlier chain. The
pinned hashes are never rewritten to make a test pass.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
from pathlib import Path

import pytest

from degelmann.deltarecon.__main__ import main
from degelmann.deltarecon.compare import first_periods, read_result_deviations
from degelmann.deltarecon.documents import (CONTRACT_VERSION, RUN_SCHEMA, document_bytes, parse_document,
                                            read_document, sha256_bytes)
from degelmann.deltarecon.signature import signature_table
from degelmann.deltarecon.walk import walk

from conftest import (CLONE, NEWER, RELEASE_N, REPOSITORIES, ROOT, START, WalkStub, build, export_coordinates, git,
                      record, require_clone, set_back_deep, written_under)

ORACLE = ROOT / "oracle"
PUBLISHED_VERSION = "3.7"
ARCHIVE = ORACLE / "archive" / "2026-10-22"
ARCHIVED_VERSION = "2.0"
# The oracle published under 3.0, with the same engine version and ends as the present one.
ARCHIVE_3_0 = ORACLE / "archive" / "2026-10-27"
# The oracle published under 3.1, with the same engine version and ends as the present one.
ARCHIVE_3_1 = ORACLE / "archive" / "2026-10-28"
# The oracle published under 3.3, with the same engine version and ends as the present one.
ARCHIVE_3_3 = ORACLE / "archive" / "2026-11-10"
# The oracle published under 3.4, with the same engine version and ends as the present one.
ARCHIVE_3_4 = ORACLE / "archive" / "2026-12-17"
# The oracle published under 3.5, with the same engine version and ends as the present one.
ARCHIVE_3_5 = ORACLE / "archive" / "2026-12-21"
# The oracle published under 3.6, with the same engine version and ends as the present one.
ARCHIVE_3_6 = ORACLE / "archive" / "2026-12-22"
ENGINE_VERSION = "modelx 0.33.0 export, pandas 3.0.6, numpy 2.5.3, Python 3.14.9"
ARCHIVED_ENGINE_VERSION = "modelx 0.33.0, pandas 3.0.6, numpy 2.5.3, Python 3.12.13"
PROFILE = ROOT / "profiles" / "tolerance-bruttobeitrag.json"
REQUESTS = {"n.request.json": ("oracle-n", "N", START), "n1.request.json": ("oracle-n1", "N+1", NEWER)}
# The ends of the archived oracle, release N and the newer revision of the earlier chain.
ARCHIVED_ENDS = {"n.request.json": RELEASE_N,
                 "n1.request.json": "ab5dc790f5bed52f94a4c8fb8d6b710bc31f0a33"}
WALK_RESULT = "walk.result.json"
SUM_LINE = re.compile(r"([0-9a-f]{64})  (walk\.result\.json|step-[0-9]{2}\.compare\.signature-table\.json)")


def listed_hashes(folder: Path = ORACLE) -> dict[str, str]:
    """The file names and hashes of ``SHA256SUMS`` in ``folder``; every line must be well formed."""
    lines = (folder / "SHA256SUMS").read_text("ascii").splitlines()
    hashes = {}
    for line in lines:
        match = SUM_LINE.fullmatch(line)
        assert match, f"not a sha256sum line of a walk file: {line!r}"
        assert match.group(2) not in hashes, f"listed twice: {match.group(2)}"
        hashes[match.group(2)] = match.group(1)
    return hashes


def tables(hashes: dict[str, str]) -> dict[str, str]:
    """The signature tables of a sums file, without the walk result."""
    return {name: digest for name, digest in hashes.items() if name != WALK_RESULT}


def in_policy_months(walk: Path, name: str) -> bytes:
    """The bytes of the signature table ``name`` of the walk folder ``walk`` rebuilt in policy months
    under the archived contract version: the rows of its step's deviation file, each period plus the
    first exported period of its model point in the step's left state export."""
    prefix = name.removesuffix(".signature-table.json")
    result = parse_document((walk / f"{prefix}.result.json").read_bytes())
    request = parse_document((walk / f"{prefix}.request.json").read_bytes())
    deviations = read_result_deviations(result, walk)
    table = parse_document((walk / name).read_bytes())
    assert table["contract_version"] == PUBLISHED_VERSION and table == signature_table(result, deviations), name
    left = walk / request["left"]["response"]["path"]
    export = left.parent / parse_document(left.read_bytes())["export"]["artifact"]["path"]
    offsets = first_periods({(point, period) for point, period, _ in export_coordinates(export)})
    rows = [{**row, "period": row["period"] + offsets[row["model_point_id"]]} for row in deviations]
    return document_bytes({**signature_table(result, rows), "contract_version": ARCHIVED_VERSION})


def set_back(walk: Path, name: str, version: str) -> bytes:
    """The bytes of the signature table ``name`` of the walk folder ``walk`` with its contract version set
    back to ``version``; the member order is kept."""
    table = parse_document((walk / name).read_bytes())
    assert table["contract_version"] == PUBLISHED_VERSION, name
    return document_bytes({**table, "contract_version": version})


def under_3_0(walk: Path, name: str) -> bytes:
    """The signature table ``name`` of ``walk`` under contract version 3.0."""
    return set_back(walk, name, "3.0")


def under_3_1(walk: Path, name: str) -> bytes:
    """The signature table ``name`` of ``walk`` under contract version 3.1."""
    return set_back(walk, name, "3.1")


def under_3_3(walk: Path, name: str) -> bytes:
    """The listed file ``name`` of ``walk`` under contract version 3.3, with every document it references."""
    return set_back_deep(walk / name, "3.3")


def under_3_4(walk: Path, name: str) -> bytes:
    """The listed file ``name`` of ``walk`` under contract version 3.4, with every document it references."""
    return set_back_deep(walk / name, "3.4")


def under_3_5(walk: Path, name: str) -> bytes:
    """The listed file ``name`` of ``walk`` under contract version 3.5, with every document it references."""
    return set_back_deep(walk / name, "3.5")


def under_3_6(walk: Path, name: str) -> bytes:
    """The listed file ``name`` of ``walk`` under contract version 3.6, with every document it references."""
    return set_back_deep(walk / name, "3.6")


def archive_mismatches(walk: Path) -> list[str]:
    """The listed files of ``walk`` that do not hash to the digest of an archive: every file, the walk result
    included, under 3.6 against the archive of 2026-12-22, under 3.5 against that of 2026-12-21, under 3.4 against
    that of 2026-12-17, and under 3.3 against that of 2026-11-10, and every signature table rebuilt in policy
    months under 2.0 against the archive of 2026-10-22, under 3.0 against that of 2026-10-27, and under 3.1
    against that of 2026-10-28."""
    mismatches = [f"{folder.name}/{name}"
                  for folder, rebuild in ((ARCHIVE_3_6, under_3_6), (ARCHIVE_3_5, under_3_5), (ARCHIVE_3_4, under_3_4),
                                          (ARCHIVE_3_3, under_3_3))
                  for name, digest in listed_hashes(folder).items()
                  if hashlib.sha256(rebuild(walk, name)).hexdigest() != digest]
    for folder, rebuild in ((ARCHIVE, in_policy_months), (ARCHIVE_3_0, under_3_0), (ARCHIVE_3_1, under_3_1)):
        mismatches += [f"{folder.name}/{name}" for name, digest in tables(listed_hashes(folder)).items()
                       if hashlib.sha256(rebuild(walk, name)).hexdigest() != digest]
    return mismatches


def check_request(request: dict, name: str, engine_version: str, revision: str) -> None:
    run_id, label, _ = REQUESTS[name]
    assert request["run_id"] == run_id and request["release"]["label"] == label
    assert request["changes"] == {"enabled": []} and request["selection"] == {"mode": "full"}
    references = {reference["kind"]: reference["value"] for reference in request["release"]["references"]}
    expected = f"git:https://github.com/Degelmann-Solutions/delib-history@{revision}"
    assert {kind: references[kind] for kind in ("code_state", "parameter_set", "input_data")} == \
        dict.fromkeys(("code_state", "parameter_set", "input_data"), expected)
    assert references["engine_version"] == engine_version


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_published_request_is_a_3_7_run_request_of_its_pinned_revision(name):
    request = read_document(ORACLE / name, RUN_SCHEMA, "run_request")
    assert request["contract_version"] == PUBLISHED_VERSION
    check_request(request, name, ENGINE_VERSION, REQUESTS[name][2])


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_published_request_is_the_archived_one_but_for_the_contract_and_engine_version_and_the_revision(name):
    published = parse_document((ORACLE / name).read_bytes())
    archived = parse_document((ARCHIVE / name).read_bytes())
    archived_bytes = (ARCHIVE / name).read_bytes()
    assert archived_bytes.count(ARCHIVED_ENDS[name].encode()) == 3
    renewed = parse_document(archived_bytes.replace(ARCHIVED_ENGINE_VERSION.encode(), ENGINE_VERSION.encode())
                             .replace(ARCHIVED_ENDS[name].encode(), REQUESTS[name][2].encode()))
    assert renewed != archived
    assert {**published, "contract_version": ARCHIVED_VERSION} == renewed
    assert (ORACLE / name).read_bytes() == document_bytes({**renewed, "contract_version": PUBLISHED_VERSION})


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_published_request_is_the_archived_3_6_one_but_for_the_contract_version(name):
    archived = (ARCHIVE_3_6 / name).read_bytes()
    assert parse_document(archived)["contract_version"] == "3.6"
    assert (ORACLE / name).read_bytes() == document_bytes(
        {**parse_document(archived), "contract_version": PUBLISHED_VERSION})
    assert (ORACLE / name).read_bytes() == archived.replace(b'"contract_version": "3.6"',
                                                           b'"contract_version": "3.7"')


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_archived_3_6_request_is_the_archived_3_5_one_but_for_the_contract_version(name):
    archived = (ARCHIVE_3_5 / name).read_bytes()
    assert (ARCHIVE_3_6 / name).read_bytes() == archived.replace(b'"contract_version": "3.5"',
                                                                b'"contract_version": "3.6"')


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_archived_3_5_request_is_the_archived_3_4_one_but_for_the_contract_version(name):
    archived = (ARCHIVE_3_4 / name).read_bytes()
    assert (ARCHIVE_3_5 / name).read_bytes() == archived.replace(b'"contract_version": "3.4"',
                                                                b'"contract_version": "3.5"')


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_archived_3_4_request_is_the_archived_3_3_one_but_for_the_contract_version(name):
    archived = (ARCHIVE_3_3 / name).read_bytes()
    assert (ARCHIVE_3_4 / name).read_bytes() == archived.replace(b'"contract_version": "3.3"',
                                                                b'"contract_version": "3.4"')


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_archived_3_3_request_is_the_archived_3_1_one_but_for_the_contract_version(name):
    archived = (ARCHIVE_3_1 / name).read_bytes()
    assert (ARCHIVE_3_3 / name).read_bytes() == archived.replace(b'"contract_version": "3.1"',
                                                                b'"contract_version": "3.3"')


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_archived_3_1_request_is_the_archived_3_0_one_but_for_the_contract_version(name):
    archived = (ARCHIVE_3_0 / name).read_bytes()
    assert (ARCHIVE_3_1 / name).read_bytes() == archived.replace(b'"contract_version": "3.0"',
                                                                b'"contract_version": "3.1"')


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_archived_request_is_a_2_0_run_request_of_its_pinned_revision(name):
    request = read_document(ARCHIVE / name, RUN_SCHEMA, "run_request")
    assert request["contract_version"] == ARCHIVED_VERSION
    check_request(request, name, ARCHIVED_ENGINE_VERSION, ARCHIVED_ENDS[name])


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_archived_request_is_a_3_0_run_request_of_its_pinned_revision(name):
    request = read_document(ARCHIVE_3_0 / name, RUN_SCHEMA, "run_request")
    assert request["contract_version"] == "3.0"
    check_request(request, name, ENGINE_VERSION, REQUESTS[name][2])


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_archived_request_is_a_3_1_run_request_of_its_pinned_revision(name):
    request = read_document(ARCHIVE_3_1 / name, RUN_SCHEMA, "run_request")
    assert request["contract_version"] == "3.1"
    check_request(request, name, ENGINE_VERSION, REQUESTS[name][2])


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_archived_request_is_a_3_3_run_request_of_its_pinned_revision(name):
    request = read_document(ARCHIVE_3_3 / name, RUN_SCHEMA, "run_request")
    assert request["contract_version"] == "3.3"
    check_request(request, name, ENGINE_VERSION, REQUESTS[name][2])


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_archived_request_is_a_3_4_run_request_of_its_pinned_revision(name):
    request = read_document(ARCHIVE_3_4 / name, RUN_SCHEMA, "run_request")
    assert request["contract_version"] == "3.4"
    check_request(request, name, ENGINE_VERSION, REQUESTS[name][2])


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_archived_request_is_a_3_5_run_request_of_its_pinned_revision(name):
    request = read_document(ARCHIVE_3_5 / name, RUN_SCHEMA, "run_request")
    assert request["contract_version"] == "3.5"
    check_request(request, name, ENGINE_VERSION, REQUESTS[name][2])


@pytest.mark.parametrize("name", sorted(REQUESTS))
def test_archived_request_is_a_3_6_run_request_of_its_pinned_revision(name):
    request = read_document(ARCHIVE_3_6 / name, RUN_SCHEMA, "run_request")
    assert request["contract_version"] == "3.6"
    check_request(request, name, ENGINE_VERSION, REQUESTS[name][2])


def test_newer_revision_lies_on_the_main_line_32_commits_after_the_start():
    require_clone(CLONE, NEWER)
    assert START in git(CLONE, "rev-list", "--first-parent", NEWER).decode("ascii").split()
    assert len(git(CLONE, "rev-list", "--first-parent", f"{START}..{NEWER}").split()) == 32


@pytest.mark.parametrize("folder", [ORACLE, ARCHIVE, ARCHIVE_3_0, ARCHIVE_3_1, ARCHIVE_3_3, ARCHIVE_3_4, ARCHIVE_3_5,
                                    ARCHIVE_3_6],
                         ids=["published", "archived-2.0", "archived-3.0", "archived-3.1", "archived-3.3",
                              "archived-3.4", "archived-3.5", "archived-3.6"])
def test_sums_list_the_walk_result_and_signature_tables_only(folder):
    hashes = listed_hashes(folder)
    assert WALK_RESULT in hashes
    assert len(hashes) > 1
    assert (folder / "REPRODUCTIONS.md").is_file()
    assert PROFILE.is_file()


@pytest.mark.parametrize("archive", [ARCHIVE, ARCHIVE_3_0, ARCHIVE_3_1, ARCHIVE_3_3, ARCHIVE_3_4, ARCHIVE_3_5,
                                     ARCHIVE_3_6],
                         ids=["2.0", "3.0", "3.1", "3.3", "3.4", "3.5", "3.6"])
def test_published_sums_list_the_archived_signature_tables(archive):
    assert set(tables(listed_hashes())) == set(tables(listed_hashes(archive)))


@pytest.mark.parametrize("archive", [ARCHIVE, ARCHIVE_3_0, ARCHIVE_3_1, ARCHIVE_3_3, ARCHIVE_3_4, ARCHIVE_3_5,
                                     ARCHIVE_3_6],
                         ids=["2.0", "3.0", "3.1", "3.3", "3.4", "3.5", "3.6"])
def test_the_published_hashes_differ_from_those_of_the_archive(archive):
    """Every version stamps itself into every table and response, so no hash stays; the published sums list the
    names of the archive in its order."""
    published, archived = listed_hashes(), listed_hashes(archive)
    assert list(published) == list(archived)
    assert all(published[name] != archived[name] for name in published)


@pytest.mark.parametrize("archive", [ARCHIVE, ARCHIVE_3_0, ARCHIVE_3_1, ARCHIVE_3_3, ARCHIVE_3_4, ARCHIVE_3_5,
                                     ARCHIVE_3_6],
                         ids=["2.0", "3.0", "3.1", "3.3", "3.4", "3.5", "3.6"])
def test_archive_holds_the_four_files_of_the_oracle_only(archive):
    assert sorted(path.name for path in archive.iterdir()) == \
        ["REPRODUCTIONS.md", "SHA256SUMS", "n.request.json", "n1.request.json"]


def test_a_file_set_back_names_the_hashes_of_the_documents_it_references_set_back(tmp_path):
    """The set-back of the 3.6, the 3.5, the 3.4, and the 3.3 check on a small folder: a document that references a
    CSV file and a document in a subfolder, which references a CSV file in its own folder; set back to the published
    version it keeps its bytes."""
    (tmp_path / "state-00").mkdir()
    (tmp_path / "state-00" / "results.csv").write_bytes(b"model_point_id,period,quantity,value\n")
    export = {"path": "results.csv", "sha256": sha256_bytes((tmp_path / "state-00" / "results.csv").read_bytes())}
    response = {"contract_version": PUBLISHED_VERSION, "outcome": "succeeded", "export": {"artifact": export}}
    (tmp_path / "state-00" / "response.json").write_bytes(document_bytes(response))
    (tmp_path / "step-01.compare.deviations.csv").write_bytes(b"model_point_id,period,quantity,left,right\n")
    deviations = {"path": "step-01.compare.deviations.csv",
                  "sha256": sha256_bytes((tmp_path / "step-01.compare.deviations.csv").read_bytes())}
    result = {"contract_version": PUBLISHED_VERSION,
              "states": [{"response": {"path": "state-00/response.json",
                                       "sha256": sha256_bytes(document_bytes(response))}}],
              "deviations": deviations}
    (tmp_path / WALK_RESULT).write_bytes(document_bytes(result))
    for set_back_to, version in ((under_3_6, "3.6"), (under_3_5, "3.5"), (under_3_4, "3.4"), (under_3_3, "3.3")):
        response_set_back = document_bytes({**response, "contract_version": version})
        assert set_back_to(tmp_path, WALK_RESULT) == document_bytes(
            {**result, "contract_version": version,
             "states": [{"response": {"path": "state-00/response.json",
                                      "sha256": sha256_bytes(response_set_back)}}],
             "deviations": deviations}), version
    assert set_back_deep(tmp_path / WALK_RESULT, PUBLISHED_VERSION) == (tmp_path / WALK_RESULT).read_bytes()


def test_the_archive_checks_name_every_file_of_every_archive_that_does_not_match(monkeypatch, tmp_path):
    """The files of the reference walk match every archive, so they do not show whether the checks leave one out.
    Here every listed file is another document; the three older archives are compared without the walk result."""
    for name in listed_hashes():
        (tmp_path / name).write_bytes(document_bytes({"contract_version": PUBLISHED_VERSION}))
    monkeypatch.setitem(globals(), "in_policy_months", under_3_0)  # the rebuild needs the deviation files of a walk
    whole, older = (ARCHIVE_3_6, ARCHIVE_3_5, ARCHIVE_3_4, ARCHIVE_3_3), (ARCHIVE, ARCHIVE_3_0, ARCHIVE_3_1)
    assert archive_mismatches(tmp_path) == [
        *(f"{archive.name}/{name}" for archive in whole for name in listed_hashes(archive)),
        *(f"{archive.name}/{name}" for archive in older for name in tables(listed_hashes(archive)))]


def test_the_oracle_carries_the_contract_version_the_tool_writes():
    """A change of the contract version renews the oracle in the same pull request: the published version and
    the version of both published requests are the one the tool writes."""
    assert PUBLISHED_VERSION == CONTRACT_VERSION
    for name in sorted(REQUESTS):
        assert parse_document((ORACLE / name).read_bytes())["contract_version"] == CONTRACT_VERSION, name


def test_the_set_back_of_a_stub_walk_gives_the_walk_written_under_3_3(tmp_path):
    """The set-back of the 3.3 check on the documents the walk writes: the stub history walked once under the
    published version and once under 3.3, each into a folder of its own; the walk result and every signature
    table of the first, set back to 3.3 with every document it references, are the files of the second."""
    folders = {}
    for version in (PUBLISHED_VERSION, "3.3"):
        world = tmp_path / version
        world.mkdir()
        build(world)
        with written_under(version):
            older = record(world, "w0", label="N", contract_version=version)
            newer = record(world, "w4", label="N+1", contract_version=version)
            assert walk(older, newer, world / "walk", WalkStub(), repositories=world).attributed
        folders[version] = world / "walk"
    first, second = folders[PUBLISHED_VERSION], folders["3.3"]
    written = {folder: sorted(path.name for path in folder.glob("*.signature-table.json")) for folder in (first, second)}
    assert written[first] and written[first] == written[second]
    for name in [WALK_RESULT] + written[first]:
        assert parse_document((second / name).read_bytes())["contract_version"] == "3.3", name
        assert set_back_deep(first / name, "3.3") == (second / name).read_bytes(), name


@pytest.mark.skipif(os.environ.get("DELTARECON_ORACLE") != "1",
                    reason="the reproduction of the reference walk runs on request: DELTARECON_ORACLE=1")
def test_reference_walk_reproduces_every_published_hash(monkeypatch, tmp_path):
    """Run both published requests, walk between them with the profile, and check every hash, every
    listed file against the 3.6, the 3.5, the 3.4, and the 3.3 archive, and every signature table against the
    older archives."""
    require_clone(CLONE, NEWER)
    monkeypatch.chdir(ROOT)
    records = []
    walk = tmp_path / "oracle-walk"
    for name, (run_id, _, _) in sorted(REQUESTS.items()):
        request = tmp_path / run_id / "request.json"
        request.parent.mkdir()
        shutil.copyfile(ORACLE / name, request)
        assert main(["run", str(request), "--repositories", str(REPOSITORIES)]) == 0
        records.append(str(request.parent / "run-record.json"))
    assert main(["walk", *records, "--tolerance", str(PROFILE), "--output", str(walk),
                 "--repositories", str(REPOSITORIES)]) == 0
    written = {path.name for path in walk.glob("*.signature-table.json")} | {WALK_RESULT}
    hashes = listed_hashes()
    assert set(hashes) == written
    assert {name: hashlib.sha256((walk / name).read_bytes()).hexdigest() for name in hashes} == hashes
    # Each listed file, with the contract version 3.6, 3.5, 3.4, or 3.3 written back into it and into every
    # document it references, is the file of that archive byte for byte; each table, with the contract
    # version of an older archive written back, and rebuilt in policy months for the 2.0 archive, is the
    # archived table byte for byte. The member order is kept, so equal bytes mean equal fields.
    assert set(tables(listed_hashes(ARCHIVE))) == set(tables(listed_hashes(ARCHIVE_3_0))) == \
        set(tables(listed_hashes(ARCHIVE_3_1))) == set(tables(listed_hashes(ARCHIVE_3_3))) == \
        set(tables(listed_hashes(ARCHIVE_3_4))) == set(tables(listed_hashes(ARCHIVE_3_5))) == \
        set(tables(listed_hashes(ARCHIVE_3_6))) == set(tables(hashes))
    assert archive_mismatches(walk) == []
