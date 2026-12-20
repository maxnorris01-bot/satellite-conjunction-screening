# Craft tables (version 1)

Ephemeris tables for deep-space craft, read by the SatPOV v2 viewer in `portfolio-site`. Built from
NASA/JPL Horizons by `src/app/craft/`. Separate from the daily conjunction run: nothing here is
imported by it. Craft list and per-craft settings: `config/craft.json`.

*Batch 2 (more craft, a refresh of these ten, and the moon tables): `docs/craft-tables-batch2.md`.*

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

Steps: 1 day by default; Parker 6 h; Solar Orbiter 1 h; Europa Clipper 1 h (its Earth flyby of
2026-12-03 is in the window); Juno 15 min; MRO 15 min; BepiColombo 10 min. The window is 10 days back to 31 days ahead of the start of the run's UTC day.

## Manifest

`version`, `format_version`, `retrieved`, `window`, `source`, `encoding`, `min_ahead_days` (8),
`attribution` (`credit`, `terms_note`), `craft`: one entry per published craft with `name`, `slug`,
`horizons_id`, `agency`, `class`, `launch`, `home`, `description`, `status`, `status_date`,
`status_url`, `page_date`, `checked`, `status_note`, `status_confirmed` (true or false) and
`table` / `table_centred` (`file`, `count`, `step_s`, `start`, `coverage_end`, `bytes`, `gz_bytes`,
`sha256`, `centre`), and
`dropped`: craft left out and why. A viewer shows a "status not confirmed" label where
`status_confirmed` is false, and must treat a craft missing from `craft` as absent.

## Planet-centred tables (Juno, MRO, BepiColombo)

The viewer's planets come from astronomy-engine and the craft from Horizons, and the two differ by
0.2 to 1.4 planet radii (Mercury 1,300-3,400 km, Mars 1,100-1,500 km, Jupiter ~15,000 km), hundreds
of pixels at planet focus. So the three orbiters have **`table_centred`**: the same format, but the
vectors are relative to the planet's centre (Horizons `500@599`, `500@499`, `500@199`; same
ecliptic ICRF axes). The viewer draws the craft at `planet position + interpolated vector`, which
keeps it on its planet whatever the planet source. These three have **no Sun-centred table**
(`sun_table: false`): both would be 1.31 MB gzipped, over the 1 MB cap. Measurements:
`runs/craft/v1/frame_offset.json`, from `uv run --with astronomy-engine python -m app.craft.frame_offset`.
Earth and the Earth-Moon barycentre differ by about 500 km (0.1 px at the free-camera limit), so
JWST needs nothing extra.

## Staleness (D4)

A craft whose table doesn't cover now through now + 8 days is dropped on its own and listed under
`dropped`; the others still publish. The builder prints every craft's coverage end. Horizons itself
can end early: SOHO's ephemeris ended 2026-12-14, so on 2026-12-07 it was dropped. A viewer should
also check `coverage_end` against the clock and hide a craft that has run out between builds.

## Accuracy (D3)

`make craft-accuracy` compares Hermite interpolation of each built table at every node midpoint
with Horizons queried at exactly those midpoints (the brief's hourly truth, except where the step
is finer than an hour). Pass: max error at most 1 px at the closest zoom where the craft is drawn,
with a 640 px view height; the report also prints the max in px for a 1080 px view. Scales are read
from `portfolio-site/src/satpov2/` (read-only) and recorded in `config/craft.json` `views`:

- **free-camera** (every heliocentric craft and JWST): `camera.ts` `LIMITS.minDist` = 0.02 AU with
  `VFOV_DEG` = 60, so 2 tan 30 x 0.02 AU / 640 px = 5,398 km/px.
- **planet focus** (Juno, MRO, BepiColombo): `mount.ts:115` `zoomClamp` with `camera.ts:95`
  `zoomInLimit`: the disc fills the view height, so one pixel is radius / 320 (radii from
  `world.ts` `PLANET_RADIUS_KM`): Jupiter 223.4 km, Mars 10.6 km, Mercury 7.6 km.

Control that must fail: Parker with daily steps (every 4th node of its 6 h table). Exit status is
non-zero if any craft fails or the control passes. Results:
`docs/sessions/2026-12-07-craft-tables-stage-a.md`.

## Running it

Locally (no credentials; about a minute; one Horizons query at a time, 4 s apart, 503s retried with
backoff):

```bash
make craft-build          # runs/craft/v1/
make craft-accuracy       # must exit 0
make craft-upload-plan    # dry run, lists the files and headers (the plan sends nothing)
```

Rebuilding on the same UTC day reuses that day's table files (idempotent); change a craft's step and
the builder refuses to reuse its dated file rather than overwrite it.

**Uploading (the route used on 2026-12-07).** The deployed image (tag `5cd87d7`) predates
`src/app/craft`, so the builder can **not** run in a Machine from it. Running the builder in a
Machine works only after `make fly-build` from a commit that has the craft code (then
`python -m app.craft.build --out /tmp/craft/v1` and `python -m app.craft.accuracy` run there).
What was actually done: build locally, copy the tree into a throwaway Machine, upload from there.

```bash
make craft-build && make craft-accuracy
COPYFILE_DISABLE=1 tar cf /tmp/craft-v1.tar -C runs/craft/v1 manifest.json tables
fly machine run $IMAGE sleep 7200 --name craft-upload --region sjc -a satellite-conjunction-screening
fly ssh sftp shell --machine <ID> -a satellite-conjunction-screening
#   sftp> put /tmp/craft-v1.tar /tmp/craft-v1.tar
#   sftp> put scripts/star_data/upload.py /tmp/upload.py
#   (the sftp shell has no `put -R` and no `exit`: copy ONE tar file, leave with Ctrl-C)
fly ssh console --machine <ID> -a satellite-conjunction-screening \
  -C "sh -c 'mkdir -p /tmp/craft/v1 && tar xf /tmp/craft-v1.tar -C /tmp/craft/v1'"
fly ssh console --machine <ID> -a satellite-conjunction-screening \
  -C "python /tmp/upload.py put --src /tmp/craft/v1 --prefix craft/v1/"   # dry run: must say 11 files
fly ssh console --machine <ID> -a satellite-conjunction-screening \
  -C "python /tmp/upload.py put --src /tmp/craft/v1 --prefix craft/v1/ --go"
uv run python scripts/star_data/upload.py verify --src runs/craft/v1 --prefix craft/v1/   # from the Mac
fly machine destroy <ID> --force -a satellite-conjunction-screening
```

`COPYFILE_DISABLE=1` matters: macOS `tar` otherwise adds `._*` AppleDouble stubs, and the first dry
run listed 21 files instead of 11. The plan now also skips dotfiles, but check the dry run says 11
files before `--go`.

**First upload, 2026-12-07 UTC:** live at `craft/v1/`: 10 dated tables (`*-20261207.bin.gz`) plus
`manifest.json`, 11 files, 723,825 B of tables and 12,140 B of manifest. `verify` passed: manifest
and all tables match, tables gzip and immutable, manifest `max-age=300`.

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

- Solar Orbiter (Venus flyby 2026-12-24) and Europa Clipper (Earth flyby 2026-12-03) need 1 h
  steps only while a flyby is in the window; the accuracy check is the gate on every build.
- BepiColombo will need finer steps again once MPO reaches its 2.3 h science orbit (April 2027).
- The Horizons terms for redistribution are unconfirmed.
