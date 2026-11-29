# Shenzhou reentry

Physical model of a Shenzhou return from the China Space Station — deorbit burn, coast, service-module separation,
lifting capsule entry, plasma blackout, parachutes and touchdown at the Dongfeng landing site — with an interactive 3D
page. Two uses so far:

- **Forecast: Shenzhou-23, 29 November 2026 (UTC).** From the station's published orbit of 27 November, which reaches
  past the return (to 2 December) with no further manoeuvre. Since 29 November it aims at the centre of the crewed
  Dongfeng landings, 57 km west of the uncrewed Shenzhou-20 point, and the descent is steered by repeated bank
  reversals. The pass of 29 November crosses the aim point at 0.1 km: touchdown 21:21 UTC (05:21 Beijing time on
  30 November), at night. See [the forecast](#shenzhou-23-forecast-29-november-2026).
- **Reconstruction: the uncrewed return of Shenzhou-20 on 19 January 2026** (the spacecraft with the cracked window),
  landed 01:34 UTC at 41.654 N 100.754 E.

![Reentry visibility, 29 November](out/sz23-1129_visibility.png)
![Entry profile, 29 November](out/sz23-1129_profile.png)

**Interactive page:** <https://exoplanet5.github.io/shenzhou-reentry/> (GitHub Pages from `docs/`), or served locally
(see below). **Methodology and results write-up:** <https://exoplanet5.github.io/shenzhou-reentry/model.html>
(`docs/model.html`). The page is the launch-page template (`~/launch/launch-page-template`) with its reentry fields:
playback from the orbit before the burn, the capsule cartoon through each phase, the self-luminous plasma trail, the
landing site, a status panel with air speed, Mach, load and range to the site, a summary table, sky charts for any
city or ground point, and the Earth-fixed or inertial frame.

These are models built from public reports and published Shenzhou return-sequence figures, **not official ephemeris
and not an official schedule**.

## What is here

| path | content |
|---|---|
| `deorbit_fit.py`, `SZ-20_reentry_trajectory.csv` | the original Keplerian fit and its SGP4 arc (kept unchanged; audited below) |
| `model/shenzhou_reentry.py` | 3-DOF reentry model and solver (WGS-84, J2, rotating Earth, NRLMSIS 2.1 / US76, capsule lift and drag, bank steering, parachutes); reconstruction and prediction modes |
| `model/atmo.py`, `model/us76.py` | atmosphere models (`us76.py` is the Starship IFT-14 module) |
| `model/missions/sz20.json` | all inputs for Shenzhou-20: element set, reported times and site, published sequence heights, vehicle data, with sources |
| `model/missions/sz23-1129.json` | the Shenzhou-23 forecast, written by `tools/css_orbit.py` |
| `SZ-landing-site.kml` | recorded Shenzhou landing points; the centroid of the crewed ones (Shenzhou-15/16/17/18/21/22) is the forecast's aim point |
| `model/elements/css_supgp_<date>.*` | CelesTrak supplemental elements of the station (NORAD 48274), as fetched on 11, 20 and 27 Nov 2026; `css_orbit.py` uses the latest by default |
| `model/atmo_msis_<id>.json` | cached NRLMSIS 2.1 columns (so reruns do not need pymsis) |
| `sz20_gp_history.json` | Space-Track element sets of SZ-20 (NORAD 63632), 14–19 Jan 2026 |
| `tools/css_orbit.py` | station orbit forecast from the supplemental elements, passes over the site, forecast mission files |
| `tools/lunar_transit.py`, `model/dem/` | lunar transit: the ground strip from which the capsule crosses the Moon (CSV, KML, map, JSON); ETOPO1 terrain subset |
| `tools/refresh_forecast.py` | refresh of a forecast from new elements in one command: fetch, orbit, solve, page, figures, tests, previous-vs-new table |
| `out/sz23_orbit_forecast.json` | the segments, the last manoeuvre and its estimated time, the fitted element set, fit residuals, drag sensitivity and every pass near the site |
| `out/<id>_solution.json`, `out/<id>_trajectory.csv` | solved parameters, events, diagnostics; 1 s trajectory (UTC, lon/lat/WGS-84 height, speeds, Mach, load, heating, phase) |
| `out/sz20_solution_0045.json`, `_0046`, `_us76` (+ CSVs) | Shenzhou-20 sensitivity runs: ignition 00:45:00 / 00:46:30, US76 atmosphere |
| `out/<id>_visibility.png` (+ `.json`), `out/<id>_profile.png`, `out/sz20_map.png` | figures; the JSON holds the map's assumptions |
| `tools/export_mission.py` | mission JSON for the page in the template's format (`out/web/<id>.json`, not kept in git: tracks, events, capsule cartoon, DE440s Sun and Moon tables, element sets) |
| `tools/build_page.py` | builds `docs/` from the launch-page template and registers every solved mission |
| `tools/export_roads.py` | the page's OpenStreetMap roads and railways, 75–102° E, 36.3–46° N, through the template's exporter (Overpass cache `out/osm/`, not kept in git) |
| `tools/plot_visibility.py`, `tools/plot_map.py`, `tools/plot_profile.py` | figures |
| `docs/` | the 3D page: template code, mission data in `docs/data/`, and this project's `docs/model.html` and `docs/img/` |
| `tests/` | mission tests (`node --test`), headless-Chrome test, screenshot helper |

## Shenzhou-23 forecast, 29 November 2026

Made on 11 November 2026, updated on 20 and 27 November with the station's newer published orbits, and on 29 November
with the crewed aim point and the steered descent (no newer orbit was published that day). Shenzhou-23,
docked since 24 May, returns after the Shenzhou-24 handover (Shenzhou-24 was due around 24–25 November) with two of its
crew and the visiting astronaut. No date had been announced at the last news check, on 20 November.

**Orbit.** CelesTrak fits supplemental elements for the station to the ephemeris CMSA publishes, in 6-hour segments;
that ephemeris includes planned manoeuvres. Each segment is valid forward from its epoch. The set of 27 November has
28 segments from 25 November 06:00 to 2 December 06:00 UTC, past the return, and no manoeuvre (`tools/css_orbit.py`
looks for a position jump between segments or a step in mean motion). One SGP4 set (mean elements and B*) is fitted to
all 28: 0.64 km RMS along track over 7 days, B* 1.7e-4. The 29 November pass lies inside the fitted span, so the set
interpolates the published ephemeris instead of extrapolating it.

```
1 69180U 26113A   26336.00000000  .00000000  00000-0  17206-3 0  9996
2 69180  41.4712  22.1333 0009537 336.9426 160.7515 15.59911527    06
```

**Changes between forecasts.** The 11 November set reached 18 November and held the 13 November reboost (about
09:40 UTC, +3.3 km); fitted on the 4.5 days after it, it was propagated 12 days. The 20 November set reached 25 November.
It brought CMSA's updated orbit after the 13 November reboost (the station 16 s behind the earlier ephemeris on
18 November) and a second reboost on 23 November at about 05:50 UTC (mean motion 15.6091 → 15.5978 rev/day, +3.2 km).
That burn fell on a segment boundary, where only the step in mean motion showed it. The 27 November set holds no new
manoeuvre, but CMSA's orbit after 23 November has changed again: the 20 November set runs 22 s ahead of the new
segments on 25 November and 62 s ahead by 29 November, and the new segments carry less drag (B* 1.7e-4 against
2.4e-4). Each update kept the days on which the track crosses the site and moved the pass later.

