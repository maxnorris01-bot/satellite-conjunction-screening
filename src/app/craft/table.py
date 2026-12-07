"""Binary craft table: `CRFT` v1. Little-endian, 32-byte header, then six float64 columns.

    0  4  magic "CRFT"          4  2  version u16 = 1       6  1  itemsize u8 (8 = float64)
    7  1  reserved              8  4  count u32            12  4  reserved
   16  8  t0 f64 (unix seconds, UTC)                       24  8  step f64 (seconds)
   32     x[count], y[count], z[count], vx[count], vy[count], vz[count]
Sun-centred, ecliptic J2000 axes (ICRF-aligned), km and km/s. Stored gzipped.
"""

from __future__ import annotations

import gzip
import struct
from dataclasses import dataclass

import numpy as np

from app.craft.interp import F64

MAGIC = b"CRFT"
VERSION = 1
HEADER = struct.Struct("<4sHBBIIdd")  # 32 bytes


@dataclass(frozen=True)
class Table:
    t0: float
    step: float
    pos: F64  # (n, 3) km
    vel: F64  # (n, 3) km/s

    @property
    def count(self) -> int:
        return int(self.pos.shape[0])

    @property
    def t_end(self) -> float:
        return self.t0 + self.step * (self.count - 1)


def pack(table: Table) -> bytes:
    cols = np.concatenate([table.pos.T, table.vel.T]).astype("<f8")
    head = HEADER.pack(MAGIC, VERSION, 8, 0, table.count, 0, table.t0, table.step)
    return head + cols.tobytes()


def unpack(raw: bytes) -> Table:
    magic, version, itemsize, _, count, _, t0, step = HEADER.unpack_from(raw)
    if magic != MAGIC or version != VERSION or itemsize != 8:
        raise ValueError("not a CRFT v1 float64 table")
    cols = np.frombuffer(raw, dtype="<f8", count=6 * count, offset=HEADER.size).reshape(6, count)
    return Table(t0, step, cols[:3].T.copy(), cols[3:].T.copy())


def gzip_bytes(raw: bytes) -> bytes:
    """Deterministic gzip (no mtime), so rebuilding identical data gives identical bytes."""
    return gzip.compress(raw, compresslevel=9, mtime=0)
