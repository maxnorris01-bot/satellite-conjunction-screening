# Craft tables, batch 2 (B1a): more craft, the first ten refreshed, and the moons

Built from NASA/JPL Horizons by `src/app/craft/batch2.py` (additions only; the first builder in
`build.py` and its tests are unchanged). Read `docs/craft-tables.md` first: the file format, the
Hermite rule and the staleness idea are the same. **Credit while the data is on screen:
NASA/JPL Horizons On-Line Ephemeris System. Horizons' terms for redistributing this data are
unconfirmed; this repo states no licence for it.**

## What a build makes

```
<stage>/craft/v1/manifest.json                      28 craft (the first ten, refreshed, and 18 new), the dropped list
<stage>/craft/v1/tables/<slug>[-<centre>]-<YYYYMMDD>.bin.gz
<stage>/moons/v1/manifest.json                      4 parent planets, 18 moons
<stage>/moons/v1/tables/<planet>-<YYYYMMDD>.bin.gz  one file per parent
```

The date in a name is the UTC day of the build. Old table files stay in the bucket; a new build
writes new files and a new manifest (the bucket upload never overwrites a dated table).

## Formats

- **Craft tables: unchanged `CRFT` v1, float64.** The brief said float32 "unless there is a
  documented reason"; there is one (`docs/craft-tables.md`): Sun-centred float32 values are about
  2,000 km apart at Voyager range. The whole batch is far inside the size budget in float64, so
  nothing was changed. Planet-centred tables (Mars, Mercury, Jupiter) and, new in this batch,
  **Moon-centred tables** use the same file with `table_centred` in the manifest and
  `centre: "Moon"`.
- **Moon tables: `MOON` v1** (new), one file per parent planet. 32-byte header (magic `MOON`,
  version u16 = 1, itemsize u8 = 8, nbodies u8, count u32, reserved u32, t0 f64 = unix seconds UTC,
  step f64 = seconds), then for each moon in the manifest's `moons` order six float64 columns
  `x[count] y z vx vy vz` (km, km/s). Planet-centred, ecliptic J2000 with ICRF axes. All moons of a
  parent share one step (the finest any of them needs). Cubic Hermite between nodes, as for craft;
  the viewer draws a moon at `planet position + interpolated vector`.
  Reader and writer: `pack_moons` / `unpack_moons` in `batch2.py`.
- **Manifests, additive.** `craft/v1/manifest.json` keeps every field the first one had (the tests
  check this) and adds: top-level `batch` (`number`, `gate_px`, `new_craft_min_ahead_days`); per
  table `gate` (`tol_px`, `km_per_px`, `worst_px`, `tried`: the steps tried coarse to fine);
  per craft `horizons_note` where Horizons names the craft oddly. `table_centred.centre` may now be
  `"Moon"`. `moons/v1/manifest.json` is new: `parents[]` with `parent`, `centre_id`, `radius_km`,
  `file`, `count`, `step_s`, `start`, `coverage_end`, `bytes`, `gz_bytes`, `sha256`, `gate`,
  `moons[]` (`name`, `id`, `index`, `needed_step_s`).

## How a step is chosen (the 0.8 px gate)

Per body and frame, one fine reference table is fetched from Horizons (5 minutes; 1 minute if
5 minutes is not fine enough), then the ladder 1 day, 12 h, 6 h, 4 h, 3 h, 2 h, 1 h, 30 min,
15 min, 10 min, 5 min, 2 min, 1 min is tried from the coarse end. A step is a subsample of the
reference (every node is a Horizons value) and passes when its cubic Hermite curve stays within
**0.8 px** of the reference at 3 points in every interval, at the viewer's closest zoom:

- heliocentric craft, L1/L2 craft: the free camera, 5,398 km/px (`config/craft.json` "views");
- planet-centred craft: the planet fills the view height, radius / 320 px (Mars 10.6 km/px,
  Mercury 7.6, Jupiter 223.4);
- Moon-centred craft: the same rule with the Moon's radius, 1,737.4 km / 320 = 5.43 km/px;
- moons: the parent planet's closest zoom, radius / 320 (Mars 10.6, Saturn 188.3, Uranus 79.9,
  Neptune 77.4 km/px).

