# Craft tables (version 1)

Ephemeris tables for deep-space craft, read by the SatPOV v2 viewer in `portfolio-site`. Built from
NASA/JPL Horizons by `src/app/craft/`. Separate from the daily conjunction run: nothing here is
imported by it. Craft list and per-craft settings: `config/craft.json`.

**Credit (shown while the data is on screen): NASA/JPL Horizons On-Line Ephemeris System.**
Horizons' terms for redistributing this data are **unconfirmed**; this repo states no licence for it.

## What's in a build

```
craft/v1/
  manifest.json                      craft list + metadata, table files, coverage, credit (written last)
  tables/<slug>-<YYYYMMDD>.bin.gz    one table per craft; the date is the retrieval date
```

Tables are never overwritten: a new build on a new day makes new files, then a new manifest. The
viewer should read `manifest.json` (cached 5 minutes) and then the tables it names (immutable).
Locally the tree is `runs/craft/v1/`, which also holds `accuracy.json` (not uploaded).

## Table file (`CRFT`, version 1)

Gzip, then little-endian: a 32-byte header and six float64 columns.

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | magic `CRFT` |
| 4 | 2 | version u16 = 1 |
| 6 | 1 | bytes per value u8 = 8 (float64) |
| 8 | 4 | count u32 |
| 16 | 8 | t0 f64: unix seconds, UTC, of the first node |
| 24 | 8 | step f64: seconds between nodes |
| 32 | 6 x 8 x count | `x[count]`, `y`, `z` (km), `vx`, `vy`, `vz` (km/s) |

Position and velocity are **Sun-centred, ecliptic J2000 axes (ICRF-aligned)**, requested from
Horizons as `CENTER='500@10'`, `REF_PLANE=ECLIPTIC`, `REF_SYSTEM=ICRF`, `TIME_TYPE=UT`. Node `i` is
at `t0 + i * step`. Between nodes the viewer uses **cubic Hermite interpolation** on position and
velocity (`src/app/craft/interp.py` is the reference; a node's velocity multiplies `step`).

**float64, not float32.** Sun-centred coordinates reach 2.6e10 km (Voyagers). float32 values are
spaced about 2,000 km apart at that range and about 16 km apart at Mars' distance, nearly a whole
19 km pixel at Mars focus. float64 costs about 0.5 MB gzipped in total, under the 1 MB limit, so there
is no reason to risk it. (Not measured; this is arithmetic.)

Steps: 1 day by default; Parker 6 h; Solar Orbiter 6 h; Juno 30 min; MRO 15 min; BepiColombo
10 min. The window is 10 days back to 31 days ahead of the start of the run's UTC day.

## Manifest

`version`, `format_version`, `retrieved`, `window`, `source`, `encoding`, `min_ahead_days` (8),
`attribution` (`credit`, `terms_note`), `craft`: one entry per published craft with `name`, `slug`,
`horizons_id`, `agency`, `class`, `launch`, `home`, `description`, `status`, `status_date`,
`status_url`, `status_note`, `verification` (`verified` or `unverified`) and
`table` (`file`, `count`, `step_s`, `start`, `coverage_end`, `bytes`, `gz_bytes`, `sha256`), and
`dropped`: craft left out and why. A viewer must show `status` as unverified where
`verification` says so, and must treat a craft missing from `craft` as absent.

## Staleness (D4)

A craft whose table doesn't cover now through now + 8 days is dropped on its own and listed under
`dropped`; the others still publish. The builder prints every craft's coverage end. Horizons itself
can end early: SOHO's ephemeris ended 2026-12-14, so on 2026-12-07 it was dropped. A viewer should
also check `coverage_end` against the clock and hide a craft that has run out between builds.

## Accuracy (D3)

`make craft-accuracy` compares Hermite interpolation of each built table at every node midpoint
with Horizons queried at exactly those midpoints (the brief's hourly truth, except the 30 min and
15 min tables, whose midpoints aren't on the hour). Pass: max error at most 1 px at the closest
zoom where the craft is drawn. The scales (`config/craft.json`, `views`) are the builder's reading
of the viewer: a planet focus view is 3.6 planet radii across 640 px; "near-sun" is 0.1 AU across;
"whole-system" is 35 AU across; the L1/L2 craft are judged at Earth focus. **Confirm these against
the PR 6 rules**, which were not available to the builder. The control must fail: Parker with
daily steps (every 4th node of its 6 h table). Exit status is non-zero if any craft fails or the
control passes. Results: `docs/sessions/2026-12-07-craft-tables-stage-a.md`.

## Running it

Locally (no credentials; about a minute; one Horizons query at a time, 4 s apart, 503s retried with
backoff):

```bash
make craft-build          # runs/craft/v1/
make craft-accuracy       # must exit 0
make craft-upload-plan    # dry run, lists the files and headers
```

Rebuilding on the same UTC day reuses that day's table files (idempotent); change a craft's step and
the builder refuses to reuse its dated file rather than overwrite it.

**As a Fly job from the existing image** (not run or tested; the image already contains `src/` and
`config/`, so the builder is there, but `scripts/` is not): start a Machine, run the builder, copy
the tree out, then upload as for the stars:

```bash
fly machine run $IMAGE sleep 7200 --name craft-build --region sjc -a satellite-conjunction-screening
fly ssh console --machine <ID> -a satellite-conjunction-screening -C "python -m app.craft.build --out /tmp/craft/v1"
fly ssh console --machine <ID> -a satellite-conjunction-screening -C "python -m app.craft.accuracy --out /tmp/craft/v1"
fly ssh sftp shell --machine <ID> -a satellite-conjunction-screening     # put scripts/star_data/upload.py /tmp/upload.py
fly ssh console --machine <ID> -a satellite-conjunction-screening -C "python /tmp/upload.py put --src /tmp/craft/v1 --prefix craft/v1/ --go"
```

The upload script (`scripts/star_data/upload.py`) takes the `craft/` prefix: dated tables
`immutable`, `manifest.json` cached 5 minutes, manifest sent last, dated tables already in the
bucket left alone, `verify` checks the public manifest and every table's checksum, `delete`
rolls a prefix back. It touches nothing outside the prefix it is given. Bucket credentials exist
only inside the Fly app (same as the stars), so the real upload runs in a Machine.

## Suggested schedule

Weekly is enough for the 8-day rule only if each build covers 31 days ahead, which it does; weekly
builds leave about 3 weeks of cover if one is missed. Suggested: Mondays, with `make craft-accuracy`
as the gate before the upload. Max sets the schedule himself; nothing here is scheduled.

## Known limits

- Juno at 30 min is close to the limit (see the session note); a perijove at a different phase
  could fail the check, in which case use 15 min.
- BepiColombo will need finer steps again once MPO reaches its 2.3 h science orbit (April 2027).
- The Horizons terms for redistribution are unconfirmed.
