"""Impedance sweeps from a PITT with the impedance box ticked: the model-free
estimators and the Randles fit. No Qt, no hardware; Python 3.7.

The first part of the PITT / ER-EIS analysis design (2026-11-14). The Randles fit
was validated on the Randles dummy (200 ohm + 3010 ohm || 1 uF); the film models and
the Kramers-Kronig check were chosen on the first real film's sweeps (2026-12-04) and
are tested on synthetic sweeps with known answers.

The film models (2026-12-05). On that film every ideal-capacitor model (Randles, a
Warburg, a transmission line) missed by 6-20% in a pattern, and the high-frequency
phase fell more slowly than any of them allow. A constant-phase element (CPE,
admittance Q (jw)^n, n about 0.8) in place of the double layer took the misfit to
2.5-5.5% and beat every ideal model by 70-150 AICc. The models fitted to each sweep:

  randles      Rs + Cdl || Rct                  (kept for reference)
  cpe          Rs + CPE                         a blocking film: no DC path seen
  cpe_randles  Rs + CPE || Rct                  an interfacial arc
  cpe_tl       Rs + CPE || (Rct + Z_TL)         a film on a blocking substrate:
               Z_TL = sqrt(Rion/(jwC)) coth(sqrt(jw Rion C)), so D = L^2/(Rion C)

The film's transmission line needs the sweep to reach its capacitance, below about
1/(2 pi L^2/D) -- a few mHz for D ~ 3e-12 cm2/s and 125 nm. Until a sweep goes that
low its Rion and C are not determined, and the fit says so.

The Kramers-Kronig check (kk_check) asks whether a sweep could have come from ANY
linear, stable, unchanging system. A sweep that fails it (a film changing during a
slow sweep, a range change mid-sweep) cannot be trusted below where it fails,
whichever model fits it.

Why C'(w) and not -1/(w Z''): with any DC path behind the series resistance (a
charge-transfer resistance, a leak), -1/(w Z'') diverges at low frequency -- 3150 uF
at 1 Hz on the 1 uF dummy. C'(w) = Im[1/(Z - Rs)]/w is the capacitance of what lies
behind Rs: for R || C it equals C at every frequency, and for any RC network it falls
with frequency towards the total capacitance, so at the lowest frequency it is a
LOWER BOUND unless the plateau is reached.

The software raises concerns; it never withholds a number. Every function returns
its values whatever it concludes, with the reasons beside them.
"""
import math

import numpy as np

# The instrument's accuracy found on the Randles dummy (2026-10-23, Reference 600):
# |Z| within ~0.5%, phase within ~0.1 deg. Used for the uncertainty of C'.
Z_MOD_REL_U = 0.005
Z_PHASE_U_DEG = 0.1

# d ln C' / d ln f over the lowest three points: within this, the plateau is reached
# (C' within ~5% of its limit).
PLATEAU_SLOPE_TOL = 0.1
# Phase of Z at the highest frequency beyond this: the high-frequency limit was not
# reached, and Re Z there is an upper bound on Rs.
HF_PHASE_LIMIT_DEG = 10.0
# Phase of Z - Rs at the lowest frequency inside this: C' rests on a small angle.
LF_RESISTIVE_PHASE_DEG = 5.0
# A fitted parameter with a relative sd above this is "not determined by this sweep".
UNDETERMINED_REL_SD = 0.5
# A fit whose rms misfit (|dZ|/|Z|) exceeds this "misses the data".
MISFIT_REL_RMS = 0.02


def z_randles(f, rs, rct, cdl):
    """Rs + (Rct || Cdl), complex ohms."""
    w = 2.0 * np.pi * np.asarray(f, dtype=float)
    return rs + rct / (1.0 + 1j * w * rct * cdl)


def z_cpe(f, rs, q, n):
    """Rs + CPE, the CPE's admittance Q (jw)^n (n = 1: a capacitor Q)."""
    w = 2.0 * np.pi * np.asarray(f, dtype=float)
    return rs + 1.0 / (q * (1j * w) ** n)


def z_cpe_randles(f, rs, rct, q, n):
    """Rs + (CPE || Rct)."""
    w = 2.0 * np.pi * np.asarray(f, dtype=float)
    return rs + 1.0 / (1.0 / rct + q * (1j * w) ** n)