The window is 10 days back to 31 days ahead of the UTC day of the run; a **new** craft needs
Horizons coverage to at least 30 days ahead and 7 days back, the refreshed first ten keep the old
8-day rule. The reference is a proxy for truth, so the real check is separate: `validate` queries
Horizons afresh at 20 random off-node epochs per body and reports the worst error (table below).

## Results of the 2026-12-20 build

### Craft

| Craft | Horizons id | Centre | Class | Step | gz bytes | Worst error px (km), 20 fresh epochs | Coverage end | Status | Status source (page date) |
|---|---|---|---|---|---|---|---|---|---|
| Voyager 1 | -31 | Sun | interstellar probe | 86400 s | 1,622 | 0.000 (0.6 km) | 2027-01-20 | engineering data only | https://science.nasa.gov/blogs/voyager/2026/12/10/nasas-voyager-1-sending-data-to-earth-again/ (2026-12-10, checked 2026-12-19) |
| Voyager 2 | -32 | Sun | interstellar probe | 86400 s | 1,653 | 0.000 (0.6 km) | 2027-01-20 | operating | https://science.nasa.gov/blogs/voyager/2026/08/04/nasa-engineers-help-prolong-voyager-2s-science-mission/ (2026-08-04, checked 2026-12-19) |
| New Horizons | -98 | Sun | Kuiper Belt probe | 86400 s | 1,742 | 0.000 (0.6 km) | 2027-01-20 | cruising | https://science.nasa.gov/missions/new-horizons/nasas-new-horizons-spacecraft-wakes-from-hibernation-in-good-health/ (2026-07-07, checked 2026-12-19) |
| Parker Solar Probe | -96 | Sun | solar probe | 86400 s | 2,049 | 0.005 (25.9 km) | 2027-01-20 | operating | https://science.nasa.gov/blogs/parker-solar-probe/2026/12/09/nasas-parker-solar-probe-marks-30th-solar-encounter/ (2026-12-09, checked 2026-12-19) |
| Solar Orbiter | -144 | Sun | solar orbiter | 21600 s | 7,703 | 0.000 (1.3 km) | 2027-01-20 | operating | https://www.cosmos.esa.int/web/solar-orbiter (undated (newest item 2026-11-25), checked 2026-12-19) |
| Europa Clipper | -159 | Sun | outer-planet orbiter | 86400 s | 2,029 | 0.000 (1.3 km) | 2027-01-20 | cruising | https://science.nasa.gov/blogs/europa-clipper/2026/12/03/nasas-europa-clipper-successfully-completes-earth-gravity-assist/ (2026-12-03, checked 2026-12-19) |
| James Webb Space Telescope | -170 | Sun | space telescope | 86400 s | 2,022 | 0.044 (235.1 km) | 2027-01-20 | operating | https://science.nasa.gov/mission/webb/ (2026-12-18, checked 2026-12-19) |
| Juno | -61 | Jupiter | outer-planet orbiter | 900 s | 178,654 | 0.002 (0.4 km) | 2027-01-20 | operating (not confirmed) | https://science.nasa.gov/mission/juno/ (2026-11-03, checked 2026-12-19) |
| Mars Reconnaissance Orbiter | -74 | Mars | planetary orbiter | 900 s | 111,920 | 0.456 (4.8 km) | 2027-01-04 | operating | https://science.nasa.gov/mission/mars-reconnaissance-orbiter/ (2026-09-03, checked 2026-12-19) |
| BepiColombo | -121 | Mercury | planetary orbiter | 600 s | 262,163 | 0.133 (1.0 km) | 2027-01-20 | arrived | https://www.esa.int/missions/about-us/directorates/science/bepicolombo (2026-12-10, checked 2026-12-19) |
| Mars Express | -41 | Mars | planetary orbiter | 600 s | 270,673 | 0.161 (1.7 km) | 2027-01-20 | operating (not confirmed) | https://www.esa.int/articles/about-us/directorates/science/mars-express-factsheet (undated, checked 2026-12-19) |
| ExoMars Trace Gas Orbiter | -143 | Mars | planetary orbiter | 900 s | 181,567 | 0.382 (4.1 km) | 2027-01-20 | operating | https://explorationscience.esa.int/esa-appoints-new-scientists-to-support-exomars-trace-gas-orbiter-mission/ (2026-10-20, checked 2026-12-19) |
| Hope (Emirates Mars Mission) | -62 | Mars | planetary orbiter | 7200 s | 22,873 | 0.277 (2.9 km) | 2027-01-20 | operating (not confirmed) | https://space.gov.ae/en/projects-and-initiatives/space-exploration/emirates-mars-mission (undated, checked 2026-12-19) |
| ESCAPADE | -9901495 | Sun | deep-space probe | 86400 s | 2,010 | 0.000 (1.3 km) | 2027-01-20 | cruising | https://science.nasa.gov/mission/escapade/ (2026-11-10, checked 2026-12-19) |
| Lunar Reconnaissance Orbiter | -85 | Moon | planetary orbiter | 900 s | 180,558 | 0.377 (2.0 km) | 2027-01-20 | operating | https://science.nasa.gov/mission/lro/ (2026-10-27, checked 2026-12-19) |
| Danuri (KPLO) | -155 | Moon | planetary orbiter | 900 s | 178,893 | 0.427 (2.3 km) | 2027-01-20 | operating (not confirmed) | https://www.kari.re.kr/eng/ (undated (footer: 2025), checked 2026-12-19) |
| Wind | -8 | Sun | solar probe | 86400 s | 2,011 | 0.000 (1.3 km) | 2027-01-20 | operating | https://wind.nasa.gov/ (2026-04, checked 2026-12-19) |
| ACE | -92 | Sun | solar probe | 86400 s | 2,028 | 0.000 (1.2 km) | 2027-01-20 | operating | https://science.nasa.gov/mission/ace/ (2026-11-10, checked 2026-12-19) |
| Aditya-L1 | -156 | Sun | solar probe | 86400 s | 2,021 | 0.000 (1.2 km) | 2027-01-20 | operating (not confirmed) | https://www.isro.gov.in/Coronagraphs_India_Aditya_L1_Europe_Proba_3.html (2026-10-15, checked 2026-12-19) |
| SOLAR-1 (SWFO-L1) | -231 | Sun | solar probe | 86400 s | 2,024 | 0.006 (32.2 km) | 2027-01-20 | operating | https://www.ospo.noaa.gov/operations/swfo/status.html (2026-12-13, checked 2026-12-19) |
| Euclid | -680 | Sun | space telescope | 86400 s | 2,023 | 0.000 (1.1 km) | 2027-01-20 | operating | https://www.esa.int/missions/about-us/directorates/science/euclid (2026-10-19, checked 2026-12-19) |
| Nancy Grace Roman Space Telescope | -211 | Sun | space telescope | 86400 s | 2,027 | 0.000 (1.2 km) | 2027-01-20 | commissioning | https://science.nasa.gov/mission/roman-space-telescope/ (2026-12-17, checked 2026-12-19) |
| STEREO-A | -234 | Sun | solar probe | 86400 s | 2,014 | 0.000 (1.3 km) | 2027-01-20 | operating | https://science.nasa.gov/mission/stereo/ (2026-12-17, checked 2026-12-19) |
| Lucy | -49 | Sun | deep-space probe | 86400 s | 1,978 | 0.000 (0.4 km) | 2027-01-20 | cruising (not confirmed) | https://science.nasa.gov/mission/lucy/ (2026-09-08, checked 2026-12-19) |
| Psyche | -255 | Sun | deep-space probe | 300 s | 427,760 | 0.000 (0.9 km) | 2027-01-20 | cruising | https://science.nasa.gov/mission/psyche/ (2026-11-03, checked 2026-12-19) |
| OSIRIS-APEX | -64 | Sun | deep-space probe | 86400 s | 1,962 | 0.000 (1.5 km) | 2027-01-20 | cruising | https://science.nasa.gov/mission/osiris-apex/ (2026-12-16, checked 2026-12-19) |
| Hayabusa2 | -37 | Sun | deep-space probe | 86400 s | 2,046 | 0.000 (1.0 km) | 2027-01-20 | cruising | https://www.hayabusa2.jaxa.jp/news/status/ (2026-12-08, checked 2026-12-19) |
| Juice | -28 | Sun | deep-space probe | 86400 s | 1,967 | 0.000 (1.5 km) | 2027-01-20 | cruising | https://www.esa.int/missions/about-us/directorates/science/juice (2026-09-28, checked 2026-12-19) |

