#!/usr/bin/env python3
"""Shenzhou return: deorbit burn, coast, service-module separation, lifting capsule entry, parachutes, touchdown.

3-DOF point-mass simulation in the Earth-fixed rotating frame (WGS-84 ellipsoid, J2 gravity, Coriolis and
centrifugal terms), a co-rotating atmosphere (NRLMSIS 2.1 column or US76), a finite constant-acceleration
retrograde deorbit burn, capsule drag and lift with Mach-dependent coefficients and bank-angle steering (one solved
reversal, or deadband lateral guidance), then drogue and main parachutes to the terrain height of the landing site. The orbit before the burn is
SGP4 from the spacecraft's own element set.

Reconstruction (a mission file with a "reported" block): free parameters solved against the reported landing point
and time (least squares) for a given burn ignition time (the reported orbital-module separation minute plus the
attitude slew):
    dv       burn delta-v                         -> landing time (the entry angle follows)
    sigma    bank-angle magnitude                 -> down-range
    t_rev    time of the single bank reversal     -> cross-range

Prediction (a mission file with "kind": "prediction" and a "target" block, written by tools/css_orbit.py): the burn
delta-v and the bank magnitude are taken from an earlier reconstruction, and the landing time is an output:
    t_ign    burn ignition time                   -> down-range
    t_rev    time of the single bank reversal     -> cross-range
The ignition is then put on a whole second and the bank magnitude takes up the fraction (a few tenths of a degree).
If the reversal alone cannot reach the site (a pass well to one side), the bank magnitude is solved as well.

Deadband lateral guidance (solver.lateral in the mission file; the forecasts use it): instead of one reversal, the
bank sign flips whenever the predicted cross-track offset (now plus the drift over a look-ahead time) leaves a band
that narrows with speed, at least a roll time after the previous reversal, as entry guidance does; below a cut-off
speed the sign is held. The offset is measured from the capsule's natural path: the same descent flown with the
lift's sideways part averaged out (lift L/D cos(bank) in the vertical plane), which stays within a couple of km of the
orbit's ground track. (On the rotating Earth that path is not the great circle to the target, which bows poleward of
it.) One long one-sided bank followed by a single reversal swings the track tens of km to one side; the band keeps it
near the natural path. The fourth parameter is the band's centre at the end of the path, a cross-track bias in km
(ramped in along the path), which takes up the small cross-range left between the natural path and the aim point:
    t_ign    burn ignition time                   -> down-range
    bias     cross-track bias of the band (km)    -> cross-range

    python model/shenzhou_reentry.py --mission model/missions/sz20.json --solve [--atmo msis|us76]
    python model/shenzhou_reentry.py --mission model/missions/sz20.json --export     # from the cached solution
    python model/shenzhou_reentry.py ... --solve --tign 00:45:00 --tag _0045   # other ignition times
    python model/shenzhou_reentry.py ... --nominal --tign 00:46:00 --dv 120 --sigma 45 --trev 2000

Outputs (out/<id>_*): solution JSON (parameters, events, diagnostics) and a 1 s trajectory CSV."""
import sys, json, argparse, csv, bisect
from pathlib import Path
from datetime import datetime, timezone, timedelta
import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import least_squares
from sgp4.api import Satrec, jday

sys.path.insert(0, str(Path(__file__).resolve().parent))
from atmo import Atmosphere

ROOT = Path(__file__).resolve().parents[1]
MU, J2, OM = 398600.4418, 1.08262668e-3, 7.2921159e-5          # km^3/s^2, -, rad/s
A_E, E2 = 6378.137, 0.00669437999014                           # WGS-84
G0 = 9.80665
W = np.array([0.0, 0.0, OM])