def z_transmission_line(f, rion, c):
    """A film on a blocking substrate: ion resistance Rion and chemical capacitance
    C spread through its thickness, sqrt(Rion/(jwC)) coth(sqrt(jw Rion C)). High
    frequency: a Warburg, sigma = sqrt(Rion/(2C)); low: Rion/3 + 1/(jwC)."""
    w = 2.0 * np.pi * np.asarray(f, dtype=float)
    s = np.sqrt(1j * w * rion * c)
    # tanh(s) is 1 to double precision past Re(s) = 20; older numpy on Windows warned of
    # an overflow for large s (2026-12-22), so it is not asked.
    return np.sqrt(rion / (1j * w * c)) / np.tanh(np.where(s.real > 20.0, 20.0, s))


def z_cpe_tl(f, rs, rct, q, n, rion, c_chem):
    """Rs + CPE || (Rct + Z_TL)."""
    w = 2.0 * np.pi * np.asarray(f, dtype=float)
    return rs + 1.0 / (1.0 / (rct + z_transmission_line(f, rion, c_chem))
                       + q * (1j * w) ** n)


# name -> (function, parameter names).
MODELS = {
    "randles": (z_randles, ("rs", "rct", "cdl")),
    "cpe": (z_cpe, ("rs", "q", "n")),
    "cpe_randles": (z_cpe_randles, ("rs", "rct", "q", "n")),
    "cpe_tl": (z_cpe_tl, ("rs", "rct", "q", "n", "rion", "c_chem")),
}
MODEL_LABELS = {
    "randles": "Randles (ideal Cdl)",
    "cpe": "CPE alone",
    "cpe_randles": "CPE Randles",
    "cpe_tl": "CPE + transmission line",
}
# The order the GUI offers them in: the film models first.
MODEL_ORDER = ("cpe", "cpe_randles", "cpe_tl", "randles")
# The CPE exponent: 1 is a capacitor, 0.5 a Warburg-like line. Below this a "CPE" is
# describing something else, and above 1 it is not physical.
CPE_N_RANGE = (0.3, 1.0)
LOG_BOUND = 34.0
# Kramers-Kronig: a sweep whose worst point departs from the KK-consistent fit by more
# than this (% of |Z|) fails. On 2026-12-04 the consistent sweeps' worst points were
# 0.5-3.8%, the inconsistent ones 7.6-23%.
KK_WORST_LIMIT_PCT = 5.0
KK_PER_DECADE = 1.5
# A sweep whose instrument-read DC potential (vdc) strays further than this from the
# step's is not that step's impedance (the 2026-12-04 Gamry sweeps before the fix sat
# at the run's first potential and dedoped the film); same limit as the driver's.
VDC_TOL_V = 0.010


def sweep_arrays(frame):
    """(f, Z) from one step's impedance frame (data.read_impedance_h5): the MEASURED
    frequency `zfreq` (it differs from `frequency_set` by up to 0.9%), only rows the
    instrument marked ok, finite values only."""
    f = np.asarray(frame["zfreq"], dtype=float)
    z = (np.asarray(frame["zreal"], dtype=float)
         + 1j * np.asarray(frame["zimag"], dtype=float))
    keep = np.isfinite(f) & (f > 0) & np.isfinite(z.real) & np.isfinite(z.imag)
    if "ok" in frame:
        keep &= np.asarray(frame["ok"]).astype(bool)
    return f[keep], z[keep]


def series_resistance(f, z):
    """(Rs, phase in degrees) from the highest frequency. A phase beyond
    HF_PHASE_LIMIT_DEG means the high-frequency limit was not reached, and Rs is an
    upper bound."""
    k = int(np.argmax(f))
    return float(z[k].real), float(np.degrees(np.angle(z[k])))


def capacitance_spectrum(f, z, rs):
    """(C', C_series) in farads at each frequency: C' = Im[1/(Z - Rs)]/w, the
    capacitance behind Rs; C_series = -1/(w Z''), for reference only (it diverges
    with any DC path)."""
    w = 2.0 * np.pi * np.asarray(f, dtype=float)
    z = np.asarray(z, dtype=complex)
    with np.errstate(divide="ignore", invalid="ignore"):
        c_parallel = (1.0 / (z - rs)).imag / w
        c_series = -1.0 / (w * z.imag)
    return c_parallel, c_series