### Dropped

| Slug | Name | Reason |
|---|---|---|
| mars-odyssey | 2001 Mars Odyssey | status ended: NASA's Odyssey page (last updated 2026-12-18) says the orbiter reached its end of mission on 2026-12-07. |
| maven | MAVEN | status ended: NASA's MAVEN page (2026-12-10) says the mission ended after loss of signal on 2025-12-06; a review board found it not recoverable. Horizons' ephemeris also ends 2026-03-01. |
| gaia | Gaia | status ended: ESA retired Gaia on 2025-03-27 (COSMOS: spacecraft passivation). Horizons still carries its trajectory. |
| tianwen-1 | Tianwen-1 | Horizons' ephemeris for it ends 2021-02-10. |
| mars-orbiter-mission | Mars Orbiter Mission | Horizons' ephemeris ends 2022-11-26 and the mission is over. |
| capstone | CAPSTONE | Horizons' ephemeris ends 2026-08-14. |
| mmx | MMX | Horizons' ephemeris ends 2027-01-15, less than 30 days after the 2026-12-19 build. |
| chandrayaan-2 | Chandrayaan-2 orbiter | Horizons' ephemeris ends 2027-01-16, less than 30 days after the 2026-12-19 build. |
| artemis-p1 | ARTEMIS P1 (THEMIS-B) | Horizons' ephemeris ends 2027-01-06, less than 30 days after the build. |
| artemis-p2 | ARTEMIS P2 (THEMIS-C) | Horizons' ephemeris ends 2027-01-06, less than 30 days after the build. |
| imap | IMAP | Horizons' ephemeris ends 2027-01-03, less than 30 days after the build. |
| dscovr | DSCOVR | Horizons' ephemeris ends 2027-01-03, less than 30 days after the build. |
| hera | Hera | Horizons' ephemeris ends 2027-01-12, less than 30 days after the build. |
| lunar-flashlight | Lunar Flashlight | no readable official status page (NASA's page returned no mission text), so a status could not be recorded. |
| mio | Mio (BepiColombo's second orbiter) | no ephemeris: Horizons carries only 'MPO-BepiColombo' (-121); Mio separated on 2026-12-09 and has no entry of its own (lookup for Mio, MMO, MIO returned nothing). |
| queqiao-2 | Queqiao-2 | no Horizons entry found by name (lookups for 'Queqiao', 'Queqiao-2' returned nothing). |
| spektr-rg | Spektr-RG | no Horizons entry found by name (lookups for 'Spektr-RG', 'SRG', 'Spectrum-RG' returned nothing). |
| tianwen-2 | Tianwen-2 | no Horizons entry found by name (lookups for 'Tianwen-2', 'Tianwen' returned nothing). |
| escapade-blue-gold | ESCAPADE Blue and Gold (separately) | Horizons has a single 'EscaPADE STAGE' entry for the pair; listed once as ESCAPADE. |

### Moons

| Moon | Parent | Step used (own need) | File gz bytes | Worst error px (km), 20 fresh epochs |
|---|---|---|---|---|
| Phobos | Mars | 1800 s (needs 1800 s) | 180,687 (whole Mars file) | 0.071 (0.8 km) |
| Deimos | Mars | 1800 s (needs 7200 s) | 180,687 (whole Mars file) | 0.005 (0.1 km) |
| Mimas | Saturn | 7200 s (needs 7200 s) | 206,340 (whole Saturn file) | 0.259 (48.8 km) |
| Enceladus | Saturn | 7200 s (needs 10800 s) | 206,340 (whole Saturn file) | 0.071 (13.4 km) |
| Tethys | Saturn | 7200 s (needs 14400 s) | 206,340 (whole Saturn file) | 0.024 (4.5 km) |
| Dione | Saturn | 7200 s (needs 21600 s) | 206,340 (whole Saturn file) | 0.007 (1.4 km) |
| Rhea | Saturn | 7200 s (needs 21600 s) | 206,340 (whole Saturn file) | 0.002 (0.4 km) |
| Titan | Saturn | 7200 s (needs 86400 s) | 206,340 (whole Saturn file) | 0.001 (0.2 km) |
| Hyperion | Saturn | 7200 s (needs 86400 s) | 206,340 (whole Saturn file) | 0.001 (0.2 km) |
| Iapetus | Saturn | 7200 s (needs 86400 s) | 206,340 (whole Saturn file) | 0.001 (0.1 km) |
| Phoebe | Saturn | 7200 s (needs 86400 s) | 206,340 (whole Saturn file) | 0.000 (0.1 km) |
| Miranda | Uranus | 10800 s (needs 10800 s) | 76,884 (whole Uranus file) | 0.403 (32.2 km) |
| Ariel | Uranus | 10800 s (needs 14400 s) | 76,884 (whole Uranus file) | 0.059 (4.7 km) |
| Umbriel | Uranus | 10800 s (needs 21600 s) | 76,884 (whole Uranus file) | 0.011 (0.9 km) |
| Titania | Uranus | 10800 s (needs 43200 s) | 76,884 (whole Uranus file) | 0.002 (0.2 km) |
| Oberon | Uranus | 10800 s (needs 43200 s) | 76,884 (whole Uranus file) | 0.002 (0.1 km) |
| Triton | Neptune | 7200 s (needs 21600 s) | 45,762 (whole Neptune file) | 0.002 (0.2 km) |
| Proteus | Neptune | 7200 s (needs 7200 s) | 45,762 (whole Neptune file) | 0.187 (14.5 km) |

Craft tables 1,857,992 B gz; moon files 509,673 B gz; manifests 51,214 + 5,939 B; total upload ~2,424,818 B


## Control

`python -m app.craft.batch2 control --stage <stage>` removes every other node from each table and
measures it against the full table: the last line is `CONTROL: 16 of 46 bodies fail the 0.8 px gate with half the nodes`; the worst five were:

```
Mars Reconnaissance Orbiter        every other node (step   1800 s):     7.174 px
Danuri (KPLO)                      every other node (step   1800 s):     6.988 px
Miranda                            every other node (step  21600 s):     6.396 px
Lunar Reconnaissance Orbiter       every other node (step   1800 s):     6.324 px
ExoMars Trace Gas Orbiter          every other node (step   1800 s):     6.044 px
```

## Notes on single bodies

- **Psyche** got 5-minute steps (428 KB): Horizons' ephemeris for it has a 26,600 km jump in
  position near 2027-01-05 00:40 UTC (a splice between two trajectory segments), so no coarser
  step can follow it; the table follows the data, jump included.
- **Parker** and **Europa Clipper** got daily steps this time because the window holds no close
  Sun pass and no flyby (Parker's next perihelion is about 2027-02-27); the gate picks again on
  every build. Solar Orbiter (6 h) has the Venus flyby of 2026-12-24 in the window.
- **BepiColombo** is MPO's trajectory (`-121`); Mio has no entry of its own in Horizons.
- **ESCAPADE** is one Horizons entry for the Blue and Gold pair.
- **Hayabusa2**: JAXA retargeted to asteroid 2015 BM510 (flyby April 2028) after the 2026-08 ion
  engine failure; Horizons' trajectory may not carry the new plan yet.

## Upload (Max does this by hand; one bucket upload of one tar)

The deployed image (tag `5cd87d7`) predates the builder, but the upload script is in it as of the
first craft upload, **without** the `moons/` prefix (added in this batch). So copy the new
`scripts/star_data/upload.py` into the Machine as before; **`make fly-build` is not needed**, the
builder runs locally.

```bash
cd ~/Desktop/Projects/satellite-conjunction-screening
git checkout feat/craft-batch2            # or main once merged
make craft-batch2-refresh                 # rebuild everything into /tmp/batchB1a/stage (10 to 30 minutes: one Horizons query at a time)
make craft-batch2-validate                # fresh Horizons at 20 random epochs per body; exit 0 = all within 0.8 px
make craft-batch2-tar                     # COPYFILE_DISABLE=1 tar cf /tmp/batchB1a/craft-batch2.tar -C STAGE craft moons
tar tf /tmp/batchB1a/craft-batch2.tar | grep -c '\.bin\.gz'   # 32 tables (28 craft, 4 moon files)

IMAGE=registry.fly.io/satellite-conjunction-screening:5cd87d7   # the deployed image, as on 2026-12-07
fly machine run $IMAGE sleep 7200 --name craft-upload --region sjc -a satellite-conjunction-screening
fly ssh sftp shell --machine <ID> -a satellite-conjunction-screening
#   sftp> put /tmp/batchB1a/craft-batch2.tar /tmp/craft-batch2.tar
#   sftp> put scripts/star_data/upload.py /tmp/upload.py
#   (the sftp shell has no `put -R` and no `exit`: ONE tar file, leave with Ctrl-C)
fly ssh console --machine <ID> -a satellite-conjunction-screening \
  -C "sh -c 'mkdir -p /tmp/stage && tar xf /tmp/craft-batch2.tar -C /tmp/stage'"
# dry run first (no --go): craft must say 29 files, moons 5 files
fly ssh console --machine <ID> -a satellite-conjunction-screening \
  -C "python /tmp/upload.py put --src /tmp/stage/craft/v1 --prefix craft/v1/"
fly ssh console --machine <ID> -a satellite-conjunction-screening \
  -C "python /tmp/upload.py put --src /tmp/stage/moons/v1 --prefix moons/v1/"
# only when both counts match the tar's: send, craft first, then moons
fly ssh console --machine <ID> -a satellite-conjunction-screening \
  -C "python /tmp/upload.py put --src /tmp/stage/craft/v1 --prefix craft/v1/ --go"
fly ssh console --machine <ID> -a satellite-conjunction-screening \
  -C "python /tmp/upload.py put --src /tmp/stage/moons/v1 --prefix moons/v1/ --go"
# verify from the Mac (checksums, gzip, caching):
uv run python scripts/star_data/upload.py verify --src /tmp/batchB1a/stage/craft/v1 --prefix craft/v1/
uv run python scripts/star_data/upload.py verify --src /tmp/batchB1a/stage/moons/v1 --prefix moons/v1/
fly machine destroy <ID> --force -a satellite-conjunction-screening
```

`COPYFILE_DISABLE=1` matters (macOS tar adds `._*` stubs; the plan skips dotfiles but check the
counts). `craft/v1/manifest.json` is replaced (it is `max-age=300`, sent last); the ten old tables
stay where they are. The upload touches nothing outside the two prefixes.

## Refresh and staleness

`make craft-batch2-refresh` is the one command: it rebuilds every craft and moon table (new date
stamp) and then prints the days of coverage left per body, shortest first
(`python -m app.craft.batch2 stale --stage <stage>`). A table is built to run 31 days ahead, so a
weekly refresh leaves about three weeks spare if one week is missed; the viewer hides a craft whose
`coverage_end` has passed. The first ten ran out on 2027-01-07; this batch's tables run to
2027-01-20. Suggested: Mondays; `craft-batch2-validate` is the gate before every upload. Nothing is
scheduled; Max sets that himself.

## Known limits

- **MRO's Horizons ephemeris ends 2027-01-04** (15 days after the build, so it passes the first ten's
  8-day rule but not the new craft's 30 days). Its table stops there; refresh by 2026-12-30 anyway.
- Statuses are labels from official pages read on 2026-12-19/20; five stayed "not confirmed"
  (Mars Express, Hope, Danuri, Aditya-L1, Lucy) and Juno stays not confirmed.
- Craft whose Horizons ephemeris ends inside 30 days (IMAP, DSCOVR, ARTEMIS P1/P2, Hera, MMX,
  Chandrayaan-2) are dropped; they would come back on a later build if Horizons extends them.
- Horizons' terms for redistribution are unconfirmed.