# ---------------------------------------------------------------- frames and geometry
def utc(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00')).astimezone(timezone.utc)


def iso(t):
    return (t + timedelta(microseconds=500000)).strftime('%Y-%m-%dT%H:%M:%SZ')     # rounded to the second


def gmst_rad(t):
    """IAU-82 Greenwich mean sidereal time, UTC taken as UT1 (error < 1 s of time, ~0.004 deg)."""
    jd = 2440587.5 + t.timestamp() / 86400.0
    T = (jd - 2451545.0) / 36525.0
    g = 67310.54841 + (876600.0 * 3600 + 8640184.812866) * T + 0.093104 * T**2 - 6.2e-6 * T**3
    return np.radians((g % 86400.0) / 240.0)


def teme_to_ecef(r, v, t):
    g = gmst_rad(t)
    c, s = np.cos(g), np.sin(g)
    R = np.array([[c, s, 0.0], [-s, c, 0.0], [0.0, 0.0, 1.0]])
    re = R @ np.asarray(r)
    return re, R @ np.asarray(v) - np.cross(W, re)


def geodetic(r):
    """ECEF km -> (lat deg, lon deg, h km) above WGS-84 (Bowring)."""
    x, y, z = r
    p = np.hypot(x, y)
    b = A_E * np.sqrt(1 - E2)
    ep2 = E2 / (1 - E2)
    th = np.arctan2(z * A_E, p * b)
    lat = np.arctan2(z + ep2 * b * np.sin(th)**3, p - E2 * A_E * np.cos(th)**3)
    N = A_E / np.sqrt(1 - E2 * np.sin(lat)**2)
    return np.degrees(lat), np.degrees(np.arctan2(y, x)), p / np.cos(lat) - N


def ecef(lat, lon, h):
    la, lo = np.radians(lat), np.radians(lon)
    N = A_E / np.sqrt(1 - E2 * np.sin(la)**2)
    return np.array([(N + h) * np.cos(la) * np.cos(lo), (N + h) * np.cos(la) * np.sin(lo), (N * (1 - E2) + h) * np.sin(la)])


def gravity(r):
    x, y, z = r
    rr = np.linalg.norm(r)
    k = 1.5 * J2 * MU * A_E**2 / rr**5
    zz = 5 * z * z / rr**2
    return -MU * r / rr**3 + k * np.array([x * (zz - 1), y * (zz - 1), z * (zz - 3)])


def offsets_km(lat, lon, lat_t, lon_t):
    """(north, east) km of (lat, lon) from the target."""
    dn = (lat - lat_t) * 111.2
    de = ((lon - lon_t + 540) % 360 - 180) * 111.2 * np.cos(np.radians(lat_t))
    return dn, de


def great_circle_km(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dl = np.radians(lon2 - lon1)
    a = np.sin((p2 - p1) / 2)**2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2)**2
    return 2 * 6371.0 * np.arcsin(np.sqrt(a))


# ---------------------------------------------------------------- vehicle aerodynamics
def capsule_aero(M, ld_hyp, cd_hyp):
    """(C_D, L/D) of the trimmed capsule vs Mach. Hypersonic values from the mission file; a supersonic drag
    rise and a subsonic drop typical of Soyuz-class blunt capsules; the trim lift fades through transonic flight."""
    cd = cd_hyp * np.interp(M, [0.6, 0.9, 1.2, 2.0, 4.0], [0.81, 0.92, 1.08, 1.09, 1.0])
    ld = ld_hyp * np.interp(M, [0.8, 1.2, 2.0, 6.0], [0.0, 0.33, 0.67, 1.0])
    return cd, ld


class Mission:
    def __init__(self, path):
        self.path = Path(path)
        self.cfg = json.loads(self.path.read_text())
        c = self.cfg
        self.id, self.name = c['id'], c['name']
        self.sat = Satrec.twoline2rv(c['tle']['line1'], c['tle']['line2'])
        self.prediction = c.get('kind') == 'prediction'
        rep, des, veh = c['target' if self.prediction else 'reported'], c['design'], c['vehicle']
        self.t_land_rep = None if self.prediction else utc(rep['landing_utc'])
        self.t_omsep_rep = None if self.prediction else utc(rep['om_separation_utc'])
        self.atmo_epoch = rep['landing_estimate_utc'] if self.prediction else rep['landing_utc']
        self.site = (rep['landing_lat'], rep['landing_lon'])
        self.h_site = rep['landing_alt_km']
        self.gamma_ref, self.gamma_ref_km = des['gamma_ref_deg'], des['gamma_ref_km']
        self.burn_dur = des['burn_duration_s']
        self.h_sep, self.h_trim, self.h_ei = des['h_sm_separation_km'], des['h_trim_km'], des['h_ei_km']
        self.h_black = des['h_blackout_km']
        self.h_chute, self.h_main, self.h_shield = des['h_chute_km'], des['h_main_km'], des['h_shield_km']
        self.m_rm, self.m_shield, self.m_sm = veh['rm_mass_kg'], veh['shield_mass_kg'], veh['sm_mass_kg']
        self.S = np.pi * veh['diameter_m']**2 / 4
        self.ld_hyp, self.cd_hyp = veh['ld_hypersonic'], veh['cd_hypersonic']
        self.rn = veh['nose_radius_m']
        self.cds_drogue, self.cds_main = veh['drogue_cds_m2'], veh['main_cds_m2']
        self.t_ref = utc(c['solver']['t_ign_utc'])                # ignition; a run may offset it by t_ign seconds
        self.lateral = c['solver'].get('lateral')                 # deadband lateral guidance, or None (one reversal)


class Sim:
    """One descent. Parameters: t_ign (s after mission.t_ref), dv (m/s), sigma (deg) and steer: the MET of the single
    bank reversal (s after ignition), or under deadband lateral guidance (mission.lateral) the cross-track bias (km)."""

    def __init__(self, mission, atmo, t_ign, dv, sigma, steer, in_plane=False):
        self.m, self.atmo = mission, atmo
        self.t_ign, self.dv, self.sigma = float(t_ign), float(dv), float(sigma)
        self.in_plane = in_plane                                   # lift L/D cos(bank) in the vertical plane, no side force
        self.guided = bool(mission.lateral) and not in_plane
        self.bias = float(steer) if self.guided else 0.0
        self.t_rev = 9e9 if self.guided else float(steer)
        self.revs, self.sign0 = [], 1.0                            # guided: reversal METs and the first bank sign
        self.t0 = mission.t_ref + timedelta(seconds=self.t_ign)   # ignition UTC; MET is measured from it
        self.segments = []

    # ---- state on the pre-burn orbit (SGP4 from the spacecraft's element set) at MET s
    def orbit_state(self, met):
        t = self.t0 + timedelta(seconds=float(met))
        jd, fr = jday(t.year, t.month, t.day, t.hour, t.minute, t.second + t.microsecond * 1e-6)
        e, r, v = self.m.sat.sgp4(jd, fr)
        if e != 0:
            raise RuntimeError(f'SGP4 error {e}')
        return teme_to_ecef(r, v, t)

    # ---- aerodynamics per phase: returns (CdS m^2, L/D, mass kg)
    def aero(self, phase, M, t):
        m = self.m
        cd, ld = capsule_aero(M, m.ld_hyp, m.cd_hyp)
        if phase == 'coast':                      # RM + SM stack, blunt end first after the burn; negligible above 145 km
            return cd * m.S, 0.0, m.m_rm + m.m_sm
        if phase == 'entry':
            return cd * m.S, ld, m.m_rm
        if phase == 'drogue':                      # pilot + drogue inflate over 2 s
            return cd * m.S + m.cds_drogue * min(1.0, (t - self.t_chute) / 2.0), 0.0, m.m_rm
        if phase in ('main', 'main2'):             # drogue released; main reefed 8 s, then full, each over ~2-3 s
            tau = t - self.t_main
            cds = m.cds_main * (0.35 * min(1.0, tau / 2.0) + 0.65 * np.clip((tau - 8.0) / 3.0, 0, 1))
            return cds, 0.0, m.m_rm - (m.m_shield if phase == 'main2' else 0.0)
        raise ValueError(phase)

    def bank(self, t):
        if self.guided:
            n = bisect.bisect_right(self.revs, t)
            return np.radians(abs(self.sigma) * self.sign0 * (-1.0) ** n)
        return np.radians(self.sigma if t < self.t_rev else -self.sigma)

    # ---- deadband lateral guidance
    @staticmethod
    def azimuth(y):
        """Earth-relative velocity azimuth (deg, clockwise from north) at state y."""
        r, v = y[:3], y[3:]
        lat, lon, _ = geodetic(r)
        la, lo = np.radians(lat), np.radians(lon)
        e = np.array([-np.sin(lo), np.cos(lo), 0.0])
        n = np.array([-np.sin(la) * np.cos(lo), -np.sin(la) * np.sin(lo), np.cos(la)])
        return float(np.degrees(np.arctan2(v @ e, v @ n)))

    def reference_path(self):
        """The natural path: this descent with the lift's sideways part averaged out, sampled every second of the
        entry as unit position vectors, along-path distance (km) and Earth-relative velocity azimuths."""
        ref = Sim(self.m, self.atmo, self.t_ign, self.dv, self.sigma, 0.0, in_plane=True).run()
        if not ref.ok:
            raise RuntimeError('reference run failed')
        tt = np.arange(ref.t_sep, ref.t_chute, 1.0)
        ys = [ref.state(t)[1] for t in tt]
        self.ref_u = np.array([y[:3] / np.linalg.norm(y[:3]) for y in ys])
        self.ref_psi = np.unwrap(np.radians([self.azimuth(y) for y in ys]))
        self.ref_s = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(self.ref_u, axis=0), axis=1))] * A_E
        self.ref_land = ref.land

    def path_frame(self, y):
        """Position relative to the natural path at its nearest point (linear between samples): cross-track km
        (positive to the right of the path), along-path km, heading error deg (positive to the right)."""
        u = y[:3] / np.linalg.norm(y[:3])
        U = self.ref_u
        k = int(np.argmax(U @ u))
        j = k + 1 if k + 1 < len(U) and (k == 0 or U[k + 1] @ u > U[k - 1] @ u) else k - 1
        a, b = (k, j) if j > k else (j, k)
        d = U[b] - U[a]
        f = float(np.clip((u - U[a]) @ d / (d @ d), 0.0, 1.0))
        n_right = np.cross(U[b], U[a])
        n_right /= np.linalg.norm(n_right)
        x = A_E * float(np.arcsin(np.clip(u @ n_right, -1.0, 1.0)))
        along = self.ref_s[a] + f * (self.ref_s[b] - self.ref_s[a])
        psi_ref = np.degrees(self.ref_psi[a] + f * (self.ref_psi[b] - self.ref_psi[a]))
        return x, along, (self.azimuth(y) - psi_ref + 180.0) % 360.0 - 180.0

    def deadband(self, y):
        """Half-width of the cross-track band (km): narrows linearly with Earth-relative speed; held open below the
        cut-off speed (no more reversals)."""
        L = self.m.lateral
        v = float(np.linalg.norm(y[3:]))
        if v < L['v_stop_kms']:
            return 1e6
        f = np.clip((v - L['v_lo_kms']) / (L['v_hi_kms'] - L['v_lo_kms']), 0.0, 1.0)
        return L['deadband_lo_km'] + f * (L['deadband_hi_km'] - L['deadband_lo_km'])

    def lateral_g(self, y, sgn):
        """Reversal function for the current bank sign: the predicted cross-track offset (now plus the drift over the
        look-ahead time at the current heading error) against the edge of the band the bank is driving toward. The
        band is centred on the bias offset, ramped in along the path. Crosses zero where the bank must reverse."""
        L = self.m.lateral
        x, along, e = self.path_frame(y)
        x_pred = x + float(np.linalg.norm(y[3:])) * np.sin(np.radians(e)) * L['lookahead_s']
        c = self.bias * min(along / self.ref_s[-1], 1.0)
        return x_pred - (c + self.deadband(y)) if sgn > 0 else x_pred - (c - self.deadband(y))

    def _entry_guided(self, t_start, y0, max_step=2.0):
        """Entry from service-module separation to the parachute height, integrated piece by piece between bank
        reversals; each reversal is a state event where the predicted cross-track offset reaches the edge of the
        band, at least min_gap_s after the previous one (the roll time)."""
        m, L = self.m, self.m.lateral
        self.revs = []
        self.reference_path()
        self.sign0 = 1.0 if self.bias >= 0 else -1.0
        t, y = t_start, y0

        def stop(t, y):
            return geodetic(y[:3])[2] - m.h_chute
        stop.terminal, stop.direction = True, -1
        integrate = lambda t0, t1, y, ev: solve_ivp(self.rhs('entry'), (t0, t1), y, method='DOP853', rtol=1e-9, atol=1e-9,
                                                    max_step=max_step, dense_output=True, events=ev)
        for _ in range(400):
            sgn = self.sign0 * (-1.0) ** len(self.revs)
            if self.revs and t < self.revs[-1] + L['min_gap_s']:          # hold the new sign through the roll
                sol = integrate(t, self.revs[-1] + L['min_gap_s'], y, [stop])
                if len(sol.t_events[0]):
                    te = float(sol.t_events[0][0])
                    self.segments.append(('entry', t, te, sol))
                    return te, sol.y_events[0][0]
                self.segments.append(('entry', t, float(sol.t[-1]), sol))
                t, y = float(sol.t[-1]), sol.y[:, -1]
                continue
            if sgn * self.lateral_g(y, sgn) > 0:                               # already past the edge: reverse now
                self.revs.append(t)
                continue

            def rev(t, y, sgn=sgn):
                return self.lateral_g(y, sgn)
            rev.terminal, rev.direction = True, (1 if sgn > 0 else -1)
            sol = integrate(t, t + 7200.0, y, [stop, rev])
            if len(sol.t_events[0]):
                te = float(sol.t_events[0][0])
                self.segments.append(('entry', t, te, sol))
                return te, sol.y_events[0][0]
            if len(sol.t_events[1]):
                te = float(sol.t_events[1][0])
                self.segments.append(('entry', t, te, sol))
                self.revs.append(te)
                t, y = te, sol.y_events[1][0]
                continue
            return None
        raise RuntimeError('more than 400 guidance steps')

    def accel(self, t, y, phase, diag=False):
        r, v = y[:3], y[3:]
        a = gravity(r) - 2 * np.cross(W, v) - np.cross(W, np.cross(W, r))
        if phase == 'coast' and 0.0 <= t < self.m.burn_dur:
            vi = v + np.cross(W, r)
            a = a - (self.dv / 1000.0 / self.m.burn_dur) * vi / np.linalg.norm(vi)
        lat, lon, h = geodetic(r)
        aero = np.zeros(3)
        rho = Mach = q = 0.0
        if h < 300.0:
            rho, T, c = self.atmo(h)
            V = np.linalg.norm(v) * 1000.0
            Mach = V / c
            cds, ld, mass = self.aero(phase, Mach, t)
            D = 0.5 * rho * V * V * cds / mass / 1000.0           # km/s^2
            vh = v / np.linalg.norm(v)
            up = r / np.linalg.norm(r)
            l0 = up - (up @ vh) * vh
            l0 /= np.linalg.norm(l0)
            side = np.cross(vh, l0)
            s = self.bank(t) if phase == 'entry' else 0.0
            if self.in_plane and phase == 'entry':
                aero = -D * vh + ld * D * np.cos(np.radians(self.sigma)) * l0
            else:
                aero = -D * vh + ld * D * (np.cos(s) * l0 + np.sin(s) * side)
            q = 0.5 * rho * V * V
            a = a + aero
        if diag:
            return a, dict(aero=aero, rho=rho, mach=Mach, q=q, h=h, lat=lat, lon=lon)
        return a

    def rhs(self, phase):
        return lambda t, y: np.r_[y[3:], self.accel(t, y, phase)]

    def _segment(self, phase, t_start, y0, h_stop, max_step, t_max=7200.0):
        def stop(t, y):
            return geodetic(y[:3])[2] - h_stop
        stop.terminal, stop.direction = True, -1
        sol = solve_ivp(self.rhs(phase), (t_start, t_start + t_max), y0, method='DOP853', rtol=1e-9, atol=1e-9,
                        max_step=max_step, dense_output=True, events=[stop])
        if not len(sol.t_events[0]):
            return None
        self.segments.append((phase, t_start, float(sol.t_events[0][0]), sol))
        return float(sol.t_events[0][0]), sol.y_events[0][0]

    def run(self):
        m = self.m
        self.segments = []
        self.ok = False
        r0, v0 = self.orbit_state(0.0)
        out = self._segment('coast', 0.0, np.r_[r0, v0], m.h_sep, 10.0)
        if out is None:
            return self
        self.t_sep, y = out
        out = self._entry_guided(self.t_sep, y) if self.guided else self._segment('entry', self.t_sep, y, m.h_chute, 2.0)
        if out is None:
            return self
        self.t_chute, y = out
        out = self._segment('drogue', self.t_chute, y, m.h_main, 0.5)
        if out is None:
            return self
        self.t_main, y = out
        out = self._segment('main', self.t_main, y, m.h_shield, 0.5)
        if out is None:
            return self
        self.t_shield, y = out
        out = self._segment('main2', self.t_shield, y, m.h_site, 0.5, t_max=3600.0)
        if out is None:
            return self
        self.t_land, y = out
        self.land = geodetic(y[:3])
        self.ok = True
        return self

    # ---- sampling
    def state(self, t):
        for phase, ta, tb, sol in self.segments:
            if t <= tb or (phase, ta, tb, sol) is self.segments[-1]:
                y = sol.sol(min(max(t, ta), tb))
                return phase, y
        raise ValueError(t)

    def sample(self, t):
        """Full diagnostic record at MET t."""
        phase, y = self.state(t)
        r, v = y[:3], y[3:]
        a, d = self.accel(t, y, phase, diag=True)
        vi = v + np.cross(W, r)
        up = r / np.linalg.norm(r)
        V = np.linalg.norm(v)
        gam_rel = np.degrees(np.arcsin(np.clip((v @ up) / V, -1, 1)))
        gam_in = np.degrees(np.arcsin(np.clip((vi @ up) / np.linalg.norm(vi), -1, 1)))
        g = np.linalg.norm(d['aero']) * 1000.0 / G0
        qdot = 1.7415e-4 * np.sqrt(d['rho'] / self.m.rn) * (V * 1000.0)**3 / 1e4    # Sutton-Graves, W/cm^2
        dr = great_circle_km(d['lat'], d['lon'], *self.m.site)
        return dict(met=t, phase=phase, lat=d['lat'], lon=d['lon'], alt=d['h'], v_rel=V, v_in=np.linalg.norm(vi),
                    mach=d['mach'], fpa_rel=gam_rel, fpa_in=gam_in, g=g, q=d['q'] / 1000.0, qdot=qdot,
                    bank=np.degrees(self.bank(t)) if phase == 'entry' else 0.0, range_km=dr, rho=d['rho'])

    def crossing(self, h, t_lo=None, t_hi=None):
        """MET of the first downward crossing of altitude h within [t_lo, t_hi] (dense solutions, bisection)."""
        lo = self.segments[0][1] if t_lo is None else t_lo
        hi = self.segments[-1][2] if t_hi is None else t_hi
        f = lambda t: geodetic(self.state(t)[1][:3])[2] - h
        tt = np.linspace(lo, hi, 400)
        vals = np.array([f(t) for t in tt])
        idx = np.where((vals[:-1] > 0) & (vals[1:] <= 0))[0]
        if not len(idx):
            return None
        a, b = tt[idx[0]], tt[idx[0] + 1]
        for _ in range(50):
            c = 0.5 * (a + b)
            if f(c) > 0:
                a = c
            else:
                b = c
        return 0.5 * (a + b)

    def deorbit_perigee(self):
        """Osculating perigee height (above the equatorial radius) just after the burn."""
        _, y = self.state(self.m.burn_dur + 1.0)
        r, v = y[:3], y[3:] + np.cross(W, y[:3])
        rr = np.linalg.norm(r)
        a = 1 / (2 / rr - (v @ v) / MU)
        e = np.linalg.norm(np.cross(v, np.cross(r, v)) / MU - r / rr)
        return a * (1 - e) - A_E, a, e


