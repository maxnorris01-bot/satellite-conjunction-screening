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


---

# Round A2 (corrections after checkpoint A)

Why: Stage A's statuses came from search snippets, its zooms were guesses, Juno passed at 0.94 px,
and viewer planets (astronomy-engine) and craft (Horizons) could disagree.

## Statuses, from full official pages, checked 2026-12-07

| Craft | Status | Page date | Confirmed | Changed from A |
|---|---|---|---|---|
| Voyager 1 | carrier-only since 2026-11-14 (no science or engineering data; cause under investigation) | 2026-11-18 | yes | **yes** (was operating) |
| Voyager 2 | operating | 2026-08-04 | yes | no (date now the post's) |
| New Horizons | cruising | 2026-07-07 | yes (APL site unreadable) | no |
| Parker Solar Probe | operating | 2026-09-10 | yes (3 months old) | no |
| Solar Orbiter | operating | undated page, newest item 2026-11-25 | yes | no |
| Europa Clipper | cruising | 2026-12-03 | yes | no |
| JWST | operating ("Active Mission" label only) | undated page | yes | source changed to NASA |
| Juno | operating | 2026-11-03 | **no** | **now unconfirmed**: pages say Active/Current but still give a September 2025 end date; newest official item found 2026-01-27 |
| MRO | operating | 2026-09-03 | yes | **now confirmed** (NASA page "Active Mission", 2006 - ongoing); the HiRISE article is Dec 2025, not 2026 |
| BepiColombo | arriving (in Mercury orbit since 2026-11-21) | 2026-12-04 | yes | source now the 2026-12-04 ESA article |

SOHO is **removed** from the craft list (it was not in this round's list; its Horizons ephemeris
also ends 2026-12-14). `config/craft.json` now has `status_confirmed`, `page_date`, `checked`.
Pages were read in full by fetch agents; a few page dates are absent and noted as such.

## Accuracy at the viewer's real zooms (640 px view; px@1080 also shown)

| Craft | Step | Zoom (km/px) | Max km | P90 km | Max px | px@1080 |
|---|---|---|---|---|---|---|
| Voyager 1, 2, New Horizons | 1 d | free-camera (5,398) | 0.000 | 0.000 | 0.000 | 0.000 |
| Parker | 6 h | free-camera | 2,167.7 | 20.6 | 0.402 | 0.678 |
| Solar Orbiter | 1 h | free-camera | 893.7 | 0.000 | 0.166 | 0.279 |
| Europa Clipper | 1 h | free-camera | 2,109.4 | 0.000 | 0.391 | 0.659 |
| JWST | 1 d | free-camera | 0.061 | 0.060 | 0.000 | 0.000 |
| Juno (Jupiter-centred) | 15 min | jupiter-focus (223.4) | 25.0 | 0.000 | 0.112 | 0.189 |
| MRO (Mars-centred) | 15 min | mars-focus (10.6) | 4.95 | 4.92 | 0.466 | 0.787 |
| BepiColombo (Mercury-centred) | 10 min | mercury-focus (7.6) | 1.96 | 0.31 | 0.258 | 0.435 |
| **Control: Parker, daily** | 1 d | free-camera | 199,977 | 3,194 | **37.0** | |

At the real zooms the first run (Clipper at 1 d, Solar Orbiter at 6 h/2 h) failed or was marginal,
so Clipper is now 1 h (its Earth flyby is in the window) and Solar Orbiter 1 h (2 h left 0.62 px,
1.04 px at 1080). Juno at 15 min: 0.112 px, a margin of 0.89 px (was 0.94 px at 30 min).

## Frame offset: astronomy-engine vs Horizons (km; radii; px at the focus zoom)

Five dates, 2026-11-27 to 2027-01-06 (full table in `runs/craft/v1/frame_offset.json`):
Mercury 1,296-3,402 km (0.53-1.39 radii, 170-446 px); Mars 1,126-1,510 km (0.33-0.44 radii,
106-142 px); Jupiter 14,665-15,427 km (0.21 radii, 66-69 px); Earth 452-557 km (0.07-0.09 radii,
0.08-0.10 px at the free-camera limit); Earth-Moon barycentre the same as Earth.
**Decision: needed.** Every planet-focus offset is far above 1 px, so Juno, MRO and BepiColombo
have planet-centred tables. They replace the Sun-centred ones: having both is 1,308,235 B gzipped,
over the 1 MB cap. This is a deviation from "beside": say if you would rather keep both and raise
the cap.

## Sizes and coverage

Total **723,825 B gzipped** (cap 1 MB). All 10 craft cover to 2027-01-07T00:00Z, 31 days past the run.

## Tests

97 pass (existing 76 unchanged plus the craft tests, 5 added this round); ruff and mypy clean.


---

# Round A3 (after the real upload)

- **Uploaded 2026-12-07 UTC:** `craft/v1/` is live (10 dated tables + `manifest.json`, 11 files,
  723,825 B of tables + 12,140 B manifest). `upload.py verify` passed: manifest and all tables
  match, tables gzip and immutable, manifest `max-age=300`.
- **Image gap:** the deployed image (`5cd87d7`) has no `src/app/craft`, so the builder can't run in
  a Machine until `make fly-build` from a commit with it. The route used: build locally, tar, copy
  into a throwaway Machine, run `upload.py` there.
- **sftp:** no `put -R`, no `exit` (Ctrl-C); copy one tar. The same `put -R` error is in the
  2026-10-14 star session note (left unedited; noted in `docs/todo.md`).
- **AppleDouble:** macOS tar added `._*` stubs (21 files listed, not 11). Fix: `COPYFILE_DISABLE=1`
  in the doc, and `craft_plan` in `upload.py` now skips dotfiles and dot folders (the stars path is
  unchanged), with a test (failed before the guard, passes after).
- Tests: 98 pass (22 craft tests); ruff and mypy clean.