| | 11 Nov | 20 Nov | 27 Nov | 29 Nov |
|---|---|---|---|---|
| elements reach | 18 Nov | 25 Nov | 2 Dec | 2 Dec |
| aim point | Shenzhou-20 | Shenzhou-20 | Shenzhou-20 | crewed centre |
| lateral steering | 1 reversal | 1 reversal | 1 reversal | 13 reversals |
| pass over the aim point (UTC) | 20:56:46 | 21:04:19 | 21:05:31 | 21:05:23 |
| track from the aim point | 2.4 km S | 1.6 km S | 1.7 km S | 0.1 km N |
| heading at the aim point | 89.1° | 90.4° | 90.6° | 90.1° |
| deorbit ignition | 20:24:04 | 20:30:55 | 20:32:07 | 20:31:58 |
| entry, 100 km | 20:50:40 | 20:58:05 | 20:59:17 | 20:59:07 |
| touchdown | 21:12:13 | 21:19:44 | 21:20:55 | 21:20:46 |
| entry angle at 100 km | −2.00° | −1.97° | −1.96° | −1.96° |
| drag ±30 % | ∓45 s | ∓9 s | ∓1 s | ∓2 s |

The burn is at the same height (387 km) in all three, but on the orbit raised on 23 November the coast from the burn
to 100 km is 34 s longer, so the ignition moved 42 s less than the pass on 20 November. The heading at the site turns
the ground track about the aim point: 0.2° on 27 November moves it 7 km north at 76° E.