# ---------------------------------------------------------------- solving
def residuals(x, mission, atmo, t_ign, verbose=False):
    s = Sim(mission, atmo, t_ign, *x).run()
    if not s.ok:
        return np.array([1e3, 1e3, 1e3])
    dn, de = offsets_km(s.land[0], s.land[1], *mission.site)
    dt_land = (s.t0 + timedelta(seconds=s.t_land) - mission.t_land_rep).total_seconds()
    w = mission.cfg['solver']['weights']
    res = np.array([dn / w['position_km'], de / w['position_km'], dt_land / w['time_s']])
    if verbose:
        print(f'  x={np.round(x, 3)}  miss N {dn:+.2f} km E {de:+.2f} km  dt_land {dt_land:+.1f} s', flush=True)
    return res


def solve(mission, atmo, t_ign):
    """Solve (dv, bank, reversal time) for the landing point and time at a fixed ignition time (s after t_ref)."""
    sv = mission.cfg['solver']
    s = Sim(mission, atmo, t_ign, sv['dv_guess_ms'], 0.0, 9e9).run()
    if not s.ok:
        raise RuntimeError('nominal run failed')
    t_ei = s.crossing(mission.h_ei, s.t_sep, s.t_chute)
    best = None
    for sig0 in (sv['sigma_guess_deg'], -sv['sigma_guess_deg']):
        x = np.array([sv['dv_guess_ms'], sig0, t_ei + sv['t_rev_after_ei_guess_s']])
        r = least_squares(residuals, x, args=(mission, atmo, t_ign), x_scale=[5.0, 10.0, 60.0],
                          bounds=([60.0, -89.0, 600.0], [250.0, 89.0, 3000.0]),
                          diff_step=[2e-3, 2e-2, 2e-2], max_nfev=150, xtol=1e-6, ftol=1e-8)
        print(f'  start sigma {sig0:+.0f}: dv {r.x[0]:.2f} m/s  bank {r.x[1]:+.2f} deg  reversal T+{r.x[2]:.0f} s  cost {r.cost:.4g}  residuals {np.round(r.fun, 3)}', flush=True)
        if best is None or r.cost < best.cost:
            best = r
    return best.x


