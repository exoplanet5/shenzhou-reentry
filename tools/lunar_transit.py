#!/usr/bin/env python3
"""Lunar transit of a Shenzhou return: the strip of ground from which the capsule passes in front of the Moon.

    ~/.venvs/astro313/bin/python tools/lunar_transit.py --id sz23-1129 --lon 75 100

Geometry, for every whole second of the modelled descent (out/<id>_trajectory.csv):
- Centre line: the ground point G from which the capsule P is seen in front of the Moon's centre M. G, P and M are
  collinear, so G = P - s (M - P)/|M - P| at the first intersection with the terrain (ETOPO1, model/dem/); the lunar
  parallax is exact. M is the DE440s apparent geocentric position of the Moon in ITRS.
- Limits: the ground points from which the capsule grazes the Moon's limb (apparent radius from G). Around G the
  capsule-to-Moon-centre angular offset is linear in the ground offset (2x2 Jacobian, terrain included); the limb
  footprint is the ellipse |J d| = r and its extreme across the centre line gives each limit.
- Transit duration on the centre line: the Moon's diameter over the capsule's angular rate relative to the Moon.
Refraction moves the Moon and the capsule alike (both above the refracting air) and is ignored.

Outputs: out/<id>_lunar_transit.csv (one row per second), .kml (centre line, limits, strip, time marks, capsule
ground track), .png (map; launch-plot conventions, 300 dpi, 3960 px wide), .json (Moon, ranges, sensitivities, notes)."""
import sys, csv, json, math, argparse
from pathlib import Path
from datetime import timedelta, datetime, timezone
from xml.sax.saxutils import escape
import numpy as np
from scipy.optimize import brentq
from scipy.interpolate import RegularGridInterpolator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'model'))
sys.path.insert(0, str(ROOT / 'tools'))
import shenzhou_reentry as R

R_MOON = 1737.4                     # km, IAU mean radius
# map cities: name, lon, lat, label dx, dy (deg), alignment; placed for this map's line labels (time labels above the line)
CITIES = [('Kashgar', 75.99, 39.47, 0.16, 0.25, 'left'), ('Aksu', 80.26, 41.17, 0.22, 0.0, 'left'), ('Kuqa', 82.96, 41.72, 0.22, 0.12, 'left'),
          ('Korla', 86.15, 41.77, 0.22, 0.18, 'left'), ('Ürümqi', 87.60, 43.80, 0.22, 0.0, 'left'), ('Turpan', 89.19, 42.95, 0.22, -0.12, 'left'),
          ('Hami', 93.51, 42.82, 0.22, -0.14, 'left'), ('Dunhuang', 94.66, 40.14, 0.0, -0.22, 'center'), ('Jiuquan', 98.49, 39.73, 0.0, 0.22, 'center'),
          ('Ejin Banner', 101.07, 41.95, 0.45, 0.75, 'right'), ('Hotan', 79.93, 37.12, 0.22, 0.0, 'left'), ('Ruoqiang', 88.17, 39.02, 0.22, -0.12, 'left'),
          ('Almaty', 76.95, 43.24, 0.22, 0.0, 'left'), ('Golmud', 94.90, 36.40, 0.22, 0.0, 'left'), ('Yining', 81.32, 43.92, 0.22, 0.0, 'left')]
DEM = ROOT / 'model' / 'dem' / 'etopo1_73-102E_36-45N.npz'
SHIFTS = (-60.0, -9.0, 9.0, 60.0)   # s: timing errors whose effect on the line is reported (+-9 s: drag bounds)


class Terrain:
    """Bilinear ETOPO1 heights (km above sea level, used as ellipsoidal heights)."""
    def __init__(self, path=DEM):
        d = np.load(path)
        self.f = RegularGridInterpolator((d['lat'], d['lon']), d['z'].astype(float) / 1000.0)
        self.source = str(d['source'])
        self.box = (d['lat'][0], d['lat'][-1], d['lon'][0], d['lon'][-1])

    def inside(self, lat, lon):
        return self.box[0] <= lat <= self.box[1] and self.box[2] <= lon <= self.box[3]

    def __call__(self, lat, lon):
        # outside the grid (only during the coarse search for the span) the nearest edge value is used
        return float(self.f((min(max(lat, self.box[0]), self.box[1]), min(max(lon, self.box[2]), self.box[3]))))


def bodies_itrs(times):
    """Apparent geocentric Moon and Sun (ITRS km, DE440s) at UTC datetimes; Moon illuminated fraction at the first."""
    from skyfield.api import Loader, load_file
    from skyfield.framelib import itrs
    from skyfield import almanac
    directory = Path.home() / 'JPLDE'
    ts = Loader(str(directory)).timescale(builtin=True)
    eph = load_file(str(directory / 'de440s.bsp'))
    try:
        t = ts.from_datetimes(times)
        earth = eph['earth'].at(t)
        moon = earth.observe(eph['moon']).apparent().frame_xyz(itrs).km.T
        sun = earth.observe(eph['sun']).apparent().frame_xyz(itrs).km.T
        frac = float(almanac.fraction_illuminated(eph, 'moon', t[0]))
        phase = float(almanac.moon_phase(eph, t[0]).degrees)
    finally:
        eph.close()
    return moon, sun, frac, phase