**Aim point and steering (29 November).** The aim point was the Shenzhou-20 landing point, but that return was
uncrewed, and it and Shenzhou-19 landed away from the crewed returns. The forecast now aims at the centroid of the
recorded crewed landings of Shenzhou-15/16/17/18/21/22 (`SZ-landing-site.kml`): 41.6408 N 100.0735 E, 998 m (ETOPO1).
The six lie within 4.1 km of it, 2.9 km RMS. It sits 57 km west of the Shenzhou-20 point and 0.1 km from the
29 November ground track.

The descent was also too far north from the plasma stage on. A constant 47° bank with one solved reversal swings
the capsule to one side and back: the solution banked left until 21:03:31 UTC and drifted up to 39 km north of the
station's ground track near 97° E before hooking south to the site. Flown with the sideways lift averaged out, the
same descent stays within 2 km of the station's track. Real entry guidance reverses the bank whenever the predicted
cross-range leaves a deadband, which keeps the track near that natural path. The forecast now does the same
(`solver.lateral` in the mission file). The bank reverses when the cross-track offset from the natural path,
predicted 30 s ahead, leaves a band of ±3 km at orbital speed narrowing to ±1 km at 2 km/s. Reversals come at least
15 s apart (the roll time) and stop below 0.5 km/s. A cross-track bias of −4.85 km, ramped in along the path, takes up
the 4.3 km between the natural path's landing point and the aim point. The result: 13 reversals between 21:01:54
and 21:06:42 UTC, and a track within 3.5 km of the station's all the way in. From 89° E the descent now runs south of the
previous forecast's, by 15 km at 92° E and 35 km at 97–98° E. The Shenzhou-20 reconstruction keeps its single
reversal.

**Passes.** The aim point lies at the top of the ground track, so the track crosses it heading east. The pass of
29 November misses it by 0.1 km (the Shenzhou-20 pass missed its own landing point by 2.3 km). The other passes of that
day miss by 286 km or more. The track repeats every 46 orbits (2 days 22.7 h): 26 November 22:24:01 (0.4 km, now past)
and 2 December 19:46:30 (0.6 km) cross the aim point as well, while 30 November 20:06:48 misses by 28 km.
29 November (30 November in Beijing) fits the handover of about five days in recent crew rotations.

**Descent.** The Shenzhou-20 reconstruction moved onto this pass: the same burn (138.8 m/s in 160 s) and bank
magnitude (47°), steered as above; the ignition time and the cross-track bias are solved for the aim point; the
landing time is an output. The ignition is then put on a whole second, which moves the bank by up to 0.2°.

| UTC date | pass over the aim point | track from aim point | ignition | entry 100 km | plasma 80–40 km | touchdown | Beijing time | Sun at site |
|---|---|---|---|---|---|---|---|---|
| 29 Nov | 21:05:23 | 0.1 km N | 20:31:58 | 20:59:07 | 21:00:25 – 21:05:19 | 21:20:46 | 30 Nov 05:20:46 | −37° |

A night landing. Entry angle −1.96° at 100 km, 3.3 g, peak heating 68 W/cm², blackout 4.9 min.
The capsule is in the Earth's shadow throughout, so only the plasma trail's own light shows, from about 78.5° E over
the western Tarim basin to 98.3° E. The map's 10° zone (sea-level sites that have some point of the 80–40 km trail at
10° or more, Sun below the horizon) covers 1.29 million km². There is no sunlight pickup to mark.

**Uncertainty.**