def newton2(f, x, steps, lo, hi, tol=0.02, max_iter=25):
    """Damped Newton iteration for two residuals in two unknowns, with fixed finite-difference steps (the library
    solver's relative steps are far too small for an ignition time near zero). Returns (x, |f|)."""
    x = np.array(x, float)
    r = f(x)
    for _ in range(max_iter):
        if np.hypot(*r) < tol:
            break
        J = np.empty((2, 2))
        for k in range(2):
            d = steps[k] if x[k] + steps[k] <= hi[k] else -steps[k]
            y = x.copy()
            y[k] += d
            J[:, k] = (f(y) - r) / d
        try:
            dx = np.linalg.lstsq(J, -r, rcond=1e-6)[0]
        except np.linalg.LinAlgError:
            break
        lam, better = 1.0, False
        while lam > 1 / 64:
            y = np.clip(x + lam * dx, lo, hi)
            ry = f(y)
            if np.hypot(*ry) < np.hypot(*r):
                x, r, better = y, ry, True
                break
            lam /= 2
        if not better:
            break
    return x, float(np.hypot(*r))


def solve_prediction_guided(mission, atmo):
    """Deadband lateral guidance: solve the ignition time (down-range) and the cross-track bias (cross-range) for the
    aim point with the burn delta-v and bank magnitude given; then put the ignition on a whole second and let the bank
    magnitude and the bias take up the fraction. Returns (t_ign, [dv, sigma, bias_km])."""
    sv = mission.cfg['solver']
    dv, sig = sv['dv_ms'], abs(sv['sigma_deg'])

    def miss(t_ign, sigma, bias):
        s = Sim(mission, atmo, t_ign, dv, sigma, bias).run()
        return np.array(offsets_km(s.land[0], s.land[1], *mission.site)) if s.ok else np.array([1e3, 1e3])
    x, km = newton2(lambda x: miss(x[0], sig, x[1]), [0.0, 0.0], [2.0, 0.5], [-900.0, -40.0], [900.0, 40.0])
    print(f'  deadband guidance: ignition {x[0]:+.1f} s  cross-track bias {x[1]:+.2f} km  miss {km:.3f} km', flush=True)
    t_whole = float(round(x[0]))
    y, km = newton2(lambda y: miss(t_whole, y[0], y[1]), [sig, x[1]], [0.5, 0.5], [0.5 * sig, -40.0], [1.5 * sig, 40.0])
    print(f'  ignition on the whole second {t_whole:+.0f} s: bank {y[0]:.2f} deg  cross-track bias {y[1]:+.2f} km  miss {km:.3f} km', flush=True)
    return t_whole, [dv, y[0], y[1]]


