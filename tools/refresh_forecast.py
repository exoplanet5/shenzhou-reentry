#!/usr/bin/env python3
"""Refresh a Shenzhou forecast from new station elements: one command from the CelesTrak fetch to a rebuilt, tested page.

    ~/.venvs/astro313/bin/python tools/refresh_forecast.py                    # the page's default forecast, fresh fetch
    ~/.venvs/astro313/bin/python tools/refresh_forecast.py --supgp FILE       # elements already downloaded
    ~/.venvs/astro313/bin/python tools/refresh_forecast.py --mission sz23-1129 --no-browser

1. Fetch the CSS supplemental elements (TLE and CSV) into model/elements/css_supgp_<UTC date>.*. If they equal the
   latest file kept, nothing has changed: stop.
2. tools/css_orbit.py for the mission's date. If the pass now misses the site by more than --max-miss km, restore the
   mission file and stop: the orbit no longer lines up that day, and choosing another day is the user's call.
3. Solve, build the page, draw the visibility and profile figures, redo the lunar transit (same longitude span) when
   out/<id>_lunar_transit.json exists, write docs/img/<id>_visibility.jpg (half size, JPEG quality 88) when the
   write-up uses it, run the mission tests and the headless-Chrome test (serving docs/ on
   8770 for the run unless something already serves it).
4. Print the previous and new values side by side, for the README forecast section and docs/model.html section 8.

Not run, because a data refresh cannot change what they check: the template's check_page.py, export_mission.py --check
(build_page.py writes those files), regressions on older element files."""
import argparse, json, subprocess, sys, time, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
URL = 'https://celestrak.org/NORAD/elements/supplemental/sup-gp.php?CATNR=48274&FORMAT='
ELEMENTS = ROOT / 'model' / 'elements'
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'model'))


def run(*cmd, log=None):
    print('$', ' '.join(str(c) for c in cmd), flush=True)
    r = subprocess.run([str(c) for c in cmd], cwd=ROOT, capture_output=bool(log), text=True)
    if log:
        Path(log).write_text(r.stdout + r.stderr)
        print(r.stdout[-1500:], end='')
    if r.returncode:
        raise SystemExit(f'failed ({r.returncode}): {" ".join(str(c) for c in cmd)}' + (f'\n{r.stderr[-1500:]}' if log else ''))


def load(path):
    p = ROOT / path
    return json.loads(p.read_text()) if p.exists() else None


def fetch():
    """Download the elements; return the TLE path, or None when they equal the latest file kept."""
    kept = sorted(ELEMENTS.glob('css_supgp_*.tle'))
    data = {fmt: urllib.request.urlopen(URL + fmt, timeout=60).read() for fmt in ('tle', 'csv')}
    if not data['tle'].strip().startswith(b'CSS'):
        raise SystemExit(f'unexpected reply from CelesTrak: {data["tle"][:200]!r}')
    if kept and kept[-1].read_bytes() == data['tle']:
        return None
    day = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    for fmt, b in data.items():
        (ELEMENTS / f'css_supgp_{day}.{fmt}').write_bytes(b)
    return ELEMENTS / f'css_supgp_{day}.tle'


def serving(url='http://127.0.0.1:8770/'):
    try:
        return urllib.request.urlopen(url, timeout=2).status == 200
    except OSError:
        return False


def table(prev, new):
    """Previous and new forecast, from the mission file, solution, visibility metadata and orbit forecast."""
    def row(c):
        if not c['sol']:
            return None
        ev = {e['key']: e['utc'][11:19] for e in c['sol']['events']}
        d, ps = c['sol']['diag'], c['cfg']['pass']
        land = datetime.fromisoformat(d['landing_utc'].replace('Z', '+00:00'))
        return {'elements fetched': c['cfg']['tle'].get('elements_fetched', '—'),
                'pass over the site (UTC)': ps['closest_utc'][11:19],
                'track from the site': f"{abs(ps['cross_track_km']):.1f} km {'south' if ps['cross_track_km'] > 0 else 'north'}",
                'deorbit ignition': ev['ignition'], 'entry, 100 km': ev['entry_interface'],
                'plasma 80–40 km': f"{ev['blackout_start']} – {ev['blackout_end']}",
                'touchdown': ev['landing'], 'Beijing time': (land + timedelta(hours=8)).strftime('%d %b %H:%M'),
                'entry angle at 100 km': f"{d['ei_fpa_inertial_deg']:.2f}°", 'max load · peak heating': f"{d['max_g']:.1f} g · {d['peak_heating_Wcm2']:.0f} W/cm²",
                'blackout': f"{d['blackout_s'] / 60:.1f} min",
                'drag ±30 %': f"∓{max(abs(v) for v in ps['drag_30pct']['time_s']):.0f} s" if ps.get('drag_30pct') else '—',
                'Sun at site': f"{c['vis']['sun_at_site_deg']:.0f}°" if c['vis'] else '—',
                '10° zone': f"{c['vis']['zone_area_km2'] / 1e6:.2f} M km²" if c['vis'] else '—'}
    a, b = row(prev), row(new)
    print('\n| | previous | new |\n|---|---|---|')
    for k in b:
        print(f"| {k} | {a[k] if a else '—'} | {b[k]} |")


