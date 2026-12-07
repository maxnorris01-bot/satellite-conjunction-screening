"""Craft tables: Horizons parsing and client behaviour, the binary format, Hermite interpolation,
coverage (D4), build idempotence and the upload plan. No network: replies are recorded fixtures
(tests/fixtures/horizons_replies.json, trimmed real Horizons output) or an analytic orbit."""

from __future__ import annotations

import gzip
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest

from app.craft import build as cb
from app.craft.accuracy import subsample
from app.craft.horizons import Horizons, NoCoverage, parse_vectors
from app.craft.interp import hermite, midpoint_errors
from app.craft.table import Table, gzip_bytes, pack, unpack

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "star_data"))
import upload  # noqa: E402

REPLIES = json.loads((Path(__file__).parent / "fixtures" / "horizons_replies.json").read_text())
NOW = datetime(2026, 12, 7, 4, 0, tzinfo=UTC)


def circular(n: int, step: float, radius: float = 1.0e6, period: float = 6720.0) -> Table:
    w = 2 * np.pi / period
    t = np.arange(n) * step
    pos = radius * np.stack([np.cos(w * t), np.sin(w * t), 0 * t], axis=1)
    vel = radius * w * np.stack([-np.sin(w * t), np.cos(w * t), 0 * t], axis=1)
    return Table(1.7e9, step, pos, vel)


def test_parse_recorded_reply() -> None:
    t = parse_vectors(REPLIES["voyager1_daily"], 86400.0)
    assert t.count == 6 and t.step == 86400.0
    assert t.pos[0, 0] == pytest.approx(-4.8218e9, rel=1e-3)
    assert t.vel[0, 1] == pytest.approx(-13.611, abs=1e-3)
    assert t.t0 == pytest.approx((2461370.5 - 2440587.5) * 86400)


def test_parse_wrong_step_rejected() -> None:
    with pytest.raises(ValueError, match="step"):
        parse_vectors(REPLIES["voyager1_daily"], 3600.0)


def test_no_ephemeris_reply_is_a_coverage_error() -> None:
    with pytest.raises(NoCoverage) as e:
        parse_vectors(REPLIES["soho_no_ephemeris"], 86400.0)
    assert e.value.kind == "after" and e.value.limit == datetime(
        2026, 12, 14, 23, 51, 9, tzinfo=UTC
    )


def test_table_roundtrip_and_deterministic_gzip() -> None:
    t = circular(10, 900.0)
    raw = pack(t)
    assert len(raw) == 32 + 6 * 10 * 8
    back = unpack(raw)
    assert back.t0 == t.t0 and back.step == t.step
    assert np.array_equal(back.pos, t.pos) and np.array_equal(back.vel, t.vel)
    assert gzip_bytes(raw) == gzip_bytes(raw)
    with pytest.raises(ValueError):
        unpack(b"XXXX" + raw[4:])


def test_hermite_hits_nodes_and_is_exact_for_cubics() -> None:
    step = 100.0
    tt = np.arange(6) * step
    poly = lambda x: np.stack([1 + 2 * x - 3e-3 * x**2 + 1e-6 * x**3, 0 * x, 5 + 0 * x], 1)  # noqa: E731
    dpoly = lambda x: np.stack([2 - 6e-3 * x + 3e-6 * x**2, 0 * x, 0 * x], 1)  # noqa: E731
    pos, vel = poly(tt), dpoly(tt)
    assert np.allclose(hermite(tt[2], 0.0, step, pos, vel), pos[2])
    assert np.allclose(hermite(333.0, 0.0, step, pos, vel), poly(np.array([333.0]))[0])
    assert np.allclose(hermite(tt[-1], 0.0, step, pos, vel), pos[-1])
    with pytest.raises(ValueError):
        hermite(-1.0, 0.0, step, pos, vel)