def solve_prediction(mission, atmo):
    """Solve the ignition time (s after the first guess) and the bank reversal for the landing point, with the burn
    delta-v and the bank magnitude given. Both bank directions are tried. Returns (t_ign, [dv, sigma, t_rev])."""
    if mission.lateral:
        return solve_prediction_guided(mission, atmo)
    sv = mission.cfg['solver']
    dv = sv['dv_ms']

    def miss(t_ign, sigma, t_rev):
        s = Sim(mission, atmo, t_ign, dv, sigma, t_rev).run()
        return np.array(offsets_km(s.land[0], s.land[1], *mission.site)) if s.ok else np.array([1e3, 1e3])

    best = None
    for sign in (1.0, -1.0):
        sig = sign * sv['sigma_deg']
        s = Sim(mission, atmo, 0.0, dv, sig, 9e9).run()
        t_ei = s.crossing(mission.h_ei, s.t_sep, s.t_chute)
        span = s.t_chute - t_ei
        # MET runs from ignition, so the entry interface keeps its MET when the ignition time moves
        f = lambda x: miss(x[0], sig, t_ei + x[1])
        x, km = newton2(f, [0.0, sv['t_rev_after_ei_guess_s']], [2.0, 10.0], [-900.0, 0.0], [900.0, span])
        print(f'  bank {sig:+.0f} deg first: ignition {x[0]:+.1f} s  reversal {x[1]:.0f} s after entry (of {span:.0f} s to the parachute)  miss {km:.3f} km', flush=True)
        # both directions usually reach the site; keep the one whose reversal is nearer the middle of the entry
        score = km if km > 0.05 else 0.05 * abs(x[1] / span - 0.5)
        if best is None or score < best[3]:
            best = (km, x[0], [dv, sig, t_ei + x[1]], score)
    if best[0] <= 1.0:
        # put the ignition on a whole second (the page's T0 and the tables are in seconds) and let the bank magnitude
        # and the reversal take up the fraction: a few tenths of a degree
        t_whole, sig, t_ei = float(round(best[1])), best[2][1], None
        s = Sim(mission, atmo, t_whole, dv, sig, best[2][2]).run()
        t_ei = s.crossing(mission.h_ei, s.t_sep, s.t_chute)
        lo, hi = sorted((0.5 * sig, 1.5 * sig))
        x, km = newton2(lambda x: miss(t_whole, x[0], t_ei + x[1]), [sig, best[2][2] - t_ei], [0.5, 10.0], [lo, 0.0], [hi, s.t_chute - t_ei])
        print(f'  ignition on the whole second {t_whole:+.0f} s: bank {x[0]:+.2f} deg  reversal {x[1]:.0f} s after entry  miss {km:.3f} km', flush=True)
        if km < 0.05:
            return t_whole, [dv, x[0], t_ei + x[1]]
    if best[0] > 1.0:
        # one reversal cannot close the cross-range: fly one side only and solve the bank magnitude with the ignition time
        for sign in (1.0, -1.0):
            lo, hi = sorted((sign * 5.0, sign * 85.0))
            x, km = newton2(lambda x: miss(x[0], x[1], 9e9), [best[1], sign * 60.0], [2.0, 1.0], [-900.0, lo], [900.0, hi])
            print(f'  one-sided bank {x[1]:+.1f} deg: ignition {x[0]:+.1f} s  miss {km:.3f} km', flush=True)
            if km < best[0]:
                best = (km, x[0], [dv, x[1], 9e9], km)
    return best[1], best[2]