def capacitance_u(f, z, rs, rel_mod=Z_MOD_REL_U, phase_deg=Z_PHASE_U_DEG):
    """Relative 1-sd uncertainty of C' from the instrument's |Z| and phase accuracy.

    Linear propagation through C' = Im[1/W]/w, W = Z - Rs: an error Z(e + j*d) in Z
    (e relative in |Z|, d in radians of phase) moves 1/W by -Z(e + j*d)/W^2, so
    dC'/C' = e*Im[-Z/W^2]/Im[1/W] + d*Im[-jZ/W^2]/Im[1/W], the two in quadrature.
    Large where the phase of W is small: C' then rests on a small angle.
    (A closed form in |Z|/|W| and tan(phase) overstated it 2.5x at high frequency
    against a Monte Carlo, 2026-11-14.)"""
    z = np.asarray(z, dtype=complex)
    w2 = (z - rs) ** 2
    with np.errstate(divide="ignore", invalid="ignore"):
        base = (1.0 / (z - rs)).imag
        g_mod = (-z / w2).imag / base
        g_phase = (-1j * z / w2).imag / base
    return np.hypot(rel_mod * g_mod, np.radians(phase_deg) * g_phase)


def low_frequency_capacitance(f, z, rs, n_low=3, slope_tol=PLATEAU_SLOPE_TOL):
    """C' at the lowest frequency, and whether its plateau was reached.

    -> dict: c_lf (F), f_lf (Hz), slope (d ln C'/d ln f over the lowest n_low
    points), reached, c_lf_u (relative 1 sd), phase_deg (of Z - Rs there), concerns.
    Not reached: c_lf is a LOWER BOUND, and says so.
    """
    f = np.asarray(f, dtype=float)
    z = np.asarray(z, dtype=complex)
    order = np.argsort(f)
    cp, _cs = capacitance_spectrum(f, z, rs)
    low = order[:n_low]
    k = order[0]
    good = np.isfinite(cp[low]) & (cp[low] > 0)
    slope = (float(np.polyfit(np.log(f[low][good]), np.log(cp[low][good]), 1)[0])
             if good.sum() >= 2 else float("nan"))
    reached = bool(math.isfinite(slope) and abs(slope) <= slope_tol)
    phase = float(np.degrees(np.angle(z[k] - rs)))
    u = float(capacitance_u(f[k:k + 1], z[k:k + 1], rs)[0])
    concerns = []
    if not reached:
        concerns.append(
            "low-frequency plateau not reached (slope %s over the lowest %d "
            "frequencies): C' = %.4g F at %.3g Hz is a lower bound"
            % ("undefined" if not math.isfinite(slope) else "%.2f" % slope,
               n_low, float(cp[k]), float(f[k])))
    if abs(phase) < LF_RESISTIVE_PHASE_DEG:
        concerns.append(
            "resistive at %.3g Hz (phase of Z - Rs %.2f deg): C' rests on a small "
            "angle, +/- %.0f%%" % (float(f[k]), phase, 100 * u))
    return {"c_lf": float(cp[k]), "f_lf": float(f[k]), "slope": slope,
            "reached": reached, "c_lf_u": u, "phase_deg": phase,
            "concerns": concerns}


def high_frequency_capacitance(f, z, rs):
    """A model-free Cdl: the flattest three-point stretch of C' on the high-frequency
    side (smallest |d ln C'/d ln f|). -> dict cdl (F), slope, f (Hz, its centre)."""
    f = np.asarray(f, dtype=float)
    order = np.argsort(f)[::-1]
    cp, _cs = capacitance_spectrum(f, z, rs)
    ff, cc = f[order], cp[order]
    best = None
    for k in range(len(ff) - 2):
        seg = slice(k, k + 3)
        if not np.all(np.isfinite(cc[seg]) & (cc[seg] > 0)):
            continue
        s = abs(float(np.polyfit(np.log(ff[seg]), np.log(cc[seg]), 1)[0]))
        if best is None or s < best[0]:
            best = (s, float(np.exp(np.mean(np.log(cc[seg])))), float(ff[k + 1]))
    if best is None:
        return {"cdl": float("nan"), "slope": float("nan"), "f": float("nan")}
    return {"cdl": best[1], "slope": best[0], "f": best[2]}


def _randles_guess(f, z):
    rs, _phase = series_resistance(f, z)
    rs = max(0.98 * rs, 1e-3)
    rdc = float(z[int(np.argmin(f))].real)
    cp, _cs = capacitance_spectrum(f, z, rs)
    finite = cp[np.isfinite(cp) & (cp > 0)]
    cdl = float(np.median(finite)) if finite.size else 1e-6
    return [rs, max(rdc - rs, 1.0), cdl]


def _cpe_guess(f, z):
    rs, _rct, cdl = _randles_guess(f, z)
    return [rs, cdl, 0.85]