def test_midpoint_errors_match_hermite_and_shrink_with_step() -> None:
    fine, coarse = circular(200, 450.0), circular(100, 900.0)
    # truth at coarse midpoints: the analytic orbit
    w = 2 * np.pi / 6720.0
    tm = (np.arange(99) + 0.5) * 900.0
    truth = 1.0e6 * np.stack([np.cos(w * tm), np.sin(w * tm), 0 * tm], 1)
    e = midpoint_errors(coarse.pos, coarse.vel, coarse.step, truth)
    assert e[3] == pytest.approx(
        np.linalg.norm(
            hermite(tm[3] + coarse.t0, coarse.t0, 900.0, coarse.pos, coarse.vel) - truth[3]
        )
    )
    e2 = midpoint_errors(fine.pos, fine.vel, fine.step, truth_mid(fine, w))
    assert e2.max() < e.max() / 8  # halving the step cuts a cubic's error by about 16x


def truth_mid(t: Table, w: float) -> Any:
    tm = (np.arange(t.count - 1) + 0.5) * t.step
    return 1.0e6 * np.stack([np.cos(w * tm), np.sin(w * tm), 0 * tm], 1)


def test_subsample_control_uses_exact_middle_nodes() -> None:
    t = circular(41, 21600.0)
    sub, mid = subsample(t, 4)
    assert sub.step == 86400.0 and sub.count == 11 and mid.shape == (10, 3)
    assert np.array_equal(mid[0], t.pos[2])


def _client(handler: Any) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_client_retries_503_with_backoff_and_paces() -> None:
    calls: list[str] = []
    sleeps: list[float] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.params["COMMAND"])
        if len(calls) == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"result": REPLIES["voyager1_daily"]})

    hz = Horizons(_client(handler), sleep=sleeps.append, pace_s=4.0)
    s = datetime(2026, 11, 26, tzinfo=UTC)
    hz.vectors("-31", s, s + timedelta(days=5), 86400)
    assert len(calls) == 2 and sleeps == [5.0]  # one backoff, no pace before the first query
    hz.vectors("-31", s, s + timedelta(days=5), 86400)
    assert sleeps[-1] == 4.0  # polite pause between queries


def test_client_gives_up_after_repeated_503() -> None:
    hz = Horizons(_client(lambda r: httpx.Response(503)), sleep=lambda s: None)
    with pytest.raises(RuntimeError, match="failed after"):
        hz.vectors("-31", NOW, NOW + timedelta(days=1), 86400)


def test_request_asks_for_sun_centred_ecliptic_ut_vectors() -> None:
    seen: dict[str, str] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(req.url.params)
        return httpx.Response(200, json={"result": REPLIES["voyager1_daily"]})

    Horizons(_client(handler), sleep=lambda s: None).vectors("-31", NOW, NOW, 86400)
    assert seen["CENTER"] == "'500@10'" and seen["REF_PLANE"] == "ECLIPTIC"
    assert seen["REF_SYSTEM"] == "ICRF" and seen["TIME_TYPE"] == "UT"
    assert seen["STEP_SIZE"] == "'1440 m'" and seen["OUT_UNITS"] == "KM-S"


def test_clamped_fetch_retries_to_the_end_of_coverage() -> None:
    stops: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        stops.append(req.url.params["STOP_TIME"])
        if len(stops) == 1:
            return httpx.Response(200, json={"result": REPLIES["soho_no_ephemeris"]})
        return httpx.Response(200, json={"result": REPLIES["voyager1_daily"]})

    hz = Horizons(_client(handler), sleep=lambda s: None)
    start = datetime(2026, 11, 26, tzinfo=UTC)
    _, used = hz.vectors_clamped("-21", start, start + timedelta(days=41), 86400)
    assert used == datetime(2026, 12, 14, tzinfo=UTC) and len(stops) == 2


def test_coverage_rule_d4() -> None:
    now = NOW
    ok = Table(
        (now - timedelta(days=10)).timestamp(), 86400.0, np.zeros((41, 3)), np.zeros((41, 3))
    )
    assert cb.coverage_problem(ok, now) is None
    short = Table(ok.t0, 86400.0, np.zeros((17, 3)), np.zeros((17, 3)))  # ends now + 6 d
    assert "before now + 8 days" in (cb.coverage_problem(short, now) or "")
    late = Table(now.timestamp() + 60, 86400.0, np.zeros((41, 3)), np.zeros((41, 3)))
    assert "after now" in (cb.coverage_problem(late, now) or "")


