"""JPL Horizons vector-table client: polite, retrying, one query at a time."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import numpy as np

from app.craft.table import Table

API = "https://ssd.jpl.nasa.gov/api/horizons.api"
PACE_S = 4.0
RETRIES = 5
_MONTHS = {m: i for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
_NO_EPH = re.compile(
    r"No ephemeris for target .*? (after|prior to) A\.D\. "
    r"(\d{4})-([A-Z]{3})-(\d\d) (\d\d):(\d\d):(\d\d)"
)


class NoCoverage(Exception):
    """Horizons has no ephemeris for the whole requested span; `limit` is the last/first date."""

    def __init__(self, kind: str, limit: datetime, message: str) -> None:
        super().__init__(message)
        self.kind = kind  # "after" (ends early) or "prior to" (starts late)
        self.limit = limit


def _stamp(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def parse_vectors(result: str, step: float) -> Table:
    """Parse a CSV vector table (VEC_TABLE=2, KM-S, UT times) into a Table."""
    if "$$SOE" not in result:
        m = _NO_EPH.search(result)
        if m:
            limit = datetime(
                int(m[2]), _MONTHS[m[3]], int(m[4]), int(m[5]), int(m[6]), int(m[7]), tzinfo=UTC
            )
            raise NoCoverage(m[1], limit, m.group(0))
        raise ValueError("Horizons reply has no data: " + result.strip()[-300:])
    rows = result.split("$$SOE")[1].split("$$EOE")[0].strip().splitlines()
    jd = np.array([float(r.split(",")[0]) for r in rows])
    vals = np.array([[float(x) for x in r.split(",")[2:8]] for r in rows])
    t = (jd - 2440587.5) * 86400.0
    t0 = float(round(t[0], 3))
    if len(t) > 1 and abs((t[1] - t[0]) - step) > 0.01:
        raise ValueError("Horizons step differs from the one requested")
    return Table(t0, step, vals[:, :3].copy(), vals[:, 3:].copy())


class Horizons:
    def __init__(
        self,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        pace_s: float = PACE_S,
    ) -> None:
        self.client = client or httpx.Client(timeout=90, headers={"User-Agent": "craft-tables/1"})
        self.sleep = sleep
        self.pace_s = pace_s
        self._last = False

    def vectors(
        self, hid: str, start: datetime, stop: datetime, step_s: int, centre: str = "500@10"
    ) -> Table:
        """Sun-centred ecliptic ICRF vectors from `start` to `stop` (UTC) every `step_s` seconds."""
        params = {
            "format": "json",
            "COMMAND": f"'{hid}'",
            "EPHEM_TYPE": "VECTORS",
            "CENTER": f"'{centre}'",
            "START_TIME": f"'{_stamp(start)}'",
            "STOP_TIME": f"'{_stamp(stop)}'",
            "STEP_SIZE": f"'{step_s // 60} m'",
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
        return parse_vectors(self._get(params), float(step_s))

    def _get(self, params: dict[str, str]) -> str:
        delay = 5.0
        for attempt in range(RETRIES):
            try:
                r = self.client.get(API, params=params)
            except httpx.TransportError:
                r = None
            if r is not None and r.status_code == 200:
                return str(r.json()["result"])
            if attempt == RETRIES - 1:
                raise RuntimeError(f"Horizons failed after {RETRIES} tries ({r and r.status_code})")
            self.sleep(delay)
            delay *= 2
        raise AssertionError("unreachable")

    def vectors_clamped(
        self, hid: str, start: datetime, stop: datetime, step_s: int, centre: str = "500@10"
    ) -> tuple[Table, datetime]:
        """Like `vectors`, but when Horizons' ephemeris ends before `stop`, retry once up to the
        last whole step it has. Returns the table and the stop actually used."""
        try:
            return self.vectors(hid, start, stop, step_s, centre), stop
        except NoCoverage as e:
            if e.kind != "after":
                raise
            span = (e.limit - start).total_seconds() - 120.0  # TDB vs UT margin
            k = int(span // step_s)
            stop2 = start + timedelta(seconds=k * step_s)
            return self.vectors(hid, start, stop2, step_s, centre), stop2