def enu(lat, lon):
    la, lo = math.radians(lat), math.radians(lon)
    e = np.array([-math.sin(lo), math.cos(lo), 0.0])
    n = np.array([-math.sin(la) * math.cos(lo), -math.sin(la) * math.sin(lo), math.cos(la)])
    u = np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])
    return e, n, u


def first_hit(P, u, terrain):
    """First terrain intersection of the ray P - s u, s > 0 (u points from the ground up to the Moon)."""
    def f(s):
        la, lo, h = R.geodetic(P - s * u)
        return h - 8.0 if h > 8.0 else h - terrain(la, lo)      # nothing in the DEM is above 7.5 km
    s0, s1, f1 = 0.0, 1.0, f(1.0)
    while f1 > 0:
        s0, s1 = s1, s1 + (1.0 if f1 < 9.0 else max(1.0, 0.8 * f1))
        f1 = f(s1)
        if s1 > 2000:
            raise RuntimeError('no terrain intersection')
    return P - brentq(f, s0, s1, xtol=1e-7) * u


class Line:
    """Capsule positions (ECEF, linear in time between the 1 s samples) and Moon/Sun positions (ECEF, on a 1 s grid)."""
    def __init__(self, met, P, t_ign, t_lo, t_hi):
        self.met, self.P, self.t_ign = met, P, t_ign
        self.grid = np.arange(math.floor(t_lo) - 70, math.ceil(t_hi) + 71, 1.0)
        moon, sun, self.illum, self.phase = bodies_itrs([t_ign + timedelta(seconds=float(s)) for s in self.grid])
        self.moon, self.sun = moon, sun

    def cap(self, t):
        return np.array([np.interp(t, self.met, self.P[:, k]) for k in range(3)])

    def body(self, arr, t):
        return np.array([np.interp(t, self.grid, arr[:, k]) for k in range(3)])

    def centre(self, t, terrain, dt_moon=0.0):
        P, M = self.cap(t), self.body(self.moon, t + dt_moon)
        u = (M - P) / np.linalg.norm(M - P)
        return first_hit(P, u, terrain)


def ground(lat0, lon0, de, dn, terrain):
    la = lat0 + math.degrees(dn / 6371.0)
    lo = lon0 + math.degrees(de / (6371.0 * math.cos(math.radians(lat0))))
    return R.ecef(la, lo, terrain(la, lo)), la, lo


def offsets(G, P, M, p, q):
    c = (P - G) / np.linalg.norm(P - G)
    m = (M - G) / np.linalg.norm(M - G)
    return np.array([(c - m) @ p, (c - m) @ q])


def compute(line, t_list, terrain):
    """Centre line, limits and per-point quantities for capsule times t_list (s from ignition)."""
    G = [line.centre(t, terrain) for t in t_list]
    geo = [R.geodetic(g) for g in G]
    out = []
    for k, t in enumerate(t_list):
        lat0, lon0, h0 = geo[k]
        e, n, u = enu(lat0, lon0)
        P, M, S = line.cap(t), line.body(line.moon, t), line.body(line.sun, t)
        m = (M - G[k]) / np.linalg.norm(M - G[k])
        r = math.asin(R_MOON / np.linalg.norm(M - G[k]))
        p = np.cross(m, u); p /= np.linalg.norm(p)
        q = np.cross(m, p)
        hstep = 0.25
        J = np.zeros((2, 2))
        for j, (de, dn) in enumerate(((hstep, 0.0), (0.0, hstep))):
            ga = ground(lat0, lon0, de, dn, terrain)[0]
            gb = ground(lat0, lon0, -de, -dn, terrain)[0]
            J[:, j] = (offsets(ga, P, M, p, q) - offsets(gb, P, M, p, q)) / (2 * hstep)
        a, b = G[max(k - 1, 0)], G[min(k + 1, len(G) - 1)]
        T = np.array([(b - a) @ e, (b - a) @ n]); T /= np.linalg.norm(T)
        N = np.array([-T[1], T[0]])                                  # left of the direction of travel
        Ai = np.linalg.inv(J.T @ J)
        half = r * math.sqrt(N @ Ai @ N)
        d = r * (Ai @ N) / math.sqrt(N @ Ai @ N)
        left, right = ground(lat0, lon0, d[0], d[1], terrain), ground(lat0, lon0, -d[0], -d[1], terrain)
        w0, w1 = offsets(G[k], line.cap(t - 0.5), line.body(line.moon, t - 0.5), p, q), offsets(G[k], line.cap(t + 0.5), line.body(line.moon, t + 0.5), p, q)
        rate = float(np.linalg.norm(w1 - w0))                         # rad/s, capsule relative to the Moon
        s_dir = (S - G[k]) / np.linalg.norm(S - G[k])
        out.append(dict(t=t, G=G[k], lat=lat0, lon=lon0, h=h0, T=T, N=N, e=e, n=n, left=left[1:], right=right[1:], width=2 * half,
                        moon_el=math.degrees(math.asin(m @ u)), moon_az=math.degrees(math.atan2(m @ e, m @ n)) % 360,
                        moon_r=math.degrees(r) * 60, slant=float(np.linalg.norm(P - G[k])), rate=math.degrees(rate),
                        dur=2 * r / rate, sun_el=math.degrees(math.asin(s_dir @ u)), cap=R.geodetic(P)))
    return out