- The day and the pass are CMSA's choice; the orbit only says which passes line up.
- Orbit: the return now lies inside the published ephemeris, so the fitted drag hardly matters (±30 % moves the pass by
  ±1 s). CMSA's own updates matter more: this one moved the pass 72 s with no new manoeuvre; the page's T0 presets are
  ±60 s for that reason. A manoeuvre before the return would move it by minutes. Fetch the elements again a day before the return
  and rerun (see Reproduce).
- Ground track: each orbit update can turn the track about the aim point; this one turned it 0.2°, 7 km at 76° E.
- The burn and bank are Shenzhou-20's. A different entry angle changes the burn-to-landing time by tens of seconds.
- The steering band (±3 to ±1 km, 30 s look-ahead) stands in for the unpublished guidance; the reversals are
  instantaneous. Its width sets how far the track wanders from the natural path, a few km.
- After undocking the spacecraft leaves the station orbit by a few km; the forecast uses the station's.
- The aim point is the centre of the crewed landings; they scatter 2.9 km RMS about it. Winds are not modeled.

### Lunar transit, 75–100° E

![Lunar transit, 29 November](out/sz23-1129_lunar_transit.png)

Where on the ground the returning capsule passes in front of the Moon (`tools/lunar_transit.py`). The Moon is waning
gibbous (65 % lit), 44–59° up in the ESE to SE; the Sun is 37–57° below the horizon. The centre line runs 8–85 km
north-west of the capsule's ground track, from the Pamir front south of Kashgar (20:59:54 UTC) across the Tarim basin
and the Gobi to 100° E (21:07:28 UTC), where the capsule is down to 14 km; Kashgar is 22 km north of it and Korla
82 km. Inside the strip the capsule crosses the Moon, on the centre line through its centre. The strip is 0.2–1.6 km
wide and the crossing lasts 0.11–0.73 s (longest at the eastern end, where the capsule is low and slow). From
21:00:25 to 21:05:19 the capsule is in its plasma sheath and crosses the Moon as a fireball; before and after it is a
dark 2.5 m silhouette, a telescope target.

- `out/sz23-1129_lunar_transit.csv`: one row per second: capsule position and phase, centre line, both limits, terrain
  height, strip width, Moon elevation, azimuth and semi-diameter, slant range, the capsule's angular rate, the crossing
  time and the Sun's elevation.
- `out/sz23-1129_lunar_transit.kml`: centre line by phase, the two limits, the strip as a polygon, time marks every
  10 s (with timestamps for the Google Earth time slider), the capsule's ground track and the landing site.
- `out/sz23-1129_lunar_transit.json`: the ranges above, the sensitivities and the notes.

**Method.** For each second the centre-line point is where the ground, the capsule and the Moon are in line, at the
first intersection with the terrain (ETOPO1, 1 arc-minute, `model/dem/`); the lunar parallax is exact. The limits
are where the capsule touches the Moon's limb as seen from the ground (apparent radius from there). Moon from DE440s.
Checked against skyfield's topocentric Moon: from the centre line the capsule is within 3″ of the Moon's centre, from
the limits within 1 % of the limb.

**How far to trust it.** The strip is about a kilometre wide; the forecast is not that good. A timing error hardly
moves the line (±60 s: 0.06 km across, 0.6 km along) but changes the time at each place by the same amount. The descent
profile does move it: the Shenzhou-20 sensitivity runs differ by up to 3 km in height at a given longitude, which moves
the line by up to 3 km toward or away from the Moon. The ground track itself turns about the aim point with each orbit
update: the 27 November update moved the line 7 km north near Kashgar, 4 km near Korla and under 1 km east of 98° E.
The steered descent of 29 November moved it with the track, up to about 35 km south near 97° E.
Treat the line as a corridor several km wide and recompute it after each forecast refresh.

## Audit of the original model (`deorbit_fit.py`, `SZ-20_reentry_trajectory.csv`)

**Inputs.** The CSS element set with epoch 2026-01-17 18:13 UTC (its line 2 is byte-identical to the SZ-20 set of
the same epoch, which is fine: docked objects share elements); a burn time of 00:48:00 UTC; and three target
constraints relative to the burn: 145 km at +21 min, 80 km at +25 min and a flight-path angle of −1.6° at 120 km.

