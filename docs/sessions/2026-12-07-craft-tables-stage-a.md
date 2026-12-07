# 2026-12-07: craft tables, Stage A (SatPOV v2 PR 6)

Branch `feat/craft-tables`. Nothing is pushed, uploaded or merged. The viewer (Stage B) is not
started.

## What changed and why

Added a builder for deep-space craft ephemeris tables, separate from the daily pipeline (which is
untouched): `src/app/craft/` (Horizons client, binary table, Hermite, build, accuracy),
`config/craft.json` (11 craft, statuses, sources, per-craft step and judging view),
`docs/craft-tables.md`, `tests/test_craft_tables.py`, make targets, and `craft/` support in
`scripts/star_data/upload.py` (plan/put/verify/delete; the star behaviour is unchanged and its test
still passes). float64 columns, gzip, cubic Hermite between nodes.

Key decisions: float64 (float32 would be ~2,000 km coarse for the Voyagers and ~16 km at Mars);
truth for the accuracy check is queried at the exact node midpoints; the builder refuses to reuse a
dated table whose step differs from the config instead of overwriting it.

## Things you should know before relying on this

- **The Project docs were not on disk.** `claude/SatPOV_v2_PR6_Rules.md`, `..._Scope.md` and
  `..._Extrapolation_Results.md` do not exist in this repo or anywhere under ~/Desktop, ~/Documents
  or ~/Downloads. I worked from the prompt and the earlier PR briefs (the 35 AU whole-system view
  comes from `satpov-v2-pr2-brief.md`). The per-craft views and km/px (see craft-tables.md) are my
  reading, not the rules. Please check them.
- **Two steps differ from the brief's list.** First accuracy run (attempt 1): Solar Orbiter at a
  daily step reached 1.7 px at the near-sun view (its Venus flyby, 2026-12-24, is inside the
  window) and BepiColombo at 1 h reached 52.7 px at Mercury focus (75 h eccentric orbit). Fixed by
  moving Solar Orbiter to 6 h and BepiColombo to 10 min (BepiColombo was not in the brief's step
  list at all).
- **Juno passes by a thin margin**: 0.94 px (378 km) at its closest perijove in the window. Another
  week's perijove phase could fail; 15 min would fix it (+80 KB).
- **SOHO is dropped** by the staleness rule: Horizons' SOHO ephemeris ends 2026-12-14.
- **Statuses** came from web search results describing official agency pages; I did not read the
  full page text. Three are marked unverified (SOHO, Juno, MRO; see the list below). JWST's source
  is a July 2026 STScI newsletter. Horizons terms stay unconfirmed everywhere.

## Craft statuses (date, source)

| Craft | Status | Date | Source |
|---|---|---|---|
| Voyager 1 | operating | 2026-11-18 | science.nasa.gov/mission/voyager/voyager-1/ |
| Voyager 2 | operating | 2026-08 | science.nasa.gov/mission/voyager/where-are-voyager-1-and-voyager-2-now/ |
| New Horizons | cruising | 2026-06-23 | science.nasa.gov/missions/new-horizons/nasas-new-horizons-spacecraft-wakes-from-hibernation-in-good-health/ |
| Parker Solar Probe | operating | 2026-09-10 | science.nasa.gov/blogs/parker-solar-probe/2026/09/10/after-latest-swing-past-sun-nasas-parker-solar-probe-checks-in/ |
| Solar Orbiter | operating | 2026-09-20 | esa.int/missions/about-us/directorates/science/solar-orbiter |
| Europa Clipper | cruising | 2026-12-03 | science.nasa.gov/blogs/europa-clipper/2026/12/03/nasas-europa-clipper-successfully-completes-earth-gravity-assist/ |
| JWST | operating | 2026-07 | stsci.edu newsletter 2026 vol 43 issue 02 |
| SOHO | **unverified** | 2026-09-22 | soho.nascom.nasa.gov/soc/ (latest entry: out of safe mode; nothing later found) |
| Juno | **unverified** | 2026-11-22 | science.nasa.gov/mission/juno/ (page stale; only an APOD page says it is still orbiting) |
| MRO | **unverified** | 2026-10-07? | science.nasa.gov/mission/mars-reconnaissance-orbiter/ (no dated 2026 status; year of the HiRISE milestone unconfirmed) |
| BepiColombo | arriving | 2026-11-21 | esa.int/.../Latest_updates_BepiColombo_s_arrival_at_Mercury (Mercury orbit reached, safe mode during the burn, stable) |

## Sizes (gzipped, retrieval 2026-12-07)

Voyager 1 1,630 B; Voyager 2 1,651; New Horizons 1,739; Parker 7,756; Solar Orbiter 7,683;
Europa Clipper 2,031; JWST 2,010; Juno 80,311; MRO 166,792; BepiColombo 261,379. **Total
532,982 B (0.53 MB) for 10 craft**, under the 1 MB limit. SOHO dropped. (Exact per-file sizes are in
`runs/craft/v1/manifest.json`.)

## Accuracy (D3): `make craft-accuracy`, exits 0

| Craft | View (km/px) | Max km | P90 km | Max px | P90 px |
|---|---|---|---|---|---|
| Voyager 1, Voyager 2, New Horizons | whole-system (8.18e6) | 0.000 | 0.000 | 0.000 | 0.000 |
| Parker (6 h) | near-sun (23,375) | 2,167.7 | 20.6 | 0.093 | 0.001 |
| Solar Orbiter (6 h) | near-sun (23,375) | 4,271.3 | 0.004 | 0.183 | 0.000 |
| Europa Clipper | whole-system (8.18e6) | 23,787.9 | 6.9 | 0.003 | 0.000 |
| JWST | earth-focus (35.9) | 0.061 | 0.060 | 0.002 | 0.002 |
| Juno (30 min) | jupiter-focus (402.1) | 378.1 | 0.000 | 0.940 | 0.000 |
| MRO (15 min) | mars-focus (19.1) | 4.95 | 4.92 | 0.260 | 0.258 |
| BepiColombo (10 min) | mercury-focus (13.7) | 1.96 | 0.31 | 0.143 | 0.023 |
| **Control: Parker, daily steps** | near-sun (23,375) | 199,977 | 3,194 | **8.6** | 0.1 |

The control fails as required. The Voyagers' 0.000 is real: they are nearly straight-line.

## Tests and checks

`uv run pytest`: 93 passed (16 new, in `tests/test_craft_tables.py`; no network). `ruff check` and
`ruff format --check` clean; `mypy` clean. `make eval-fast` passes (the mock plumbing check; no
prompts or agent logic changed, so no live eval applies).

## Open questions

- Are the view scales right (see above)? Juno's 15 min vs 30 min?
- Should BepiColombo's description wait until after the 9-10 December orbiter separation?
- Fly: is a Machine-based build wanted, or is a local build plus the star-style upload enough? The
  Fly commands in `docs/craft-tables.md` have not been run.

## Next command

Review: `git diff main --stat`. Then, to upload (nothing has been):
`make craft-build && make craft-accuracy && make craft-upload-plan`, and the Machine-based `put` and
`verify` commands in `docs/craft-tables.md`.