def kml_color(hex_rgb, alpha=1.0):
    h = hex_rgb.lstrip('#')
    return f"{int(round(alpha * 255)):02x}{h[4:6]}{h[2:4]}{h[0:2]}"


def write_kml(path, name, rows, track, site, meta, plasma):
    coords = lambda pts: ' '.join(f'{lo:.6f},{la:.6f},0' for lo, la in pts)
    style = lambda sid, col, w, fill=None: (f'<Style id="{sid}"><LineStyle><color>{col}</color><width>{w}</width></LineStyle>'
                                            + (f'<PolyStyle><color>{fill}</color><outline>0</outline></PolyStyle>' if fill else '') + '</Style>')
    line = lambda nm, sid, pts, desc='': (f'<Placemark><name>{escape(nm)}</name>' + (f'<description>{escape(desc)}</description>' if desc else '')
                                          + f'<styleUrl>#{sid}</styleUrl><LineString><tessellate>1</tessellate><altitudeMode>clampToGround</altitudeMode>'
                                          f'<coordinates>{coords(pts)}</coordinates></LineString></Placemark>')
    seg_plasma = [r for r in rows if plasma(r['t'])]
    dark_before = [r for r in rows if r['t'] <= (seg_plasma[0]['t'] if seg_plasma else 1e9)]
    dark_after = [r for r in rows if seg_plasma and r['t'] >= seg_plasma[-1]['t']]
    centre = lambda rs: [(r['lon'], r['lat']) for r in rs]
    parts = ['<?xml version="1.0" encoding="UTF-8"?>', '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>',
             f'<name>{escape(name)}</name>', f'<description>{escape(meta)}</description>',
             f'<LookAt><longitude>{rows[len(rows) // 2]["lon"]:.4f}</longitude><latitude>{rows[len(rows) // 2]["lat"]:.4f}</latitude>'
             '<altitude>0</altitude><range>2600000</range><tilt>0</tilt><heading>0</heading></LookAt>',
             style('plasma', kml_color('#ffd9a0'), 3), style('dark', kml_color('#d8e6f3'), 2.5), style('limit', kml_color('#ffffff', 0.75), 1),
             style('strip', kml_color('#ffffff', 0.6), 0.5, fill=kml_color('#ffd9a0', 0.35)), style('track', kml_color('#ff7043', 0.9), 2),
             '<Style id="tick"><IconStyle><scale>0.5</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/shaded_dot.png</href></Icon></IconStyle><LabelStyle><scale>0.7</scale></LabelStyle></Style>',
             '<Style id="site"><IconStyle><scale>1.1</scale><color>ff4fd5ff</color><Icon><href>http://maps.google.com/mapfiles/kml/shapes/star.png</href></Icon></IconStyle></Style>',
             '<Folder><name>Transit centre line</name>']
    if len(dark_before) > 1:
        parts.append(line('Centre line, dark capsule (before 80 km)', 'dark', centre(dark_before)))
    if len(seg_plasma) > 1:
        parts.append(line('Centre line, plasma (80-40 km)', 'plasma', centre(seg_plasma)))
    if len(dark_after) > 1:
        parts.append(line('Centre line, dark capsule (below 40 km)', 'dark', centre(dark_after)))
    nl = 'north' if rows[0]['left'][0] > rows[0]['right'][0] else 'south'
    sl = 'south' if nl == 'north' else 'north'
    parts += ['</Folder><Folder><name>Transit limits (Moon limb)</name>',
              line(f'{nl.capitalize()} limit', 'limit', [(r['left'][1], r['left'][0]) for r in rows]),
              line(f'{sl.capitalize()} limit', 'limit', [(r['right'][1], r['right'][0]) for r in rows]),
              '</Folder><Folder><name>Transit strip</name><Placemark><name>Strip: the capsule crosses the Moon</name><styleUrl>#strip</styleUrl>'
              '<Polygon><tessellate>1</tessellate><altitudeMode>clampToGround</altitudeMode><outerBoundaryIs><LinearRing><coordinates>'
              + coords([(r['left'][1], r['left'][0]) for r in rows] + [(r['right'][1], r['right'][0]) for r in rows[::-1]] + [(rows[0]['left'][1], rows[0]['left'][0])])
              + '</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></Folder><Folder><name>Times (every 10 s)</name>']
    for r in rows:
        if abs(r['utc'].second % 10) == 0:
            desc = (f"{r['utc']:%Y-%m-%d %H:%M:%S} UTC · capsule {r['cap'][2]:.1f} km · {'plasma' if plasma(r['t']) else 'dark capsule'}\n"
                    f"Moon el {r['moon_el']:.1f}° az {r['moon_az']:.1f}° · strip {r['width']:.2f} km · crossing {r['dur']:.2f} s")
            parts.append(f'<Placemark><name>{r["utc"]:%H:%M:%S}</name><description>{escape(desc)}</description>'
                         f'<TimeStamp><when>{r["utc"]:%Y-%m-%dT%H:%M:%SZ}</when></TimeStamp><styleUrl>#tick</styleUrl>'
                         f'<Point><coordinates>{r["lon"]:.6f},{r["lat"]:.6f},0</coordinates></Point></Placemark>')
    parts += ['</Folder><Folder><name>Capsule ground track (same seconds)</name>', line('Capsule ground track', 'track', track), '</Folder>',
              f'<Placemark><name>{escape(site[2])}</name><styleUrl>#site</styleUrl><Point><coordinates>{site[0]:.6f},{site[1]:.6f},0</coordinates></Point></Placemark>',
              '</Document></kml>']
    Path(path).write_text('\n'.join(parts) + '\n')