**Method.** SGP4 gives the position at the burn time; a two-body ellipse with the same position (descending branch)
is fitted in (a, e) by least squares to the three constraints, with the entry-angle weight increased until it is met
to 0.01°. The remaining elements come from the SGP4 state; a TLE is written with B* = 0; the CSV is SGP4 of that TLE
(verified: identical to the metre). Assumptions: impulsive burn, two-body motion (no J2), spherical Earth of radius
6378.135 km, no atmosphere, and osculating elements used as TLE mean elements.

**Findings.**

1. **The delta-v is wrong by a factor of 60.** `rv_from_coe` uses the transposed rotation about the x axis
   (`R1 = [[1,0,0],[0,c,s],[0,-s,c]]`), so the reconstructed state sits 4,759 km from the burn point and the printed
   delta-v is 8,590 m/s, 55° off retrograde. With the standard rotation the position matches to a metre and the
   delta-v of the fitted ellipse is 142.7 m/s, 36.9° off pure retrograde. The large angle is a second problem: the
   "same position, descending branch" constraint near apogee forces a radial velocity component, so the fitted
   ellipse is not what a retrograde burn produces. A tangential burn to the same semi-major axis would be 108 m/s.
2. **Three constraints, two unknowns.** The fit cannot meet them: it reaches 138.8 km at +21 min (target 145) and
   87.1 km at +25 min (target 80) while hitting the angle. The two height-time constraints themselves imply a
   vertical speed between 145 and 80 km that no single Keplerian arc through the burn point provides.
3. **No atmosphere.** The SGP4 arc keeps 7.9 km/s down to 37.8 km at 101.2 E. A capsule is at 3.1 km/s at 40 km and
   under its drogue at 10 km; the published Shenzhou sequence has the capsule at ~200 m/s at 10 km. The track below
   about 80 km is therefore not a trajectory, and the arc's perigee of −2.7 km is a bookkeeping value.
4. **Entry angle reference.** The −1.6° was applied at 120 km, where the fitted ellipse gives −1.52° at 100 km. The
   published 1.5–1.7° figure does not state its reference height; the reconstruction below shows that the reported
   timeline forces about −2.0°.
5. **What was right.** The geometry: the ground track passes within 0.1° of the landing site, and the 100 km point
   (01:12:00 at 70.4 E 36.7 N) is within a minute and 300 km of the reconstruction (01:12:49 at 73.2 E 37.6 N).
   The CSS/SZ-20 orbit, the burn-side geometry over the South Atlantic and the entry heading over Central Asia all
   carry over.

## The reconstruction

**Dynamics.** 3-DOF point mass integrated in the Earth-fixed rotating frame (DOP853, 1e-9 tolerances): J2 gravity,
Coriolis and centrifugal terms, WGS-84 ellipsoid for heights, a co-rotating atmosphere (no wind). The state before
the burn is SGP4 from SZ-20's own Space-Track element set (epoch 00:56 UTC on 19 Jan, the last set consistent with the
pre-burn orbit), rotated TEME → ECEF with GMST.

**Deorbit burn.** Constant acceleration, retrograde along the inertial velocity, 160 s (published 150–180 s). The
delta-v is solved. With the return and propulsion modules at about 5.7 t the solved 139 m/s implies 5.0 kN, i.e. two
of the four 2.5 kN main engines.

**Return module.** 3,240 kg, 2.52 m diameter (S = 4.99 m²), hypersonic C_D 1.30 and L/D 0.30 (Soyuz-class blunt
capsule at its trim angle; ballistic coefficient ~500 kg/m²), with a supersonic drag rise and a subsonic drop and
the trim lift fading through transonic flight. The lift vector is banked by a constant angle with one reversal
(solved), a proxy for the roll-modulated guidance. Lift is only applied after service-module separation at 145 km.

**Atmosphere.** NRLMSIS 2.1 column above the landing site at the landing epoch (fixed F10.7 = 150, Ap = 10): a January
mid-latitude column is 15–30 % thinner than US76 between 60 and 140 km. US76 is available for comparison (`--atmo
us76`).

