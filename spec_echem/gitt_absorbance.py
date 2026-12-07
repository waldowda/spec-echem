"""
The absorbance through each GITT pulse: how much each band changes per charge, and
how much of that change arrives after the current stops. No Qt; Python 3.7.

Requested 2026-12-07. A GITT pulse puts a known charge q into the film, so the
spectra recorded through it say what that charge did:

  dA            the band's change over the whole step (pulse + relaxation):
                A at the relaxation's end minus A at the pulse's start
  dA / q        per charge; with the film area, the coloration efficiency
                eta = dA / (q / area), cm^2 C^-1. Constant if each charge makes the
                same species; a change says the charge is going somewhere else
                (bipolarons, an optically silent side reaction, a saturated band)
  after         the part of dA that arrives during the relaxation, when no charge
                enters: charge spreading through the film's depth, or the film
                itself changing (pairing, reorganisation). Its fraction of dA is
                the optical side of GITT's "not relaxed" check

The bands are the run's own: the wavelengths of the largest fall and rise at the
most-changed step's end (staircase_views.run_bands), as the "Bands vs charge" view
uses. Each band is the mean over +/- BAND_HALF_WIDTH_NM.

Concerns, never deletions (the software raises concerns, the scientist decides):
  - dA within NOISE_FACTOR x the band's noise at the step's end;
  - the band still moving at the relaxation's end by more than DRIFT_FRACTION of
    dA over DRIFT_WINDOW_S (gitt_analysis's rule for E): the step's dA and its
    "after" part are bounds.
"""
import json

import numpy as np

from spec_echem import staircase_views as sv

BAND_HALF_WIDTH_NM = 5.0
END_WINDOW_S = 5.0          # the relaxation's end: these seconds are averaged
DRIFT_WINDOW_S = 10.0       # and the drift is measured over these (as GITT's E)
NOISE_FACTOR = 3.0
DRIFT_FRACTION = 0.10
BANDS = ("rise", "fall")


def band_mean(wavelengths, absorbance, wavelength, half_width=BAND_HALF_WIDTH_NM):
    """Mean absorbance over wavelength +/- half_width (the nearest pixel if the
    window holds none). `absorbance` is (pixels,) or (pixels, spectra)."""
    wl = np.asarray(wavelengths, dtype=float)
    a = np.asarray(absorbance, dtype=float)
    keep = np.abs(wl - wavelength) <= half_width
    if not keep.any():
        keep = np.zeros(wl.size, dtype=bool)
        keep[int(np.argmin(np.abs(wl - wavelength)))] = True
    return np.nanmean(a[keep], axis=0)


def band_change(t, a, pulse_s, end_window_s=END_WINDOW_S):
    """One band through one step. `t` the step's spectra times (from the pulse's
    start), `a` the band's absorbance at each. -> dict: a_start, a_pulse_end, a_end,
    da, da_pulse, da_after, frac_after, noise, drift (A per s at the end), reasons."""
    t = np.asarray(t, dtype=float)
    a = np.asarray(a, dtype=float)
    ok = np.isfinite(t) & np.isfinite(a)
    t, a = t[ok], a[ok]
    out = {"a_start": None, "a_pulse_end": None, "a_end": None, "da": None,
           "da_pulse": None, "da_after": None, "frac_after": None, "noise": None,
           "drift": None, "reasons": []}
    if t.size < 3:
        return out
    a_start = float(a[0])
    under = t <= pulse_s
    a_pulse_end = float(a[under][-1]) if under.any() else a_start
    end = (t >= t[-1] - end_window_s) & (t > pulse_s)
    if end.sum() < 2:
        # The step ended in (or just after) its pulse: an E limit, a stop.
        da = float(a[-1]) - a_start
        out.update(a_start=a_start, a_pulse_end=a_pulse_end, a_end=float(a[-1]),
                   da=da, da_pulse=a_pulse_end - a_start)
        out["reasons"].append("no relaxation recorded: dA is the pulse's alone")
        return out
    a_end = float(np.mean(a[end]))
    da = a_end - a_start
    out.update(a_start=a_start, a_pulse_end=a_pulse_end, a_end=a_end, da=da,
               da_pulse=a_pulse_end - a_start, da_after=a_end - a_pulse_end)
    noise = float(np.std(a[end], ddof=1)) if end.sum() > 2 else None
    tail = (t >= t[-1] - DRIFT_WINDOW_S) & (t > pulse_s)
    drift = None
    if tail.sum() > 2 and np.ptp(t[tail]) > 0:
        drift = float(np.polyfit(t[tail], a[tail], 1)[0])
    out.update(noise=noise, drift=drift)
    if noise is not None and abs(da) < NOISE_FACTOR * noise:
        out["reasons"].append("dA %.2g is within %g x the noise (%.2g)"
                              % (da, NOISE_FACTOR, noise))
    elif da != 0:
        out["frac_after"] = out["da_after"] / da
    if (drift is not None and da != 0
            and abs(drift * DRIFT_WINDOW_S) > DRIFT_FRACTION * abs(da)):
        out["reasons"].append(
            "still changing at the relaxation's end (%.0f%% of dA over %g s): dA and "
            "its part after the pulse are bounds"
            % (100 * abs(drift * DRIFT_WINDOW_S / da), DRIFT_WINDOW_S))
    return out


