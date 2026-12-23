"""The pin of the quick-start search: ``measurements/quick-start-search.SHA256SUMS``.

The pin holds the SHA-256 of ``search.result.json`` that the last command of the README quick start
writes, and of every file that the search result hashes, in ``sha256sum`` format with paths relative
to the search folder: ``search.result.json`` first, the others in the order in which the search result
first names them. ``sha256sum -c`` run inside a search folder compares the folder with the pin. Run
records are not pinned: they hold the time of the run and a random record id.

The fast tests check the format of the pin and the check of a search folder against it on a
synthetic folder. The chain test runs the quick start, the steps of ``tools/quick_start_steps.py``,
which equal the README lines, in process; its twin runs the guided quick start ``deltarecon quickstart``.
Both are skipped unless they are asked for:
``DELTARECON_QUICK_START=1``. The pinned hashes are never rewritten to make a test pass.

The pin was renewed seven times. In the commit that introduces contract version 3.2: the search folder of
the quick start written under 3.1 (pin ``8fb7c40c...`` of ``search.result.json``), normalised by dropping
``domain_reference``, setting ``contract_version``, and masking the ``sha256`` values, equals the folder
written under 3.2 (pin ``745ebe65...``); every export and deviation file kept its bytes. In the commit that
introduces contract version 3.3: the folder written under 3.2, normalised by setting ``contract_version``
and masking the ``sha256`` values, equals the folder written under 3.3 (pin ``6e1acd24...``); every
export and deviation file kept its bytes. In the commit that introduces contract version 3.4: the folder
written under 3.4 (pin ``47e356d0...``), with ``contract_version`` set back to ``3.3`` in every document
and every referenced ``sha256`` computed again from the documents so set back, hashes to every line of the
3.3 pin; every export and deviation file kept its bytes. In the commit that introduces contract version 3.5: the
folder written under 3.5 (pin ``cd2a6f90...``), set back to ``3.4`` in the same way, hashes to every line of the
3.4 pin; every export and deviation file kept its bytes. In the commit that lets the reference model name the
revisions that change a path its stage uses: the search holds the input data, so its held kind gains the member
``not_shown_for_stage`` and ``search.result.json`` a new hash (pin ``de73c4d3...``); without that member the
result hashes to ``cd2a6f90...``, and no other line of the pin changed. In the commit that introduces contract
version 3.6: the folder written under 3.6 (pin ``977f4dd9...``), set back to ``3.5`` in the same way, hashes to
every line of the 3.5 pin; every export and deviation file kept its bytes. In the commit that introduces contract
version 3.7: the folder written under 3.7 (pin ``adfda468...``), set back to ``3.6`` in the same way, hashes to
every line of the 3.6 pin; every export and deviation file kept its bytes. The two chain tests check that the
result, set back to ``3.5`` and without the member, still hashes to ``cd2a6f90...``.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from degelmann.deltarecon.__main__ import main
from degelmann.deltarecon.documents import CONTRACT_VERSION, document_bytes, sha256_bytes, sha256_file

from conftest import CLONE, NEWER, REPOSITORIES, ROOT, artifacts, require_clone, set_back_deep
from tools import quick_start_steps

# Contract version 3.7: search.result.json adfda468... renews the 3.6 pin 977f4dd9..., as 977f4dd9... renewed
# de73c4d3... under contract version 3.6; the documents differ in contract_version and the hashes of the documents
# they reference. The revisions of a stage: de73c4d3... renewed cd2a6f90... of the same file; the result differs in
# the member not_shown_for_stage of its held kind alone, and every other line of the pin is that of before. Contract
# version 3.5: cd2a6f90... renewed the 3.4 pin 47e356d0...; the documents differ in contract_version and the hashes
# of the documents they reference. That pin renewed the 3.3 pin 6e1acd24... in
# the same way, that one the 3.2 pin 745ebe65..., and that one the 3.1 pin 8fb7c40c..., whose documents differed
# from it also in the member domain_reference of the responses.
PIN = ROOT / "measurements" / "quick-start-search.SHA256SUMS"
SEARCH_RESULT = "search.result.json"
# What search.result.json hashed to before its held kind named the revisions of the stage: the first line of the
# pin as the commit that introduces contract version 3.5 left it.
WITHOUT_THE_REVISIONS_OF_THE_STAGE = "cd2a6f9057b6334903e3a038808c3a777f2b323e8477d041542620e0ed43cc7c"
PIN_LINE = re.compile(r"([0-9a-f]{64})  ((?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+)")

tool = quick_start_steps


def parse_pin(text: str) -> dict[str, str]:
    """The paths and hashes of a pin, in its order; every line must be a ``sha256sum`` line of a
    relative path below the search folder, and no path may be listed twice."""
    hashes = {}
    for line in text.splitlines():
        match = PIN_LINE.fullmatch(line)
        assert match, f"not a sha256sum line of a file below the search folder: {line!r}"
        path = match.group(2)
        assert not {".", ".."} & set(path.split("/")), f"not a path below the search folder: {line!r}"
        assert path not in hashes, f"listed twice: {line!r}"
        hashes[path] = match.group(1)
    return hashes


def read_pin() -> dict[str, str]:
    return parse_pin(PIN.read_text("ascii"))


def hashed_paths(folder: Path) -> list[str]:
    """``search.result.json`` and every path its artifact references name, in the order of first appearance."""
    paths = [SEARCH_RESULT]
    for reference in artifacts(json.loads((folder / SEARCH_RESULT).read_text("utf-8"))):
        if reference["path"] not in paths:
            paths.append(reference["path"])
    return paths


def set_back(folder: Path) -> str:
    """The SHA-256 of the search result of ``folder`` as it was before its held kind named the revisions of the
    stage: under contract version 3.5, with every SHA-256 it references recomputed from the documents set back the
    same way, and without the member ``not_shown_for_stage``, which every held kind of the result must carry. The
    result references every other file of the pin, so this one hash holds all of them."""
    result = json.loads(set_back_deep(folder / SEARCH_RESULT, "3.5"))
    assert result["held"]
    for entry in result["held"]:
        del entry["not_shown_for_stage"]
    return hashlib.sha256(document_bytes(result)).hexdigest()


def pin_problems(folder: Path, pinned: dict[str, str]) -> list[str]:
    """What differs between the search folder ``folder`` and the pin: ``missing: <path>`` for a pinned
    file that is absent, ``mismatch: <path>`` for one with another hash, and ``unlisted: <path>`` for a
    path the search result hashes that the pin lacks. An empty list means the folder matches the pin."""
    problems = []
    for path, digest in pinned.items():
        file = folder / path
        if not file.is_file():
            problems.append(f"missing: {path}")
        elif sha256_file(file) != digest:
            problems.append(f"mismatch: {path}")
    try:
        written = hashed_paths(folder)
    except (OSError, ValueError):  # absent or no longer JSON: reported above as missing or mismatch
        written = []
    problems += [f"unlisted: {path}" for path in written if path not in pinned]
    return problems


def test_pin_is_well_formed_and_starts_with_the_search_result():
    pinned = read_pin()
    assert PIN.read_bytes().endswith(b"\n")
    assert list(pinned)[0] == SEARCH_RESULT
    assert len(pinned) > 1


def test_pin_names_no_run_record():
    for path in read_pin():
        assert not path.endswith("run-record.json"), path


@pytest.mark.parametrize("text", [
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b85  search.result.json",  # 63 hex digits
    "E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855  search.result.json",  # upper case
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 search.result.json",  # one space
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855 *search.result.json",  # binary mark
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  /tmp/search.result.json",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  ../oracle/SHA256SUMS",
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  state-00/results.csv\n"
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  state-00/results.csv",
])
def test_malformed_pin_line_is_rejected(text):
    with pytest.raises(AssertionError, match="state-00/results.csv|search.result.json|SHA256SUMS"):
        parse_pin(text)


def synthetic_search(folder: Path) -> dict[str, str]:
    """A search folder whose result hashes two files, and its pin in the order of the real one."""
    (folder / "state-00").mkdir(parents=True)
    (folder / "changes.json").write_bytes(b'{"changes": []}\n')
    (folder / "state-00" / "results.csv").write_bytes(b"model_point_id,period\n1,0\n")
    (folder / "search.run-record.json").write_bytes(b'{"recorded_at": "now"}\n')
    result = {"manifest": {"path": "changes.json", "sha256": sha256_file(folder / "changes.json")},
              "states": [{"results": {"path": "state-00/results.csv",
                                      "sha256": sha256_file(folder / "state-00" / "results.csv")}}]}
    (folder / SEARCH_RESULT).write_text(json.dumps(result, indent=2) + "\n", "utf-8")
    pin = "".join(f"{sha256_file(folder / path)}  {path}\n" for path in hashed_paths(folder))
    (folder / "pin.SHA256SUMS").write_text(pin, "ascii")
    return parse_pin(pin)


def flip_one_byte(path: Path) -> None:
    data = bytearray(path.read_bytes())
    data[-2] ^= 0x01
    path.write_bytes(bytes(data))


def test_the_set_back_drops_the_version_and_the_revisions_of_the_stage_and_nothing_else(tmp_path):
    """The set-back the chain tests hold: the result under 3.5 and without ``not_shown_for_stage`` in its held kind
    has the bytes of the same result written under 3.5 without the member, the hash of the document it references
    set back with it."""
    held = {"kind": "input_data", "classes": ["data"], "not_shown": ["a"]}

    def written(version: str, entry: dict) -> bytes:
        manifest = document_bytes({"document": "change_manifest", "contract_version": version})
        (tmp_path / "changes.json").write_bytes(manifest)
        result = document_bytes({"document": "search_result", "contract_version": version,
                                 "manifest": {"path": "changes.json", "sha256": sha256_bytes(manifest)},
                                 "held": [entry], "findings": []})
        (tmp_path / SEARCH_RESULT).write_bytes(result)
        return result

    before = written("3.5", held)
    written(CONTRACT_VERSION, {**held, "not_shown_for_stage": []})
    assert set_back(tmp_path) == hashlib.sha256(before).hexdigest()
    written(CONTRACT_VERSION, held)
    with pytest.raises(KeyError):  # a held kind without the member is no result of this pin
        set_back(tmp_path)


def test_a_matching_folder_has_no_problem(tmp_path):
    pinned = synthetic_search(tmp_path)
    assert list(pinned) == [SEARCH_RESULT, "changes.json", "state-00/results.csv"]
    assert pin_problems(tmp_path, pinned) == []


@pytest.mark.parametrize("path", [SEARCH_RESULT, "changes.json", "state-00/results.csv"])
def test_one_changed_byte_is_reported(tmp_path, path):
    pinned = synthetic_search(tmp_path)
    flip_one_byte(tmp_path / path)
    assert pin_problems(tmp_path, pinned) == [f"mismatch: {path}"]


def test_a_missing_file_is_reported(tmp_path):
    pinned = synthetic_search(tmp_path)
    (tmp_path / "state-00" / "results.csv").unlink()
    assert pin_problems(tmp_path, pinned) == ["missing: state-00/results.csv"]


def test_a_hashed_path_the_pin_lacks_is_reported(tmp_path):
    pinned = synthetic_search(tmp_path)
    del pinned["changes.json"]
    assert pin_problems(tmp_path, pinned) == ["unlisted: changes.json"]


@pytest.mark.skipif(shutil.which("sha256sum") is None, reason="needs sha256sum")
def test_sha256sum_reports_the_changed_file(tmp_path):
    """The documented compare command reads the pin as the test does."""
    synthetic_search(tmp_path)
    command = ["sha256sum", "-c", "pin.SHA256SUMS"]
    assert subprocess.run(command, cwd=tmp_path, capture_output=True).returncode == 0
    flip_one_byte(tmp_path / "state-00" / "results.csv")
    done = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 1
    assert "state-00/results.csv: FAILED" in done.stdout


@pytest.mark.skipif(os.environ.get("DELTARECON_QUICK_START") != "1",
                    reason="the quick-start chain runs on request: DELTARECON_QUICK_START=1")
def test_quick_start_chain_writes_the_pinned_search(monkeypatch, tmp_path):
    """Run the README quick start in process and check the search folder against the pin."""
    require_clone(CLONE, NEWER)
    monkeypatch.chdir(ROOT)
    for name, step in tool.STEPS.items():
        argv = tool.rewrite(step["argv"], tmp_path)
        assert argv[:3] == ["uv", "run", "deltarecon"], name
        assert main([*argv[3:], "--repositories", str(REPOSITORIES)]) == step["expect"], name
    search = tmp_path / "search"
    pinned = read_pin()
    assert pin_problems(search, pinned) == []
    assert list(pinned) == hashed_paths(search)
    assert set_back(search) == WITHOUT_THE_REVISIONS_OF_THE_STAGE


@pytest.mark.skipif(os.environ.get("DELTARECON_QUICK_START") != "1",
                    reason="the quick-start chain runs on request: DELTARECON_QUICK_START=1")
def test_the_guided_quick_start_writes_the_pinned_search(monkeypatch, tmp_path, capsys):
    """Run ``deltarecon quickstart`` in process in a new working directory and check its search folder against
    the pin; the demo works in its folder, names the clone relative to it, and changes back at the end."""
    require_clone(CLONE, NEWER)
    monkeypatch.chdir(tmp_path)
    assert main(["quickstart", "--no-pause", "--lang", "en", "--repositories", str(REPOSITORIES)]) == 0
    assert Path.cwd() == tmp_path
    folders = list((tmp_path / "runs").glob("quickstart-*"))
    assert len(folders) == 1
    assert {path.name for path in folders[0].iterdir()} == {"release-n", "regression", "changes.json", "search"}
    search = folders[0] / "search"
    pinned = read_pin()
    assert pin_problems(search, pinned) == []
    assert list(pinned) == hashed_paths(search)
    assert set_back(search) == WITHOUT_THE_REVISIONS_OF_THE_STAGE
    assert " ".join(capsys.readouterr().out.split()).endswith(f"Done. Every file is in {Path('runs') / folders[0].name}.")
