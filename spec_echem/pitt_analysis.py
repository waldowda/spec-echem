"""
PITT staircase analysis: the charge of each step, dQ/dE, and the density of states.

Reads a `{folder}_pitt.h5` (docs/data-format.md §5) and never writes to it. The
numbers are derived, so they go to a CSV beside the run, not into the archive.

Per step (step k goes from E_{k-1} to E_k):
  - the hold window: on a step swept for impedance, the samples before the first
    gap longer than `gap_factor` sample periods -- the sweep is that gap, and the
    samples after it are not part of the step's charge. Any other step keeps every
    sample: a gap there is a Gamry curve restarting mid-hold, cell on (2026-12-04);
  - E_k, the MEASURED potential over the tail, never the setpoint (the Reference
    600 sits about +1 mV off);
  - I_ss, the steady (leak) current over the tail, tail = min(tail_s, 0.2 x the hold);
  - dQ = the integral of the current less I_ss over the hold. The other bound is a
    background that rose linearly from the previous step's I_ss, and half the
    difference between the two is `u_background`;
  - the head: the charge before the first sample, extrapolated back as
    charge.head_charge_max does. It is a bias of one sign, so it is shown as its
    own number and NOT folded into the uncertainty;
  - C = dQ/dE at the midpoint of the step, given twice: from the sampled charge
    and with the head added;
  - C per film volume and g(E) = C/(e V) at the energy -E_mid (as in the CV's DOS).

The double layer is not in a PITT dQ: R_s * Cdl is about a millisecond, so its
charge flows before the first sample. A PITT C estimates the film's chemical
capacitance, to be compared with the impedance Cmu, not Cmu + Cdl.

Every number is returned; a step a check objects to carries the reason and the
status `needs_review`. The software raises concerns, the scientist decides.

D from the step current (2026-12-05), the long-time method: late in a step the
current of a film on a blocking substrate decays as one exponential,
I = A exp(-k t) + I_bg. With no series resistance k = pi^2 D / (4 L^2) (Wen and
Huggins). A series resistance R slows the decay, and then (Montella, 2002)
k = b^2 D / L^2 with b tan b = L^2 / (D R C), C the step's dQ/dE; that is solved
for D given k, R and C. Uncorrected, D reads LOW -- up to 2.3x on the 2026-12-04
film. R is the step's own impedance sweep (Rs + Rct of the CPE Randles fit) when it
has one that determines Rct, else a typed value, else none: then D is the
uncorrected one and is said to be a lower bound.

The whole transient was tried and rejected as the default: on 100 s holds of a
real film the fit could not separate R from D (R ran to 0, the charge to
+-5000 uC). The long-time window starts at LONG_TIME_START_FRACTION of the hold.
"""
import math
import json

import numpy as np

from spec_echem import charge
from spec_echem.pitt import (END_ABORTED, END_ERROR, END_MAX_HOLD, END_STOPPED,
                             ROLE_DEDOPE, ROLE_FORWARD, ROLE_RETURN)

E_CHARGE_C = charge.E_CHARGE_C

DEFAULT_TAIL_S = 5.0
TAIL_FRACTION = 0.2          # a tail longer than the step averages the step itself
GAP_FACTOR = 5.0
TREND_FRACTION = 0.05        # the tail trend carried over the step, against dQ
TREND_SIGMAS = 2.0           # ...and only when the slope is beyond its own noise
HEAD_FRACTION = 0.10
BACKGROUND_FRACTION = 0.20
SETPOINT_OFF_V = 2.0e-3

# The long-time window: from this fraction of the hold to its end.
LONG_TIME_START_FRACTION = 0.25
LONG_TIME_MIN_POINTS = 10
# The next term of the series decays at least ~9x faster (no R); by the window's
# start it is down by exp(-8 k t0) when k t0 is at least this.
LONG_TIME_MIN_KT0 = 0.3
# A decay time longer than this fraction of the hold is not resolved by it.
LONG_TIME_MAX_TAU_FRACTION = 0.5
LONG_TIME_MAX_RMS = 0.05
# b / (pi/2) below this: D depends on R more than on the decay.
MONTELLA_B_RATIO_WARN = 0.5
# A transmission-line C_chem below this fraction of the step's dQ/dE is not the
# film's capacitance.
TL_C_FRACTION = 0.2


