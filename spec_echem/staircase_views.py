"""
Whole-run views of a PITT or GITT h5: every step on one plot.

Requested 2026-11-20: one step at a time hides how the steps differ, so these put
them side by side. Pure data, no Qt; the PITT and GITT tabs draw them.

  - `step_traces`: each step's echem on its own clock (from its start) and on the
    run's clock (`time_potentiostat`, continuous across steps), so a timeline and
    an overlay are both one call;
  - `step_end_spectra`: the absorbance at each step's END (the end of its hold,
    for a step swept for impedance), and the reference the
    changes are taken from (the first spectrum of the first step);
  - `band_wavelengths`: where the run's absorbance fell most and rose most, so the
    band traces follow the sample's own bands without a wavelength typed in.
"""
import numpy as np

# The ends of a detector's range are noise; the bands are looked for inside this
# fraction of the measured span, trimmed from each end.
EDGE_TRIM_FRACTION = 0.05
SMOOTH_POINTS = 9
# hold_s is the time the step's end rule fired; a sample stamped a little after it
# by float rounding is still the hold's.
HOLD_TOL_S = 0.01


def in_hold(time, row):
    """Mask of a step's samples (on its own clock) that belong to its potential hold.

    A step swept for impedance goes on recording after the hold: spectra all through
    the sweep, and a few current samples once it ends. Those are not the step's
    response to the potential step, so for a swept step only t <= hold_s counts
    (2026-12-04: the post-sweep current was drawn, integrated and fitted as part of
    the step). Every sample counts for a step with no sweep. `row` is the step's
    entry in the steps json, or its group's attrs.
    """
    t = np.asarray(time, dtype=float)
    hold = row.get("hold_s")
    if row.get("sweep_end") is None or hold is None:
        return np.ones(t.shape, dtype=bool)
    return t <= float(hold) + HOLD_TOL_S


def _steps_json(f):
    import json
    for key in ("pitt_steps_json", "gitt_steps_json"):
        if key in f.attrs:
            return json.loads(f.attrs[key])
    return []


def step_traces(path):
    """[{index, role, setpoint, t, t_run, e, i}] per step group, in run order.

    A swept step is cut at the end of its hold (`in_hold`).
    `setpoint` is the step's potential (PITT) or current (GITT); `t` is the step's
    own clock; `t_run` the run's, from `time_potentiostat` when the step has it and
    else the steps laid end to end.
    """
    import h5py
    out, run_end = [], 0.0
    with h5py.File(path, "r") as f:
        for row in _steps_json(f):
            key = str(int(row["index"]))
            if key not in f or "echem" not in f[key]:
                continue
            e = f[key]["echem"]
            t = np.asarray(e["time"], dtype=float)
            keep = in_hold(t, row)
            if "time_potentiostat" in e:
                t_run = np.asarray(e["time_potentiostat"], dtype=float)[keep]
            else:
                t_run = t[keep] + run_end
            t = t[keep]
            if t_run.size:
                run_end = float(t_run[-1])
            setpoint = row.get("potential_set")
            if setpoint is None:
                setpoint = row.get("current_set_A")
            out.append(dict(index=int(row["index"]), role=row.get("role"),
                            setpoint=setpoint, t=t, t_run=t_run,
                            e=np.asarray(e["potential"], dtype=float)[keep],
                            i=np.asarray(e["current"], dtype=float)[keep]))
    return out


def step_end_spectra(path):
    """(wavelengths, reference, [(index, role, absorbance at the step's end)]).

    The reference is the first spectrum of the first step: the film before the
    titration moved it. None when the file has no spectra.
    """
    import h5py
    ends, reference = [], None
    with h5py.File(path, "r") as f:
        if "wavelength" not in f:
            return None, None, []
        wl = np.asarray(f["wavelength"], dtype=float)
        for row in _steps_json(f):
            key = str(int(row["index"]))
            if key not in f or "absorbance_vs_time" not in f[key]:
                continue
            a = np.asarray(f[key]["absorbance_vs_time"], dtype=float)
            if a.ndim == 2 and "time" in f[key]:
                a = a[:, in_hold(np.asarray(f[key]["time"], dtype=float), row)]
            if a.ndim != 2 or a.shape[1] == 0:
                continue
            if reference is None:
                reference = a[:, 0]
            ends.append((int(row["index"]), row.get("role"), a[:, -1]))
    return wl, reference, ends


def _smooth(y, n=SMOOTH_POINTS):
    if y.size < n:
        return y
    kernel = np.ones(n) / n
    return np.convolve(np.nan_to_num(y), kernel, mode="same")


def band_wavelengths(wavelengths, change):
    """(wavelength of the largest fall, of the largest rise) in `change`, or None
    for one that does not exist. The detector's edges are left out."""
    wl = np.asarray(wavelengths, dtype=float)
    d = _smooth(np.asarray(change, dtype=float))
    if wl.size < 3:
        return None, None
    trim = int(EDGE_TRIM_FRACTION * wl.size)
    inner = slice(trim, wl.size - trim) if wl.size - 2 * trim >= 3 else slice(None)
    w, d = wl[inner], d[inner]
    k_min, k_max = int(np.argmin(d)), int(np.argmax(d))
    fall = float(w[k_min]) if d[k_min] < 0 else None
    rise = float(w[k_max]) if d[k_max] > 0 else None
    return fall, rise


def run_bands(path):
    """(fall, rise) wavelengths of a run: those of the most-changed step's end
    (the last step may be a dedope back to where the run began). (None, None)
    when the file has no spectra."""
    wl, ref, ends = step_end_spectra(path)
    if ref is None or not ends:
        return None, None
    biggest = max(ends, key=lambda e: float(np.nanmax(np.abs(e[2] - ref))))
    return band_wavelengths(wl, biggest[2] - ref)


def absorbance_at(wavelengths, spectrum, wavelength):
    wl = np.asarray(wavelengths, dtype=float)
    return float(np.asarray(spectrum, dtype=float)[int(np.argmin(np.abs(wl - wavelength)))])