def _cpe_randles_guess(f, z):
    rs, rct, cdl = _randles_guess(f, z)
    return [rs, rct, cdl, 0.85]


def _cpe_tl_guess(f, z):
    rs, rct, cdl = _randles_guess(f, z)
    return [rs, 0.3 * rct, cdl, 0.85, rct, 100.0 * cdl]


_GUESSES = {"randles": _randles_guess, "cpe": _cpe_guess,
            "cpe_randles": _cpe_randles_guess, "cpe_tl": _cpe_tl_guess}


def kk_check(f, z, per_decade=KK_PER_DECADE, limit_pct=KK_WORST_LIMIT_PCT):
    """Kramers-Kronig consistency of one sweep (the linear "Lin-KK" test).

    Fits a series resistance, a series capacitance and a ladder of R || C elements
    with FIXED time constants, `per_decade` per decade across the sweep, by LINEAR
    least squares weighted by 1/|Z|. Any linear, stable, unchanging system can be
    written that way, so a sweep the ladder cannot follow is not one: the film
    changed during the sweep, the instrument changed range, or the response was not
    linear. Few enough elements that it cannot follow noise or a jump.

    -> dict: rms_pct and worst_pct (|residual| / |Z|), f_worst (Hz), residual
    (complex, fraction of |Z|, per point), passed, concerns.
    """
    f = np.asarray(f, dtype=float)
    z = np.asarray(z, dtype=complex)
    w = 2.0 * np.pi * f
    decades = math.log10(f.max() / f.min()) if f.min() > 0 and f.size > 1 else 0.0
    m = max(3, int(decades * per_decade) + 2)
    tau = np.geomspace(1.0 / w.max(), 1.0 / w.min(), m)
    cols = ([np.ones_like(w, dtype=complex)] + [1.0 / (1.0 + 1j * w * t) for t in tau]
            + [1.0 / (1j * w)])
    a = np.array(cols).T
    wgt = 1.0 / np.abs(z)
    a_w = np.vstack([(a.real.T * wgt).T, (a.imag.T * wgt).T])
    b_w = np.concatenate([z.real * wgt, z.imag * wgt])
    concerns = []
    if a_w.shape[0] <= a_w.shape[1]:
        return {"rms_pct": float("nan"), "worst_pct": float("nan"),
                "f_worst": float("nan"), "residual": np.full(f.size, np.nan),
                "passed": None, "concerns": ["too few frequencies for the KK check"]}
    x, *_ = np.linalg.lstsq(a_w, b_w, rcond=None)
    resid = (a @ x - z) / np.abs(z)
    mag = np.abs(resid) * 100.0
    k = int(np.argmax(mag))
    worst = float(mag[k])
    passed = worst <= limit_pct
    if not passed:
        concerns.append(
            "fails the Kramers-Kronig check: %.1f%% off at %.3g Hz (limit %.0f%%); "
            "the film or the instrument changed during the sweep, so nothing fitted "
            "below about there can be trusted" % (worst, float(f[k]), limit_pct))
    return {"rms_pct": float(np.sqrt(np.mean(np.abs(resid) ** 2)) * 100.0),
            "worst_pct": worst, "f_worst": float(f[k]), "residual": resid,
            "passed": bool(passed), "concerns": concerns}


def _determined(fit, name):
    if not fit or "params" not in fit:
        return False
    value, sd = fit["params"].get(name), fit["sd"].get(name)
    return (value is not None and sd is not None and math.isfinite(sd)
            and sd <= UNDETERMINED_REL_SD * value
            and abs(math.log(value)) < LOG_BOUND - 0.5)


def fit_all(f, z):
    """Every model in MODELS on one sweep. -> {model: fit_impedance result}.
    The CPE + transmission line starts from the CPE Randles result as well as its
    own guesses, since its six parameters have several local minima."""
    fits = {}
    for name in ("randles", "cpe", "cpe_randles"):
        fits[name] = fit_impedance(f, z, name)
    extra = []
    base = fits["cpe_randles"].get("params")
    if base:
        for rion, c in ((3e4, 2e-3), (3e3, 2e-4)):
            for rct in (0.05 * base["rct"], 0.5 * base["rct"]):
                extra.append([base["rs"], max(rct, 1.0), base["q"], base["n"], rion, c])
    fits["cpe_tl"] = fit_impedance(f, z, "cpe_tl", extra_starts=extra)
    return fits