class PittStepResult:
    """One step's numbers. Every field is filled where it can be, flagged or not."""

    def __init__(self, **kw):
        self.index = kw.get("index")
        self.role = kw.get("role")
        self.potential_set = kw.get("potential_set")
        self.end_reason = kw.get("end_reason")
        self.hold_s = kw.get("hold_s")                # the sampled duration used
        self.n_used = kw.get("n_used", 0)
        self.n_dropped = kw.get("n_dropped", 0)       # after a gap (the sweep)
        self.e = kw.get("e")                          # V, measured, tail mean
        self.e_u = kw.get("e_u")
        self.i_ss = kw.get("i_ss")                    # A
        self.q_raw = kw.get("q_raw")                  # C
        self.dq = kw.get("dq")                        # C, constant background
        self.dq_ramp = kw.get("dq_ramp")              # C, the other bound
        self.u_background = kw.get("u_background")
        self.u_integration = kw.get("u_integration")
        self.u_noise = kw.get("u_noise")
        self.q_u = kw.get("q_u")
        self.q_head = kw.get("q_head")                # C, NOT in dq or q_u
        self.de = kw.get("de")                        # V
        self.de_u = kw.get("de_u")
        self.e_mid = kw.get("e_mid")                  # V
        self.c = kw.get("c")                          # F, sampled dQ / dE
        self.c_head = kw.get("c_head")                # F, with the head
        self.c_u = kw.get("c_u")                      # F, from q_u and de_u
        self.c_chem = kw.get("c_chem")                # F cm^-3
        self.c_chem_head = kw.get("c_chem_head")
        self.g = kw.get("g")                          # states eV^-1 cm^-3
        self.g_head = kw.get("g_head")
        self.r_dc = kw.get("r_dc")                    # ohm, dE / d(I_ss)
        self.sweep = kw.get("sweep")                  # impedance.analyse_sweep, or None
        # D from the long-time decay (long_time_fit, montella_d)
        self.k_long = kw.get("k_long")                # 1/s
        self.k_long_u = kw.get("k_long_u")
        self.i_bg_long = kw.get("i_bg_long")          # A, the fit's background
        self.long_t0 = kw.get("long_t0")              # s, the window's start
        self.long_rms = kw.get("long_rms")            # relative
        self.long_curve = kw.get("long_curve")        # (t, I) of the fit, for drawing
        self.r_used = kw.get("r_used")                # ohm, in the correction
        self.r_source = kw.get("r_source")
        self.d_uncorr = kw.get("d_uncorr")            # cm^2/s, no series R
        self.d = kw.get("d")                          # cm^2/s, R-corrected
        self.d_u = kw.get("d_u")                      # from k_long_u only
        self.b_ratio = kw.get("b_ratio")              # b / (pi/2); 1 = R no matter
        self.d_tl = kw.get("d_tl")                    # cm^2/s, the sweep's line
        self.d_reasons = list(kw.get("d_reasons", ()))
        self.reasons = list(kw.get("reasons", ()))
        self.notes = list(kw.get("notes", ()))        # statements, not concerns

    @property
    def status(self):
        return "needs_review" if self.reasons else "ok"

    @property
    def energy_ev(self):
        return None if self.e_mid is None else -self.e_mid


def hold_window(time, gap_factor=GAP_FACTOR):
    """Mask of the samples before the first gap longer than `gap_factor` times the
    median sample period. All True when there is no such gap."""
    t = np.asarray(time, dtype=float)
    keep = np.ones(t.size, dtype=bool)
    if t.size < 3:
        return keep
    dt = np.diff(t)
    period = float(np.median(dt))
    if period <= 0:
        return keep
    gaps = np.flatnonzero(dt > gap_factor * period)
    if gaps.size:
        keep[gaps[0] + 1:] = False
    return keep