def _pulse_s(row):
    for key in ("pulse_s_applied", "pulse_s"):
        value = row.get(key)
        if value is not None and np.isfinite(value):
            return float(value)
    return None


def step_band_traces(path, bands):
    """{index: (t, {name: band absorbance at each spectrum})} for every step with
    spectra; `bands` is {name: wavelength}."""
    import h5py
    out = {}
    with h5py.File(path, "r") as f:
        if "wavelength" not in f:
            return out
        wl = np.asarray(f["wavelength"], dtype=float)
        rows = json.loads(f.attrs.get("gitt_steps_json", "[]"))
        for row in rows:
            key = str(int(row["index"]))
            if key not in f or "absorbance_vs_time" not in f[key] or "time" not in f[key]:
                continue
            a = np.asarray(f[key]["absorbance_vs_time"], dtype=float)
            t = np.asarray(f[key]["time"], dtype=float)
            if a.ndim != 2 or a.shape[1] != t.size:
                continue
            out[int(row["index"])] = (t, {name: band_mean(wl, a, w)
                                          for name, w in bands.items()})
    return out


def analyse_absorbance(path, results, area_cm2=None):
    """Per titration pulse of a GITT h5 (not the rest), every band. `results` from gitt_analysis.analyse_gitt
    (for q and the potentials). -> (bands {name: wavelength}, {index: {name:
    band_change dict + da_per_q (C^-1) + eta (cm^2 C^-1, with an area)}})."""
    import h5py
    fall, rise = sv.run_bands(path)
    bands = {name: w for name, w in (("rise", rise), ("fall", fall)) if w is not None}
    if not bands:
        return {}, {}
    with h5py.File(path, "r") as f:
        rows = {int(r["index"]): r
                for r in json.loads(f.attrs.get("gitt_steps_json", "[]"))}
    from spec_echem.gitt import ROLE_TITRATION
    traces = step_band_traces(path, bands)
    out = {}
    for r in results:
        if (r.role != ROLE_TITRATION or r.index not in traces
                or r.index not in rows):
            continue
        pulse_s = _pulse_s(rows[r.index])
        if pulse_s is None:
            continue
        t, by_band = traces[r.index]
        per = {}
        for name, a in by_band.items():
            ch = band_change(t, a, pulse_s)
            q = r.q
            ch["da_per_q"] = ch["da"] / q if ch["da"] is not None and q else None
            ch["eta"] = (ch["da"] / (q / area_cm2)
                         if ch["da"] is not None and q and area_cm2 else None)
            per[name] = ch
        out[r.index] = per
    return bands, out


# (name, unit): the GITT table's absorbance columns, per band.
TABLE_COLUMNS = []
for _band in BANDS:
    TABLE_COLUMNS += [
        (f"{_band}_nm", "nm"), (f"dA_{_band}", ""), (f"dA_after_{_band}", ""),
        (f"frac_after_{_band}", ""), (f"dA_per_q_{_band}", "C^-1"),
        (f"eta_{_band}_cm2_C", "cm^2 C^-1"),
    ]
TABLE_COLUMNS.append(("A_concerns", ""))


def table_rows(bands, per_step):
    """{index: {column: value}} for TABLE_COLUMNS."""
    out = {}
    for index, per in per_step.items():
        row, reasons = {}, []
        for name in BANDS:
            ch = per.get(name) or {}
            row[f"{name}_nm"] = bands.get(name)
            row[f"dA_{name}"] = ch.get("da")
            row[f"dA_after_{name}"] = ch.get("da_after")
            row[f"frac_after_{name}"] = ch.get("frac_after")
            row[f"dA_per_q_{name}"] = ch.get("da_per_q")
            row[f"eta_{name}_cm2_C"] = ch.get("eta")
            reasons += [f"{name}: {x}" for x in ch.get("reasons") or []]
        row["A_concerns"] = "; ".join(reasons)
        out[index] = row
    return out
