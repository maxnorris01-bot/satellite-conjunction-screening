"""D3 accuracy: Hermite interpolation of each built table vs Horizons at every node midpoint.

    python -m app.craft.accuracy --out runs/craft/v1

Truth is queried at exactly the node midpoints (for the 30 min and 15 min craft these are not on
an hourly grid). The error must be at most 1 px at the closest zoom where the craft is drawn
(config/craft.json "views"). The control, Parker with daily steps (every 4th node of its 6 h table,
truth = the 6 h table's own Horizons node at the middle), must fail.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from app.craft.build import load_config
from app.craft.horizons import Horizons
from app.craft.interp import F64, midpoint_errors
from app.craft.table import Table, unpack

CENTRES = [(c["slug"], c["centre"]["id"]) for c in load_config()["craft"] if c.get("centre")]


def km_per_px(views: dict[str, Any], view: str) -> float:
    return float(views[view]["km_per_px"])


def stats(err_km: F64, kpp: float, alt: float = 1.0) -> dict[str, float]:
    return {
        "max_km": float(err_km.max()),
        "p90_km": float(np.percentile(err_km, 90)),
        "max_px": float(err_km.max() / kpp),
        "p90_px": float(np.percentile(err_km, 90) / kpp),
        "km_per_px": kpp,
        "max_px_alt": float(err_km.max() / kpp * alt),
    }


def truth_at_midpoints(hz: Horizons, hid: str, table: Table, centre: str = "500@10") -> F64:
    t = datetime.fromtimestamp(table.t0 + table.step / 2, UTC)
    t_stop = datetime.fromtimestamp(table.t_end - table.step / 2, UTC)
    truth = hz.vectors(hid, t, t_stop, int(table.step), centre)
    if truth.count != table.count - 1:
        raise ValueError(f"truth has {truth.count} rows, expected {table.count - 1}")
    return truth.pos


def subsample(table: Table, k: int) -> tuple[Table, F64]:
    """Every k-th node as a coarser table (k even), and the original table's nodes at the middle
    of each coarse interval, which are exact Horizons values."""
    sub = Table(table.t0, table.step * k, table.pos[::k].copy(), table.vel[::k].copy())
    n = sub.count - 1
    mid = table.pos[k // 2 :: k][:n]
    return sub, mid


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", default="runs/craft/v1")
    a = p.parse_args(argv)
    out = Path(a.out)
    manifest = json.loads((out / "manifest.json").read_text())
    cfg = load_config()
    views = cfg["views"]
    alt = float(views["alt_view_h_px"]) / float(views["view_h_px"])
    view_of = {c["slug"]: c["view"] for c in cfg["craft"]}
    hz = Horizons()
    rows: list[dict[str, Any]] = []
    control: dict[str, Any] | None = None
    print(
        f"{'craft':<28}{'view':<14}{'km/px':>10}{'max km':>12}{'p90 km':>12}"
        f"{'max px':>9}{'p90 px':>9}{'px@1080':>9}  "
    )
    for e, key in [(e, k) for e in manifest["craft"] for k in ("table", "table_centred") if k in e]:
        table = unpack(gzip.decompress((out / e[key]["file"]).read_bytes()))
        kpp = km_per_px(views, view_of[e["slug"]])
        centre = "500@10" if key == "table" else "500@" + dict(CENTRES)[e["slug"]]
        truth = truth_at_midpoints(hz, e["horizons_id"], table, centre)
        s = stats(midpoint_errors(table.pos, table.vel, table.step, truth), kpp, alt)
        row = {
            "slug": e["slug"],
            "name": e["name"] + ("" if key == "table" else f" ({e[key]['centre']}-centred)"),
            "view": view_of[e["slug"]],
            "step_s": e[key]["step_s"],
            **s,
            "pass": s["max_px"] <= 1.0,
        }
        rows.append(row)
        print(
            f"{row['name']:<28}{row['view']:<14}{kpp:>10,.1f}{s['max_km']:>12,.3f}"
            f"{s['p90_km']:>12,.3f}{s['max_px']:>9.3f}{s['p90_px']:>9.3f}{s['max_px_alt']:>9.3f}  "
            + ("PASS" if row["pass"] else "FAIL")
        )
        if e["slug"] == "parker-solar-probe" and key == "table":
            sub, mid = subsample(table, 4)
            cs = stats(
                midpoint_errors(sub.pos, sub.vel, sub.step, mid),
                km_per_px(views, view_of[e["slug"]]),
            )
            control = {
                "slug": e["slug"],
                "step_s": int(sub.step),
                **cs,
                "failed_as_required": cs["max_px"] > 1.0,
            }
    if control:
        print(
            f"CONTROL Parker daily steps: max {control['max_km']:,.0f} km = "
            f"{control['max_px']:.1f} px, "
            f"p90 {control['p90_km']:,.0f} km = {control['p90_px']:.1f} px -> "
            + (
                "FAILS as required"
                if control["failed_as_required"]
                else "DID NOT FAIL: the check cannot see the problem"
            )
        )
    (out / "accuracy.json").write_text(
        json.dumps({"rows": rows, "control": control}, indent=1) + "\n"
    )
    ok = all(r["pass"] for r in rows) and bool(control and control["failed_as_required"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