def _tail_mask(t, tail_s):
    length = min(tail_s, TAIL_FRACTION * float(t[-1] - t[0]))
    return t >= t[-1] - length


def film_volume_cm3(area_cm2, thickness_nm):
    if not area_cm2 or not thickness_nm:
        return None
    return float(area_cm2) * float(thickness_nm) * 1e-7


def analyse_pitt_step(row, time, current, potential, prev=None, area_cm2=None,
                      thickness_nm=None, tail_s=DEFAULT_TAIL_S, gap_factor=GAP_FACTOR):
    """The numbers for one step. `row` is the step's entry in `pitt_steps_json`;
    `prev` the PittStepResult of the step before it in run order, or None."""
    t_all = np.asarray(time, dtype=float)
    i_all = np.asarray(current, dtype=float)
    v_all = np.asarray(potential, dtype=float)
    finite = np.isfinite(t_all) & np.isfinite(i_all) & np.isfinite(v_all)
    t_all, i_all, v_all = t_all[finite], i_all[finite], v_all[finite]
    # Only a swept step has a sweep to leave out. Elsewhere a gap is a Gamry curve
    # chained at the same setpoint (GAMRY_CURVE_MAX_POINTS), and cutting there threw
    # away the rest of the hold.
    if row.get("sweep_end") is not None:
        keep = hold_window(t_all, gap_factor)
    else:
        keep = np.ones(t_all.size, dtype=bool)
    t, i, v = t_all[keep], i_all[keep], v_all[keep]

    out = dict(index=int(row["index"]), role=row.get("role"),
               potential_set=row.get("potential_set"),
               end_reason=row.get("end_reason"), n_used=int(t.size),
               n_dropped=int(t_all.size - t.size))
    reasons, notes = [], []
    if t.size < 3:
        reasons.append("fewer than 3 current samples")
        return PittStepResult(reasons=reasons, notes=notes, **out)

    duration = float(t[-1] - t[0])
    tail = _tail_mask(t, tail_s)
    if tail.sum() < 2:
        tail = np.zeros(t.size, dtype=bool)
        tail[-2:] = True
    i_ss = float(np.mean(i[tail]))
    e = float(np.mean(v[tail]))
    e_u = charge.block_sem(v[tail])
    q_raw = charge.integrate(t, i)
    dq = q_raw - i_ss * duration
    base = prev.i_ss if (prev is not None and prev.i_ss is not None) else 0.0
    dq_ramp = q_raw - 0.5 * (base + i_ss) * duration
    u_background = abs(dq - dq_ramp) / 2.0
    u_integration = abs(q_raw - charge.integrate_every_other(t, i)) if t.size >= 3 else 0.0

    # Noise: each sample's weight in dq is its trapezoid weight, less duration/n_tail
    # if the leak mean uses it (charge.analyse_step explains why this, not two terms).
    u_noise, slope, slope_sd = 0.0, None, None
    if tail.sum() >= 4:
        line, cov = np.polyfit(t[tail], i[tail], 1, cov=True)
        slope, slope_sd = float(line[0]), float(np.sqrt(abs(cov[0, 0])))
        sigma = float(np.std(i[tail] - np.polyval(line, t[tail]), ddof=2))
        w = np.zeros(t.size)
        half = np.diff(t) / 2.0
        w[:-1] += half
        w[1:] += half
        w[tail] -= duration / tail.sum()
        u_noise = float(2.0 * sigma * np.sqrt(np.sum(w ** 2)))
    q_u = float(np.sqrt(u_background ** 2 + u_integration ** 2 + u_noise ** 2))

    # A first sample at the setpoint change misses nothing. Otherwise the head is
    # extrapolated; None when it cannot be (too few samples).
    q_head = (charge.head_charge_max(t, i - i_ss, float(t[0])) if t[0] > 0 else 0.0)

    out.update(hold_s=duration, e=e, e_u=e_u, i_ss=i_ss, q_raw=q_raw, dq=dq,
               dq_ramp=dq_ramp, u_background=u_background,
               u_integration=u_integration, u_noise=u_noise, q_u=q_u, q_head=q_head)

    # --- concerns that do not need the step before -------------------------
    reason = row.get("end_reason")
    if reason == END_MAX_HOLD:
        reasons.append("reached the maximum hold: not at equilibrium")
    elif reason in (END_STOPPED, END_ABORTED, END_ERROR):
        reasons.append("cut short (%s): dQ is a lower bound" % reason)
    if row.get("cutoff_unresolved"):
        reasons.append("cutoff below one count of the current range: never judged")
    if row.get("settle_fallback"):
        reasons.append("the potential never settled at the setpoint")
    setpoint = row.get("potential_set")
    if setpoint is not None and abs(e - float(setpoint)) > SETPOINT_OFF_V:
        reasons.append("measured E is %.1f mV from the setpoint"
                       % (1e3 * (e - float(setpoint))))
    if dq and slope is not None and slope_sd is not None:
        effect = abs(slope) * duration ** 2 / 2.0 / abs(dq)
        if effect > TREND_FRACTION and abs(slope) > TREND_SIGMAS * slope_sd:
            reasons.append("current at the end still changing (%+.3g nA/s): over the "
                           "step that is %.0f%% of dQ" % (1e9 * slope, 100 * effect))
    if dq and u_background > BACKGROUND_FRACTION * abs(dq):
        reasons.append("the background is %.0f%% of dQ" % (100 * u_background / abs(dq)))
    if dq and q_head is not None and abs(q_head) > HEAD_FRACTION * abs(dq):
        reasons.append("%.0f%% of the charge is before the first sample (estimated)"
                       % (100 * abs(q_head) / abs(dq)))
    if out["n_dropped"]:
        notes.append("%d samples after the impedance sweep not in dQ" % out["n_dropped"])

    # --- dQ/dE --------------------------------------------------------------
    if row.get("role") == ROLE_DEDOPE:
        notes.append("end dedope: a reset, not part of the staircase; no dQ/dE")
    elif prev is None or prev.e is None:
        notes.append("first step: the potential before it is not known; no dQ/dE")
    else:
        de = e - prev.e
        de_u = (float(np.hypot(e_u or 0.0, prev.e_u or 0.0))
                if (e_u is not None or prev.e_u is not None) else None)
        out.update(de=de, de_u=de_u, e_mid=0.5 * (e + prev.e))
        if de != 0:
            c = dq / de
            rel = (q_u / dq) ** 2 if dq else 0.0
            rel += ((de_u or 0.0) / de) ** 2
            out.update(c=c, c_u=abs(c) * float(np.sqrt(rel)),
                       c_head=(dq + q_head) / de if q_head is not None else None)
            if np.sign(dq) != np.sign(de):
                reasons.append("dQ has the opposite sign to the step")
            if prev.i_ss is not None and i_ss != prev.i_ss:
                out["r_dc"] = de / (i_ss - prev.i_ss)
            volume = film_volume_cm3(area_cm2, thickness_nm)
            if volume:
                out["c_chem"] = c / volume
                out["g"] = c / (E_CHARGE_C * volume)
                if out["c_head"] is not None:
                    out["c_chem_head"] = out["c_head"] / volume
                    out["g_head"] = out["c_head"] / (E_CHARGE_C * volume)
    return PittStepResult(reasons=reasons, notes=notes, **out)


