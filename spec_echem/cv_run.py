"""
A run's CV, read from its folder: the sweep and its scan rate. No Qt; Python 3.7.

Shared by the Analysis CV tab (the DOS, and a scan-rate series of several runs) and
the Film tab's cross-check, which plots the CV's C(E) = i/v beside PITT dQ/dE and
GITT C (2026-12-10, Phase 3 of docs/analysis-organization.md).

The scan rate is MEASURED first, as everywhere else: CV.txt has no time column, but
the CV's spectra carry times, and total path swept / elapsed time is the rate
(analysis.scan_rate_from_sweep). The run's recorded cv_scan_rate (mV/s) is the
fallback, and the result says which was used.
"""
import json
import pathlib

import numpy as np

from spec_echem.analysis import (density_of_states, dos_equilibrium_check,
                                 scan_rate_from_sweep)
from spec_echem.data import (DATA_TYPE_CV, echem_txt_path, h5_path,
                             read_segment_echem_h5, read_segment_h5)
from spec_echem.gamry_data import CURRENT_COL, POTENTIAL_COL, read_cv

# The Film tab's CV points are averaged over bins this wide: a sweep has hundreds
# of points against a PITT's one per 0.1 V step, and a table row per point would
# bury the other techniques.
CV_BIN_V = 0.05


def run_settings(folder):
    """The settings a run recorded in its metadata JSON, or {}."""
    folder = pathlib.Path(folder)
    try:
        path = folder / f"{folder.name}_metadata.json"
        if not path.exists():
            return {}
        return json.loads(path.read_text()).get("settings") or {}
    except Exception:  # noqa: BLE001 -- a damaged metadata file must not block review
        return {}


def _spectra_duration(folder):
    """Seconds the CV's spectra span, from its .h5 or CVspectra.txt, or None."""
    folder = pathlib.Path(folder)
    times = None
    h5 = pathlib.Path(h5_path(folder, DATA_TYPE_CV))
    if h5.exists():
        try:
            times = np.asarray(read_segment_h5(h5, 0).columns.values, dtype=float)
        except Exception:  # noqa: BLE001 -- fall through to the text file
            times = None
    txt = folder / "CVspectra.txt"
    if times is None and txt.exists():
        import pandas as pd
        try:
            times = pd.read_csv(txt, sep="\t", usecols=["Corrected time (s)"])[
                "Corrected time (s)"].to_numpy(dtype=float)
        except Exception:  # noqa: BLE001
            times = None
    if times is None:
        return None
    times = times[np.isfinite(times)]
    if times.size < 2:
        return None
    return float(times.max() - times.min())


def load_cv(folder, duration_s=None, settings=None):
    """The run's CV, or None when it has none.

    -> {"run", "potential", "current", "rate" (V/s or None), "rate_source"
    ("measured" | "nominal" | None)}. `duration_s` (how long the CV's spectra ran)
    and `settings` may be passed by a caller that already holds them.
    """
    folder = pathlib.Path(folder)
    df = None
    txt = echem_txt_path(folder, DATA_TYPE_CV, 0)
    if txt is not None and txt.exists():
        df = read_cv(txt)
    else:
        h5 = pathlib.Path(h5_path(folder, DATA_TYPE_CV))
        if h5.exists():
            df = read_segment_echem_h5(h5, 0, DATA_TYPE_CV)
    if df is None or df.empty:
        return None
    v = df[POTENTIAL_COL].to_numpy(dtype=float)
    i = df[CURRENT_COL].to_numpy(dtype=float)
    if duration_s is None:
        duration_s = _spectra_duration(folder)
    rate, source = scan_rate_from_sweep(v, duration_s), "measured"
    if rate is None:
        if settings is None:
            settings = run_settings(folder)
        rate_mv = settings.get("cv_scan_rate")
        # cv_scan_rate is in mV/s; the formula needs V/s (x1000 if got wrong).
        rate, source = ((float(rate_mv) / 1000.0, "nominal") if rate_mv
                        else (None, None))
    return {"run": folder.name, "potential": v, "current": i, "rate": rate,
            "rate_source": source}


def capacitance_points(cv, bin_v=CV_BIN_V):
    """C(E) = i/v in F from the CV's last complete cycle, one point per `bin_v` of
    potential and sweep direction, for the Film tab. -> (points, note).

    Each point is a dict like cross_check's (quantity "C"). The reducing sweep is
    the "return" leg. When the two directions disagree (dos_equilibrium_check),
    every point carries that reason: i/v is a capacitance only at quasi-equilibrium.
    The double layer is NOT subtracted (as in the DOS).
    """
    if cv is None or not cv.get("rate"):
        return [], None
    curves = density_of_states(cv["potential"], cv["current"], cv["rate"])
    if not curves:
        return [], "%s: CV has no complete cycle" % cv["run"]
    ok, msg = dos_equilibrium_check(curves)
    reasons = "" if ok else "not at equilibrium: " + msg
    out = []
    for curve in curves:
        reducing = curve["direction"].startswith("reducing")
        method = "CV (reducing, return)" if reducing else "CV (oxidizing)"
        e = -np.asarray(curve["energy_ev"], dtype=float)       # back to potential
        c = np.asarray(curve["dos"], dtype=float)              # C/V = F, no volume
        keys = np.floor(e / bin_v).astype(int)
        for key in np.unique(keys):
            sel = keys == key
            out.append({"quantity": "C", "method": method, "run": cv["run"],
                        "e": float(e[sel].mean()), "value": float(c[sel].mean()),
                        "u": None, "role": "return" if reducing else None,
                        "flagged": bool(reasons), "reasons": reasons})
    note = "%s: CV, %.1f mV/s (%s)" % (cv["run"], cv["rate"] * 1000.0,
                                       cv["rate_source"])
    return out, note
