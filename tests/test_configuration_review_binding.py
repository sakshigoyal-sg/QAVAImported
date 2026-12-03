"""PRIV-016: a Configuration Review dataset is served only to the project it is
bound to, never to a different project that reuses the numeric id."""
import json

import pytest

from core import configuration_review as cr

NAME = "Acme Fusion Rollout"
CREATED = 1_760_000_000.123


def _dataset(meta=None):
    return {
        "_meta": meta or {},
        "reference_bu": "US01",
        "business_units": [{"code": "US01", "name": "US", "country": "US"}],
        "country_profiles": {},
        "comparison_columns": [],
        "items": [],
    }


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(cr, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cr, "_ALIAS_PATH", tmp_path / "_project_aliases.json")
    return tmp_path


def _write(d, pid, meta=None):
    (d / f"project_{pid}.json").write_text(json.dumps(_dataset(meta)), encoding="utf-8")


def _aliases(d, mapping):
    (d / "_project_aliases.json").write_text(json.dumps({"_meta": {"purpose": "x"}, **mapping}))


def test_bound_by_name_serves_the_owner(data_dir):
    _write(data_dir, 7, {"binding": {"project_name": NAME}})
    assert cr.resolve_dataset_id(7, NAME) == 7


def test_reused_id_with_another_name_is_refused(data_dir):
    _write(data_dir, 7, {"binding": {"project_name": NAME}})
    assert cr.resolve_dataset_id(7, "Different customer") is None


def test_reused_id_with_same_name_but_different_created_at_is_refused(data_dir):
    _write(data_dir, 7, {"binding": {"project_name": NAME,
                                     "instances": [{"project_id": 7, "created_at": CREATED}]}})
    assert cr.resolve_dataset_id(7, NAME, CREATED) == 7
    assert cr.resolve_dataset_id(7, NAME, CREATED + 3600) is None


def test_instance_match_survives_a_rename(data_dir):
    _write(data_dir, 7, {"binding": {"project_name": NAME,
                                     "instances": [{"project_id": 7, "created_at": CREATED}]}})
    assert cr.resolve_dataset_id(7, "Renamed project", CREATED) == 7


def test_legacy_dataset_uses_alias_name_as_binding(data_dir):
    _write(data_dir, 685)  # no binding at all (pre-PRIV-016 file)
    _aliases(data_dir, {NAME: 685})
    assert cr.resolve_dataset_id(685, NAME) == 685
    assert cr.resolve_dataset_id(685, "Re-imported other project") is None


def test_unbound_dataset_without_alias_fails_closed(data_dir):
    _write(data_dir, 9)
    assert cr.resolve_dataset_id(9, "Anything") is None


def test_alias_path_still_works_across_environments(data_dir):
    _write(data_dir, 685, {"binding": {"project_name": NAME}})
    _aliases(data_dir, {NAME: 685})
    # Same project, different autoincrement id in this environment.
    assert cr.resolve_dataset_id(2, NAME, 123.0) == 685


def test_alias_path_falls_back_when_own_id_file_belongs_to_someone_else(data_dir):
    _write(data_dir, 685, {"binding": {"project_name": NAME}})
    _write(data_dir, 2, {"binding": {"project_name": "Old owner of id 2"}})
    _aliases(data_dir, {NAME: 685})
    assert cr.resolve_dataset_id(2, NAME) == 685


def test_bind_dataset_instance_is_dry_run_by_default_and_non_destructive(data_dir):
    _write(data_dir, 685, {"title": "keep me"})
    _aliases(data_dir, {NAME: 685})
    before = (data_dir / "project_685.json").read_text()
    res = cr.bind_dataset_instance(685, 685, NAME, CREATED)
    assert res["changed"] and res["dry_run"]
    assert (data_dir / "project_685.json").read_text() == before

    res = cr.bind_dataset_instance(685, 685, NAME, CREATED, dry_run=False)
    assert res["changed"] and not res["dry_run"]
    meta = json.loads((data_dir / "project_685.json").read_text())["_meta"]
    assert meta["title"] == "keep me"
    assert meta["binding"] == {"project_name": NAME,
                               "instances": [{"project_id": 685, "created_at": CREATED}]}
    # Now a reused id 685 with the same name but a new row is refused.
    assert cr.resolve_dataset_id(685, NAME, CREATED + 10) is None
    # Idempotent.
    assert cr.bind_dataset_instance(685, 685, NAME, CREATED, dry_run=False)["changed"] is False


def test_bind_refuses_to_repoint_a_dataset_to_another_project(data_dir):
    _write(data_dir, 7, {"binding": {"project_name": NAME}})
    res = cr.bind_dataset_instance(7, 7, "Other customer", CREATED, dry_run=False)
    assert res["refused"] and not res["changed"]


def test_committed_demo_dataset_is_bound():
    meta = json.loads(cr.dataset_path(685).read_text())["_meta"]
    assert meta["binding"]["project_name"] == "Oracle Multi-Pillar Fusion Rollout"