def best_model(fits):
    """The converged model with the lowest AICc, or None."""
    ok = [(fit["aicc"], name) for name, fit in fits.items() if "aicc" in fit]
    return min(ok)[1] if ok else None


def series_r(fits):
    """(R, source) in front of the film for a PITT's series-R correction: Rs + Rct
    of the CPE Randles fit, when its Rct is determined; else (None, why not). A
    sweep that sees no DC path (CPE alone) has no Rct to give."""
    fit = fits.get("cpe_randles") or {}
    if not _determined(fit, "rct"):
        return None, "the sweep does not determine Rct"
    p = fit["params"]
    return p["rs"] + p["rct"], "CPE Randles Rs + Rct"


def tl_diffusion(fit, thickness_nm):
    """D = L^2 / (Rion C_chem) from a CPE + transmission line fit, cm^2/s, or None
    when the fit does not determine both or there is no thickness."""
    if not thickness_nm or not (_determined(fit, "rion") and _determined(fit, "c_chem")):
        return None
    p = fit["params"]
    length = float(thickness_nm) * 1e-7
    return length * length / (p["rion"] * p["c_chem"])


def _bounds(names):
    lo = np.full(len(names), -LOG_BOUND)
    hi = np.full(len(names), LOG_BOUND)
    for k, name in enumerate(names):
        if name == "n":
            lo[k], hi[k] = np.log(CPE_N_RANGE[0]), np.log(CPE_N_RANGE[1])
    return lo, hi


def fit_impedance(f, z, model="randles", p0=None, extra_starts=()):
    """Complex non-linear least squares of one model to one sweep.

    Residuals (Z_fit - Z)/|Z|, real and imaginary parts, in log-parameters so every
    parameter stays positive and the scales (ohms to microfarads) do not matter;
    seven starts (p0 and six scattered round it) plus any `extra_starts`, the best
    kept. A CPE exponent n is held to CPE_N_RANGE. The covariance is scaled by the reduced chi-square.

    -> dict: model, status ("ok" | "needs_review" | "did_not_converge"), params and
    sd (name -> value, 1 sd), rel_rms, aicc, n_points, concerns, curve_z. Never
    raises; parameters are returned whatever the concerns.
    """
    from scipy.optimize import least_squares

    f = np.asarray(f, dtype=float)
    z = np.asarray(z, dtype=complex)
    func, names = MODELS[model]
    keep = np.isfinite(f) & (f > 0) & np.isfinite(z.real) & np.isfinite(z.imag)
    f, z = f[keep], z[keep]
    n, k = 2 * f.size, len(names)
    if n <= k + 1:
        return {"model": model, "status": "did_not_converge", "concerns": [],
                "reason": "%d frequencies for %d parameters" % (f.size, k)}
    p0 = np.asarray(_GUESSES[model](f, z) if p0 is None else p0, dtype=float)
    lo, hi = _bounds(names)
    weight = np.abs(z)

    def residual(log_p):
        d = (func(f, *np.exp(log_p)) - z) / weight
        return np.concatenate([d.real, d.imag])

    rng = np.random.RandomState(0)
    starts = ([np.log(p0)] + [np.log(p0) + rng.normal(0.0, 1.0, k) for _ in range(6)]
              + [np.log(np.asarray(x, dtype=float)) for x in extra_starts])
    # least_squares wants a start strictly inside the bounds.
    pad = 1e-6
    starts = [np.clip(x, lo + pad, hi - pad) for x in starts]
    best = None
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        for start in starts:
            try:
                r = least_squares(residual, start, method="trf", bounds=(lo, hi),
                                  max_nfev=4000)
            except Exception:  # noqa: BLE001 -- one bad start is not a failed fit
                continue
            if np.all(np.isfinite(r.x)) and (best is None or r.cost < best.cost):
                best = r
    if best is None:
        return {"model": model, "status": "did_not_converge", "concerns": [],
                "reason": "no start converged"}

    ssr = 2.0 * best.cost
    jtj = best.jac.T @ best.jac
    # An undetermined parameter makes J'J singular; a tiny ridge keeps the inverse
    # finite, so determined parameters keep their sd and the others get a huge one.
    ridge = 1e-12 * np.trace(jtj) / k
    cov = np.linalg.inv(jtj + ridge * np.eye(k)) * (ssr / (n - k))
    rel_sd = np.sqrt(np.abs(np.diag(cov)))          # sd of ln p = relative sd
    p = np.exp(best.x)
    concerns = []
    for name, rsd, log_p, low, high in zip(names, rel_sd, best.x, lo, hi):
        if name == "n":
            if log_p > high - 1e-4:
                concerns.append("n is at 1: the CPE is an ideal capacitor here")
            elif log_p < low + 1e-4:
                concerns.append("n is at its floor of %.1f: the CPE is describing "
                                "something else" % CPE_N_RANGE[0])
            elif not math.isfinite(rsd) or rsd > UNDETERMINED_REL_SD:
                concerns.append("n is not determined by this sweep")
            continue
        if abs(log_p) > LOG_BOUND - 0.5:
            concerns.append("%s is at its bound: not determined by this sweep" % name)
        elif not math.isfinite(rsd) or rsd > UNDETERMINED_REL_SD:
            concerns.append("%s is uncertain by %s: not determined by this sweep"
                            % (name, "%.0f%%" % (100 * rsd) if rsd < 10
                               else "more than 1000%"))
    rel_rms = float(math.sqrt(ssr / n))
    if rel_rms > MISFIT_REL_RMS:
        concerns.append("the model misses the data by %.1f%% rms" % (100 * rel_rms))
    aicc = n * math.log(max(ssr, 1e-300) / n) + 2 * k + 2.0 * k * (k + 1) / max(n - k - 1, 1)
    return {"model": model, "status": "needs_review" if concerns else "ok",
            "params": dict(zip(names, (float(v) for v in p))),
            "sd": dict(zip(names, (float(v) for v in p * rel_sd))),
            "rel_rms": rel_rms, "aicc": float(aicc), "n_points": int(f.size),
            "concerns": concerns, "curve_z": func(f, *p)}