def long_time_fit(t, i, start_fraction=LONG_TIME_START_FRACTION):
    """I = A exp(-k t) + I_bg over the last (1 - start_fraction) of the step.

    -> dict k, k_u (1 sd), a, i_bg, t0, rel_rms (of |I - I_bg| over the window),
    curve (t, I); or None with too few points or no convergence."""
    from scipy.optimize import curve_fit
    t = np.asarray(t, dtype=float)
    i = np.asarray(i, dtype=float)
    t0 = float(t[0] + start_fraction * (t[-1] - t[0]))
    sel = t >= t0
    tt, ii = t[sel], i[sel]
    if tt.size < LONG_TIME_MIN_POINTS:
        return None
    span = float(tt[-1] - tt[0]) or 1.0
    k0 = 2.0 / span
    a0 = (ii[0] - ii[-1]) * math.exp(k0 * tt[0])

    def model(x, a, k, b):
        return a * np.exp(-k * x) + b
    import warnings
    try:
        # An undetermined covariance is reported as k_u = None, not a warning.
        with warnings.catch_warnings(), np.errstate(over="ignore", invalid="ignore"):
            warnings.simplefilter("ignore")
            p, cov = curve_fit(model, tt, ii, p0=[a0, k0, ii[-1]], maxfev=20000)
    except Exception:  # noqa: BLE001 -- a decay that will not fit is a state
        return None
    if not (np.all(np.isfinite(p)) and p[1] > 0):
        return None
    fit = model(tt, *p)
    scale = float(np.mean(np.abs(ii - p[2]))) or 1.0
    k_u = float(np.sqrt(abs(cov[1, 1]))) if np.all(np.isfinite(cov)) else None
    return {"k": float(p[1]), "k_u": k_u, "a": float(p[0]), "i_bg": float(p[2]),
            "t0": t0, "rel_rms": float(np.sqrt(np.mean((fit - ii) ** 2)) / scale),
            "curve": (tt, fit)}