def plot(path, name, rows, sol, met, lon, lat, alt, plasma, ext, t_ign):
    sys.path.insert(0, '/Users/mickey/sda/starship-ITF-14/work')
    import ift14_style as st
    import matplotlib.pyplot as plt
    from matplotlib import patheffects as pe
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch, Rectangle
    x0, x1, y0, y1 = ext
    ev = {e['key']: e for e in sol['events']}
    d = sol['diag']
    site = (d['target'][1], d['target'][0])
    mid = rows[len(rows) // 2]
    ref64 = np.datetime64(mid['utc'].replace(tzinfo=None).isoformat())
    W, top_in, bot_in, side = 13.2, 0.42, 0.62, 0.012
    ax_w = W * (1 - 2 * side)
    ax_h = ax_w * (y1 - y0) / (x1 - x0) / math.cos(math.radians((y0 + y1) / 2))
    H = ax_h + top_in + bot_in
    fig = plt.figure(figsize=(W, H), facecolor=st.BG)
    ax = fig.add_axes([side, bot_in / H, ax_w / W, ax_h / H])
    ax.set_facecolor('#05070a')
    for s in ax.spines.values():
        s.set_edgecolor('#2a323c')
    title = f'{name} Lunar transit'
    span = f"{rows[0]['utc']:%Y-%m-%d %H:%M}–{rows[-1]['utc']:%H:%M} UTC"
    fig.text(side, 1 - 0.5 * top_in / H, title, color='#cfd6dd', fontsize=13, fontweight='bold', va='center', ha='left')
    fig.text(side + (0.112 * len(title) + 0.25) / W, 1 - 0.5 * top_in / H, span, color=st.FG, fontsize=12, va='center', ha='left')
    st.draw_base(ax, ext, ref64, grat=5, night=False, sun=False, label_step=5)
    glon, glat = np.meshgrid(np.arange(x0, x1 + 1e-9, 0.1), np.arange(y0, y1 + 1e-9, 0.1))
    alt_sun = st.sun_alt(ref64, glon, glat)
    shade = np.zeros(alt_sun.shape + (4,))
    shade[..., 2] = 10 / 255
    shade[..., 3] = np.where(alt_sun < -12, 0.48, np.where(alt_sun < 0, 0.32, 0.0))
    ax.imshow(shade, extent=ext, aspect='auto', origin='lower', zorder=1, interpolation='bilinear')
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1)
    solar = []
    for level, colour, lw, lab in ((0, st.SUN, 1.5, 'Sun 0°'), (-12, st.ACCENT, 1.3, 'Sun −12°')):
        if alt_sun.min() < level < alt_sun.max():
            ax.contour(glon, glat, alt_sun, levels=[level], colors=[colour], linewidths=lw, linestyles='solid', zorder=3)
            solar.append(Line2D([], [], color=colour, lw=lw, label=lab))
    halo = lambda lw: [pe.withStroke(linewidth=lw + 1.8, foreground=(0, 0, 0, 0.6))]
    PLASMA, CORE, DARK = '#ff7043', '#ffd9a0', '#d8e6f3'
    # capsule ground track, for reference
    s = (met >= ev['sm_separation']['met']) & (met <= ev['landing']['met'])
    st.plot_track(ax, lon[s], lat[s], color=PLASMA, lw=1.0, alpha=0.85, zorder=4)
    s = (met >= ev['blackout_start']['met']) & (met <= ev['blackout_end']['met'])
    st.plot_track(ax, lon[s], lat[s], color=PLASMA, lw=6, alpha=0.22, zorder=4, solid_capstyle='round')
    # transit strip and centre line
    def draw_line(axis, lw):
        runs, k = [], 0                                              # consecutive seconds of one kind, joined end to end
        while k < len(rows) - 1:
            kind = plasma(0.5 * (rows[k]['t'] + rows[k + 1]['t']))
            j = k
            while j < len(rows) - 1 and plasma(0.5 * (rows[j]['t'] + rows[j + 1]['t'])) == kind:
                j += 1
            runs.append((kind, rows[k:j + 1]))
            k = j
        for kind, rs in runs:
            axis.plot([r['lon'] for r in rs], [r['lat'] for r in rs], color=CORE if kind else DARK, lw=lw, zorder=6,
                      solid_capstyle='butt', solid_joinstyle='round', path_effects=halo(lw))
    def draw_strip(axis, lw=0.6):
        L = np.array([r['left'] for r in rows]); Rr = np.array([r['right'] for r in rows])
        axis.fill(np.r_[L[:, 1], Rr[::-1, 1]], np.r_[L[:, 0], Rr[::-1, 0]], color=CORE, alpha=0.28, lw=0, zorder=5)
        axis.plot(L[:, 1], L[:, 0], color='white', lw=lw, alpha=0.9, zorder=6)
        axis.plot(Rr[:, 1], Rr[:, 0], color='white', lw=lw, alpha=0.9, zorder=6)
    draw_line(ax, 1.6)
    # label boxes in data units (Menlo: 0.6 em per character), to keep minute labels off city labels and each other
    gx, gy = (x1 - x0) / ax_w, (y1 - y0) / ax_h
    placed = []
    def box(x, y, text, size, ha, va):
        w, h = len(text) * size * 0.6 / 72 * gx, size * 1.25 / 72 * gy
        xl = x - w / 2 if ha == 'center' else (x - w if ha == 'right' else x)
        yb = y - h / 2 if va == 'center' else (y if va == 'bottom' else y - h)
        return (xl, xl + w, yb, yb + h)
    clear = lambda b: not any(b[0] < c[1] and c[0] < b[1] and b[2] < c[3] and c[2] < b[3] for c in placed)
    st.star(ax, *site, st.SUN, ms=13)
    st.label(ax, site[0] - 0.25, site[1] - 0.42, 'Dongfeng', size=8.5, color=st.SUN, ha='center', va='top')
    placed.append(box(site[0] - 0.25, site[1] - 0.42, 'Dongfeng', 8.5, 'center', 'top'))
    # inset, upper left (clear of the line, which stays south of it): a 44 km stretch of the strip around the peak-heating second
    iw, ih = 0.27, 0.36
    ibox = [0.008, 1 - 0.014 - ih, iw, ih]
    fx, fy = lambda x: (x - x0) / (x1 - x0), lambda y: (y - y0) / (y1 - y0)
    in_inset = lambda x, y: ibox[0] - 0.01 < fx(x) < ibox[0] + iw + 0.01 and ibox[1] - 0.03 < fy(y) < ibox[1] + ih + 0.01
    assert not any(in_inset(r['lon'], r['lat'] + 0.45) for r in rows), 'inset would cover the line or its time labels'
    for txt in ax.texts:                                             # base-map labels under the inset
        tx, ty = txt.get_position()
        if in_inset(tx, ty):
            txt.set_visible(False)
    for nm, cx, cy, dx, dy, ha in CITIES:
        if not (x0 + 0.3 < cx < x1 - 0.3 and y0 + 0.2 < cy < y1 - 0.15) or in_inset(cx, cy):
            continue
        ax.plot(cx, cy, 'o', ms=3.0, mfc='#c9ccd1', mec=(8 / 255, 10 / 255, 14 / 255, 0.9), mew=0.8, zorder=7)
        st.label(ax, cx + dx, cy + dy, nm, size=7.5, color='#e3e7eb', ha=ha)
        placed += [box(cx + dx, cy + dy, nm, 7.5, ha, 'center'), box(cx, cy, 'o', 7.5, 'center', 'center')]
    for r in rows:                                                    # dots every 10 s; minute labels where they fit
        if r['utc'].second % 10 == 0:
            big = r['utc'].second == 0
            ax.plot(r['lon'], r['lat'], 'o', ms=3.6 if big else 2.2, mfc='white', mec=(0, 0, 0, 0.8), mew=0.6, zorder=7)
            b = box(r['lon'], r['lat'] + 0.32, f"{r['utc']:%H:%M:%S}", 8, 'center', 'bottom')
            if big and clear(b):
                st.label(ax, r['lon'], r['lat'] + 0.32, f"{r['utc']:%H:%M:%S}", size=8, ha='center', va='bottom')
                placed.append(b)
    pk = min(rows, key=lambda r: abs(r['t'] - ev['peak_heating']['met']))
    ins = ax.inset_axes(ibox)
    ins.set_zorder(20)
    ins.set_facecolor('#0b1016')
    half_x = 22.0 / (111.32 * math.cos(math.radians(pk['lat'])))
    half_y = half_x * (ih * ax_h) / (iw * ax_w) * math.cos(math.radians(pk['lat']))
    ie = (pk['lon'] - half_x, pk['lon'] + half_x, pk['lat'] - half_y, pk['lat'] + half_y)
    draw_strip(ins, lw=0.8)
    draw_line(ins, 1.8)
    for r in rows:
        if ie[0] < r['lon'] < ie[1] and ie[2] < r['lat'] < ie[3]:
            ins.plot(r['lon'], r['lat'], 'o', ms=3.0, mfc='white', mec=(0, 0, 0, 0.8), mew=0.5, zorder=7)
            if ie[0] + 0.08 * (ie[1] - ie[0]) < r['lon'] < ie[1] - 0.08 * (ie[1] - ie[0]):
                st.label(ins, r['lon'], r['lat'] + 0.13 * half_y, f"{r['utc']:%H:%M:%S}", size=7, ha='center', va='bottom')
    ins.set_xlim(ie[0], ie[1]); ins.set_ylim(ie[2], ie[3])
    ins.set_xticks([]); ins.set_yticks([])
    for sp in ins.spines.values():
        sp.set_edgecolor('#cfd6dd'); sp.set_linewidth(0.8)
    kx = 10.0 / (111.32 * math.cos(math.radians(pk['lat'])))
    bx0, by0 = ie[0] + 0.07 * (ie[1] - ie[0]), ie[2] + 0.07 * (ie[3] - ie[2])
    ins.plot([bx0, bx0 + kx], [by0, by0], color=st.FG, lw=1.2, solid_capstyle='butt', zorder=8)
    st.label(ins, bx0 + kx / 2, by0 + 0.03 * (ie[3] - ie[2]), '10 km', size=7, ha='center', va='bottom')
    st.label(ins, ie[1] - 0.04 * (ie[1] - ie[0]), ie[2] + 0.07 * (ie[3] - ie[2]),
             f"strip {pk['width']:.1f} km · {pk['dur']:.2f} s", size=7, ha='right', va='bottom')
    ax.add_patch(Rectangle((ie[0], ie[2]), ie[1] - ie[0], ie[3] - ie[2], fill=False, edgecolor=st.FG, lw=0.8, zorder=8))
    els = [r['moon_el'] for r in rows]; azs = [r['moon_az'] for r in rows]; wid = [r['width'] for r in rows]; dur = [r['dur'] for r in rows]
    st.hud(ax, [(f"Moon {rows[0]['illum'] * 100:.0f}% lit · el {min(els):.0f}–{max(els):.0f}° · az {min(azs):.0f}–{max(azs):.0f}°", st.FG, False),
                (f"Strip {min(wid):.1f}–{max(wid):.1f} km · crossing {min(dur):.2f}–{max(dur):.2f} s", st.FG, False)],
           x0=1 - 0.008 - 0.262, y0=0.895, lh=0.045, width=0.262, fontsize=8.5)
    handles = [Line2D([], [], color=CORE, lw=2, label='Transit · plasma'), Line2D([], [], color=DARK, lw=2, label='Transit · dark capsule'),
               Patch(facecolor=(1, 0.85, 0.63, 0.28), edgecolor='white', lw=0.6, label='Transit strip'),
               Line2D([], [], color=PLASMA, lw=1.2, label='Ground track'), Line2D([], [], color=PLASMA, lw=6, alpha=0.3, label='Plasma trail'),
               Line2D([], [], marker='o', ls='', ms=4, mfc='white', mec='k', label='Every 10 s'), *solar,
               Line2D([], [], marker='*', ls='', ms=10, mfc=st.SUN, mec='k', label='Landing')]
    fig.legend(handles=handles, loc='lower left', bbox_to_anchor=(side, 0.06 / H), ncol=math.ceil(len(handles) / 2), frameon=False, fontsize=8.0,
               labelcolor=st.FG, handlelength=2.0, columnspacing=1.2, handletextpad=0.5, borderaxespad=0.0)
    fig.text(1 - side, 0.10 / H, 'Illustration: Mickey · base map NASA Blue Marble', color=st.FGDIM, fontsize=7.5, ha='right', va='bottom')
    fig.savefig(path, dpi=300, facecolor=st.BG)
    plt.close(fig)
    return round(W * 300), round(H * 300)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--id', default='sz23-1129')
    ap.add_argument('--lon', nargs=2, type=float, default=[75.0, 100.0], help='longitude span of the centre line, deg E')
    a = ap.parse_args()
    sol = json.loads((ROOT / 'out' / f'{a.id}_solution.json').read_text())
    rows = list(csv.DictReader(open(ROOT / 'out' / f'{a.id}_trajectory.csv')))
    col = lambda k: np.array([float(r[k]) for r in rows])
    met, lon, lat, alt = col('met_s'), col('lon_deg'), col('lat_deg'), col('alt_km')
    t_ign = R.utc(sol['parameters']['t_ign_utc'])
    ev = {e['key']: e for e in sol['events']}
    name, forecast = sol['inputs']['name'], sol['inputs'].get('kind') == 'prediction'
    b0, b1 = ev['blackout_start']['met'], ev['blackout_end']['met']
    plasma = lambda t: b0 <= t <= b1
    P = np.array([R.ecef(la, lo, h) for la, lo, h in zip(lat, lon, alt)])
    lo_min, lo_max = a.lon
    # capsule seconds whose centre-line point can fall in the span: the line lies up to ~1 deg west of the capsule
    cand = [float(t) for t in np.arange(math.ceil(met[0]), math.floor(ev['landing']['met']))
            if np.interp(t, met, lon) > lo_min - 1.6 and np.interp(t, met, alt) > 0.5 and t >= ev['sm_separation']['met']]
    line = Line(met, P, t_ign, cand[0], cand[-1])
    terrain = Terrain()
    # coarse pass to find the seconds that land in the span, then the full computation on those (plus one each side)
    keep = []
    for t in cand[::5]:
        la_, lo_, _ = R.geodetic(line.centre(t, terrain))
        if lo_min - 0.3 <= lo_ <= lo_max + 0.3:
            keep.append(t)
    t_list = [t for t in cand if keep[0] - 6 <= t <= keep[-1] + 6]
    res = [r for r in compute(line, t_list, terrain)]
    for r in res:
        r['utc'] = t_ign + timedelta(seconds=r['t'])
        r['illum'] = line.illum
    inside = [r for r in res if lo_min <= r['lon'] <= lo_max]
    k0, k1 = res.index(inside[0]), res.index(inside[-1])
    out_rows = res[k0:k1 + 1]
    assert all(terrain.inside(r['lat'], r['lon']) and terrain.inside(*r['left']) and terrain.inside(*r['right']) for r in out_rows), 'line leaves the DEM'

    # sensitivity: the same Earth-fixed descent with the Moon of a shifted T0 (the page's T0 presets)
    sens = {}
    for dt in SHIFTS:
        dn, da = [], []
        for r in out_rows[::5]:
            g = line.centre(r['t'], terrain, dt_moon=dt)
            dv = g - r['G']
            dn.append(float(np.array([dv @ r['e'], dv @ r['n']]) @ r['N']))
            da.append(float(np.array([dv @ r['e'], dv @ r['n']]) @ r['T']))
        sens[f'{dt:+.0f} s'] = dict(across_km=[round(min(dn), 2), round(max(dn), 2)], along_km=[round(min(da), 2), round(max(da), 2)])
    # sensitivity to the descent profile: height differences at equal longitude between the Shenzhou-20 runs
    prof = {}
    base = ROOT / 'out' / 'sz20_trajectory.csv'
    if base.exists():
        def hl(path):
            rr = [r for r in csv.DictReader(open(path)) if r['phase'] != 'coast' or float(r['alt_km']) < 130]
            x = np.array([float(r['lon_deg']) for r in rr]); y = np.array([float(r['alt_km']) for r in rr])
            o = np.argsort(x)
            return x[o], y[o]
        xb, yb = hl(base)
        grid = np.arange(76.0, 99.0, 0.5)
        hb = np.interp(grid, xb, yb)
        dh = []
        for tag in ('_0045', '_0046', '_us76'):
            pth = ROOT / 'out' / f'sz20_trajectory{tag}.csv'
            if pth.exists():
                xv, yv = hl(pth)
                dh.append(np.abs(np.interp(grid, xv, yv) - hb))
        if dh:
            mx = float(np.max(dh))
            cot = 1 / math.tan(math.radians(min(r['moon_el'] for r in out_rows)))
            prof = dict(max_height_difference_km=round(mx, 1), line_shift_up_to_km=round(mx * cot, 1),
                        note='Shenzhou-20 sensitivity runs (ignition 00:45:00 / 00:46:30, US76 atmosphere) against the nominal: height at equal longitude, 76-99 E; the line moves by that times cot(Moon elevation), toward or away from the Moon.')

    # ---- CSV
    out = ROOT / 'out'
    csv_path = out / f'{a.id}_lunar_transit.csv'
    nl = 'north' if out_rows[0]['left'][0] > out_rows[0]['right'][0] else 'south'
    sl = 'south' if nl == 'north' else 'north'
    with open(csv_path, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['time_utc', 'met_s', 'capsule_phase', 'capsule_lon_deg', 'capsule_lat_deg', 'capsule_alt_km',
                    'center_lon_deg', 'center_lat_deg', 'terrain_m', f'{nl}_limit_lon_deg', f'{nl}_limit_lat_deg', f'{sl}_limit_lon_deg', f'{sl}_limit_lat_deg',
                    'strip_width_km', 'moon_el_deg', 'moon_az_deg', 'moon_semidiameter_arcmin', 'slant_range_km', 'capsule_rate_deg_s', 'transit_s', 'sun_el_deg'])
        for r in out_rows:
            ph = 'plasma' if plasma(r['t']) else ('dark, above 80 km' if r['t'] < b0 else 'dark, below 40 km')
            w.writerow([f"{r['utc']:%Y-%m-%dT%H:%M:%SZ}", f"{r['t']:.0f}", ph, f"{r['cap'][1]:.5f}", f"{r['cap'][0]:.5f}", f"{r['cap'][2]:.3f}",
                        f"{r['lon']:.5f}", f"{r['lat']:.5f}", f"{r['h'] * 1000:.0f}", f"{r['left'][1]:.5f}", f"{r['left'][0]:.5f}", f"{r['right'][1]:.5f}", f"{r['right'][0]:.5f}",
                        f"{r['width']:.3f}", f"{r['moon_el']:.2f}", f"{r['moon_az']:.2f}", f"{r['moon_r']:.3f}", f"{r['slant']:.1f}", f"{r['rate']:.3f}", f"{r['dur']:.3f}", f"{r['sun_el']:.1f}"])

    # ---- JSON
    els, azs = [r['moon_el'] for r in out_rows], [r['moon_az'] for r in out_rows]
    pl = [r for r in out_rows if plasma(r['t'])]
    meta = dict(
        mission=a.id, kind='forecast' if forecast else 'reconstruction', longitude_span_deg=[lo_min, lo_max],
        window_utc=[f"{out_rows[0]['utc']:%Y-%m-%dT%H:%M:%SZ}", f"{out_rows[-1]['utc']:%Y-%m-%dT%H:%M:%SZ}"],
        plasma_on_line_utc=[f"{pl[0]['utc']:%H:%M:%S}", f"{pl[-1]['utc']:%H:%M:%S}"] if pl else None,
        moon=dict(illuminated=round(line.illum, 3), phase_deg=round(line.phase, 1), elevation_deg=[round(min(els), 1), round(max(els), 1)],
                  azimuth_deg=[round(min(azs), 1), round(max(azs), 1)], semidiameter_arcmin=[round(min(r['moon_r'] for r in out_rows), 2), round(max(r['moon_r'] for r in out_rows), 2)]),
        strip_width_km=[round(min(r['width'] for r in out_rows), 2), round(max(r['width'] for r in out_rows), 2)],
        transit_s=[round(min(r['dur'] for r in out_rows), 3), round(max(r['dur'] for r in out_rows), 3)],
        capsule_alt_km=[round(min(r['cap'][2] for r in out_rows), 1), round(max(r['cap'][2] for r in out_rows), 1)],
        sun_el_deg=[round(min(r['sun_el'] for r in out_rows), 1), round(max(r['sun_el'] for r in out_rows), 1)],
        timing_sensitivity=dict(note='Centre-line shift across (left of travel positive) and along the line when the whole descent happens earlier (-) or later (+) over the same ground (T0 shift).', **sens),
        descent_profile_sensitivity=prof or None,
        inputs=dict(trajectory=f'out/{a.id}_trajectory.csv', solution=f'out/{a.id}_solution.json', moon='JPL DE440s (~/JPLDE/de440s.bsp), apparent geocentric, ITRS via skyfield',
                    terrain=terrain.source, moon_radius_km=R_MOON),
        notes=['Model forecast, not official ephemeris: the line moves with the trajectory. Within the strip the capsule crosses the Moon; on the centre line through its centre.',
               'The strip is about a kilometre wide, while the forecast trajectory is uncertain by more: timing (see timing_sensitivity), the descent profile (descent_profile_sensitivity) and the ground track itself, which turns about the aim point between orbit updates (several km at the western end).',
               'Before 80 km and below 40 km the capsule is dark (Earth shadow): a silhouette of 2.5 m against the Moon, a telescope target. Between 80 and 40 km it is inside its plasma sheath and self-luminous.',
               'Terrain: ETOPO1 1 arc-minute, sea-level heights used as ellipsoidal heights (geoid tens of metres, ignored). 1 km of terrain moves the line by about cot(Moon elevation) km.',
               'The separated service and orbital modules are not modeled. No refraction (common to Moon and capsule), no weather.'])
    (out / f'{a.id}_lunar_transit.json').write_text(json.dumps(meta, indent=1, ensure_ascii=False))

    # ---- KML
    track = [(float(np.interp(r['t'], met, lon)), float(np.interp(r['t'], met, lat))) for r in out_rows]
    site = (sol['diag']['target'][1], sol['diag']['target'][0], 'Dongfeng landing site')
    desc = (f"{name} return, {'forecast' if forecast else 'reconstruction'} of {sol['diag']['landing_utc'][:10]}: ground strip from which the capsule crosses the Moon, "
            f"{meta['window_utc'][0][11:19]}-{meta['window_utc'][1][11:19]} UTC, {lo_min:g}-{lo_max:g} E. Moon {line.illum * 100:.0f}% lit, elevation {min(els):.0f}-{max(els):.0f} deg. "
            f"Strip {meta['strip_width_km'][0]:.1f}-{meta['strip_width_km'][1]:.1f} km wide, crossing {meta['transit_s'][0]:.2f}-{meta['transit_s'][1]:.2f} s. "
            'Model forecast, not official; positions uncertain by more than the strip width. Illustration: Mickey.')
    write_kml(out / f'{a.id}_lunar_transit.kml', f"{name} lunar transit {sol['diag']['landing_utc'][:10]}", out_rows, track, site, desc, plasma)

    # ---- map
    la_all = [r['lat'] for r in out_rows] + [r['cap'][0] for r in out_rows]
    x0, x1, y0, y1 = lo_min - 0.6, lo_max + 1.6, math.floor(min(la_all) - 2.2), math.ceil(max(la_all) + 2.0)
    # room for the upper-left inset (27 % of the width, the top 36 % of the height) above the line and its time labels
    while any((r['lon'] - x0) / (x1 - x0) < 0.29 and (r['lat'] + 0.45 - y0) / (y1 - y0) > 0.59 for r in out_rows):
        y1 += 1
    ext = (x0, x1, y0, y1)
    wpx, hpx = plot(out / f'{a.id}_lunar_transit.png', name, out_rows, sol, met, lon, lat, alt, plasma, ext, t_ign)
    print(f"{len(out_rows)} s, {meta['window_utc'][0][11:19]}-{meta['window_utc'][1][11:19]} UTC; Moon {line.illum * 100:.0f}% lit, el {min(els):.1f}-{max(els):.1f} deg; "
          f"strip {meta['strip_width_km']} km; crossing {meta['transit_s']} s")
    print('timing:', json.dumps(sens))
    print('profile:', prof)
    print(f'wrote out/{a.id}_lunar_transit.csv .kml .json .png ({wpx}x{hpx} px)')


if __name__ == '__main__':
    main()
