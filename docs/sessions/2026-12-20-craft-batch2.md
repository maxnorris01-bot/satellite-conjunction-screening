# 2026-12-20: craft tables, batch 2 (B1a)

Branch `feat/craft-batch2` (from main at 5b7ea1c, PR #67). Nothing was uploaded or pushed.

## What changed and why

The ten craft tables from the first upload run out on 2027-01-07, so they are rebuilt here with a
date stamp of 2026-12-20, together with 18 more spacecraft and tables for 18 moons. All of it is
staged under `/tmp/batchB1a/stage` (mirroring the bucket) and packed in one tar for a single upload by
hand. Details, formats and the exact upload steps are in `docs/craft-tables-batch2.md`.

- `src/app/craft/batch2.py` (new; the first builder and its tests are unchanged): fetches a fine
  reference table per body from Horizons, picks the coarsest step that keeps cubic Hermite within
  0.8 px at the viewer's closest zoom, writes the same `CRFT` float64 tables, writes the moons as
  `MOON` v1 files (one per parent planet), and has `validate` (fresh Horizons at 20 random epochs per
  body), `control` (half the nodes must fail), `check` (round trip, manifest match, no junk files) and
  `stale` (days of coverage left) commands.
- `config/craft_batch2.json` (new craft, their statuses from official pages, the dropped list with
  reasons, re-checked statuses of the first ten), `config/moons.json`.
- `scripts/star_data/upload.py`: the `moons/` prefix is handled like `craft/` (the plan, `verify` of
  a moons manifest, `delete` guard). A small edit to existing code; the craft tests pass unchanged.
- Makefile targets `craft-batch2-refresh`, `-validate`, `-stale`, `-tar`.

## Decisions (see also the working notes)

- The brief wanted float32 "unless documented"; the existing tables are float64 for a documented
  reason, so batch 2 stays float64. Total craft tables are 1.86 MB gzipped (budget 3.5), each moon file
  at most 0.21 MB (budget 1.5), the upload about 2.4 MB (budget 6).
- 18 new craft, not 35: Horizons has no entry by name for Queqiao-2, Mio, Spektr-RG, Tianwen-2;
  seven more have Horizons coverage under 30 days; four have ended (Odyssey ended 2026-12-07, MAVEN
  lost 2025-12-06, Gaia retired 2025-03-27, Tianwen-1 and the MOM ephemerides stop years ago).
- Statuses are from the full text of official pages; where a page had no date or did not state the
  current state, the label stays but is marked not confirmed (five new craft, plus Juno).
- Voyager 1 changed: NASA's 2026-12-10 post says it resumed sending engineering data on 2026-12-08
  (no science data yet); BepiColombo is now at Mercury (MPO and Mio separated 2026-12-09).

## Numbers

Craft worst error against fresh Horizons at 20 random off-node epochs: 0.456 px (MRO), all others
below 0.5 px (gate 0.8); moons worst 0.403 px (Miranda). Control (every other node removed): 16 of 46
bodies fail the gate. Tests: 115 pass (the 98 earlier unchanged, 17 new), ruff and mypy clean. The mock
eval was not run: no prompt or agent logic changed.

## Things to flag before this merges

- Juno's table was first built Sun-centred by mistake (a lookup dict lacked Jupiter); the validation
  caught it (8e8 km), it was rebuilt and a test now checks every table's centre. The final tar is
  from the rebuilt tree.
- Psyche's Horizons ephemeris has a 26,600 km jump near 2027-01-05, so its table is 5-minute (428 KB).
- Hayabusa2's table follows Horizons, which may not carry JAXA's November retargeting yet.
- Horizons' redistribution terms are still unconfirmed.

## Next command

`git diff main --stat`, then follow the upload steps in `docs/craft-tables-batch2.md`
(`make craft-batch2-validate` first if the stage has been rebuilt).
