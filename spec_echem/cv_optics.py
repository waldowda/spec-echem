"""A CV's optics against potential: A(E) and dA/dE per sweep, and its cycles.

Requested 2026-12-14: absorbance against potential beside the I-vs-E plot (the
plot a spectroelectrochemistry reader expects), dA/dE as an OPTICAL density of
states, and a colour per cycle on every CV plot.

dA/dE counts only what the film absorbs, so the double-layer charging and side
currents that sit in the electrical DOS (i/v) are not in it. Where the two shapes
agree, both are believable.

Each spectrum's potential comes from the PATH SWEPT, not a clock. The CV echem file
has no time column (docs/data-format.md), so the spectrum at time t (from the first
spectrum) is placed at path length rate * t along the measured potential trace. With
the measured rate (total path / spectra duration) the two ends line up exactly; this
is the assumption scan_rate_from_sweep already makes.

No Qt, no hardware.
"""
import numpy as np

from spec_echem.analysis import auto_wavelengths, cv_sweeps

DEFAULT_SMOOTH_MV = 60.0


def cv_cycles(potential, tol_fraction=0.02):
    """Cycle number (1, 2, ...) for every sample of a CV.

    A cycle ends where the trace comes back through its STARTING potential, moving
    the way it first moved, as Gamry and NOVA count them. The crossing is taken a
    little way in (tol_fraction of the span), so a CV that starts at a vertex still
    counts: it returns to the vertex and leaves again. Only one crossing is counted
    per sweep, and none in the first sweep, so noise at the threshold cannot split a
    cycle.
    """
    v = np.asarray(potential, dtype=float)
    out = np.ones(v.size, dtype=int)
    sweeps = cv_sweeps(v)
    if len(sweeps) < 2:
        return out
    span = float(np.nanmax(v) - np.nanmin(v))
    first_up = v[sweeps[0]][-1] > v[sweeps[0]][0]
    d0 = 1.0 if first_up else -1.0
    threshold = v[0] + d0 * tol_fraction * span
    cycle = 1
    for s in sweeps[1:]:
        vv = v[s]
        if (vv[-1] > vv[0]) != first_up:
            continue
        rel = (vv - threshold) * d0
        hits = np.nonzero((rel[:-1] < 0) & (rel[1:] >= 0))[0]
        if hits.size:
            cycle += 1
            out[s.start + int(hits[0]) + 1:] = cycle
    return out


def cv_rising(potential, min_fraction=0.05):
    """True where a CV is sweeping up (oxidizing), False where down, per sample.

    Each sweep from cv_sweeps takes its direction from its two ends. A sweep shorter
    than min_fraction of the span is a wobble at a vertex, not a sweep, so it takes
    the direction of the real sweep AFTER it (it belongs to the turn); otherwise a
    jittery vertex would flicker the line style.
    """
    v = np.asarray(potential, dtype=float)
    sweeps = cv_sweeps(v)
    if not sweeps:
        return np.ones(v.size, dtype=bool)
    span = float(np.nanmax(v) - np.nanmin(v))
    dirs = [bool(v[s][-1] > v[s][0]) for s in sweeps]
    real = [abs(v[s][-1] - v[s][0]) >= min_fraction * span for s in sweeps]
    if not any(real):
        real = [True] * len(sweeps)
    out = np.full(v.size, -1, dtype=int)
    carry = dirs[max(k for k, r in enumerate(real) if r)]
    for s, up, r in reversed(list(zip(sweeps, dirs, real))):
        if r:
            carry = up
        out[s.start + 1:s.stop] = carry
    # Gaps (a step too short for cv_sweeps, often the first one after a vertex) move
    # the way the sweep after them does.
    if out[-1] < 0:
        out[-1] = int(carry if v.size == 1 else dirs[-1])
    for k in range(v.size - 2, -1, -1):
        if out[k] < 0:
            out[k] = out[k + 1]
    return out.astype(bool)


def spectra_potential(potential, spectra_times, rate):
    """The potential at each spectrum, by path length (see the module docstring).

    -> (E, index into the echem trace of the nearest sample) per spectrum. Spectra
    past the end of the trace are given its last potential.
    """
    v = np.asarray(potential, dtype=float)
    t = np.asarray(spectra_times, dtype=float)
    path = np.concatenate([[0.0], np.cumsum(np.abs(np.diff(v)))])
    s = (t - t.min()) * float(rate)
    s = np.clip(s, 0.0, path[-1])
    e = np.interp(s, path, v)
    nearest = np.clip(np.searchsorted(path, s), 0, v.size - 1)
    return e, nearest


def _derivative(a, e, smooth_mv):
    """dA/dE along one sweep: a local straight-line fit to A against E over a window
    of smooth_mv, at every point. Straight lines, not a polynomial, so the result
    never rings; the window is the resolution, and it is stated on the plot."""
    n = a.size
    out = np.full(n, np.nan)
    half = smooth_mv / 2000.0
    for k in range(n):
        m = np.abs(e - e[k]) <= half
        if m.sum() < 3:
            continue
        x, y = e[m], a[m]
        dx = x - x.mean()
        den = float((dx * dx).sum())
        if den > 0:
            out[k] = float((dx * (y - y.mean())).sum()) / den
    return out


def cv_optics(absorbance, wavelengths, spectra_times, potential, rate,
              chosen_wl=None, smooth_mv=DEFAULT_SMOOTH_MV):
    """A(E) and dA/dE for a CV, per sweep, at two wavelengths.

    absorbance: (n_wavelengths, n_spectra). chosen_wl: {"bleach": nm, "polaron": nm}
    or None for automatic: the largest fall and the largest rise between the spectrum
    at the lowest potential and the one at the highest.

    -> {"bands": {"bleach": nm, "polaron": nm}, "auto": bool,
        "e": E per spectrum, "cycle": cycle per spectrum, "n_cycles",
        "curves": [{"band", "wavelength", "cycle", "direction" ("oxidizing" |
                    "reducing"), "e", "a", "dadE"}], "smooth_mv"}
    """
    a = np.asarray(absorbance, dtype=float)
    wl = np.asarray(wavelengths, dtype=float)
    t = np.asarray(spectra_times, dtype=float)
    e, nearest = spectra_potential(potential, t, rate)
    cycle = cv_cycles(potential)[nearest]

    auto = chosen_wl is None
    if auto:
        lo, hi = int(np.nanargmin(e)), int(np.nanargmax(e))
        grows, bleaches = auto_wavelengths(a, wl, early=lo, late=hi)
        chosen_wl = {}
        if bleaches is not None:
            chosen_wl["bleach"] = float(bleaches)
        if grows is not None:
            chosen_wl["polaron"] = float(grows)

    curves = []
    sweeps = cv_sweeps(e)
    for band, target in chosen_wl.items():
        row = int(np.abs(wl - target).argmin())
        trace = a[row, :]
        for s in sweeps:
            es, as_ = e[s], trace[s]
            if es.size < 3:
                continue
            up = es[-1] > es[0]
            curves.append({
                "band": band, "wavelength": float(wl[row]),
                "cycle": int(np.bincount(cycle[s]).argmax()),
                "direction": "oxidizing" if up else "reducing",
                "e": es, "a": as_, "dadE": _derivative(as_, es, smooth_mv)})
    return {"bands": {k: float(wl[int(np.abs(wl - v).argmin())])
                      for k, v in chosen_wl.items()},
            "auto": auto, "e": e, "cycle": cycle,
            "n_cycles": int(cycle.max()) if cycle.size else 0,
            "curves": curves, "smooth_mv": float(smooth_mv)}