**Parachutes.** Pilot/drogue at 10 km (drogue 24 m², C_D 0.8, 2 s inflation), main at 8 km (C_D·S = 920 m², reefed
35 % for 8 s), heat shield (300 kg) jettisoned at 6 km, touchdown at the 1.0 km terrain height. The main's drag area is
set so the descent rate is 7.5 m/s at the site, matching the published 7–8 m/s; the retro-rocket pulse at 1 m is not
modeled.

**Heating.** Sutton–Graves stagnation-point indicator with a 2.5 m nose radius; it is a comparison number, not a
thermal-protection analysis.

**Solver.** For a given burn ignition time the free parameters delta-v, bank angle and reversal time are solved by
least squares so that the capsule touches down at the reported point and the reported minute (01:34:30 ± 30 s). The
ignition time is set from the reported orbital-module separation minute (08:44 Beijing = 00:44 UTC) plus the ~60–90 s
second attitude slew: nominal 00:45:45, with 00:45:00 and 00:46:30 as bounds. The entry angle, loads, heating and
blackout duration are outputs.

### Shenzhou-20 result (nominal, ignition 00:45:45 UTC)

| event | model (UTC) | T+ | reported / published |
|---|---|---|---|
| orbital module separation | — | −1:45 | 00:44 (CCTV) |
| deorbit burn ignition | 00:45:45 | 0:00 | after the second slew |
| burn cutoff | 00:48:25 | 2:40 | 150–180 s burn |
| service module separation, 145 km | 01:09:58 | 24:14 | 145 km |
| trim attitude, 120 km | 01:11:33 | 25:48 | 120 km |
| entry interface, 100 km, 7.88 km/s | 01:12:49 | 27:04 | 100 km, ~7 km/s |
| blackout begins, 80 km | 01:14:06 | 28:22 | 80 km |
| peak heating 69 W/cm², 57 km | 01:15:56 | 30:11 | |
| blackout ends, 40 km | 01:19:01 | 33:16 | 40 km |
| maximum deceleration 3.3 g, 37 km | 01:19:16 | 33:32 | 4–5 g quoted for crewed returns |
| Mach 1 | 01:20:59 | 35:14 | |
| parachute cover off, 10 km, 191 m/s | 01:21:30 | 35:45 | 10 km, ~200 m/s |
| main parachute, 8 km, 72 m/s | 01:21:51 | 36:06 | drogue slows to 60–90 m/s |
| heat shield jettison, 6 km | 01:24:41 | 38:56 | 6 km |
| touchdown, 7.4 m/s before retro-rockets | 01:34:30 | 48:45 | 01:34, 7–8 m/s under the main |

Deorbit delta-v 138.8 m/s, perigee −69 km, entry flight-path angle −1.96° at 100 km (−2.00° at 120 km, inertial;
−2.05° relative to the air), bank ±47° reversing 4.2 min after entry, blackout 4.9 min (published "4–6 min"),
landing point matched to the metre by construction. The plasma phase ran from 79.4 E over the western Tarim basin between Kashgar and Aksu
to 99.0 E in the Gobi west of Ejin Banner, 09:14–09:19 Beijing time, with the Sun rising along the track (−9° at blackout start,
−3° at peak heating, +4° at blackout end): a dawn fireball over Xinjiang in nautical-to-civil twilight, visible from
Aksu, Korla or Hami had the sky been clear.

![Shenzhou-20 entry corridor](out/sz20_map.png)
![Shenzhou-20 reentry visibility](out/sz20_visibility.png)
![Shenzhou-20 entry profile](out/sz20_profile.png)

### Sensitivity

| ignition (UTC) · atmosphere | Δv m/s | perigee km | γ at 100 km | γ at 120 km | bank ° | max g | peak W/cm² | blackout min | burn→entry min | entry→chute min | thrust kN |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 00:45:00 · MSIS | 135.0 | −58 | −1.89 | −1.94 | 46 | 3.2 | 67 | 5.1 | 27.6 | 8.9 | 4.8 |
| **00:45:45 · MSIS (nominal)** | **138.8** | **−69** | **−1.96** | **−2.00** | **47** | **3.3** | **69** | **4.9** | **27.1** | **8.7** | **5.0** |
| 00:46:30 · MSIS | 142.9 | −82 | −2.03 | −2.07 | 48 | 3.3 | 71 | 4.7 | 26.6 | 8.4 | 5.1 |
| 00:45:45 · US76 | 138.0 | −66 | −1.94 | −1.99 | 49 | 3.3 | 67 | 4.8 | 27.2 | 8.6 | 5.0 |

