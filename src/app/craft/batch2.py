"""Craft tables, batch 2 (B1a): about 35 more spacecraft, a refresh of the first ten, and the moons.

    python -m app.craft.batch2 build  --stage /tmp/batchB1a/stage      # craft/v1 and moons/v1 trees
    python -m app.craft.batch2 stale  --stage /tmp/batchB1a/stage   # days of coverage left per body
    python -m app.craft.batch2 validate --stage ... --out r.json  # fresh Horizons, random epochs

Additions only: this module reuses `build`, `horizons`, `interp` and `table` unchanged. The step of
every table is chosen by an accuracy gate (docs/craft-tables.md, "Batch 2"): a fine reference table
is fetched once, then the coarsest step whose cubic Hermite interpolation stays within 0.8 px at the
viewer's closest zoom is kept (the nodes are Horizons' own values, a subsample of the reference).
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import random
import struct
import sys
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from app.craft.build import CONFIG, MIN_AHEAD_DAYS, iso, load_config, window
from app.craft.horizons import Horizons, NoCoverage
from app.craft.interp import F64
from app.craft.table import Table, gzip_bytes, pack, unpack

CONFIG2 = Path(__file__).resolve().parents[3] / "config" / "craft_batch2.json"
MOON_CONFIG = Path(__file__).resolve().parents[3] / "config" / "moons.json"
TOL_PX = 0.8  # D2-2: the accuracy gate, at the viewer's closest zoom
NEW_AHEAD_DAYS = 30  # D1-2: a new craft needs Horizons coverage at least this far ahead
BACK_DAYS = 7  # ... and this far back
LADDER = [86400, 43200, 21600, 14400, 10800, 7200, 3600, 1800, 900, 600, 300, 120, 60]
REF_STEPS = [300, 60]  # reference tables: 5 minutes first, 1 minute when 5 minutes is not enough
FRACS = (0.25, 0.5, 0.75)
VIEW_H = 640  # the viewer's reference view height (config/craft.json "views")
MOON_RADIUS_KM = 1737.4
CENTRE_CODES = {
    "Sun": "500@10",
    "Mercury": "500@199",
    "Moon": "500@301",
    "Mars": "500@499",
    "Jupiter": "500@599",
}
MOON_MAGIC = b"MOON"
MOON_HEADER = struct.Struct("<4sHBBIIdd")  # 32 bytes, like CRFT: magic, version, itemsize, nbodies


def hermite_many(t0: float, step: float, pos: F64, vel: F64, ts: F64) -> F64:
    """`hermite` for an array of times (all inside the table)."""
    n = pos.shape[0]
    u = (ts - t0) / step
    i = np.clip(np.floor(u).astype(int), 0, n - 2)
    s = (u - i)[:, None]
    s2, s3 = s * s, s * s * s
    out: F64 = (
        (2 * s3 - 3 * s2 + 1) * pos[i]
        + (s3 - 2 * s2 + s) * step * vel[i]
        + (-2 * s3 + 3 * s2) * pos[i + 1]
        + (s3 - s2) * step * vel[i + 1]
    )
    return out


def subtable(ref: Table, step: int) -> Table | None:
    """Every k-th node of `ref` as a coarser table (None when `step` is not a multiple of it)."""
    if step % int(ref.step):
        return None
    k = step // int(ref.step)
    n = (ref.count - 1) // k + 1
    if n < 2:
        return None
    return Table(ref.t0, float(step), ref.pos[::k][:n].copy(), ref.vel[::k][:n].copy())


def interval_errors(cand: Table, ref: Table) -> F64:
    """Error (km) of `cand`'s Hermite curve against the reference's, at FRACS of each interval."""
    j = np.arange(cand.count - 1)
    ts = np.concatenate([cand.t0 + (j + f) * cand.step for f in FRACS])
    a = hermite_many(cand.t0, cand.step, cand.pos, cand.vel, ts)
    b = hermite_many(ref.t0, ref.step, ref.pos, ref.vel, ts)
    return np.asarray(np.linalg.norm(a - b, axis=1), dtype=np.float64)


def choose_step(
    ref: Table, km_per_px: float, tol_px: float = TOL_PX, ladder: list[int] = LADDER
) -> tuple[int | None, list[dict[str, float]]]:
    """The coarsest ladder step whose Hermite curve stays within `tol_px` of the reference at the
    viewer's closest zoom. None when even the finest multiple of the reference fails. Also returns
    what was tried (step, worst error in km and px)."""
    tried: list[dict[str, float]] = []
    chosen: int | None = None
    for s in ladder:
        sub = subtable(ref, s)
        if sub is None:
            continue
        worst = 0.0 if s == int(ref.step) else float(interval_errors(sub, ref).max())
        tried.append({"step_s": s, "max_km": worst, "max_px": worst / km_per_px})
        if worst / km_per_px <= tol_px:
            chosen = s
            break
    return chosen, tried


def km_per_px(radius_km: float | None = None, *, free_camera: float | None = None) -> float:
    """Closest-zoom scale: a planet or the Moon fills the view height (radius / (h/2)); the free
    camera uses the value in config/craft.json."""
    if free_camera is not None:
        return free_camera
    assert radius_km is not None
    return radius_km / (VIEW_H / 2)


def table_ref(
    hz: Horizons, hid: str, start: datetime, stop: datetime, centre: str, km: float
) -> tuple[Table, int, list[dict[str, float]]]:
    """Fetch a reference table (5 min, then 1 min if needed) and pick the step by the gate."""
    last: list[dict[str, float]] = []
    for r in REF_STEPS:
        ref, _ = hz.vectors_clamped(hid, start, stop, r, centre)
        step, tried = choose_step(ref, km)
        last = tried
        if step is not None:
            # the finest reference step is only trustworthy as its own table when it was needed
            return ref, step, tried
    raise RuntimeError("accuracy gate failed even at 1 minute: " + json.dumps(last[-1:]))


# ------------------------------------------------------------------------------------ moons file
def pack_moons(t0: float, step: float, bodies: list[tuple[F64, F64]]) -> bytes:
    """`MOON` v1: 32-byte header (magic, version 1, itemsize 8, nbodies, count, 0, t0, step) then,
    for each body in manifest order, six float64 columns x, y, z (km), vx, vy, vz (km/s) of `count`
    Planet-centred, ecliptic J2000 (ICRF axes). Same cubic Hermite rule as the craft tables."""
    count = bodies[0][0].shape[0]
    out = [MOON_HEADER.pack(MOON_MAGIC, 1, 8, len(bodies), count, 0, t0, step)]
    for pos, vel in bodies:
        out.append(np.concatenate([pos.T, vel.T]).astype("<f8").tobytes())
    return b"".join(out)


def unpack_moons(raw: bytes) -> tuple[float, float, list[tuple[F64, F64]]]:
    magic, version, itemsize, nb, count, _, t0, step = MOON_HEADER.unpack_from(raw)
    if magic != MOON_MAGIC or version != 1 or itemsize != 8:
        raise ValueError("not a MOON v1 float64 table")
    off, bodies = MOON_HEADER.size, []
    for _ in range(nb):
        cols = np.frombuffer(raw, dtype="<f8", count=6 * count, offset=off).reshape(6, count)
        bodies.append((cols[:3].T.copy(), cols[3:].T.copy()))
        off += 6 * count * 8
    return t0, step, bodies


# ------------------------------------------------------------------------------------ the build
@dataclass
class Frame:
    key: str  # "table" (Sun-centred) or "table_centred"
    suffix: str
    centre_name: str
    km: float
    code: str = "500@10"  # the Horizons CENTER of the table


def load_config2(path: Path = CONFIG2) -> dict[str, Any]:
    cfg: dict[str, Any] = json.loads(path.read_text())
    return cfg


def all_craft(cfg1: dict[str, Any], cfg2: dict[str, Any]) -> list[dict[str, Any]]:
    """The first ten (config/craft.json, statuses re-checked in craft_batch2.json), then the new."""
    over = cfg2.get("existing_status", {})
    old = [c | over.get(c["slug"], {}) for c in cfg1["craft"]]
    return old + [c for c in cfg2["craft"]]


def frames_of(c: dict[str, Any], views: dict[str, Any]) -> list[Frame]:
    free = float(views["free-camera"]["km_per_px"])
    out: list[Frame] = []
    if c.get("sun_table", True):
        out.append(
            Frame("table", "", "Sun", free if c["view"] == "free-camera" else km_for(c, views))
        )
    if c.get("centre"):
        out.append(
            Frame(
                "table_centred",
                "-" + c["centre"]["name"].lower(),
                c["centre"]["name"],
                km_for(c, views),
                "500@" + c["centre"]["id"],
            )
        )
    return out


def km_for(c: dict[str, Any], views: dict[str, Any]) -> float:
    if c["view"] in views:
        return float(views[c["view"]]["km_per_px"])
    raise KeyError(c["view"])


def coverage_problem(table: Table, now: datetime, ahead_days: int, back_days: int) -> str | None:
    if table.t0 > (now - timedelta(days=back_days)).timestamp():
        return f"table starts {iso(table.t0)}, less than {back_days} days before the build"
    if table.t_end < (now + timedelta(days=ahead_days)).timestamp():
        return f"Horizons coverage ends {iso(table.t_end)}, under {ahead_days} days after the build"
    return None


def build_craft(
    out: Path,
    now: datetime,
    hz: Horizons,
    craft: list[dict[str, Any]],
    views: dict[str, Any],
    cfg: dict[str, Any],
    only: set[str] | None = None,
    log: Callable[[str], None] = print,
    extra_dropped: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    start, stop = window(now)
    stamp = now.strftime("%Y%m%d")
    (out / "tables").mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    dropped: list[dict[str, str]] = list(extra_dropped or [])
    for c in craft:
        if only and c["slug"] not in only:
            continue
        if c.get("drop"):
            dropped.append({"slug": c["slug"], "name": c["name"], "reason": c["drop"]})
            continue
        new = bool(c.get("new"))
        tabs: dict[str, dict[str, Any]] = {}
        problem: str | None = None
        for f in frames_of(c, views):
            rel = f"tables/{c['slug']}{f.suffix}-{stamp}.bin.gz"
            path = out / rel
            try:
                ref, step, tried = table_ref(
                    hz,
                    c["horizons_id"],
                    start,
                    stop,
                    f.code,
                    f.km,
                )
            except NoCoverage as e:
                problem = f"Horizons: no ephemeris {e.kind} {e.limit.date()}"
                break
            except Exception as e:  # one craft failing must not sink the others
                problem = f"fetch failed: {e}"
                break
            table = subtable(ref, step)
            assert table is not None
            problem = coverage_problem(
                table, now, NEW_AHEAD_DAYS if new else MIN_AHEAD_DAYS, BACK_DAYS if new else 0
            )
            log(
                f"{'DROP ' if problem else 'ok   '} {c['name']:<30} {f.centre_name:<8} "
                f"step {step:>6} s coverage end {iso(table.t_end)}  {table.count} nodes  "
                f"worst {tried[-1]['max_px']:.3f} px" + (f"  ({problem})" if problem else "")
            )
            if problem:
                break
            if not path.exists():
                path.write_bytes(gzip_bytes(pack(table)))
            gz = path.read_bytes()
            tabs[key_of(f)] = {
                "file": rel,
                "count": table.count,
                "step_s": step,
                "start": iso(table.t0),
                "coverage_end": iso(table.t_end),
                "bytes": len(pack(table)),
                "gz_bytes": len(gz),
                "sha256": hashlib.sha256(gz).hexdigest(),
                "centre": f.centre_name,
                "gate": {
                    "tol_px": TOL_PX,
                    "km_per_px": f.km,
                    "worst_px": tried[-1]["max_px"],
                    "tried": tried,
                },
            }
        if problem:
            dropped.append({"slug": c["slug"], "name": c["name"], "reason": problem})
            continue
        meta = {
            k: v
            for k, v in c.items()
            if k not in ("view", "step_s", "slug", "sun_table", "new", "drop", "id_note")
        }
        if c.get("id_note"):
            meta["horizons_note"] = c["id_note"]
        entries.append(meta | {"slug": c["slug"]} | tabs)
    manifest = {
        "version": 1,
        "format_version": 1,
        "retrieved": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window": {"start": iso(start.timestamp()), "stop_requested": iso(stop.timestamp())},
        "source": {
            "service": "JPL Horizons API",
            "centre": "Sun (500@10); planet- or Moon-centred tables name their centre in `centre`",
            "frame": "ecliptic J2000, ICRF axes",
            "units": "km, km/s",
            "time": "UTC",
        },
        "encoding": {
            "magic": "CRFT",
            "version": 1,
            "dtype": "float64 little-endian",
            "header_bytes": 32,
            "columns": ["x", "y", "z", "vx", "vy", "vz"],
            "interpolation": "cubic Hermite between nodes",
        },
        "min_ahead_days": MIN_AHEAD_DAYS,
        "attribution": {"credit": cfg["credit"], "terms_note": cfg["terms_note"]},
        "batch": {"number": 2, "gate_px": TOL_PX, "new_craft_min_ahead_days": NEW_AHEAD_DAYS},
        "craft": entries,
        "dropped": dropped,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")  # last
    return manifest


def key_of(f: Frame) -> str:
    return f.key


def build_moons(
    out: Path,
    now: datetime,
    hz: Horizons,
    mcfg: dict[str, Any],
    cfg: dict[str, Any],
    only: set[str] | None = None,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    start, stop = window(now)
    stamp = now.strftime("%Y%m%d")
    (out / "tables").mkdir(parents=True, exist_ok=True)
    parents: list[dict[str, Any]] = []
    for p in mcfg["parents"]:
        if only and p["slug"] not in only:
            continue
        kmpp = p["radius_km"] / (VIEW_H / 2)
        refs: list[Table] = []
        needs: list[dict[str, Any]] = []
        for m in p["moons"]:
            ref, step, tried = table_ref(hz, m["id"], start, stop, "500@" + p["id"], kmpp)
            refs.append(ref)
            needs.append(
                {
                    "name": m["name"],
                    "id": m["id"],
                    "needed_step_s": step,
                    "ref_step_s": int(ref.step),
                    "worst_px": tried[-1]["max_px"],
                }
            )
            log(
                f"moon {m['name']:<10} {p['name']:<8} needs step {step:>6} s  "
                f"worst {tried[-1]['max_px']:.3f} px"
            )
        step = min(n["needed_step_s"] for n in needs)
        ends = min(r.t_end for r in refs)
        subs = []
        for r in refs:
            s = subtable(r, step)
            assert s is not None
            subs.append(s)
        count = min(s.count for s in subs)
        subs = [Table(s.t0, s.step, s.pos[:count], s.vel[:count]) for s in subs]
        raw = pack_moons(subs[0].t0, float(step), [(s.pos, s.vel) for s in subs])
        rel = f"tables/{p['slug']}-{stamp}.bin.gz"
        path = out / rel
        if not path.exists():
            path.write_bytes(gzip_bytes(raw))
        gz = path.read_bytes()
        t_end = subs[0].t0 + (count - 1) * step
        problem = coverage_problem(subs[0], now, NEW_AHEAD_DAYS, BACK_DAYS)
        log(
            f"{'DROP ' if problem else 'ok   '} {p['name']:<8} moons file step {step} s "
            f"coverage end {iso(t_end)} "
            f"{count} nodes x {len(subs)} moons  {len(gz):,} B gzipped"
            + (f" ({problem})" if problem else "")
        )
        del ends
        parents.append(
            {
                "parent": p["name"],
                "slug": p["slug"],
                "centre_id": p["id"],
                "radius_km": p["radius_km"],
                "file": rel,
                "count": count,
                "step_s": step,
                "start": iso(subs[0].t0),
                "coverage_end": iso(t_end),
                "bytes": len(raw),
                "gz_bytes": len(gz),
                "sha256": hashlib.sha256(gz).hexdigest(),
                "gate": {"tol_px": TOL_PX, "km_per_px": kmpp},
                "moons": [
                    {
                        "name": n["name"],
                        "id": n["id"],
                        "index": i,
                        "needed_step_s": n["needed_step_s"],
                        "worst_px_at_needed_step": n["worst_px"],
                    }
                    for i, n in enumerate(needs)
                ],
                **({"problem": problem} if problem else {}),
            }
        )
    manifest = {
        "version": 1,
        "format_version": 1,
        "retrieved": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window": {"start": iso(start.timestamp()), "stop_requested": iso(stop.timestamp())},
        "source": {
            "service": "JPL Horizons API",
            "centre": "the parent planet's centre (500@<planet>)",
            "frame": "ecliptic J2000, ICRF axes",
            "units": "km, km/s",
            "time": "UTC",
        },
        "encoding": {
            "magic": "MOON",
            "version": 1,
            "dtype": "float64 little-endian",
            "header_bytes": 32,
            "layout": "header (magic, version u16, itemsize u8 = 8, nbodies u8, count u32, "
            "reserved u32, t0 f64, step f64), then for each body in `moons` order: "
            "x, y, z, vx, vy, vz "
            "columns of `count` float64",
            "interpolation": "cubic Hermite between nodes",
        },
        "attribution": {
            "credit": cfg["credit"],
            "terms_note": cfg["terms_note"],
            "note": mcfg["note"],
        },
        "parents": parents,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    return manifest


# ------------------------------------------------------------------------------------ validation
def jd_list(epochs: list[datetime]) -> str:
    return " ".join(f"{e.timestamp() / 86400.0 + 2440587.5:.6f}" for e in epochs)


class HorizonsList(Horizons):
    """The existing client plus a query at a list of epochs (Horizons' TLIST)."""

    def vectors_at(self, hid: str, epochs: list[datetime], centre: str) -> tuple[F64, F64]:
        params = {
            "format": "json",
            "COMMAND": f"'{hid}'",
            "EPHEM_TYPE": "VECTORS",
            "CENTER": f"'{centre}'",
            "TLIST": f"'{jd_list(epochs)}'",
            "TLIST_TYPE": "JD",
            "REF_PLANE": "ECLIPTIC",
            "REF_SYSTEM": "ICRF",
            "OUT_UNITS": "KM-S",
            "VEC_TABLE": "2",
            "CSV_FORMAT": "YES",
            "TIME_TYPE": "UT",
        }
        if self._last:
            self.sleep(self.pace_s)
        self._last = True
        result = self._get(params)
        if "$$SOE" not in result:
            raise ValueError("Horizons reply has no data: " + result.strip()[-300:])
        rows = result.split("$$SOE")[1].split("$$EOE")[0].strip().splitlines()
        vals = np.array([[float(x) for x in r.split(",")[2:8]] for r in rows])
        return vals[:, :3].copy(), vals[:, 3:].copy()


def random_epochs(t0: float, t_end: float, step: float, n: int, seed: int) -> list[datetime]:
    """`n` epochs inside the table, none on a node (15% to 85% of the way through an interval)."""
    rng = random.Random(seed)
    k = int((t_end - t0) // step)
    out = []
    for _ in range(n):
        i = rng.randrange(0, k)
        f = rng.uniform(0.15, 0.85)
        out.append(datetime.fromtimestamp(t0 + (i + f) * step, UTC).replace(microsecond=0))
    return sorted(out)  # Horizons returns a TLIST in time order


def table_error_km(
    table_pos: F64, table_vel: F64, t0: float, step: float, epochs: list[datetime], truth: F64
) -> F64:
    ts = np.array([e.timestamp() for e in epochs])
    mine = hermite_many(t0, step, table_pos, table_vel, ts)
    return np.asarray(np.linalg.norm(mine - truth, axis=1), dtype=np.float64)


def staleness(stage: Path, now: datetime) -> list[tuple[str, float]]:
    """Days of coverage left per body, from the manifests in a staging tree or a bucket mirror."""
    rows: list[tuple[str, float]] = []
    cm = json.loads((stage / "craft" / "v1" / "manifest.json").read_text())
    for e in cm["craft"]:
        ends = [
            datetime.fromisoformat(t["coverage_end"].replace("Z", "+00:00"))
            for k in ("table", "table_centred")
            if k in e
            for t in [e[k]]
        ]
        rows.append((e["name"], (min(ends) - now).total_seconds() / 86400))
    mm = json.loads((stage / "moons" / "v1" / "manifest.json").read_text())
    for p in mm["parents"]:
        end = datetime.fromisoformat(p["coverage_end"].replace("Z", "+00:00"))
        for m in p["moons"]:
            rows.append((f"{m['name']} ({p['parent']})", (end - now).total_seconds() / 86400))
    return rows


def control(stage: Path) -> list[dict[str, Any]]:
    """D5-1 control: every body's table with every other node removed, against the full table (whose
    nodes are Horizons' own values). At least one body must fail, or the gate sees nothing."""
    rows: list[dict[str, Any]] = []
    cm = json.loads((stage / "craft" / "v1" / "manifest.json").read_text())
    for e in cm["craft"]:
        for key in ("table", "table_centred"):
            if key not in e:
                continue
            full = unpack(gzip.decompress((stage / "craft" / "v1" / e[key]["file"]).read_bytes()))
            half = Table(full.t0, full.step * 2, full.pos[::2].copy(), full.vel[::2].copy())
            err = interval_errors(half, full).max()
            kmpp = e[key]["gate"]["km_per_px"]
            rows.append({"name": e["name"], "step_s": int(half.step), "max_px": float(err / kmpp)})
    mm = json.loads((stage / "moons" / "v1" / "manifest.json").read_text())
    for pnt in mm["parents"]:
        t0, step, bodies = unpack_moons(
            gzip.decompress((stage / "moons" / "v1" / pnt["file"]).read_bytes())
        )
        for m, (pos, vel) in zip(pnt["moons"], bodies, strict=True):
            full = Table(t0, step, pos, vel)
            half = Table(t0, step * 2, pos[::2].copy(), vel[::2].copy())
            err = interval_errors(half, full).max()
            rows.append(
                {
                    "name": m["name"],
                    "step_s": int(half.step),
                    "max_px": float(err / pnt["gate"]["km_per_px"]),
                }
            )
    return rows


def check_stage(stage: Path) -> list[str]:
    """D5-2: every written file parses with the readers, re-packs to the same bytes, matches its
    manifest entry (count, step, start, end, size, sha256), and the tree holds no junk files.
    Returns the problems (empty when clean)."""
    bad: list[str] = []
    for p in stage.rglob("*"):
        if p.is_file() and (p.name.startswith(".") or p.name == ".DS_Store"):
            bad.append(f"junk file {p.relative_to(stage)}")

    def entry(
        rel: Path, e: dict[str, Any], raw: bytes, gz: bytes, count: int, t0: float, step: float
    ) -> None:
        if hashlib.sha256(gz).hexdigest() != e["sha256"] or len(gz) != e["gz_bytes"]:
            bad.append(f"{rel}: checksum or size differs from the manifest")
        if len(raw) != e["bytes"] or count != e["count"] or step != e["step_s"]:
            bad.append(f"{rel}: count, step or size differs from the manifest")
        if iso(t0) != e["start"] or iso(t0 + (count - 1) * step) != e["coverage_end"]:
            bad.append(f"{rel}: start or coverage end differs from the manifest")

    cm = json.loads((stage / "craft" / "v1" / "manifest.json").read_text())
    for c in cm["craft"]:
        for key in ("table", "table_centred"):
            if key not in c:
                continue
            rel = Path("craft/v1") / c[key]["file"]
            gz = (stage / rel).read_bytes()
            raw = gzip.decompress(gz)
            t = unpack(raw)
            if pack(t) != raw or gzip_bytes(raw) != gz:
                bad.append(f"{rel}: does not round-trip")
            entry(rel, c[key], raw, gz, t.count, t.t0, t.step)
    mm = json.loads((stage / "moons" / "v1" / "manifest.json").read_text())
    for pn in mm["parents"]:
        rel = Path("moons/v1") / pn["file"]
        gz = (stage / rel).read_bytes()
        raw = gzip.decompress(gz)
        t0, step, bodies = unpack_moons(raw)
        if pack_moons(t0, step, bodies) != raw or gzip_bytes(raw) != gz:
            bad.append(f"{rel}: does not round-trip")
        if len(bodies) != len(pn["moons"]):
            bad.append(f"{rel}: body count differs from the manifest")
        entry(rel, pn, raw, gz, bodies[0][0].shape[0], t0, step)
    return bad


def _now(a: argparse.Namespace) -> datetime:
    return (datetime.fromisoformat(a.now).astimezone(UTC) if a.now else datetime.now(UTC)).replace(
        microsecond=0
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("build", "stale", "validate", "control", "check"):
        s = sub.add_parser(name)
        s.add_argument("--stage", default="/tmp/batchB1a/stage")
        s.add_argument("--now")
        s.add_argument("--only", nargs="*")
        s.add_argument("--config2", default=str(CONFIG2))
        if name == "validate":
            s.add_argument("--out", default="/tmp/batchB1a/validation.json")
            s.add_argument("--n", type=int, default=20)
    a = p.parse_args(argv)
    stage = Path(a.stage)
    now = _now(a)
    cfg1, cfg2 = load_config(CONFIG), load_config2(Path(a.config2))
    if a.cmd == "build":
        hz = Horizons()
        only = set(a.only) if a.only else None
        views = cfg1["views"] | cfg2.get("views", {})
        craft = all_craft(cfg1, cfg2)
        m = build_craft(
            stage / "craft" / "v1",
            now,
            hz,
            craft,
            views,
            cfg1,
            only,
            extra_dropped=cfg2.get("drops", []),
        )
        mc = json.loads(MOON_CONFIG.read_text())
        mm = build_moons(stage / "moons" / "v1", now, hz, mc, cfg1, only)
        gz = sum(
            t["gz_bytes"]
            for e in m["craft"]
            for k, t in e.items()
            if k in ("table", "table_centred")
        )
        print(
            f"{len(m['craft'])} craft ({gz:,} B), {len(m['dropped'])} dropped, "
            f"moons {sum(x['gz_bytes'] for x in mm['parents']):,} B"
        )
        return 0
    if a.cmd == "check":
        problems = check_stage(stage)
        print(
            "\n".join(problems) or "stage is clean: every file round-trips and matches its manifest"
        )
        return 1 if problems else 0
    if a.cmd == "control":
        rows = control(stage)
        for r in sorted(rows, key=lambda r: -r["max_px"]):
            print(
                f"{r['name']:<34} every other node (step {r['step_s']:>6} s): {r['max_px']:9.3f} px"
            )
        failing = [r for r in rows if r["max_px"] > TOL_PX]
        print(
            f"CONTROL: {len(failing)} of {len(rows)} bodies fail the {TOL_PX} px gate "
            "with half the nodes"
        )
        return 0 if failing else 1
    if a.cmd == "stale":
        for name, days in sorted(staleness(stage, now), key=lambda r: r[1]):
            print(f"{days:7.1f} days  {name}")
        return 0
    return validate(stage, now, Path(a.out), a.n, set(a.only) if a.only else None, Path(a.config2))


def validate(
    stage: Path, now: datetime, out: Path, n: int, only: set[str] | None, config2: Path = CONFIG2
) -> int:
    """D5-1: fresh Horizons queries at `n` random off-node epochs per body; worst error km, px."""
    cfg1, cfg2 = load_config(CONFIG), load_config2(config2)
    hz = HorizonsList()
    rows: list[dict[str, Any]] = []
    cm = json.loads((stage / "craft" / "v1" / "manifest.json").read_text())
    byslug = {c["slug"]: c for c in all_craft(cfg1, cfg2)}
    for e in cm["craft"]:
        if only and e["slug"] not in only:
            continue
        for key in ("table", "table_centred"):
            if key not in e:
                continue
            t = unpack(gzip.decompress((stage / "craft" / "v1" / e[key]["file"]).read_bytes()))
            centre = CENTRE_CODES[
                e[key]["centre"]
            ]  # the code the table was built with (tests check)
            eps = random_epochs(t.t0, t.t_end, t.step, n, seed=zlib.crc32(e["slug"].encode()))
            pos, _ = hz.vectors_at(e["horizons_id"], eps, centre)
            err = table_error_km(t.pos, t.vel, t.t0, t.step, eps, pos)
            kmpp = e[key]["gate"]["km_per_px"]
            rows.append(
                {
                    "name": e["name"],
                    "slug": e["slug"],
                    "frame": e[key]["centre"],
                    "step_s": int(t.step),
                    "n": n,
                    "max_km": float(err.max()),
                    "max_px": float(err.max() / kmpp),
                    "km_per_px": kmpp,
                    "pass": bool(err.max() / kmpp <= TOL_PX),
                }
            )
            print(
                f"{e['name']:<30}{e[key]['centre']:<8}step {int(t.step):>6}  "
                f"worst {err.max():10.3f} km = {err.max() / kmpp:7.3f} px"
            )
    del byslug
    mm = json.loads((stage / "moons" / "v1" / "manifest.json").read_text())
    for pnt in mm["parents"]:
        if only and pnt["slug"] not in only:
            continue
        t0, step, bodies = unpack_moons(
            gzip.decompress((stage / "moons" / "v1" / pnt["file"]).read_bytes())
        )
        t_end = t0 + (pnt["count"] - 1) * step
        eps = random_epochs(t0, t_end, step, n, seed=zlib.crc32(pnt["slug"].encode()))
        for m, (pos, vel) in zip(pnt["moons"], bodies, strict=True):
            truth, _ = hz.vectors_at(m["id"], eps, "500@" + pnt["centre_id"])
            err = table_error_km(pos, vel, t0, step, eps, truth)
            kmpp = pnt["gate"]["km_per_px"]
            rows.append(
                {
                    "name": m["name"],
                    "parent": pnt["parent"],
                    "step_s": int(step),
                    "n": n,
                    "max_km": float(err.max()),
                    "max_px": float(err.max() / kmpp),
                    "km_per_px": kmpp,
                    "pass": bool(err.max() / kmpp <= TOL_PX),
                }
            )
            print(
                f"{m['name']:<30}{pnt['parent']:<8}step {int(step):>6}  "
                f"worst {err.max():10.3f} km = {err.max() / kmpp:7.3f} px"
            )
    out.write_text(json.dumps(rows, indent=1) + "\n")
    return 0 if all(r["pass"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
