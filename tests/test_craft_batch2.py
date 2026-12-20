"""Craft batch 2 (B1a): accuracy-gated steps, the MOON file, the batch-2 manifest and config. No
network: Horizons is replaced by analytic circular orbits."""

from __future__ import annotations

import gzip
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from app.craft import batch2 as b2
from app.craft import build as cb
from app.craft.interp import hermite
from app.craft.table import Table, unpack

NOW = datetime(2026, 12, 19, 21, 0, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[1]


def orbit(n: int, step: float, radius: float, period: float, t0: float = 1.7e9) -> Table:
    w = 2 * np.pi / period
    t = np.arange(n) * step
    pos = radius * np.stack([np.cos(w * t), np.sin(w * t), 0 * t], axis=1)
    vel = radius * w * np.stack([-np.sin(w * t), np.cos(w * t), 0 * t], axis=1)
    return Table(t0, step, pos, vel)


def test_hermite_many_matches_the_scalar_reference() -> None:
    t = orbit(50, 600.0, 2.0e4, 7200.0)
    ts = t.t0 + np.array([0.0, 123.4, 599.9, 600.0, 17000.7, 29399.0])
    many = b2.hermite_many(t.t0, t.step, t.pos, t.vel, ts)
    for i, x in enumerate(ts):
        assert many[i] == pytest.approx(hermite(float(x), t.t0, t.step, t.pos, t.vel), abs=1e-9)


def test_subtable_takes_every_kth_node_and_needs_a_multiple() -> None:
    ref = orbit(121, 300.0, 1.0e4, 9000.0)
    sub = b2.subtable(ref, 1200)
    assert sub is not None and sub.step == 1200.0 and sub.count == 31
    assert np.array_equal(sub.pos[3], ref.pos[12])
    assert b2.subtable(ref, 700) is None


def test_step_choice_is_the_coarsest_that_passes_and_the_next_coarser_fails() -> None:
    # a 2 h orbit of radius 1,837 km (LRO-like) seen at 5.43 km/px (the Moon's closest zoom)
    ref = orbit(2881, 300.0, 1837.0, 7200.0)
    kmpp = b2.km_per_px(1737.4)
    step, tried = b2.choose_step(ref, kmpp)
    assert step is not None
    assert tried[-1]["step_s"] == step and tried[-1]["max_px"] <= b2.TOL_PX
    coarser = [s for s in b2.LADDER if s > step and s % 300 == 0]
    assert coarser, "the test orbit should not already pass at one day"
    assert tried[-2]["max_px"] > b2.TOL_PX  # the next step up in the ladder failed


def test_control_every_other_node_removed_fails_the_gate() -> None:
    ref = orbit(2881, 300.0, 1837.0, 7200.0)
    kmpp = b2.km_per_px(1737.4)
    step, _ = b2.choose_step(ref, kmpp)
    assert step is not None
    half = b2.subtable(ref, 2 * step)
    assert half is not None
    worst = b2.interval_errors(half, ref).max() / kmpp
    assert worst > b2.TOL_PX  # a table with half the nodes does not pass


def test_a_slow_cruise_gets_the_daily_step() -> None:
    ref = orbit(3 * 288 + 1, 300.0, 1.5e8, 3.15e7)  # a one-year heliocentric orbit
    step, _ = b2.choose_step(ref, 5398.1)
    assert step == 86400


def test_gate_that_cannot_be_met_returns_none() -> None:
    ref = orbit(2881, 300.0, 1.0e6, 600.0)  # period 10 min on a 5 min reference: hopeless
    step, tried = b2.choose_step(ref, 1.0, ladder=[1200, 600])
    assert step is None and tried and tried[-1]["max_px"] > b2.TOL_PX


def test_moon_file_roundtrip_and_header() -> None:
    a, c = orbit(40, 1800.0, 9.4e3, 27540.0), orbit(40, 1800.0, 2.3e4, 109000.0)
    raw = b2.pack_moons(a.t0, 1800.0, [(a.pos, a.vel), (c.pos, c.vel)])
    assert raw[:4] == b"MOON" and len(raw) == 32 + 2 * 6 * 40 * 8
    t0, step, bodies = b2.unpack_moons(raw)
    assert t0 == a.t0 and step == 1800.0 and len(bodies) == 2
    assert np.array_equal(bodies[1][0], c.pos) and np.array_equal(bodies[0][1], a.vel)
    with pytest.raises(ValueError, match="MOON"):
        b2.unpack_moons(b"CRFT" + raw[4:])


def test_random_epochs_are_inside_and_off_node() -> None:
    t0, step = 1.7e9, 900.0
    eps = b2.random_epochs(t0, t0 + 900 * 100, step, 20, seed=3)
    assert len(eps) == 20 and eps == sorted(eps)
    for e in eps:
        u = (e.timestamp() - t0) / step
        assert 0 <= u < 100 and abs(u - round(u)) > 0.05


class FakeHz:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, int]] = []

    def vectors_clamped(
        self, hid: str, start: datetime, stop: datetime, step_s: int, centre: str = "500@10"
    ) -> Any:
        self.calls.append((hid, centre, step_s))
        if hid == "-9":
            stop = NOW + timedelta(days=12)  # coverage ends too soon for a new craft
        n = int((stop - start).total_seconds() // step_s) + 1
        period = 7200.0 if hid == "-85" else 3.0e7
        radius = 1837.0 if hid == "-85" else 1.5e8
        t = orbit(n, float(step_s), radius, period, start.timestamp())
        return t, stop


def _cfg2() -> dict[str, Any]:
    def c(slug: str, hid: str, **kw: Any) -> dict[str, Any]:
        base = {
            "slug": slug,
            "name": slug.title(),
            "horizons_id": hid,
            "view": "free-camera",
            "home": "x",
            "new": True,
            "agency": "A",
            "class": "deep-space probe",
        }
        return base | kw

    return {
        "craft": [
            c("cruiser", "-1"),
            c("shorty", "-9"),
            c(
                "lunar",
                "-85",
                view="moon-focus",
                centre={"id": "301", "name": "Moon"},
                sun_table=False,
            ),
        ],
        "credit": "NASA/JPL Horizons On-Line Ephemeris System",
        "terms_note": "Horizons' terms for redistributing this data are unconfirmed.",
    }


VIEWS = {"free-camera": {"km_per_px": 5398.1}, "moon-focus": {"km_per_px": 5.4294}}


def test_build_craft_chooses_steps_drops_short_coverage_and_extends_the_manifest(
    tmp_path: Path,
) -> None:
    cfg = _cfg2()
    hz = FakeHz()
    m = b2.build_craft(
        tmp_path,
        NOW,
        hz,
        cfg["craft"],
        VIEWS,
        cfg,
        extra_dropped=[{"slug": "x", "name": "X", "reason": "r"}],  # type: ignore[arg-type]
    )
    assert [e["slug"] for e in m["craft"]] == ["cruiser", "lunar"]
    assert {d["slug"] for d in m["dropped"]} == {"x", "shorty"}
    assert "under 30 days" in next(d for d in m["dropped"] if d["slug"] == "shorty")["reason"]
    cruiser, lunar = m["craft"]
    assert cruiser["table"]["step_s"] == 86400 and "table_centred" not in cruiser
    assert lunar["table_centred"]["centre"] == "Moon" and "table" not in lunar
    assert lunar["table_centred"]["step_s"] < 7200
    assert ("-85", "500@301", 300) in hz.calls  # the Moon-centred query
    for e in m["craft"]:
        for k in ("table", "table_centred"):
            if k in e:
                raw = (tmp_path / e[k]["file"]).read_bytes()
                t = unpack(gzip.decompress(raw))
                assert t.count == e[k]["count"] and t.step == e[k]["step_s"]
                assert t.t0 <= (NOW - timedelta(days=7)).timestamp()
                assert t.t_end >= (NOW + timedelta(days=30)).timestamp()
    assert m["batch"]["gate_px"] == 0.8 and m["encoding"]["magic"] == "CRFT"
    assert (tmp_path / "manifest.json").exists()


OLD_KEYS = {
    "name", "slug", "horizons_id", "agency", "class", "launch", "home", "description", "status",
    "status_date", "status_url", "page_date", "checked", "status_note", "status_confirmed",
}  # fmt: skip
OLD_TOP = {
    "version", "format_version", "retrieved", "window", "source", "encoding", "min_ahead_days",
    "attribution", "craft", "dropped",
}  # fmt: skip


def test_new_manifest_keeps_every_field_the_current_viewer_reads(tmp_path: Path) -> None:
    cfg = cb.load_config()
    cfg2 = b2.load_config2()
    craft = b2.all_craft(cfg, cfg2)
    assert len(craft) == 10 + len(cfg2["craft"])
    for c in craft:
        assert OLD_KEYS <= set(c), c["slug"]
    m = b2.build_craft(tmp_path, NOW, FakeHz(), craft[:2], cfg["views"], cfg)  # type: ignore[arg-type]
    assert OLD_TOP <= set(m)
    for e in m["craft"]:
        assert OLD_KEYS <= set(e) and ("table" in e or "table_centred" in e)
        for k in ("table", "table_centred"):
            if k in e:
                assert {"file", "count", "step_s", "start", "coverage_end", "bytes", "gz_bytes",
                        "sha256", "centre"} <= set(e[k])  # fmt: skip
    # the committed manifest of the first upload still has every key we kept
    old = ROOT / "runs" / "craft" / "v1" / "manifest.json"
    if old.exists():
        first = json.loads(old.read_text())["craft"][0]
        assert set(first) - {"table", "table_centred"} <= set(m["craft"][0]) | {"table_centred"}


def test_batch2_config_is_complete() -> None:
    cfg = b2.load_config2()
    cfg1 = cb.load_config()
    slugs = [c["slug"] for c in cfg["craft"]]
    assert len(slugs) == len(set(slugs)) and not set(slugs) & {c["slug"] for c in cfg1["craft"]}
    views = cfg1["views"] | cfg["views"]
    for c in cfg["craft"]:
        assert c["status_url"].startswith("https://") and c["checked"] == "2026-12-19"
        assert isinstance(c["status_confirmed"], bool) and c["page_date"]
        assert c["view"] in views and c["new"] is True
        assert any(w in c["class"] for w in ("orbiter", "probe", "telescope", "solar")), c["slug"]
        if c.get("centre"):
            assert c["sun_table"] is False and c["centre"]["name"] in b2.CENTRE_CODES
    assert set(cfg["existing_status"]) <= {c["slug"] for c in cfg1["craft"]}
    assert all(d["reason"] and d["slug"] for d in cfg["drops"])
    assert "licen" not in json.dumps(cfg).lower()  # Horizons terms stay unconfirmed
    unconfirmed = {c["slug"] for c in cfg["craft"] if not c["status_confirmed"]}
    assert {"mars-express", "hope", "danuri", "aditya-l1", "lucy"} == unconfirmed


def test_moon_config_has_the_17_bodies_and_not_the_ones_the_viewer_already_has() -> None:
    mc = json.loads((ROOT / "config" / "moons.json").read_text())
    names = [m["name"] for p in mc["parents"] for m in p["moons"]]
    assert len(names) == 18 and "Phoebe" in names  # 17 asked for, plus Phoebe (cheap)
    assert not {"Moon", "Io", "Europa", "Ganymede", "Callisto"} & set(names)
    assert {p["name"]: p["radius_km"] for p in mc["parents"]}["Saturn"] == 60268
    assert "unconfirmed" in mc["note"]


def test_staleness_reports_days_left(tmp_path: Path) -> None:
    (tmp_path / "craft" / "v1").mkdir(parents=True)
    (tmp_path / "moons" / "v1").mkdir(parents=True)
    end = (NOW + timedelta(days=31)).strftime("%Y-%m-%dT%H:%M:%SZ")
    (tmp_path / "craft" / "v1" / "manifest.json").write_text(
        json.dumps({"craft": [{"name": "A", "table": {"coverage_end": end}}]})
    )
    (tmp_path / "moons" / "v1" / "manifest.json").write_text(
        json.dumps(
            {"parents": [{"parent": "Mars", "coverage_end": end, "moons": [{"name": "Phobos"}]}]}
        )
    )
    rows = dict(b2.staleness(tmp_path, NOW))
    assert rows["A"] == pytest.approx(31, abs=0.01) and rows["Phobos (Mars)"] == pytest.approx(
        31, abs=0.01
    )


def test_upload_script_treats_moons_like_craft_and_verifies_parent_files(tmp_path: Path) -> None:
    import sys

    sys.path.insert(0, str(ROOT / "scripts" / "star_data"))
    import upload

    (tmp_path / "tables").mkdir()
    (tmp_path / "tables" / "mars-20261220.bin.gz").write_bytes(b"x")
    (tmp_path / "manifest.json").write_text("{}")
    items = upload.plan(tmp_path, "moons/v1/")
    assert [k for _, k, _ in items] == [
        "moons/v1/tables/mars-20261220.bin.gz",
        "moons/v1/manifest.json",
    ]
    assert items[0][2]["ContentEncoding"] == "gzip" and "immutable" in items[0][2]["CacheControl"]
    assert upload.is_craft("craft/v1/") and not upload.is_craft("stars/v1/")


def test_control_command_finds_bodies_that_fail_with_half_the_nodes(tmp_path: Path) -> None:
    cm = tmp_path / "craft" / "v1"
    (cm / "tables").mkdir(parents=True)
    (tmp_path / "moons" / "v1" / "tables").mkdir(parents=True)
    fast = orbit(300, 900.0, 1837.0, 7200.0)
    from app.craft.table import gzip_bytes, pack

    (cm / "tables" / "f.bin.gz").write_bytes(gzip_bytes(pack(fast)))
    (cm / "manifest.json").write_text(
        json.dumps(
            {
                "craft": [
                    {"name": "F", "table": {"file": "tables/f.bin.gz", "gate": {"km_per_px": 5.43}}}
                ]
            }
        )
    )
    a = orbit(40, 1800.0, 9.4e3, 27540.0)
    raw = b2.pack_moons(a.t0, 1800.0, [(a.pos, a.vel)])
    (tmp_path / "moons" / "v1" / "tables" / "m.bin.gz").write_bytes(gzip.compress(raw))
    (tmp_path / "moons" / "v1" / "manifest.json").write_text(
        json.dumps(
            {
                "parents": [
                    {
                        "file": "tables/m.bin.gz",
                        "gate": {"km_per_px": 10.6},
                        "moons": [{"name": "P"}],
                    }
                ]
            }
        )
    )
    rows = {r["name"]: r["max_px"] for r in b2.control(tmp_path)}
    assert set(rows) == {"F", "P"} and rows["F"] > b2.TOL_PX


def test_every_table_is_requested_in_the_centre_it_is_labelled_with(tmp_path: Path) -> None:
    """Juno (Jupiter-centred) was once built Sun-centred because a lookup table lacked Jupiter."""
    cfg1 = cb.load_config()
    cfg2 = b2.load_config2()
    hz = FakeHz()
    craft = [c for c in b2.all_craft(cfg1, cfg2) if c.get("centre")]
    assert {c["slug"] for c in craft} >= {"juno", "mro", "bepicolombo", "lro", "exomars-tgo"}
    b2.build_craft(tmp_path, NOW, hz, craft, cfg1["views"] | cfg2["views"], cfg1)  # type: ignore[arg-type]
    asked = {(h, c) for h, c, _ in hz.calls}
    for c in craft:
        assert (c["horizons_id"], "500@" + c["centre"]["id"]) in asked, c["slug"]
        assert b2.CENTRE_CODES[c["centre"]["name"]] == "500@" + c["centre"]["id"], c["slug"]


def test_check_stage_accepts_a_built_tree_and_flags_junk(tmp_path: Path) -> None:
    cfg = _cfg2()
    b2.build_craft(tmp_path / "craft" / "v1", NOW, FakeHz(), cfg["craft"][:1], VIEWS, cfg)  # type: ignore[arg-type]
    a = orbit(40, 1800.0, 9.4e3, 27540.0, 1.7e9)
    raw = b2.pack_moons(a.t0, 1800.0, [(a.pos, a.vel)])
    from app.craft.table import gzip_bytes

    gz = gzip_bytes(raw)
    (tmp_path / "moons" / "v1" / "tables").mkdir(parents=True)
    (tmp_path / "moons" / "v1" / "tables" / "mars-1.bin.gz").write_bytes(gz)
    import hashlib

    t_end = a.t0 + 39 * 1800.0
    (tmp_path / "moons" / "v1" / "manifest.json").write_text(
        json.dumps(
            {
                "parents": [
                    {
                        "file": "tables/mars-1.bin.gz", "sha256": hashlib.sha256(gz).hexdigest(),
                        "gz_bytes": len(gz), "bytes": len(raw), "count": 40, "step_s": 1800,
                        "start": cb.iso(a.t0), "coverage_end": cb.iso(t_end),
                        "moons": [{"name": "P"}],
                    }
                ]
            }
        )
    )  # fmt: skip
    assert b2.check_stage(tmp_path) == []
    (tmp_path / "craft" / "v1" / "tables" / "._x").write_bytes(b"junk")
    assert any("junk" in p for p in b2.check_stage(tmp_path))