def vdc_concern(frame, potential):
    """A concern when the frame's vdc (the instrument's own DC potential at each
    frequency) strays more than VDC_TOL_V from `potential`, else None."""
    if potential is None or "vdc" not in frame:
        return None
    vdc = np.asarray(frame["vdc"], dtype=float)
    keep = np.isfinite(vdc)
    if "ok" in frame:
        keep &= np.asarray(frame["ok"]).astype(bool)
    vdc = vdc[keep]
    off = np.abs(vdc - potential) > VDC_TOL_V
    if not off.any():
        return None
    worst = vdc[np.argmax(np.abs(vdc - potential))]
    return ("%d of %d frequencies were measured at a DC potential of up to %+.3f V, not "
            "the step's %+.3f V: this is not the step's impedance, and the film was "
            "changing during the sweep" % (int(off.sum()), vdc.size, worst, potential))


def analyse_sweep(frame, potential=None):
    """Everything model-free about one step's sweep, the KK check and every model.

    -> dict: f, z, rs, rs_phase_deg, c_parallel, c_series, c_u, low (see
    low_frequency_capacitance), high (see high_frequency_capacitance), kk (see
    kk_check), fits ({model: fit_impedance}), best (lowest AICc), randles (=
    fits["randles"]), r_series and r_series_source (see series_r), e_concern (see
    vdc_concern, given the step's `potential`), concerns (sweep-level, the KK check's
    and e_concern among them). None when the frame has no usable rows.
    """
    f, z = sweep_arrays(frame)
    if f.size < 3:
        return None
    rs, phase = series_resistance(f, z)
    concerns = []
    e_concern = vdc_concern(frame, potential)
    if e_concern:
        concerns.append(e_concern)
    n_bad = int(len(frame) - f.size)
    if n_bad:
        concerns.append("%d frequenc%s without a value" % (n_bad, "y" if n_bad == 1 else "ies"))
    if abs(phase) > HF_PHASE_LIMIT_DEG:
        concerns.append("high-frequency limit not reached (phase %.1f deg at %.3g Hz): "
                        "Rs = %.4g ohm is an upper bound" % (phase, float(f.max()), rs))
    cp, cs = capacitance_spectrum(f, z, rs)
    kk = kk_check(f, z)
    concerns.extend(kk["concerns"])
    fits = fit_all(f, z)
    r_series, r_source = series_r(fits)
    return {"f": f, "z": z, "rs": rs, "rs_phase_deg": phase,
            "c_parallel": cp, "c_series": cs, "c_u": capacitance_u(f, z, rs),
            "low": low_frequency_capacitance(f, z, rs),
            "high": high_frequency_capacitance(f, z, rs),
            "kk": kk, "fits": fits, "best": best_model(fits),
            "randles": fits["randles"], "r_series": r_series,
            "r_series_source": r_source, "e_concern": e_concern,
            "concerns": concerns}
