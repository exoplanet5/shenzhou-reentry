# Shenzhou reentry

## Refresh the forecast when new station elements are out

1. `~/.venvs/astro313/bin/python tools/refresh_forecast.py` (about 2 min). It fetches the CSS supplemental elements
   from CelesTrak, refits the orbit for the forecast's date, solves the descent, rebuilds `docs/`, redraws the figures
   and `docs/img/<id>_visibility.jpg`, redoes the lunar transit (`tools/lunar_transit.py`) if one exists, runs
   `npm test` and the browser test, and prints a previous-vs-new table.
   - "no new elements … nothing to do": report that and stop.
   - "the pass now misses the site by … km": the mission file is restored and nothing is solved. Show the user the
     passes it lists and ask which day. A new day is a new mission id: `css_orbit.py --dates <day>`, then `DEFAULT` in
     `tools/build_page.py` and the ids in `tests/missions.test.mjs`.
2. Glance at `out/<id>_visibility.png`.
3. Put the table's numbers into the README (top bullet; forecast section: orbit paragraph, TLE, changes table, passes,
   descent row, uncertainty; lunar transit times and ranges from `out/<id>_lunar_transit.json`) and `docs/model.html`
   section 8. The changes table compares with the previous forecast.
4. Commit and push only when the user asks (as exoplanet5).

Skip the first-build checks on a refresh; they test code and the template, which new data does not change: the
template's `check_page.py`, `export_mission.py --check`, runs on older element files, raw segment comparisons, the
Shenzhou-20 sensitivity runs. Run them after a code change or `build_page.py --upgrade`. Search the news only when the
return date is in question.
