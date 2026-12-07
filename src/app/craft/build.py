"""Build the craft tables: `python -m app.craft.build --out runs/craft/v1` (docs/craft-tables.md).

Idempotent: a craft whose dated table file already exists is reused, never overwritten. The
manifest is written last. A craft that fails or whose table doesn't cover now through now+8 days
is dropped alone and reported; the rest are still published.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.craft.horizons import Horizons
from app.craft.table import Table, gzip_bytes, pack, unpack

CONFIG = Path(__file__).resolve().parents[3] / "config" / "craft.json"
DAYS_BACK = 10
DAYS_AHEAD = 31  # from the start of the run's UTC day, so at least 30 days from any moment in it
MIN_AHEAD_DAYS = 8  # D4: the table must cover now through now + 8 days
SOURCE = "NASA/JPL Horizons On-Line Ephemeris System"


def load_config(path: Path = CONFIG) -> dict[str, Any]:
    cfg: dict[str, Any] = json.loads(path.read_text())
    return cfg


def window(now: datetime) -> tuple[datetime, datetime]:
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return day - timedelta(days=DAYS_BACK), day + timedelta(days=DAYS_AHEAD)


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def coverage_problem(table: Table, now: datetime) -> str | None:
    """D4: None when the table covers now through now + 8 days, else the reason it doesn't."""
    need_from, need_to = now.timestamp(), (now + timedelta(days=MIN_AHEAD_DAYS)).timestamp()
    if table.t0 > need_from:
        return f"table starts {iso(table.t0)}, after now"
    if table.t_end < need_to:
        return f"coverage ends {iso(table.t_end)}, before now + {MIN_AHEAD_DAYS} days"
    return None


def build(
    out: Path,
    now: datetime,
    hz: Horizons,
    only: set[str] | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = config or load_config()
    start, stop = window(now)
    stamp = now.strftime("%Y%m%d")
    (out / "tables").mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []
    dropped: list[dict[str, str]] = []
    for c in cfg["craft"]:
        if only and c["slug"] not in only:
            continue
        # (manifest key, file suffix, Horizons centre). Orbiters also get a planet-centred table
        # (the viewer's planets come from astronomy-engine, which is off Horizons by 0.2-1.4 planet
        # radii); `sun_table: false` leaves the Sun-centred one out to stay under the size cap.
        frames = [("table", "", "500@10")] if c.get("sun_table", True) else []
        if c.get("centre"):
            frames.append(
                ("table_centred", "-" + c["centre"]["name"].lower(), "500@" + c["centre"]["id"])
            )
        tabs: dict[str, dict[str, Any]] = {}
        problem = None
        for key, suffix, centre in frames:
            rel = f"tables/{c['slug']}{suffix}-{stamp}.bin.gz"
            path = out / rel
            try:
                if path.exists():  # never overwrite a dated table
                    table = unpack(gzip.decompress(path.read_bytes()))
                    if table.step != c["step_s"]:
                        raise RuntimeError(
                            f"{rel} exists with step {table.step:.0f} s but the config says "
                            f"{c['step_s']} s; dated tables are never overwritten, so remove it "
                            "on purpose or build on another day"
                        )
                    reused = True
                else:
                    table, _ = hz.vectors_clamped(
                        c["horizons_id"], start, stop, c["step_s"], centre
                    )
                    reused = False
            except Exception as e:  # one craft failing must not sink the others
                problem = f"fetch failed: {e}"
                break
            problem = coverage_problem(table, now)
            print(
                f"{'DROP ' if problem else 'ok   '} {c['name']:<28} {centre:<8} coverage end "
                f"{iso(table.t_end)}  {table.count} nodes @ {c['step_s']} s"
                + (f"  ({problem})" if problem else "")
            )
            if problem:
                break
            if not reused:
                path.write_bytes(gzip_bytes(pack(table)))
            gz = path.read_bytes()
            tabs[key] = {
                "file": rel,
                "count": table.count,
                "step_s": c["step_s"],
                "start": iso(table.t0),
                "coverage_end": iso(table.t_end),
                "bytes": len(pack(table)),
                "gz_bytes": len(gz),
                "sha256": hashlib.sha256(gz).hexdigest(),
                "centre": "Sun" if key == "table" else c["centre"]["name"],
            }
        if problem:
            dropped.append({"slug": c["slug"], "name": c["name"], "reason": problem})
            continue
        meta = {k: v for k, v in c.items() if k not in ("view", "step_s", "slug", "sun_table")}
        entries.append(meta | {"slug": c["slug"]} | tabs)
    manifest = {
        "version": 1,
        "format_version": 1,
        "retrieved": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window": {"start": iso(start.timestamp()), "stop_requested": iso(stop.timestamp())},
        "source": {
            "service": "JPL Horizons API",
            "centre": "Sun (500@10)",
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
        "craft": entries,
        "dropped": dropped,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")  # last
    gz_total = sum(
        t["gz_bytes"] for e in entries for k, t in e.items() if k in ("table", "table_centred")
    )
    print(f"{len(entries)} craft, {len(dropped)} dropped, tables {gz_total:,} B gzipped")
    return manifest


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", default="runs/craft/v1")
    p.add_argument("--only", nargs="*", help="craft slugs (default: all)")
    p.add_argument("--now", help="override the run time (ISO UTC), for testing")
    a = p.parse_args(argv)
    now = (datetime.fromisoformat(a.now).astimezone(UTC) if a.now else datetime.now(UTC)).replace(
        microsecond=0
    )
    build(Path(a.out), now, Horizons(), set(a.only) if a.only else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
