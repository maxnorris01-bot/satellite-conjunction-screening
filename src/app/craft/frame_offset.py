"""A2-4: how far astronomy-engine (the viewer's planets) is from Horizons (the craft tables).

    uv run --with astronomy-engine python -m app.craft.frame_offset

astronomy-engine is not a project dependency; this check is run on demand. Both sides are
Sun-centred, ecliptic J2000 (the viewer rotates HelioVector with Rotation_EQJ_ECL, as here).
Horizons centres: 199 Mercury, 499 Mars, 599 Jupiter, 399 Earth, 3 Earth-Moon barycentre.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from app.craft.accuracy import km_per_px
from app.craft.build import load_config
from app.craft.horizons import Horizons
from app.craft.interp import F64

# body: (Horizons id, astronomy-engine body, planet radius km as in the viewer's world.ts, view)
BODIES: dict[str, tuple[str, str, float, str]] = {
    "Mercury": ("199", "Mercury", 2439.7, "mercury-focus"),
    "Mars": ("499", "Mars", 3396.2, "mars-focus"),
    "Jupiter": ("599", "Jupiter", 71492.0, "jupiter-focus"),
    "Earth": ("399", "Earth", 6378.137, "free-camera"),
    "Earth-Moon barycentre": ("3", "EMB", 6378.137, "free-camera"),
}


def offset_row(delta: F64, radius_km: float, kpp: float) -> dict[str, float]:
    km = float(np.linalg.norm(delta))
    return {"km": km, "radii": km / radius_km, "px": km / kpp}


def astronomy_engine_pos(body: str, t: datetime) -> F64:
    import astronomy  # type: ignore[import-not-found]

    v = astronomy.RotateVector(
        astronomy.Rotation_EQJ_ECL(),
        astronomy.HelioVector(
            getattr(astronomy.Body, body),
            astronomy.Time.Make(t.year, t.month, t.day, t.hour, t.minute, t.second),
        ),
    )
    return np.array([v.x, v.y, v.z]) * 149597870.7


def main() -> int:
    views = load_config()["views"]
    start = datetime(2026, 11, 27, tzinfo=UTC)
    dates = [start + timedelta(days=d) for d in (0, 10, 20, 30, 40)]  # across the table window
    hz = Horizons()
    rows: list[dict[str, Any]] = []
    print(f"{'body':<24}{'date':<12}{'km':>10}{'radii':>9}{'px (focus)':>12}")
    for name, (hid, ae, radius, view) in BODIES.items():
        tab = hz.vectors(hid, start, dates[-1], 86400)
        for d in dates:
            i = round((d - start).total_seconds() / 86400)
            r = offset_row(tab.pos[i] - astronomy_engine_pos(ae, d), radius, km_per_px(views, view))
            rows.append({"body": name, "date": d.strftime("%Y-%m-%d"), "view": view, **r})
            print(f"{name:<24}{d:%Y-%m-%d}  {r['km']:>10,.1f}{r['radii']:>9.4f}{r['px']:>12.3f}")
    Path("runs/craft/v1/frame_offset.json").write_text(json.dumps(rows, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
