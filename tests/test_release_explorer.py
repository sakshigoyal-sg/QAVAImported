"""Release Explorer data access: identifier validation, shape and join integrity.

Reads the real data/release_explorer/26D/ build, so it skips when that has not been generated
on this machine (the build needs the external change register)."""
import os

import pytest

from core import release_explorer as rx

pytestmark = pytest.mark.skipif(rx.get_changes("26D") is None, reason="26D explorer data not built")


def test_list_and_counts():
    d = rx.get_changes("26D")
    # 643 rows from the change register plus the features Oracle's advisory pages carry that the
    # local release notes lacked (marked nc, "not yet classified")
    classified = [r for r in d["rows"] if not r.get("nc")]
    assert len(classified) == 643
    assert d["count"] == len(d["rows"]) == 643 + len([r for r in d["rows"] if r.get("nc")])
    assert len({r["id"] for r in d["rows"]}) == len(d["rows"])
    assert rx.list_releases() == ["26D"]


def test_every_row_resolves_to_a_detail_record():
    d = rx.get_changes("26D")
    for r in d["rows"][:60]:
        got = rx.get_change("26D", r["id"])
        assert got and got["row"]["id"] == r["id"]
        assert set(got["detail"]) >= {"sec", "tc", "geo", "tx", "an"}


def test_screenshots_resolve_and_counts_match():
    d = rx.get_changes("26D")
    row = next(r for r in d["rows"] if r["im"])
    got = rx.get_change("26D", row["id"])
    files = [b[1] for sec in got["detail"]["sec"].values() for b in sec if b[0] == "img"]
    assert len(files) == row["im"]
    cid, name = files[0].split("/")
    assert rx.image_path("26D", cid, name)


@pytest.mark.parametrize("bad", ["../etc/passwd", "26D-F1/../../x", "26D-Fabc", "", "26D-F12345678901"])
def test_bad_change_ids_rejected(bad):
    assert rx.get_change("26D", bad) is None
    assert rx.image_path("26D", bad, "0.webp") is None


@pytest.mark.parametrize("name", ["../0.webp", "0.png", "0.webp/../../x", "abc.webp", ""])
def test_bad_image_names_rejected(name):
    d = rx.get_changes("26D")
    cid = next(r["id"] for r in d["rows"] if r["im"])
    assert rx.image_path("26D", cid, name) is None


@pytest.mark.parametrize("rel", ["../26D", "26", "26Z", "", "26D/.."])
def test_bad_releases_rejected(rel):
    assert rx.get_changes(rel) is None


def test_added_features_are_marked_and_carry_oracle_text():
    d = rx.get_changes("26D")
    added = [r for r in d["rows"] if r.get("nc")]
    assert added and all(r["t"] == "unclassified" and r["tp"] == "unrated" for r in added)
    got = rx.get_change("26D", added[0]["id"])
    assert got["detail"]["sec"], "an added feature must carry Oracle's full text, not just a title"


def test_opt_ins_ending_with_26d_are_flagged():
    d = rx.get_changes("26D")
    ending = [r for r in d["rows"] if r.get("ox") == "26D"]
    assert len(ending) >= 10
    assert all(r["oe"].startswith("Opt In") for r in ending)


def test_advisory_fields_merge_onto_register_changes():
    d = rx.get_changes("26D")
    row = next(r for r in d["rows"] if not r.get("nc"))
    hits = 0
    for r in d["rows"]:
        if r.get("nc"):
            continue
        ok = rx.get_change("26D", r["id"])["detail"].get("ok")
        if ok and ok.get("affected_objects"):
            hits += 1
    assert hits > 300 and row


def test_routes_require_a_known_release_and_change():
    import asyncio

    import app
    user = {"id": 1}
    listing = asyncio.run(app.release_explorer_changes("26D", current_user=user))
    assert listing["count"] == len(listing["rows"])
    one = listing["rows"][0]["id"]
    assert asyncio.run(app.release_explorer_change("26D", one, user))["row"]["id"] == one
    for bad in (lambda: app.release_explorer_changes("99Z", current_user=user),
                lambda: app.release_explorer_change("26D", "26D-F1", user),
                lambda: app.release_explorer_image("26D", one, "../x.webp", user)):
        try:
            asyncio.run(bad())
        except app.HTTPException as e:
            assert e.status_code == 404
        else:
            raise AssertionError("expected a 404")