def montella_d(k, length_cm, r=None, c=None):
    """(D cm^2/s, b / (pi/2)) from the long-time rate k. Without R or C,
    Wen-Huggins: D = 4 L^2 k / pi^2. With them, b tan b = L^2/(D R C) and
    k = b^2 D / L^2, i.e. tan b = b / (k R C)."""
    from scipy.optimize import brentq
    if not r or not c or r <= 0:
        return 4.0 * length_cm ** 2 * k / math.pi ** 2, 1.0
    krc = k * r * abs(c)
    hi = math.pi / 2.0 - 1e-12
    try:
        b = brentq(lambda x: math.tan(x) - x / krc, 1e-12, hi)
    except ValueError:
        # k R C beyond 1: tan b = b/krc has no root below pi/2 -- the decay is
        # faster than R C allows. Said, with the uncorrected value.
        return None, None
    return k * length_cm ** 2 / b ** 2, b / (math.pi / 2.0)


def step_diffusion(res, t, i, thickness_nm, r=None, r_source=None):
    """Fill res's long-time fields: the fit, D uncorrected and R-corrected, and the
    reasons D might be wrong (res.d_reasons, kept apart from the charge's)."""
    reasons = res.d_reasons
    if res.role not in (ROLE_FORWARD, ROLE_RETURN):
        return res
    fit = long_time_fit(t, i)
    if fit is None:
        reasons.append("the late current would not fit one exponential")
        return res
    res.k_long, res.k_long_u, res.i_bg_long = fit["k"], fit["k_u"], fit["i_bg"]
    res.long_t0, res.long_rms, res.long_curve = fit["t0"], fit["rel_rms"], fit["curve"]
    hold = res.hold_s or float(t[-1] - t[0])
    tau = 1.0 / fit["k"]
    if tau > LONG_TIME_MAX_TAU_FRACTION * hold:
        reasons.append("decay time %.0f s is over half the %.0f s hold: not resolved; "
                       "a longer hold is needed" % (tau, hold))
    if fit["k"] * fit["t0"] < LONG_TIME_MIN_KT0:
        reasons.append("the window starts at %.0f s, only %.2f decay times in: faster "
                       "terms may remain" % (fit["t0"], fit["k"] * fit["t0"]))
    if fit["rel_rms"] > LONG_TIME_MAX_RMS:
        reasons.append("one exponential misses the late current by %.0f%% rms"
                       % (100 * fit["rel_rms"]))
    if not thickness_nm:
        reasons.append("no film thickness: no D")
        return res
    length = float(thickness_nm) * 1e-7
    res.d_uncorr, _ = montella_d(fit["k"], length)
    c = res.c
    res.r_used, res.r_source = r, (r_source if r else None)
    if not r:
        reasons.append("no series R (no sweep that determines it, none typed): D is "
                       "the uncorrected one, a LOWER bound")
        res.d, res.b_ratio = res.d_uncorr, None
    elif c is None:
        reasons.append("no dQ/dE for this step: D is the uncorrected one, a LOWER bound")
        res.d, res.b_ratio = res.d_uncorr, None
    else:
        d, ratio = montella_d(fit["k"], length, r, c)
        if d is None:
            reasons.append("the decay is faster than R x C = %.3g s allows: R or C is "
                           "wrong; D is the uncorrected one" % (r * abs(c)))
            res.d = res.d_uncorr
        else:
            res.d, res.b_ratio = d, ratio
            if ratio < MONTELLA_B_RATIO_WARN:
                reasons.append("the R correction is x%.1f: D rests on R more than on "
                               "the decay" % (d / res.d_uncorr))
    if res.d is not None and fit["k_u"] is not None and fit["k"]:
        res.d_u = res.d * fit["k_u"] / fit["k"]
    return res