def main():
    import build_page
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--mission', default=build_page.DEFAULT, help='forecast mission id (default: the page default)')
    ap.add_argument('--supgp', help='use this element file instead of fetching')
    ap.add_argument('--max-miss', type=float, default=10.0, help='km; stop if the pass misses the site by more')
    ap.add_argument('--no-browser', action='store_true', help='skip the headless-Chrome test')
    a = ap.parse_args()
    mid = a.mission
    mpath = ROOT / 'model' / 'missions' / f'{mid}.json'
    cfg = json.loads(mpath.read_text())
    if cfg.get('kind') != 'prediction':
        raise SystemExit(f'{mid} is not a forecast')
    prefix, l1 = mid.rsplit('-', 1)[0], cfg['tle']['line1']
    prev = dict(text=mpath.read_text(), cfg=cfg, sol=load(f'out/{mid}_solution.json'), vis=load(f'out/{mid}_visibility.json'))
    t_start = time.time()

    supgp = Path(a.supgp) if a.supgp else fetch()
    if supgp is None:
        print('CelesTrak has no new elements since', sorted(ELEMENTS.glob('css_supgp_*.tle'))[-1].name, '- nothing to do.')
        return
    run(PY, 'tools/css_orbit.py', '--supgp', supgp, '--dates', cfg['date'], '--id', prefix, '--name', cfg['name'],
        '--norad', l1[2:7], '--intl', l1[9:17].strip())
    new_cfg = json.loads(mpath.read_text())
    miss = abs(new_cfg['pass']['cross_track_km'])
    fc = load(f'out/{prefix}_orbit_forecast.json')
    import css_orbit, shenzhou_reentry as R
    from sgp4.api import Satrec
    day = R.utc(cfg['date'] + 'T00:00:00Z')
    near = css_orbit.passes(Satrec.twoline2rv(new_cfg['tle']['line1'], new_cfg['tle']['line2']), day - timedelta(days=4), day + timedelta(days=5),
                            (new_cfg['target']['landing_lat'], new_cfg['target']['landing_lon']), new_cfg['target']['landing_alt_km'], limit_km=30)
    man = fc.get('manoeuvre')
    print(f"\nelements {supgp.name}: {fc['segments'][0]['epoch'][:16]} to {fc['fit']['span_utc'][1][:16]} UTC; "
          + (f"last manoeuvre about {man['time_utc_estimate'][:16]} UTC (n {man['mean_motion_before']} -> {man['mean_motion_after']} rev/day)" if man else 'no manoeuvre')
          + f"\nfit RMS (R, T, N) {fc['fit']['rms_rtn_km']} km, B* {fc['fit']['bstar']:.2e}\n{new_cfg['tle']['line1']}\n{new_cfg['tle']['line2']}")
    print('passes within 30 km of the site, -4 to +5 days:', ', '.join(f"{p['closest_utc'][5:19]} {p['cross_track_km']:+.1f} km" for p in near))
    if miss > a.max_miss:
        mpath.write_text(prev['text'])
        raise SystemExit(f"\nthe {cfg['date']} pass now misses the site by {miss:.1f} km (> {a.max_miss} km): mission file restored, "
                         'nothing solved. Pick the day with the user (passes above), then run css_orbit.py --dates <day> and the chain by hand.')

    run(PY, 'model/shenzhou_reentry.py', '--mission', mpath, '--solve', log=ROOT / 'out' / f'solve_{mid}.log')
    run(PY, 'tools/build_page.py')
    run(PY, 'tools/plot_visibility.py', '--id', mid)
    run(PY, 'tools/plot_profile.py', '--id', mid)
    transit = load(f'out/{mid}_lunar_transit.json')
    if transit:
        run(PY, 'tools/lunar_transit.py', '--id', mid, '--lon', *(str(v) for v in transit['longitude_span_deg']))
    jpg = ROOT / 'docs' / 'img' / f'{mid}_visibility.jpg'
    if jpg.exists():
        from PIL import Image
        im = Image.open(ROOT / 'out' / f'{mid}_visibility.png').convert('RGB')
        im.resize((im.width // 2, im.height // 2), Image.LANCZOS).save(jpg, 'JPEG', quality=88)
        print('wrote', jpg.relative_to(ROOT))
    run('npm', 'test')
    if not a.no_browser:
        server = None if serving() else subprocess.Popen([sys.executable, 'tools/serve.py'], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(40):
                if serving():
                    break
                time.sleep(0.25)
            run('npm', 'run', 'test:browser')
        finally:
            if server:
                server.terminate()
                server.wait()

    new = dict(cfg=new_cfg, sol=load(f'out/{mid}_solution.json'), vis=load(f'out/{mid}_visibility.json'))
    table(prev, new)
    print(f"\ndone in {(time.time() - t_start) / 60:.1f} min. By hand: README (top bullet, forecast section) and docs/model.html "
          f"section 8 from the table above; then commit when asked.")


if __name__ == '__main__':
    main()
