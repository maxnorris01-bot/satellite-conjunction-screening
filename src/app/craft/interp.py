"""Cubic Hermite interpolation of a position/velocity table (what the viewer does per frame)."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

F64 = NDArray[np.float64]


def hermite(t: float, t0: float, step: float, pos: F64, vel: F64) -> F64:
    """Position (km) at time `t` from nodes at `t0 + i*step` (s), positions (n,3) km, velocities
    (n,3) km/s. `t` must lie inside the table."""
    n = pos.shape[0]
    u = (t - t0) / step
    i = int(np.floor(u))
    if u < 0 or u > n - 1:
        raise ValueError("time outside the table")
    if i >= n - 1:
        i = n - 2
    s = u - i
    s2, s3 = s * s, s * s * s
    h00 = 2 * s3 - 3 * s2 + 1
    h10 = s3 - 2 * s2 + s
    h01 = -2 * s3 + 3 * s2
    h11 = s3 - s2
    out: F64 = h00 * pos[i] + h10 * step * vel[i] + h01 * pos[i + 1] + h11 * step * vel[i + 1]
    return out


def midpoint_errors(pos: F64, vel: F64, step: float, truth: F64) -> F64:
    """Distance (km) between the Hermite midpoint of every node interval and `truth` (n-1, 3)."""
    mid = 0.5 * (pos[:-1] + pos[1:]) + 0.125 * step * (vel[:-1] - vel[1:])
    return np.asarray(np.linalg.norm(mid - truth, axis=1), dtype=np.float64)