def read_steps_json(path):
    """(steps, completed, error) from a PITT h5's root attributes."""
    import h5py
    with h5py.File(path, "r") as f:
        steps = json.loads(f.attrs["pitt_steps_json"])
        completed = bool(f.attrs.get("pitt_completed", False))
        error = f.attrs.get("pitt_error")
    return steps, completed, (str(error) if error is not None else None)


def analyse_staircase(path, area_cm2=None, thickness_nm=None, tail_s=DEFAULT_TAIL_S,
                      impedance=True, r_typed=None):
    """Every step of a PITT h5, in run order. -> list of PittStepResult.

    D's series R (step_diffusion): the step's own sweep when it determines Rct,
    else `r_typed` (ohm), else none.

    A step with no group (Abort between its setpoint and its first spectrum) has
    no echem to analyse and is left out; the next step then takes its dQ/dE from
    the step before the missing one, which is still a measured potential.
    """
    from spec_echem.data import read_impedance_h5, read_segment_echem_h5
    from spec_echem.gamry_data import CURRENT_COL, POTENTIAL_COL
    steps, _completed, _error = read_steps_json(path)
    results, prev = [], None
    for row in steps:
        k = int(row["index"])
        frame = read_segment_echem_h5(path, k)
        if frame is None or len(frame) == 0:
            continue
        res = analyse_pitt_step(row, frame["Time (s)"].to_numpy(),
                                frame[CURRENT_COL].to_numpy(),
                                frame[POTENTIAL_COL].to_numpy(), prev=prev,
                                area_cm2=area_cm2, thickness_nm=thickness_nm,
                                tail_s=tail_s)
        if impedance:
            z = read_impedance_h5(path, k)
            if z is not None:
                from spec_echem.impedance import analyse_sweep
                res.sweep = analyse_sweep(z, res.potential_set)
                if row.get("sweep_end") not in (None, "complete"):
                    res.reasons.append("impedance sweep ended %s" % row.get("sweep_end"))
        r, r_source = _series_r(res, r_typed)
        t = frame["Time (s)"].to_numpy()
        i = frame[CURRENT_COL].to_numpy()
        held = (hold_window(t) if row.get("sweep_end") is not None
                else np.ones(t.size, dtype=bool))
        good = held & np.isfinite(t) & np.isfinite(i)
        step_diffusion(res, t[good], i[good], thickness_nm, r, r_source)
        _transmission_line(res, thickness_nm)
        results.append(res)
        prev = res
    return results


def _series_r(res, r_typed):
    sweep = res.sweep or {}
    if sweep.get("e_concern"):
        res.d_reasons.append("this step's sweep was not at the step's potential, so its "
                             "R is not used")
    elif sweep.get("r_series"):
        source = "this step's sweep (%s)" % sweep.get("r_series_source")
        kk = sweep.get("kk") or {}
        if kk.get("passed") is False:
            res.d_reasons.append("R is from a sweep that fails the Kramers-Kronig check")
        return sweep["r_series"], source
    if r_typed:
        return float(r_typed), "typed"
    return None, None