class FakeHz:
    """Stands in for Horizons: a circular orbit per craft; one ends 6 days ahead, one errors."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def vectors_clamped(
        self, hid: str, start: datetime, stop: datetime, step_s: int, centre: str = "500@10"
    ) -> Any:
        self.calls.append(hid)
        if hid == "-1":
            raise RuntimeError("boom")
        if hid == "-2":
            stop = NOW + timedelta(days=6)
        n = int((stop - start).total_seconds() // step_s) + 1
        t = circular(n, float(step_s))
        return Table(start.timestamp(), float(step_s), t.pos, t.vel), stop


def _cfg() -> dict[str, Any]:
    def c(slug: str, hid: str) -> dict[str, Any]:
        return {
            "slug": slug,
            "name": slug.title(),
            "horizons_id": hid,
            "step_s": 86400,
            "view": "whole-system",
            "home": "x",
        }

    return {
        "craft": [c("good", "-3"), c("short", "-2"), c("bad", "-1")],
        "credit": "NASA/JPL Horizons On-Line Ephemeris System",
        "terms_note": "unconfirmed",
    }


def test_build_drops_stale_and_failed_craft_alone_and_is_idempotent(tmp_path: Path) -> None:
    hz = FakeHz()
    m = cb.build(tmp_path, NOW, hz, config=_cfg())  # type: ignore[arg-type]
    assert [e["slug"] for e in m["craft"]] == ["good"]
    assert {d["slug"] for d in m["dropped"]} == {"short", "bad"}
    e = m["craft"][0]
    assert e["table"]["file"] == "tables/good-20261207.bin.gz"
    assert e["table"]["coverage_end"] >= "2027-01-06"  # at least 30 days past the run
    assert m["attribution"]["credit"] == "NASA/JPL Horizons On-Line Ephemeris System"
    assert "unconfirmed" in m["attribution"]["terms_note"]
    first = (tmp_path / e["table"]["file"]).read_bytes()
    first_manifest = (tmp_path / "manifest.json").read_text()
    n = len(hz.calls)
    cb.build(tmp_path, NOW, hz, config=_cfg())  # type: ignore[arg-type]
    assert (tmp_path / e["table"]["file"]).read_bytes() == first  # never overwritten
    assert (tmp_path / "manifest.json").read_text() == first_manifest
    assert hz.calls[n:] == ["-2", "-1"]  # the good craft's dated file was reused, not refetched
    assert unpack(gzip.decompress(first)).count == 42  # 10 days back .. 31 days ahead, daily


def test_existing_dated_table_with_another_step_is_reported_not_reused(tmp_path: Path) -> None:
    cb.build(tmp_path, NOW, FakeHz(), config=_cfg())  # type: ignore[arg-type]
    cfg = _cfg()
    cfg["craft"][0]["step_s"] = 43200
    m = cb.build(tmp_path, NOW, FakeHz(), config=cfg)  # type: ignore[arg-type]
    assert "good" not in [e["slug"] for e in m["craft"]]
    assert any("never overwritten" in d["reason"] for d in m["dropped"])


def test_real_config_is_complete() -> None:
    cfg = cb.load_config()
    names = {c["name"] for c in cfg["craft"]}
    assert len(names) == 10 and {"Voyager 1", "Juno", "BepiColombo"} <= names
    for c in cfg["craft"]:
        assert c["view"] in cfg["views"] and c["status_url"].startswith("https://")
        assert isinstance(c["status_confirmed"], bool) and c["checked"] == "2026-12-07"
        assert c["page_date"]
    steps = {c["slug"]: c["step_s"] for c in cfg["craft"]}
    assert (
        steps["parker-solar-probe"] == 21600
        and steps["solar-orbiter"] == 3600
        and steps["bepicolombo"] == 600
        and steps["juno"] == 900
        and steps["mro"] == 900
    )
    assert "licen" not in json.dumps(cfg).lower()  # Horizons terms stay unconfirmed


def test_craft_upload_plan_headers_and_manifest_last(tmp_path: Path) -> None:
    (tmp_path / "tables").mkdir()
    (tmp_path / "tables" / "a-20261207.bin.gz").write_bytes(b"x")
    (tmp_path / "accuracy.json").write_text("{}")
    (tmp_path / "manifest.json").write_text("{}")
    items = upload.plan(tmp_path, "craft/v1/")
    keys = [k for _, k, _ in items]
    assert keys == ["craft/v1/tables/a-20261207.bin.gz", "craft/v1/manifest.json"]
    table_h, manifest_h = items[0][2], items[1][2]
    assert "immutable" in table_h["CacheControl"] and table_h["ContentEncoding"] == "gzip"
    assert "immutable" not in manifest_h["CacheControl"]
    assert (
        "max-age=" in manifest_h["CacheControl"]
        and "max-age=31536000" not in manifest_h["CacheControl"]
    )
    # the star plan is unchanged
    star = upload.plan(tmp_path, "stars/v1/")
    assert [k for _, k, _ in star] == ["stars/v1/manifest.json"]


def test_real_zoom_scales_come_from_the_viewer_constants() -> None:
    from app.craft.accuracy import km_per_px

    v = cb.load_config()["views"]
    # camera.ts: minDist 0.02 AU, vertical FOV 60 degrees, 640 px view
    assert km_per_px(v, "free-camera") == pytest.approx(
        2 * np.tan(np.pi / 6) * 0.02 * 149597870.7 / 640
    )
    # zoomInLimit: the disc fills the view height, so one pixel is radius / (h / 2)
    assert km_per_px(v, "jupiter-focus") == pytest.approx(71492 / 320)
    assert km_per_px(v, "mars-focus") == pytest.approx(3396.2 / 320)


def test_offset_row_units() -> None:
    from app.craft.frame_offset import offset_row

    r = offset_row(np.array([3.0, 4.0, 0.0]), 10.0, 0.5)
    assert r == {"km": 5.0, "radii": 0.5, "px": 10.0}


def test_unconfirmed_statuses_are_flagged_and_voyager_1_is_carrier_only() -> None:
    by = {c["slug"]: c for c in cb.load_config()["craft"]}
    assert by["voyager-1"]["status"] == "carrier-only" and by["voyager-1"]["status_confirmed"]
    assert by["juno"]["status_confirmed"] is False and "soho" not in by


def test_orbiter_gets_a_planet_centred_table_and_sun_table_can_be_left_out(tmp_path: Path) -> None:
    class CentreHz(FakeHz):
        centres: list[str] = []

        def vectors_clamped(
            self, hid: str, start: datetime, stop: datetime, step_s: int, centre: str = "500@10"
        ) -> Any:
            self.centres.append(centre)
            return super().vectors_clamped(hid, start, stop, step_s, centre)

    cfg = _cfg()
    cfg["craft"] = cfg["craft"][:1]
    cfg["craft"][0]["centre"] = {"id": "599", "name": "Jupiter"}
    hz = CentreHz()
    m = cb.build(tmp_path, NOW, hz, config=cfg)  # type: ignore[arg-type]
    e = m["craft"][0]
    assert hz.centres == ["500@10", "500@599"]
    assert e["table_centred"]["file"] == "tables/good-jupiter-20261207.bin.gz"
    assert e["table_centred"]["centre"] == "Jupiter" and e["table"]["centre"] == "Sun"
    cfg["craft"][0]["sun_table"] = False
    m2 = cb.build(tmp_path / "b", NOW, CentreHz(), config=cfg)  # type: ignore[arg-type]
    assert "table" not in m2["craft"][0] and "table_centred" in m2["craft"][0]


def test_craft_plan_skips_dotfiles_and_dot_folders(tmp_path: Path) -> None:
    (tmp_path / "tables").mkdir()
    (tmp_path / "tables" / "a-20261207.bin.gz").write_bytes(b"x")
    (tmp_path / "tables" / "._a-20261207.bin.gz").write_bytes(b"stub")  # macOS AppleDouble
    (tmp_path / "._manifest.json").write_bytes(b"stub")
    (tmp_path / "._tables").write_bytes(b"stub")
    (tmp_path / ".hidden").mkdir()
    (tmp_path / ".hidden" / "b.bin.gz").write_bytes(b"x")
    (tmp_path / "manifest.json").write_text("{}")
    keys = [k for _, k, _ in upload.plan(tmp_path, "craft/v1/")]
    assert keys == ["craft/v1/tables/a-20261207.bin.gz", "craft/v1/manifest.json"]