The ignition minute moves the delta-v by ±4 m/s and the entry angle by ±0.07°; the atmosphere model moves the bank
angle by 2°. All cases land at the reported point and minute. The quoted 1.5–1.7° entry angle cannot be reconciled
with the 50 minutes from orbital-module separation to touchdown: a −1.6° entry (120 km) needs about 3 minutes more
between the burn and the landing than the reports allow, so either the angle refers to another convention or the
published figure is rounded.

**Limitations.** No winds (the 13 min parachute descent drifts with the wind in reality); no attitude dynamics; a
single bank reversal instead of the real guidance; capsule coefficients are literature values for Soyuz-class
capsules, not Shenzhou wind-tunnel data; the orbital-module separation and landing times are known to the minute
only; the landing coordinates are from Wikipedia, not CMSA; the terrain height is an assumption (±100 m ≈ ±13 s).

## Interactive page

```sh
python3 tools/serve.py             # http://127.0.0.1:8770/
```

- The mission menu holds the Shenzhou-23 forecast and the Shenzhou-20 reconstruction; it opens on the forecast. Changing
  the mission keeps the camera, frame and MET.
- T± is time from deorbit-burn ignition; the slider runs from one orbit before the burn to touchdown. Space toggles
  playback, arrows seek 10 s (300 s with Shift). Click the track or a timeline row to jump; hover the track to inspect.
- T0 (burn ignition) can be shifted: the Earth-fixed track stays and only the Sun moves. Forecasts have three
  presets, the model time and ±60 s (the size of the moves between station-ephemeris updates); the reconstruction has "Actual".
- The cartoon follows the sequence: three modules in orbit, two for the retro burn (engine first), the capsule alone
  behind its heat shield, in its plasma sheath, scorched, then upright under the drogue and the main parachute.
- Click any city or anywhere on the globe for its sky chart. The plasma phase is drawn as a self-luminous orange arc
  and counted as visible in a dark sky whether or not the Sun reaches it. The green dashed 10° circle follows the capsule.
- The status panel shows phase, altitude, inertial and air speed, Mach and load, illumination, ground lighting and
  the range and time to the landing site; "Forecast summary" or "Reconstruction vs reported" gives the solution.
- ECEF / GCRS in the title bar switches between ground tracks over the turning Earth and a fixed orbit with the Earth
  turning under it. Layers: terminators, labels, ground track, graticule, cities, city lights, borders, roads & rail,
  stars with Sun and Moon.
