"""The skip gate for controlled datasets: registered paths only, skip only when the whole dataset is absent, never on a partial or
damaged install, and every marker in the suite names registered paths."""
import json
import re
from pathlib import Path

import pytest
from _controlled_data import ROOT, load_registry, requires_dataset, skip_reason

REG = {"datasets": [{"path": "data/ds_dir/", "kind": "prefix"}, {"path": "data/ds_file.json", "kind": "file"}]}


@pytest.fixture()
def checkout(tmp_path):
    reg = tmp_path / "reg.json"
    reg.write_text(json.dumps(REG))
    return tmp_path, reg


def test_absent_dataset_skips_with_the_dataset_named(checkout):
    root, reg = checkout
    reason = skip_reason(["data/ds_dir/index.json"], root=root, registry=reg)
    assert reason and "data/ds_dir/" in reason and "ADR-096/ADR-100" in reason
    assert skip_reason(["data/ds_file.json"], root=root, registry=reg)


def test_unregistered_path_is_rejected_not_skipped(checkout):
    root, reg = checkout
    for bad in ("data/shipped_map.json", "data/ds_dir", "data/ds_file.json.bak", "core/anything.py"):
        with pytest.raises(ValueError, match="not a registered controlled dataset"):
            skip_reason([bad], root=root, registry=reg)


def test_present_dataset_is_tested_in_full(checkout):
    root, reg = checkout
    (root / "data/ds_dir").mkdir(parents=True)
    (root / "data/ds_dir/index.json").write_text("{}")
    (root / "data/ds_file.json").write_text("{}")
    assert skip_reason(["data/ds_dir/index.json", "data/ds_file.json"], root=root, registry=reg) is None


def test_partially_installed_dataset_does_not_skip_so_the_test_fails(checkout):
    root, reg = checkout
    (root / "data/ds_dir").mkdir(parents=True)  # dataset directory present, the required file inside it is not
    assert skip_reason(["data/ds_dir/index.json"], root=root, registry=reg) is None


def test_malformed_present_dataset_does_not_skip(checkout):
    root, reg = checkout
    (root / "data/ds_dir").mkdir(parents=True)
    (root / "data/ds_dir/index.json").write_text("{broken")
    assert skip_reason(["data/ds_dir/index.json"], root=root, registry=reg) is None  # runs, and the real assertion fails on the bad file


def test_mixed_inputs_skip_only_when_a_whole_dataset_is_missing(checkout):
    root, reg = checkout
    (root / "data/ds_dir").mkdir(parents=True)
    (root / "data/ds_dir/index.json").write_text("{}")
    reason = skip_reason(["data/ds_dir/index.json", "data/ds_file.json"], root=root, registry=reg)
    assert reason and "data/ds_file.json" in reason and "data/ds_dir/" not in reason


def test_mixed_inputs_with_a_damaged_present_dataset_are_not_skipped(checkout):
    root, reg = checkout
    (root / "data/ds_dir").mkdir(parents=True)  # present dataset, required file missing; the other dataset is absent
    assert skip_reason(["data/ds_dir/index.json", "data/ds_file.json"], root=root, registry=reg) is None
    (root / "data/ds_dir/index.json").write_text("{broken")  # present, malformed
    assert skip_reason(["data/ds_dir/index.json", "data/ds_file.json"], root=root, registry=reg) is None
    (root / "data/ds_dir/index.json").write_text("{}")  # intact: the absent dataset alone justifies the skip
    assert skip_reason(["data/ds_dir/index.json", "data/ds_file.json"], root=root, registry=reg)


@pytest.mark.parametrize("bad", ["data/ds_dir/../shipped_map.json", "/etc/passwd", "data/ds_dir/./index.json", "data//ds_dir/index.json", "data\\ds_dir\\x.json", "", "data/ds_dir/.."])
def test_noncanonical_paths_are_rejected(checkout, bad):
    root, reg = checkout
    with pytest.raises(ValueError):
        skip_reason([bad], root=root, registry=reg)


@pytest.mark.parametrize("content", [None, "{broken", "{}", '{"datasets": []}', '{"datasets": [{"path": ""}]}'])
def test_missing_or_malformed_registry_cannot_be_evaluated(tmp_path, content):
    reg = tmp_path / "reg.json"
    if content is not None:
        reg.write_text(content)
    with pytest.raises((OSError, ValueError, KeyError)):
        load_registry(reg)


def test_marker_for_an_unregistered_path_fails_at_collection():
    with pytest.raises(ValueError):
        requires_dataset("data/oracle_knowledge/upl_intelligence/module_setup_map.json")  # shipped data may never be a skip ground


def test_every_requires_dataset_marker_in_the_suite_names_registered_paths():
    entries = load_registry()
    rx = re.compile(r"requires_dataset\(((?:\s*\"[^\"]+\"\s*,?)+)\)")
    n = 0
    for f in sorted((ROOT / "tests").glob("test_*.py")):
        if f.name == Path(__file__).name:
            continue  # this file deliberately shows an unregistered path
        for m in rx.finditer(f.read_text()):
            for p in re.findall(r"\"([^\"]+)\"", m.group(1)):
                n += 1
                assert any(p == e or (e.endswith("/") and p.startswith(e)) for e in entries), f"{f.name}: {p} is not registered"
    assert n > 0


def test_shipped_runtime_data_is_not_registered_as_controlled():
    shipped = ["data/oracle_knowledge/upl_intelligence/module_setup_map.json", "data/oracle_knowledge/upl_intelligence/setup_task_hierarchy.json",
               "data/oracle_knowledge/source_authorization.json", "data/oracle_taxonomy.json"]
    entries = load_registry()
    for p in shipped:
        assert (Path(ROOT) / p).is_file(), f"shipped file missing: {p}"
        assert not any(p == e or (e.endswith("/") and p.startswith(e)) for e in entries), p