def _transmission_line(res, thickness_nm):
    """The sweep's own D (CPE + transmission line), checked against the step's C."""
    from spec_echem.impedance import tl_diffusion
    sweep = res.sweep or {}
    fit = (sweep.get("fits") or {}).get("cpe_tl")
    if not fit:
        return
    res.d_tl = tl_diffusion(fit, thickness_nm)
    c_line = (fit.get("params") or {}).get("c_chem")
    if res.d_tl is not None and res.c and c_line and c_line < TL_C_FRACTION * abs(res.c):
        res.d_reasons.append(
            "the transmission line's C is %.0f%% of the step's dQ/dE: it is not the "
            "film's capacitance, so its D (%.2g) is not the film's"
            % (100 * c_line / abs(res.c), res.d_tl))


def running_charge(results):
    """{role: (E, Q)} for the forward and return legs: Q is the running sum of dQ
    from 0 at the first step (whose own dQ came from wherever the film was before
    the staircase), and the return leg carries on from the forward leg's total."""
    out = {}
    fwd = [r for r in results if r.role == ROLE_FORWARD and r.e is not None]
    if fwd:
        q = np.r_[0.0, np.cumsum([r.dq for r in fwd[1:]])]
        out[ROLE_FORWARD] = (np.array([r.e for r in fwd]), q)
        ret = [r for r in results if r.role == ROLE_RETURN and r.e is not None]
        if ret:
            q_ret = q[-1] + np.cumsum([r.dq for r in ret])
            out[ROLE_RETURN] = (np.array([r.e for r in ret]), q_ret)
    return out


def staircase_hysteresis(results):
    """How far the way back down departs from the way up.

    -> dict: q_gap_fraction (the largest gap between the two Q(E) curves at the
    same setpoint, over the forward total), closure (charge left in the film at the
    end of the return leg, over the forward total; 0 = all of it came back),
    centre_shift_v (Gaussian centre of the return leg's C less the forward's; from
    analysis.fit_gaussian_dos, None when either fit fails). None without a return leg.
    """
    legs = running_charge(results)
    if ROLE_RETURN not in legs:
        return None
    fwd = [r for r in results if r.role == ROLE_FORWARD and r.e is not None]
    ret = [r for r in results if r.role == ROLE_RETURN and r.e is not None]
    q_f = dict(zip((round(r.potential_set, 6) for r in fwd), legs[ROLE_FORWARD][1]))
    q_r = dict(zip((round(r.potential_set, 6) for r in ret), legs[ROLE_RETURN][1]))
    total = legs[ROLE_FORWARD][1][-1]
    shared = sorted(set(q_f) & set(q_r))
    gap = (max(abs(q_f[p] - q_r[p]) for p in shared) / abs(total)
           if shared and total else None)
    closure = legs[ROLE_RETURN][1][-1] / total if total else None
    return {"q_gap_fraction": gap, "closure": closure,
            "centre_shift_v": _centre_shift(fwd, ret)}


def _centre_shift(fwd, ret):
    from spec_echem.analysis import fit_gaussian_dos

    def centre(rows):
        rows = [r for r in rows if r.c is not None and r.e_mid is not None]
        if len(rows) < 5:
            return None
        fit = fit_gaussian_dos([-r.e_mid for r in rows], [r.c for r in rows])
        return -fit["center_ev"] if fit.get("ok") else None

    a, b = centre(fwd), centre(ret)
    return None if a is None or b is None else b - a


def dos_fits(results, use_head=False):
    """{role: analysis.fit_gaussian_dos result} on g(E) (or C without a film size)
    for each leg with at least 5 steps of dQ/dE."""
    from spec_echem.analysis import fit_gaussian_dos
    out = {}
    for role in (ROLE_FORWARD, ROLE_RETURN):
        rows = [r for r in results if r.role == role and r.e_mid is not None]
        ys = []
        for r in rows:
            y = (r.g_head if use_head else r.g) if r.g is not None else \
                (r.c_head if use_head else r.c)
            ys.append(np.nan if y is None else y)
        if sum(np.isfinite(ys)) >= 5:
            out[role] = fit_gaussian_dos([-r.e_mid for r in rows], ys)
    return out