- Roads & rail (on here; the template's default is off): OpenStreetMap motorways and trunk roads (pink), primary roads
  (sand) and main-line railways (cased line) from the Pamirs to Dongfeng, 75–102° E, 36.3–46° N, plus secondary roads
  (grey) around the landing site. They load in three levels of detail as you zoom (0.05, 0.32 and 0.75 MB), stay
  visible on the night side and fade out at the edge of the area. `tools/export_roads.py` refreshes them.
- **Drag** turns the globe; **right-drag**, Ctrl/Shift-drag or **two fingers** tilt and rotate about the view point;
  scroll or pinch zooms. The camera presets reset to a north-up vertical view.
- URL parameters restore a view, e.g. `?mission=sz20&met=1850&cam=92,40.5,1.5&sky=Jiuquan`; `cam` is
  `lon,lat,dist,heading,tilt` (the last two optional), `frame=gcrs` the inertial view.

The page code is the template's and is not edited here: `tools/build_page.py --upgrade` rebuilds `docs/` from the
current template and carries over `docs/model.html`, `docs/img/` and the road files (`docs/data/roads-*.json`,
`ROADS-LICENSE.txt`). The reentry features are optional mission
fields of the template (`meta.met_min`, `meta.landing`, `meta.plasma_intervals`, the `service` / `capsule` /
`orbital` stack kinds, `meta.summary`, track arrays `vrel`, `vin`, `mach`, `g`), described under "Reentry missions"
in the template's `PROFILE_FORMAT.md`. `tools/export_mission.py --id <id> --check` verifies that a published mission
file is a reproducible build of the model outputs.

## Reproduce

Python 3.13 environment with numpy, scipy, sgp4, skyfield, pymsis (only for a fresh MSIS column), matplotlib, pillow;
the shared `~/JPLDE/de440s.bsp` for the Sun and Moon tables; Node 22+ and Chrome for the tests; the launch-page skill
and template for the page.

```sh
P=~/.venvs/astro313/bin/python
# Shenzhou-20 reconstruction
$P model/shenzhou_reentry.py --solve                          # nominal (about 3 min); --tign 00:46:30 --tag _0046 for variants
$P model/shenzhou_reentry.py --solve --atmo us76 --tag _us76
# Shenzhou-23 forecast refresh: fetch, orbit, solve, page, its figures and the tests in one command (about 2 min)
$P tools/refresh_forecast.py
# Shenzhou-23 forecast by hand: fetch the current elements, forecast the orbit, solve
curl -o model/elements/css_supgp_$(date -u +%F).tle 'https://celestrak.org/NORAD/elements/supplemental/sup-gp.php?CATNR=48274&FORMAT=tle'
$P tools/css_orbit.py --dates 2026-11-29                     # latest file in model/elements; --supgp for another
$P model/shenzhou_reentry.py --mission model/missions/sz23-1129.json --solve     # about 2 min
# page and figures
$P tools/build_page.py                                        # export every solved mission, register it in docs/ (--upgrade: new template)
for id in sz23-1129 sz20; do $P tools/plot_visibility.py --id $id; $P tools/plot_profile.py --id $id; done
$P tools/plot_map.py                                          # Shenzhou-20 entry-corridor map
npm test                                                      # mission tests
python3 tools/serve.py & npm run test:browser                 # headless-Chrome test, screenshots in .test-artifacts/
$P ~/.claude/skills/launch-page/scripts/check_page.py .       # the template's performance budgets
```

To add another return, copy `model/missions/sz20.json` for a reconstruction (element set from `st.py gp <norad>
--from … --lines`, reported times and site) or run `tools/css_orbit.py` with other dates, `--id` and `--name` for a
forecast; then solve and run `tools/build_page.py`. Its `DEFAULT` sets the mission the page opens on.

## Sources

CMSA / Xinhua / CCTV reports of 19 Jan 2026 (undocking 00:23 Beijing, orbital-module separation 08:44, landing 09:34
Beijing at Dongfeng); the Wikipedia Shenzhou 20 article for the landing coordinates; CCTV / Xinhua / CASC
return-sequence explainers (Shenzhou-14, -16, -20) for the sequence heights, burn duration, blackout, parachute and
retro-rocket figures; astronautix.com, braeunig.us and China Space Report for the vehicle (masses, dimensions, L/D,
engines, parachute areas); Space-Track for the Shenzhou-20 element sets; CelesTrak supplemental GP data (source CSS-E,
from the CMSA ephemeris) for the station orbit of the forecast; GCAT (J. McDowell) for the Shenzhou-23 launch and
catalog number; press reports of the expected Shenzhou-24 launch date. Starship IFT-14 (`~/sda/starship-ITF-14`) supplied the
3-DOF entry framework, the US76 module and the map style; the launch-page template (`~/launch/launch-page-template`,
grown from the CZ-6A viewer) the 3D page.

## Credits

Illustration: Mickey. Base map NASA Blue Marble Next Generation and Black Marble. Boundaries: Natural Earth. Roads
and railways © OpenStreetMap contributors (ODbL 1.0, `docs/data/ROADS-LICENSE.txt`). three.js
(MIT, `docs/vendor/three/LICENSE`); star catalog and Milky Way from d3-celestial (BSD-3). Viewer code adapted from
[CZ-6A](https://github.com/exoplanet5/CZ-6A) and [Starship IFT-14](https://github.com/exoplanet5/Starship-IFT14).
Code: MIT, see `LICENSE`.