# ---------------------------------------------------------------- export
def events_and_diag(s, mission, atmo_name):
    m = mission
    t_ei = s.crossing(m.h_ei, s.t_sep, s.t_chute)
    t_trim = s.crossing(m.h_trim, s.t_sep, s.t_chute)
    t_b0 = s.crossing(m.h_black[0], s.t_sep, s.t_chute)
    t_b1 = s.crossing(m.h_black[1], s.t_sep, s.t_chute)
    tt = np.arange(s.t_sep, s.t_chute, 0.5)
    rec = [s.sample(t) for t in tt]
    G = np.array([r['g'] for r in rec]); Q = np.array([r['qdot'] for r in rec]); Mh = np.array([r['mach'] for r in rec])
    i_g, i_q = int(np.argmax(G)), int(np.argmax(Q))
    below = lambda lev: float(tt[np.argmax(Mh < lev)]) if np.any(Mh < lev) else None
    ei = s.sample(t_ei)
    gref = s.sample(s.crossing(m.gamma_ref_km, s.t_sep, s.t_chute))
    land = s.sample(s.t_land)
    burn_end = s.sample(m.burn_dur)
    ign = s.sample(0.0)
    rp, a, e = s.deorbit_perigee()
    dn, de = offsets_km(s.land[0], s.land[1], *m.site)
    t_land_utc = s.t0 + timedelta(seconds=s.t_land)
    ev = [
        ('ignition', 0.0, 'Deorbit burn ignition'),
        ('burn_end', m.burn_dur, 'Deorbit burn cutoff'),
        ('sm_separation', s.t_sep, f'Service module separation, {m.h_sep:.0f} km'),
        ('trim', t_trim, f'Trim attitude, heat shield forward, {m.h_trim:.0f} km'),
        ('entry_interface', t_ei, f'Entry interface, {m.h_ei:.0f} km'),
        ('blackout_start', t_b0, f'Plasma blackout begins, {m.h_black[0]:.0f} km'),
        ('peak_heating', float(tt[i_q]), 'Peak heating'),
        ('max_g', float(tt[i_g]), f'Maximum deceleration, {G[i_g]:.1f} g'),
        ('blackout_end', t_b1, f'Blackout ends, {m.h_black[1]:.0f} km'),
        ('mach1', below(1.0), 'Subsonic, Mach 1'),
        ('chute', s.t_chute, f'Parachute cover off, pilot and drogue chutes, {m.h_chute:.0f} km'),
        ('main', s.t_main, f'Main parachute, {m.h_main:.0f} km'),
        ('shield', s.t_shield, f'Heat shield jettison, {m.h_shield:.0f} km'),
        ('landing', s.t_land, 'Touchdown'),
    ]
    events = [dict(key=k, met=round(float(t), 2), utc=iso(s.t0 + timedelta(seconds=float(t))), label=lbl)
              for k, t, lbl in ev if t is not None]
    m0 = m.m_rm + m.m_sm
    diag = dict(
        atmosphere=atmo_name,
        t_ign_utc=iso(s.t0), dv_ms=round(s.dv, 2), burn_s=m.burn_dur,
        thrust_implied_kN=round(m0 * s.dv / m.burn_dur / 1000.0, 2), mass_at_burn_kg=m0,
        burn_point=[round(ign['lat'], 3), round(ign['lon'], 3), round(ign['alt'], 1)],
        deorbit_perigee_km=round(float(rp), 1), deorbit_a_km=round(float(a), 2), deorbit_e=round(float(e), 6),
        v_after_burn_kms=round(burn_end['v_in'], 4),
        ei_point=[round(ei['lat'], 3), round(ei['lon'], 3)], ei_v_inertial_kms=round(ei['v_in'], 4),
        ei_v_relative_kms=round(ei['v_rel'], 4), ei_fpa_inertial_deg=round(ei['fpa_in'], 3),
        ei_fpa_relative_deg=round(ei['fpa_rel'], 3), ei_range_to_site_km=round(ei['range_km'], 1),
        gamma_ref_km=m.gamma_ref_km, gamma_at_ref_deg=round(gref['fpa_in'], 3), gamma_target_deg=m.gamma_ref,
        bank_deg=round(s.sigma, 2),
        **(dict(lateral='deadband', cross_track_bias_km=round(s.bias, 3), bank_first_sign=int(s.sign0),
                bank_reversals_met=[round(float(t), 1) for t in s.revs]) if s.guided else dict(bank_reversal_met=round(s.t_rev, 1))),
        max_g=round(float(G[i_g]), 2), max_g_alt_km=round(rec[i_g]['alt'], 1), max_g_mach=round(rec[i_g]['mach'], 1),
        peak_heating_Wcm2=round(float(Q[i_q]), 1), peak_heating_alt_km=round(rec[i_q]['alt'], 1), peak_heating_mach=round(rec[i_q]['mach'], 1),
        blackout_s=round(t_b1 - t_b0, 1) if t_b0 and t_b1 else None,
        v_at_chute_ms=round(s.sample(s.t_chute)['v_rel'] * 1000, 1),
        v_at_main_ms=round(s.sample(s.t_main)['v_rel'] * 1000, 1),
        v_touchdown_ms=round(land['v_rel'] * 1000, 2),
        chute_descent_s=round(s.t_land - s.t_chute, 1), entry_to_chute_s=round(s.t_chute - t_ei, 1),
        burn_to_ei_s=round(t_ei, 1),
        landing=[round(float(s.land[0]), 5), round(float(s.land[1]), 5)], landing_utc=iso(t_land_utc),
        target=list(m.site), target_utc=None if m.prediction else iso(m.t_land_rep),
        miss_north_km=round(float(dn), 3), miss_east_km=round(float(de), 3),
    )
    if m.prediction:
        del diag['target_utc']
        diag.update(bank_reversal=bool(s.revs) if s.guided else bool(s.t_rev < s.t_chute))
    else:
        diag.update(landing_time_error_s=round((t_land_utc - m.t_land_rep).total_seconds(), 1),
                    ignition_after_om_separation_s=round((s.t0 - m.t_omsep_rep).total_seconds(), 1),
                    om_separation_reported_utc=iso(m.t_omsep_rep))
    return events, diag