TABLE_COLUMNS = [
    ("step", ""), ("role", ""), ("E_set_V", "V"), ("E_V", "V"), ("dE_mV", "mV"),
    ("E_mid_V", "V"), ("hold_s", "s"), ("end", ""), ("I_ss_A", "A"),
    ("dQ_C", "C"), ("dQ_u_C", "C"), ("u_background_C", "C"),
    ("u_integration_C", "C"), ("u_noise_C", "C"), ("dQ_ramp_C", "C"),
    ("Q_head_C", "C"), ("C_F", "F"), ("C_u_F", "F"), ("C_head_F", "F"),
    ("C_chem_F_cm3", "F cm-3"), ("C_chem_head_F_cm3", "F cm-3"),
    ("g_per_eV_cm3", "eV-1 cm-3"), ("g_head_per_eV_cm3", "eV-1 cm-3"),
    ("R_dc_ohm", "ohm"), ("Rs_ohm", "ohm"), ("Cdl_F", "F"), ("C_lf_F", "F"),
    ("C_lf_reached", ""), ("status", ""), ("reasons", ""),
    ("tau_long_s", "s"), ("I_bg_long_A", "A"), ("long_t0_s", "s"),
    ("R_used_ohm", "ohm"), ("R_source", ""), ("D_uncorr_cm2_s", "cm2 s-1"),
    ("D_cm2_s", "cm2 s-1"), ("D_u_cm2_s", "cm2 s-1"), ("b_ratio", ""),
    ("D_concerns", ""), ("Z_best", ""), ("Z_KK_worst_pct", "%"),
    ("D_TL_cm2_s", "cm2 s-1"), ("Z_concerns", ""), ("notes", ""),
]


def pitt_table_rows(results):
    """One dict per step, keys as TABLE_COLUMNS. A flagged row carries its reasons;
    a missing value is None. `status` and `reasons` are the step's charge; an
    impedance sweep's concerns are in `Z_concerns`, since they say nothing about dQ."""
    rows = []
    for r in results:
        sweep = r.sweep or {}
        low, high = sweep.get("low") or {}, sweep.get("high") or {}
        z_concerns = list(sweep.get("concerns") or []) + list(low.get("concerns") or [])
        rows.append({
            "step": r.index, "role": r.role, "E_set_V": r.potential_set, "E_V": r.e,
            "dE_mV": None if r.de is None else 1e3 * r.de, "E_mid_V": r.e_mid,
            "hold_s": r.hold_s, "end": r.end_reason, "I_ss_A": r.i_ss,
            "dQ_C": r.dq, "dQ_u_C": r.q_u, "u_background_C": r.u_background,
            "u_integration_C": r.u_integration, "u_noise_C": r.u_noise,
            "dQ_ramp_C": r.dq_ramp, "Q_head_C": r.q_head, "C_F": r.c,
            "C_u_F": r.c_u, "C_head_F": r.c_head, "C_chem_F_cm3": r.c_chem,
            "C_chem_head_F_cm3": r.c_chem_head, "g_per_eV_cm3": r.g,
            "g_head_per_eV_cm3": r.g_head, "R_dc_ohm": r.r_dc,
            "Rs_ohm": sweep.get("rs"), "Cdl_F": high.get("cdl"),
            "C_lf_F": low.get("c_lf"),
            "C_lf_reached": low.get("reached") if low else None,
            "status": r.status, "reasons": "; ".join(r.reasons),
            "tau_long_s": 1.0 / r.k_long if r.k_long else None,
            "I_bg_long_A": r.i_bg_long, "long_t0_s": r.long_t0,
            "R_used_ohm": r.r_used, "R_source": r.r_source,
            "D_uncorr_cm2_s": r.d_uncorr, "D_cm2_s": r.d, "D_u_cm2_s": r.d_u,
            "b_ratio": r.b_ratio, "D_concerns": "; ".join(r.d_reasons),
            "Z_best": sweep.get("best"),
            "Z_KK_worst_pct": (sweep.get("kk") or {}).get("worst_pct"),
            "D_TL_cm2_s": r.d_tl,
            "Z_concerns": "; ".join(z_concerns), "notes": "; ".join(r.notes),
        })
    return rows