def write_csv(s, path, dt=1.0):
    cols = ['time_utc', 'met_s', 'phase', 'lon_deg', 'lat_deg', 'alt_km', 'v_rel_kms', 'v_inertial_kms', 'mach',
            'fpa_inertial_deg', 'fpa_relative_deg', 'g_load', 'dyn_pressure_kPa', 'heating_Wcm2', 'bank_deg', 'range_to_site_km', 'rho_kgm3']
    grid = np.arange(0.0, s.t_land, dt)
    if s.t_land - grid[-1] > 1e-6:
        grid = np.r_[grid, s.t_land]
    with open(path, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(cols)
        for t in grid:
            r = s.sample(t)
            w.writerow([iso(s.t0 + timedelta(seconds=float(t))) if abs(t - round(t)) < 1e-6 else (s.t0 + timedelta(seconds=float(t))).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z',
                        f'{t:.1f}', r['phase'], f"{r['lon']:.5f}", f"{r['lat']:.5f}", f"{r['alt']:.4f}", f"{r['v_rel']:.5f}", f"{r['v_in']:.5f}",
                        f"{r['mach']:.3f}", f"{r['fpa_in']:.4f}", f"{r['fpa_rel']:.4f}", f"{r['g']:.3f}", f"{r['q']:.4f}", f"{r['qdot']:.2f}",
                        f"{r['bank']:.1f}", f"{r['range_km']:.2f}", f"{r['rho']:.4e}"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--mission', default=str(ROOT / 'model' / 'missions' / 'sz20.json'))
    ap.add_argument('--atmo', default='msis', choices=['msis', 'us76'])
    ap.add_argument('--solve', action='store_true')
    ap.add_argument('--export', action='store_true')
    ap.add_argument('--nominal', action='store_true', help='single run with --tign/--dv/--sigma/--trev, no solving')
    ap.add_argument('--tign', help='ignition HH:MM:SS UTC (overrides the mission file)')
    ap.add_argument('--dv', type=float, help='m/s (nominal)')
    ap.add_argument('--sigma', type=float, default=0.0)
    ap.add_argument('--trev', type=float, default=9e9, help='bank reversal MET s (nominal)')
    ap.add_argument('--tag', default='', help='suffix for output files')
    a = ap.parse_args()
    mission = Mission(a.mission)
    atmo = Atmosphere(a.atmo, site=mission.site, epoch=mission.atmo_epoch,
                      cache=ROOT / 'model' / f'atmo_msis_{mission.id}.json')
    print('atmosphere:', atmo.describe)
    out = ROOT / 'out'
    out.mkdir(exist_ok=True)
    sol_path = out / f'{mission.id}_solution{a.tag}.json'
    t_ign = (utc(f"{mission.cfg['date']}T{a.tign}Z") - mission.t_ref).total_seconds() if a.tign else 0.0
    if a.nominal:
        x = [a.dv or mission.cfg['solver'].get('dv_guess_ms') or mission.cfg['solver']['dv_ms'], a.sigma, a.trev]
    elif a.solve and mission.prediction:
        t_ign, x = solve_prediction(mission, atmo)
    elif a.solve:
        x = solve(mission, atmo, t_ign)
    else:
        prev = json.loads(sol_path.read_text())
        x, t_ign = prev['x'], prev['t_ign_s_from_ref']
    s = Sim(mission, atmo, t_ign, *x).run()
    if not s.ok:
        raise SystemExit('run failed (no touchdown)')
    events, diag = events_and_diag(s, mission, atmo.describe)
    print(f"ignition {diag['t_ign_utc']}" + ('' if mission.prediction else f" ({diag['ignition_after_om_separation_s']:+.0f} s after reported OM separation)") + f"  dv {diag['dv_ms']} m/s  "
          f"bank {diag['bank_deg']:+.1f} deg" + (f", {len(s.revs)} reversals in the deadband (bias {s.bias:+.2f} km) at T+" + ' '.join(f'{t:.0f}' for t in s.revs) if s.guided
                                                 else f" reversing at T+{diag['bank_reversal_met']:.0f} s" if s.t_rev < s.t_chute else ', no reversal') + f"  perigee {diag['deorbit_perigee_km']} km")
    print(f"EI {events[[e['key'] for e in events].index('entry_interface')]['utc']} gamma {diag['ei_fpa_inertial_deg']} deg (rel {diag['ei_fpa_relative_deg']})  "
          f"v {diag['ei_v_inertial_kms']} km/s  range to site {diag['ei_range_to_site_km']} km")
    print(f"max g {diag['max_g']} at {diag['max_g_alt_km']} km  peak heating {diag['peak_heating_Wcm2']} W/cm2 at {diag['peak_heating_alt_km']} km  blackout {diag['blackout_s']} s")
    print(f"chute at {diag['v_at_chute_ms']} m/s, main at {diag['v_at_main_ms']} m/s, touchdown {diag['v_touchdown_ms']} m/s; chute descent {diag['chute_descent_s']} s")
    print(f"landing {diag['landing_utc']} at {diag['landing']}  miss N {diag['miss_north_km']:+.2f} E {diag['miss_east_km']:+.2f} km" + ('' if mission.prediction else f"  time error {diag['landing_time_error_s']:+.1f} s"))
    for e in events:
        print(f"  T+{e['met']:7.1f}  {e['utc'][11:19]}  {e['label']}")
    if a.solve or a.export or a.nominal:
        sol = dict(mission=mission.id, x=[float(v) for v in x], t_ign_s_from_ref=float(t_ign),
                   parameters=dict(t_ign_utc=iso(s.t0), dv_ms=x[0], sigma_deg=x[1], cross_track_bias_km=x[2], reversals_met=list(s.revs)) if s.guided
                   else dict(t_ign_utc=iso(s.t0), dv_ms=x[0], sigma_deg=x[1], t_rev_met_s=x[2]),
                   events=events, diag=diag, inputs=mission.cfg)
        sol_path.write_text(json.dumps(sol, indent=1))
        csv_path = out / f'{mission.id}_trajectory{a.tag}.csv'
        write_csv(s, csv_path)
        print('wrote', sol_path.name, csv_path.name)


if __name__ == '__main__':
    main()
