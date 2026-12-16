"""
Qt-free experiment orchestration.

Builds the segment list from a settings dict and runs a single segment through
the acquire -> compute -> write pipeline. No Qt, no vendor SDK — the spectrometer
is injected, so this is fully testable with FakeSpectrometer.
"""
from dataclasses import dataclass

import copy as _copy
import math
import time as _time
import numpy as np

from spec_echem.acquisition import acquire_pitt, acquire_segment
from spec_echem.data import (
    compute_absorbance, write_spectra_file, write_echem_file, write_segment_h5,
    write_gitt_h5, write_pitt_h5,
    DATA_TYPE_CV, DATA_TYPE_DOPING, DATA_TYPE_DEDOPING, DATA_TYPE_PREDEDOPING,
    DATA_TYPE_GITT, DATA_TYPE_PITT,
)
from spec_echem.gitt import gitt_duration_bounds, gitt_plan
from spec_echem.pitt import PittRecord, pitt_duration_bounds, pitt_plan
from spec_echem.logging_config import get_run_logger


@dataclass
class Segment:
    label: str          # e.g. "CV", "Pre-dedoping", "Doping 0"
    data_type: int      # DATA_TYPE_* constant
    run_number: int     # cycle index for the filename
    num_points: int     # number of spectra to collect
    delta_time: float   # seconds between spectra
    trigger: bool       # wait for Gamry trigger on the first spectrum
    save: bool = True   # False: run the segment normally but write no files


def n_doping_cycles(settings):
    """
    Number of doping/dedoping cycles: every potential start, start+step, ... that
    does NOT pass `end`.

    Rounded DOWN, never to nearest. In Python and Autolab modes the driver applies
    start + n*step, so the count decides the highest potential the film sees, and
    the end is a limit the user set -- it must never be exceeded. Rounding to
    nearest did exceed it: start 0.05, end 0.2, step 0.1 gave round(1.5) + 1 = 3
    steps and held the film at +0.25 V (found on the bench, 2026-09-18).

    The small tolerance only absorbs binary float error, so a ladder that lands
    exactly on its end keeps that step: (0.7 - 0.2) / 0.1 is 4.999999999999999.
    """
    start = settings["doping_potential_start"]
    end = settings["doping_potential_end"]
    step = settings["doping_potential_step"]
    if step == 0:
        return 1
    return max(1, int(math.floor((end - start) / step + 1e-9)) + 1)


def cv_progress(potential, n_cycles, threshold_v=0.010, start_v=None, limit1_v=None):
    """(cycle, direction) of a CV in progress, from its measured potential so far.

    For the live readout, so a slow CV visibly moves (2026-10-07: at 1 mV/s a point
    arrives every 20 s). direction: +1 up, -1 down, 0 not yet known. The count stops
    at `n_cycles`.

    A cycle is start -> limit 1 -> limit 2 -> back through the START heading the
    way it began. The first version counted vertex to vertex, which is only right
    when the start IS a vertex: on 0 -> -0.5 -> +0.7 -> ... (2026-10-09) it began
    each cycle at the top vertex, so cycle 1 looked short and the last 'cycle'
    carried the final sweep as well. Given `start_v` (and `limit1_v`, which fixes the
    first direction), a cycle ends where the potential passes back through the
    start; a start within `threshold_v` of a vertex falls back to counting vertices,
    since there the return IS the vertex. Every comparison carries `threshold_v`,
    larger than the measured wobble (+-2.5 mV on 20261007) and smaller than a step.
    """
    e = np.asarray(potential, dtype=float)
    n = max(int(n_cycles), 1)
    direction, reversals = 0, 0
    if e.size:
        extreme = e[0]
        for v in e[1:]:
            if direction == 0:
                if abs(v - extreme) > threshold_v:
                    direction = 1 if v > extreme else -1
                    extreme = v
            elif (v - extreme) * direction > 0:
                extreme = v
            elif abs(v - extreme) > threshold_v:
                direction, extreme = -direction, v
                reversals += 1
    at_vertex = (start_v is None or limit1_v is None
                 or abs(float(start_v) - float(limit1_v)) <= threshold_v)
    if at_vertex or not e.size:
        return min(reversals // 2 + 1, n), direction

    e0 = float(start_v)
    d0 = 1 if float(limit1_v) > e0 else -1          # the way the CV leaves its start
    completed, armed = 0, False
    for v in e:
        if (e0 - v) * d0 > threshold_v:             # well behind the start
            armed = True
        elif armed and (v - e0) * d0 >= 0:         # back through it, the original way
            completed += 1
            armed = False
    return min(completed + 1, n), direction


def format_current(amps):
    """'+3.41 µA' -- a current in the unit that keeps 1-999 before the point."""
    a = float(amps)
    if not math.isfinite(a):
        return "--"
    for scale, unit in ((1.0, "A"), (1e-3, "mA"), (1e-6, "\u00b5A"), (1e-9, "nA")):
        if abs(a) >= scale:
            return f"{a / scale:+.3g} {unit}"
    return f"{a / 1e-12:+.3g} pA"


def pitt_live(record, n_steps):
    """The running PITT step for the live plot: (t_in_step, current, status), or None.

    Reads a PittRecord that another thread is filling, so it takes one length for
    all four lists and slices to it -- they can differ by one mid-append. NaN samples
    (a Gamry gap just after a step) are dropped. Status, like live_status's:
    "Step 3 of 21 / t = 4.2 s / E = +0.020 V / I = +3.41 µA".
    """
    if record is None:
        return None
    n = min(len(record.echem_step), len(record.echem_t_in_step),
            len(record.echem_potential), len(record.echem_current))
    if n == 0:
        return None
    steps = record.echem_step[:n]
    k = steps[-1]
    j = n
    while j > 0 and steps[j - 1] == k:
        j -= 1
    t = np.asarray(record.echem_t_in_step[j:n], dtype=float)
    v = np.asarray(record.echem_potential[j:n], dtype=float)
    i = np.asarray(record.echem_current[j:n], dtype=float)
    ok = np.isfinite(i) & np.isfinite(t)
    if not ok.any():
        return None
    t, v, i = t[ok], v[ok], i[ok]
    status = (f"Step {k + 1} of {n_steps}\nt = {t[-1]:.1f} s\nE = {v[-1]:+.3f} V\n"
              f"I = {format_current(i[-1])}")
    return t, i, status


def gitt_live(record, n_steps):
    """The running GITT step for the live plot: (t_in_step, potential, status), or
    None. The POTENTIAL, not the current: in a galvanostat the current is the
    setting and E is the measurement. Reads the record as pitt_live does.
    "Step 3 of 21 / t = 4.2 s / E = +0.020 V / I = +3.41 µA"."""
    if record is None:
        return None
    n = min(len(record.echem_step), len(record.echem_t_in_step),
            len(record.echem_potential), len(record.echem_current))
    if n == 0:
        return None
    steps = record.echem_step[:n]
    k = steps[-1]
    j = n
    while j > 0 and steps[j - 1] == k:
        j -= 1
    t = np.asarray(record.echem_t_in_step[j:n], dtype=float)
    v = np.asarray(record.echem_potential[j:n], dtype=float)
    i = np.asarray(record.echem_current[j:n], dtype=float)
    ok = np.isfinite(v) & np.isfinite(t)
    if not ok.any():
        return None
    t, v, i = t[ok], v[ok], i[ok]
    status = (f"Step {k + 1} of {n_steps}\nt = {t[-1]:.1f} s\nE = {v[-1]:+.3f} V\n"
              f"I = {format_current(i[-1])}")
    return t, v, status


def ereis_live(record, n_steps, n_freq):
    """The running PITT step for the live plot when it sweeps impedance:
    (t_in_step, current, status), or None -- the hold's current, as pitt_live gives
    it, and once the step's sweep has begun, how far it has got:
    "Sweep 12 of 26 / f = 3.16 Hz / |Z| = 3.2 kOhm"."""
    live = pitt_live(record, n_steps)
    if live is None:
        return None
    t, i, status = live
    k = record.echem_step[min(len(record.echem_step), len(record.echem_t_in_step)) - 1]
    points = [p for p in list(record.impedance) if p.get("step") == k]
    if points:
        last = points[-1]
        z = last.get("zmod", float("nan"))
        status += (f"\nSweep {len(points)} of {n_freq}\n"
                   f"f = {float(last.get('frequency_set', float('nan'))):.3g} Hz\n"
                   f"|Z| = {format_ohms(z)}")
    return t, i, status


def ereis_live_nyquist(record):
    """The running step's impedance so far, for a live Nyquist plot: (Z', -Z''), two
    lists in Ohm, high frequency first; or None before its sweep has a point. The
    running step is the one the newest current sample belongs to, so the plot goes
    back to the current as soon as the next step's hold begins. Frequencies the
    instrument returned no value for (ok false) are left out, as on Results."""
    if record is None:
        return None
    n = min(len(record.echem_step), len(record.echem_t_in_step))
    if n == 0:
        return None
    k = record.echem_step[n - 1]
    points = [p for p in list(record.impedance) if p.get("step") == k]
    if not points:
        return None
    ok = [p for p in points if p.get("ok", True)
          and "zreal" in p and "zimag" in p]
    return [float(p["zreal"]) for p in ok], [-float(p["zimag"]) for p in ok]


def format_ohms(ohms):
    """'3.21 kOhm' -- an impedance in the unit that keeps 1-999 before the point."""
    z = float(ohms)
    if not math.isfinite(z):
        return "--"
    for scale, unit in ((1e9, "G\u03a9"), (1e6, "M\u03a9"), (1e3, "k\u03a9")):
        if abs(z) >= scale:
            return f"{z / scale:.3g} {unit}"
    return f"{z:.3g} \u03a9"


def live_status(is_cv, time, potential, current, n_cycles=1, start_v=None,
                limit1_v=None):
    """The live plot's readout: where the segment is now.

    CV:    "Cycle 2 of 3  up / E = +0.512 V / I = +3.41 µA"
    holds: "t = 12.3 s / E = +0.700 V / I = +3.41 µA"
    Empty string before the first point.
    """
    if len(current) == 0:
        return ""
    e, i = float(potential[-1]), float(current[-1])
    if is_cv:
        cycle, direction = cv_progress(potential, n_cycles, start_v=start_v,
                                       limit1_v=limit1_v)
        way = {1: "\u2191 up", -1: "\u2193 down"}.get(direction, "")
        head = f"Cycle {cycle} of {max(int(n_cycles), 1)}  {way}".rstrip()
    else:
        head = f"t = {float(time[-1]) - float(time[0]):.1f} s"
    return f"{head}\nE = {e:+.3f} V\nI = {format_current(i)}"


def build_segments(settings):
    """Translate a settings dict into the ordered list of segments to run."""
    trigger = settings["trigger"]
    segments = []

    if settings["cv_enabled"]:
        # Sweep path length from the vertices (init→limit1→limit2→final), so the
        # spectrum count is exact — same value cv_total_voltage used to hold.
        cv_path = (abs(settings["cv_initial_v"] - settings["cv_limit1_v"])
                   + abs(settings["cv_limit1_v"] - settings["cv_limit2_v"])
                   + abs(settings["cv_limit2_v"] - settings["cv_final_v"]))
        # round() not truncation: exact ratios land at N-epsilon in binary float
        # (e.g. 1.4/10*1000 = 139.9999…), so int()+1 would drop a spectrum. round
        # keeps the count matching the waveform's duration. (Clean ratios unchanged.)
        cv_points = int(round(cv_path / settings["cv_step_size"]
                              * 1000 * settings["cv_cycles"])) + 1
        cv_delta = settings["cv_step_size"] / settings["cv_scan_rate"]
        segments.append(Segment("CV", DATA_TYPE_CV, 0, cv_points, cv_delta, trigger))

    chrono_points = int(round(settings["chrono_time"] / settings["chrono_delta_time"])) + 1
    chrono_delta = settings["chrono_delta_time"]

    if settings["prededoping_enabled"]:
        # Pre-dedoping has its OWN duration (prededoping_time) — it is NOT the
        # doping/dedoping step time; spectra are just spaced at the same chrono delta.
        # The step conditions the film; its data is often just a baseline you don't
        # want cluttering the folder, so discard = run it, keep nothing.
        pre_points = int(round(settings["prededoping_time"]
                               / settings["chrono_delta_time"])) + 1
        segments.append(Segment("Pre-dedoping", DATA_TYPE_PREDEDOPING, 0,
                                 pre_points, chrono_delta, trigger,
                                 save=not settings.get("prededoping_discard", False)))

    if settings["doping_enabled"]:
        for run in range(n_doping_cycles(settings)):
            segments.append(Segment(f"Doping {run}", DATA_TYPE_DOPING, run,
                                    chrono_points, chrono_delta, trigger))
            segments.append(Segment(f"Dedoping {run}", DATA_TYPE_DEDOPING, run,
                                    chrono_points, chrono_delta, trigger))

    # After the whole ladder, as decided. ONE segment for the whole staircase -- the
    # cell must stay on between steps -- with num_points counting STEPS, not spectra:
    # how many spectra a step takes depends on when its current settles.
    if settings.get("pitt_enabled", False):
        segments.append(Segment("PITT", DATA_TYPE_PITT, 0, len(pitt_plan(settings)),
                                chrono_delta, trigger))

    # After the PITT, the same way: one segment, num_points counting titration steps.
    if settings.get("gitt_enabled", False):
        segments.append(Segment("GITT", DATA_TYPE_GITT, 0, len(gitt_plan(settings)),
                                chrono_delta, trigger))

    return segments


def run_duration_bounds(settings):
    """(shortest, longest, n_segments): the measuring time of the whole run, in s.

    Requested 2026-11-06, so a run can be planned. A CV or a chrono hold lasts
    exactly its spectra; a PITT or GITT has a range, because a step may end early.
    Measuring time only: the setup between segments is not counted.
    """
    lo = hi = 0.0
    segments = build_segments(settings)
    for seg in segments:
        if seg.data_type == DATA_TYPE_PITT:
            a, b = pitt_duration_bounds(settings)
        elif seg.data_type == DATA_TYPE_GITT:
            a, b = gitt_duration_bounds(settings)
        else:
            a = b = max(seg.num_points - 1, 0) * seg.delta_time
        lo += a
        hi += b
    return lo, hi, len(segments)


def pitt_step_segments(settings):
    """One Segment per planned PITT step, labelled 'PITT 0' ... -- what the GUI
    registers so each step's results can be found, labelled and plotted like any
    other segment. Not run: the staircase runs as the single 'PITT' segment."""
    if not settings.get("pitt_enabled", False):
        return []
    delta = settings["chrono_delta_time"]
    return [Segment(f"PITT {step.index}", DATA_TYPE_PITT, step.index, 0, delta,
                    False) for step in pitt_plan(settings)]


def gitt_step_segments(settings):
    """One Segment per planned GITT step, 'GITT 0' ..., as pitt_step_segments."""
    if not settings.get("gitt_enabled", False):
        return []
    delta = settings["chrono_delta_time"]
    return [Segment(f"GITT {step.index}", DATA_TYPE_GITT, step.index, 0, delta,
                    False) for step in gitt_plan(settings)]


class SegmentSaveError(RuntimeError):
    """A segment's data was collected but a file could not be written. Raised only
    after every writer has been tried; the message names what was saved."""


def run_one_segment(spec, segment, dark, ref, wavelengths,
                    data_root, added_path, abort_event=None, potentiostat=None,
                    settings=None):
    """
    Acquire one segment, compute absorbance, and write the data file.

    If a potentiostat is given (Python-controlled mode), it is started the
    instant the spectrometer trigger is armed and stopped once collection ends —
    so the Gamry runs concurrently with spectrum acquisition. An ExternalPotentiostat
    (or None) makes this a no-op, preserving the manual two-step behavior exactly.

    Returns (absorbance_df, path), or None if it was aborted before a single
    spectrum arrived. An abort AFTER that keeps what was recorded (2026-12-15): the
    files are written as usual, up to the abort, and the HDF5 group is marked
    ended = "aborted". `path` is None when segment.save is False — the segment ran
    and its absorbance is returned for plotting, but nothing is written.
    Raises SegmentSaveError when an ascii file could not be written, after every
    writer has been tried (the HDF5 first).
    """
    on_armed = None
    on_tick = None
    on_first = None
    if potentiostat is not None:
        potentiostat.prepare(segment)   # slow setup, before the spectrometer is armed
        on_armed = potentiostat.fire    # fired from inside measure(), once armed
        on_tick = potentiostat.pump     # per-spectrum: cook the Gamry curve's data
        on_first = potentiostat.note_first_spectrum   # closes the edge->spectrum gap
    try:
        spectra, timestamps = acquire_segment(
            spec, segment.num_points, segment.delta_time, segment.trigger,
            abort_event, on_armed, on_tick, on_first_spectrum=on_first,
        )
    finally:
        if potentiostat is not None:
            aborted = abort_event is not None and abort_event.is_set()
            potentiostat.finish(aborted=aborted)
    aborted = abort_event is not None and abort_event.is_set()
    if not spectra:
        return None
    if aborted:
        # Requested 2026-12-15: Abort used to throw the whole segment away, so a
        # CV's completed cycles went with the one in progress. Keep everything up
        # to the abort; the analysis already treats a part cycle as a part cycle.
        get_run_logger().warning(
            "%s ABORTED after %d of %d spectra (%.1f s): keeping what was recorded.",
            segment.label, len(spectra), segment.num_points,
            (timestamps[-1] - timestamps[0]) if len(timestamps) > 1 else 0.0)

    # Report the ACTUAL spectra cadence from the hardware timestamps, so any timing
    # impact (e.g. the live-plot redraw contending for the GIL) is visible per segment
    # and can be compared against the target delta_time. Logged at INFO -> status pane.
    if len(timestamps) > 1:
        d = np.diff(timestamps)
        get_run_logger().info(
            "%s spectra cadence: mean %.1f ms (target %.1f), min %.1f, max %.1f, "
            "jitter(sd) %.1f ms, n=%d",
            segment.label, d.mean() * 1000, segment.delta_time * 1000,
            d.min() * 1000, d.max() * 1000, d.std() * 1000, len(timestamps))

    absorb_df = compute_absorbance(spectra, dark, ref, wavelengths, timestamps)

    # A discarded segment still ran, still gets plotted — it just leaves no files
    # behind (no spectra .txt, no echem .txt; the native .dta is skipped in
    # ToolkitPotentiostat._write_dta, which is the only other writer).
    if not segment.save:
        get_run_logger().info("%s: data discarded by request — no files written.",
                              segment.label)
        return absorb_df, None

    # Which formats to write. Taken from the run's settings, falling back to the
    # potentiostat's -- External mode has no potentiostat settings at all, and that
    # is the mode most runs use, so the preference must not hang off it.
    file_settings = settings or getattr(potentiostat, "settings", None) or {}
    fmt = file_settings.get("data_format", "h5+ascii")
    write_ascii = fmt in ("h5+ascii", "ascii")
    write_h5 = fmt in ("h5+ascii", "h5")

    # Each writer on its own (2026-12-04): a 3301-spectrum CV ran the 32-bit env out
    # of memory in the spectra writer, and because that ran first and raised, the
    # echem .txt and the HDF5 were never attempted -- the whole segment was lost.
    # Now the HDF5 goes FIRST (it holds the spectra too, and is the most compact),
    # every writer is tried whatever the others did, and only then does a failed
    # ascii write end the segment in error, naming what was saved.
    #
    # Settings come from the potentiostat, the same source and the same getattr the
    # worker's potential log line uses. External mode has none -- the .GSequence sets
    # the potentials there -- so potential_set is simply absent, which is honest.
    pot_settings = getattr(potentiostat, "settings", None) or {}
    echem = potentiostat.last_data() if potentiostat is not None else None
    saved, failed = [], []

    # HDF5 beside the ascii -- ADDITIVE, never instead. docs/data-format.md is the
    # authority and the downstream reader depends on the ascii names, so the text
    # files stay the source of truth through the transition, and a failed HDF5 alone
    # is a warning, never an error.
    if write_h5:
        try:
            write_segment_h5(
                absorb_df, spectra, dark, ref, wavelengths, timestamps, echem,
                segment.data_type, segment.run_number, data_root, added_path,
                segment=segment, settings=pot_settings or None,
                compression=pot_settings.get("hdf5_compression", 0),
                extra_attrs={"ended": "aborted"} if aborted else None,
            )
            saved.append("the HDF5")
        except Exception:  # noqa: BLE001 -- an additive file must not sink a run
            get_run_logger().warning(
                "%s: the HDF5 file could not be written. The ascii files are "
                "written regardless.", segment.label, exc_info=True)

    path = None
    if write_ascii:
        try:
            path = write_spectra_file(
                absorb_df, spectra, dark, ref, wavelengths, timestamps,
                segment.data_type, segment.run_number, data_root, added_path,
            )
            saved.append("the spectra .txt")
        except Exception as exc:  # noqa: BLE001 -- the other writers still run
            get_run_logger().error("%s: the spectra .txt could not be written.",
                                   segment.label, exc_info=True)
            failed.append(("the spectra .txt", exc))

    # Python mode: write the echem data (current/potential) captured during the
    # segment next to the spectra. External/None has no data — this is a no-op.
    if echem is not None and write_ascii:
        try:
            write_echem_file(echem, segment.data_type, segment.run_number,
                             data_root, added_path)
            saved.append("the echem .txt")
        except Exception as exc:  # noqa: BLE001 -- the other writers still run
            get_run_logger().error("%s: the echem .txt could not be written.",
                                   segment.label, exc_info=True)
            failed.append(("the echem .txt", exc))

    if failed:
        what = ", ".join("%s (%s: %s)" % (name, type(exc).__name__, exc)
                         for name, exc in failed)
        raise SegmentSaveError(
            "%s: could not write %s. Saved: %s." % (
                segment.label, what, ", ".join(saved) or "nothing")) from failed[0][1]

    return absorb_df, path


class _StepsAsTheyEnd:
    """Writes a staircase's finished steps into its .h5 while the run goes on
    (2026-12-04): the Analysis tab can show each step's current and charge without
    waiting for the end, and a crash costs at most the steps since the last write.

    Called as each step ends, it writes the steps BEFORE it: the one just ending is
    still being sampled through its display hold, and on the Gamry its points arrive
    a moment late. Best effort: a failure (the tab reading the file at that instant)
    is logged and those steps are tried again at the next step. The end-of-run write
    still replaces the whole file, so the final file does not depend on these.
    """

    def __init__(self, writer, label, potentiostat, dark, ref, wavelengths,
                 data_root, added_path, settings, prepare=None):
        self.writer, self.label, self.pot = writer, label, potentiostat
        self.args = (dark, ref, wavelengths, data_root, added_path)
        self.settings, self.prepare = settings, prepare
        self.written = set()

    def __call__(self, record, ending_index):
        todo = {int(st["index"]) for st in record.steps
                if int(st["index"]) != int(ending_index)} - self.written
        if not todo:
            return
        log = get_run_logger()
        try:
            snap = _copy.copy(record)          # the copy gets the instrument's points
            _use_hardware_echem(snap, self.pot)
            if self.prepare is not None:
                self.prepare(snap)
            t0 = _time.perf_counter()
            self.writer(snap, *self.args, settings=self.settings,
                        compression=self.settings.get("hdf5_compression", 0),
                        only_steps=todo)
            self.written |= todo
            log.debug("%s: saved step(s) %s as the run goes, %.0f ms.", self.label,
                      sorted(todo), 1000.0 * (_time.perf_counter() - t0))
        except Exception:  # noqa: BLE001 -- the end-of-run write still has them
            log.warning("%s: step(s) %s could not be saved yet; trying again at the "
                        "next step, and every step is written at the end.",
                        self.label, sorted(todo), exc_info=True)


def run_pitt_segment(spec, segment, dark, ref, wavelengths, data_root, added_path,
                     settings, potentiostat, abort_event=None, stop_event=None,
                     on_step_result=None, record=None):
    """Run the whole PITT staircase, write its HDF5, and return each step's data.

    -> (steps, path, record), `steps` being [(label, absorbance DataFrame)] for every
    step that took a spectrum, in order. Unlike run_one_segment this never returns
    None on Abort: a staircase can run for hours, so whatever was collected is written
    and returned, with the interrupted step marked in its end_reason.

    HDF5 is the ONLY copy -- there is no ascii for a PITT -- so a failed write is an
    ERROR, never the quiet warning an additive .h5 gets beside its text files.

    `on_step_result(label, absorbance)`, when given, is called as each step that is
    not the last ends, and may return a `ready()` callable; the staircase holds the
    setpoint, still sampling current, until it is true (see acquire_pitt). `record`
    is passed through so a caller can read the samples live.
    """
    from spec_echem.ereis import ereis_frequencies, ereis_sweep_steps
    log = get_run_logger()
    plan = pitt_plan(settings)
    sweeps = ereis_sweep_steps(settings, plan)
    n_freq = len(ereis_frequencies(settings)) if sweeps else 0

    def announce(k, step):
        log.info("PITT step %d of %d: %+.3f V (%s)%s", k + 1, len(plan),
                 step.potential, step.role,
                 f", then {n_freq} impedance frequencies" if k in sweeps else "")

    save_so_far = _StepsAsTheyEnd(write_pitt_h5, "PITT", potentiostat, dark, ref,
                                  wavelengths, data_root, added_path, settings)

    def step_done(row):
        save_so_far(record, row["index"])
        if on_step_result is None:
            return None
        return _show_step(record, row, "PITT", dark, ref, wavelengths, on_step_result)

    if record is None:
        record = PittRecord()
    failure = None
    try:
        acquire_pitt(spec, potentiostat, plan, settings, trigger=segment.trigger,
                     abort_event=abort_event, stop_event=stop_event,
                     on_step=announce, on_step_done=step_done, record=record)
    except Exception as exc:  # noqa: BLE001 -- written below, then re-raised
        failure = exc
        log.error("PITT ended by an ERROR (%s). Writing the %d step(s) collected "
                  "before it.", record.error or exc, len(record.steps))
    _use_hardware_echem(record, potentiostat)
    # The summary must never cost the data: a fault in it is logged and the file
    # is written anyway, the original error (if any) re-raised after.
    try:
        cutoff = float(settings["pitt_cutoff_pct"]) / 100.0
        for st in record.steps:
            log.info("PITT %d at %+.3f V: %s after %.1f s, peak %.3g A, %d spectra",
                     st["index"], st["potential_set"], st["end_reason"], st["hold_s"],
                     st["peak_current_A"], st["n_spectra"])
            if st["end_reason"] not in ("cutoff", "max_hold"):
                pass                 # a fixed hold: the peak decided nothing
            elif st.get("settle_fallback"):
                log.warning(
                    "PITT %d: the potential never settled on the setpoint before the "
                    "minimum hold, so every sample from then on counted towards the peak.",
                    st["index"])
            elif st.get("n_unsettled") and st.get("peak_all_A", 0) > st["peak_current_A"]:
                log.info(
                    "PITT %d: %d sample(s) before the potential reached the setpoint were "
                    "left out of the peak (largest %.3g A); they are in the saved data.",
                    st["index"], st["n_unsettled"], st["peak_all_A"])
            if st["end_reason"] == "max_hold" and st.get("cutoff_unresolved"):
                log.warning(
                    "PITT %d: settling could NOT be judged. %g%% of its %.3g A peak is "
                    "%.3g A, finer than one count of this current range, so no reading "
                    "could show it -- the step ran to its maximum hold. Use a finer "
                    "range for currents this small.", st["index"], cutoff * 100,
                    st["peak_current_A"], cutoff * st["peak_current_A"])
            elif st["end_reason"] == "max_hold":
                # The concern, raised where it can be: the cutoff is a fraction of a peak
                # nobody knows before the step runs, so this cannot be checked at Start.
                log.warning(
                    "PITT %d did not settle: the current never fell to %.3g A (%g%% of "
                    "its %.3g A peak) within %.0f s. It is NOT at equilibrium. If %.3g A "
                    "is near the current range's noise floor, the cutoff cannot be met "
                    "on that range.", st["index"], cutoff * st["peak_current_A"],
                    cutoff * 100, st["peak_current_A"], st["hold_s"],
                    cutoff * st["peak_current_A"])
            if st["index"] in sweeps:
                _log_sweep(record, st, n_freq, log)
        waits = [st["display_wait_s"] for st in record.steps if "display_wait_s" in st]
        if waits:
            log.info("PITT: held %d step ends for the display, mean %.0f ms, max %.0f ms "
                     "(setpoint held and current sampled throughout).", len(waits),
                     1000.0 * float(np.mean(waits)), 1000.0 * max(waits))
    except Exception:  # noqa: BLE001
        log.exception("PITT: the per-step summary failed; writing the data anyway.")
    if not record.steps:
        if failure is not None:
            raise failure
        return [], None, record

    path = None
    try:
        path = write_pitt_h5(record, dark, ref, wavelengths, data_root, added_path,
                             settings=settings,
                             compression=settings.get("hdf5_compression", 0))
    except Exception:  # noqa: BLE001 -- the only copy: say so as loudly as possible
        log.exception("PITT: the HDF5 file could NOT be written, and it is the only "
                      "copy of this staircase's data.")
    if path is None:
        log.error("PITT: no file was written for this staircase (see above).")
    if failure is not None:
        raise failure
    return _step_results(record, "PITT", dark, ref, wavelengths), path, record


def _step_absorbance(record, index, dark, ref, wavelengths):
    """One step's absorbance from its tagged spectra, or None if it took none."""
    tags = np.asarray(record.spectrum_step, dtype=int)
    rows = np.flatnonzero(tags == index)
    if not rows.size:
        return None
    return compute_absorbance([record.spectra[j] for j in rows], dark, ref,
                              wavelengths, [record.timestamps[j] for j in rows])


def _show_step(record, row, label, dark, ref, wavelengths, on_step_result):
    """Hand a finished step to the display; its ready() callable, or None.
    Never lets the display stop a run: on any failure, skip the hold."""
    try:
        absorb = _step_absorbance(record, row["index"], dark, ref, wavelengths)
        if absorb is None:
            return None
        return on_step_result(f"{label} {row['index']}", absorb)
    except Exception:  # noqa: BLE001
        get_run_logger().debug("%s %d: could not hand the step to the display",
                               label, row["index"], exc_info=True)
        return None


def _step_results(record, label, dark, ref, wavelengths):
    """[(label, absorbance)] for every step that took a spectrum, in order."""
    out = []
    for st in record.steps:
        absorb = _step_absorbance(record, st["index"], dark, ref, wavelengths)
        if absorb is not None:
            out.append((f"{label} {st['index']}", absorb))
    return out


def run_gitt_segment(spec, segment, dark, ref, wavelengths, data_root, added_path,
                     settings, potentiostat, abort_event=None, stop_event=None,
                     on_step_result=None, record=None):
    """Run the whole GITT, write its HDF5, and return each step's data.

    The GITT twin of run_pitt_segment, through the same loop (acquire_pitt with
    kind="gitt"). -> (steps, path, record). Whatever was collected is written on
    Stop, Abort or a potential outside the window, with the step that ended it
    marked in its end_reason. HDF5 is the only copy, so a failed write is an ERROR.
    """
    from spec_echem.gitt import END_E_LIMIT, END_RELAXED
    from spec_echem.pitt import END_MAX_HOLD
    log = get_run_logger()
    plan = gitt_plan(settings)

    def announce(k, step):
        if step.pulse_s > 0:
            log.info("GITT step %d of %d: %+.4g A for %g s, then 0 A", k + 1,
                     len(plan), step.current, step.pulse_s)
        else:
            log.info("GITT step %d of %d: rest at 0 A", k + 1, len(plan))

    def applied_pulses(snap):
        pulses = getattr(potentiostat, "gitt_pulse_actual", dict)() or {}
        for st in snap.steps:
            if st["index"] in pulses:
                st["pulse_s_applied"] = float(pulses[st["index"]])

    save_so_far = _StepsAsTheyEnd(write_gitt_h5, "GITT", potentiostat, dark, ref,
                                  wavelengths, data_root, added_path, settings,
                                  prepare=applied_pulses)

    def step_done(row):
        save_so_far(record, row["index"])
        if on_step_result is None:
            return None
        return _show_step(record, row, "GITT", dark, ref, wavelengths, on_step_result)

    if record is None:
        record = PittRecord()
    failure = None
    try:
        acquire_pitt(spec, potentiostat, plan, settings, trigger=segment.trigger,
                     abort_event=abort_event, stop_event=stop_event,
                     on_step=announce, on_step_done=step_done, record=record,
                     kind="gitt")
    except Exception as exc:  # noqa: BLE001 -- written below, then re-raised
        failure = exc
        log.error("GITT ended by an ERROR (%s). Writing the %d step(s) collected "
                  "before it.", record.error or exc, len(record.steps))
    _use_hardware_echem(record, potentiostat)
    pulses = getattr(potentiostat, "gitt_pulse_actual", dict)() or {}
    for st in record.steps:
        if st["index"] in pulses:
            st["pulse_s_applied"] = float(pulses[st["index"]])
    # The summary must never cost the data: a fault in it is logged and the file
    # is written anyway, the original error (if any) re-raised after.
    try:
        for st in record.steps:
            log.info("GITT %d: %s after %.1f s, last E %+.4f V, %d spectra", st["index"],
                     st["end_reason"], st["hold_s"], st["e_last_V"], st["n_spectra"])
            if st["end_reason"] == END_E_LIMIT:
                log.warning(
                    "GITT STOPPED at step %d: the potential (last read %+.4f V) left the "
                    "window %+.3f to %+.3f V, so the cell was switched off and no further "
                    "pulse was applied. Every step up to here is saved.", st["index"],
                    st["e_last_V"], float(settings["gitt_e_min_v"]),
                    float(settings["gitt_e_max_v"]))
            elif st["end_reason"] == END_MAX_HOLD:
                log.warning(
                    "GITT %d did not relax: dE/dt was still %.3g \u00b5V/s (threshold %g) "
                    "when the %g s relaxation ended. Its last potential is NOT an "
                    "equilibrium one.", st["index"], st["relax_dvdt_V_s"] * 1e6,
                    float(settings["gitt_relax_dvdt_uv_s"]), float(settings["gitt_relax_s"]))
            elif st["end_reason"] == END_RELAXED:
                log.info("GITT %d relaxed: dE/dt %.3g \u00b5V/s.", st["index"],
                         st["relax_dvdt_V_s"] * 1e6)
    except Exception:  # noqa: BLE001
        log.exception("GITT: the per-step summary failed; writing the data anyway.")
    if not record.steps:
        if failure is not None:
            raise failure
        return [], None, record

    path = None
    try:
        path = write_gitt_h5(record, dark, ref, wavelengths, data_root, added_path,
                             settings=settings,
                             compression=settings.get("hdf5_compression", 0))
    except Exception:  # noqa: BLE001 -- the only copy: say so as loudly as possible
        log.exception("GITT: the HDF5 file could NOT be written, and it is the only "
                      "copy of this titration's data.")
    if path is None:
        log.error("GITT: no file was written for this titration (see above).")
    if failure is not None:
        raise failure
    return _step_results(record, "GITT", dark, ref, wavelengths), path, record


# The DC current after a sweep may differ from before it by this fraction before it is
# a concern. A range left where the sweep put it reads a FLAT ~109% of the smaller
# range's full scale -- 5x low on the Reference 600 (2026-10-23) -- so a real clip is
# far outside this; a film still relaxing drifts well inside it.
EREIS_AFTER_SWEEP_TOL = 0.5


def _log_sweep(record, st, n_freq, log):
    """One PITT step's impedance sweep in the run log: how it ended, |Z| at both
    ends, frequencies with no value, and the current before and after it."""
    from spec_echem.ereis import SWEEP_COMPLETE
    k = st["index"]
    points = [p for p in record.impedance if p.get("step") == k and p.get("ok")]
    z_text = ""
    if points:
        z_text = (f"; |Z| {format_ohms(points[0].get('zmod', float('nan')))} at "
                  f"{float(points[0]['frequency_set']):.3g} Hz to "
                  f"{format_ohms(points[-1].get('zmod', float('nan')))} at "
                  f"{float(points[-1]['frequency_set']):.3g} Hz")
    log.info("PITT %d impedance: sweep %s, %d of %d frequencies in %.1f s%s", k,
             st.get("sweep_end", "not run"), st.get("n_freq", 0), n_freq,
             st.get("sweep_s", 0.0), z_text)
    if st.get("sweep_end") == SWEEP_COMPLETE and st.get("n_freq", 0) < n_freq:
        log.warning("PITT %d: the instrument returned no impedance at %d of %d "
                    "frequencies; they are in the file, marked ok = 0.", k,
                    n_freq - st["n_freq"], n_freq)
    _check_current_after_sweep(record, st, log)


def _check_current_after_sweep(record, st, log):
    """Compare the hold's current just before the sweep with any sampled after it
    (the display hold). Says so when they disagree; never changes the data."""
    if st.get("sweep_end") is None:
        return
    k = st["index"]
    t = np.asarray([x for x, j in zip(record.echem_t_in_step, record.echem_step)
                    if j == k], dtype=float)
    i = np.asarray([x for x, j in zip(record.echem_current, record.echem_step)
                    if j == k], dtype=float)
    ok = np.isfinite(t) & np.isfinite(i)
    t, i = t[ok], i[ok]
    sweep_end = st["hold_s"] + float(st.get("sweep_s", 0.0))
    before = i[(t <= st["hold_s"]) & (t >= st["hold_s"] - 2.0)]
    after = i[t > sweep_end]
    if not before.size or not after.size:
        return
    b, a = float(np.median(before)), float(np.median(after))
    st["current_before_sweep_A"], st["current_after_sweep_A"] = b, a
    if abs(a - b) > EREIS_AFTER_SWEEP_TOL * max(abs(b), 1e-12):
        log.warning(
            "PITT %d: the current after the impedance sweep (%s) is not the current "
            "before it (%s). If every point after it reads the same, the current range "
            "was not restored after the sweep and that reading is clipped.", k,
            format_current(a), format_current(b))


def ereis_start_problems(settings):
    """Why a PITT with impedance sweeps cannot start, or [] when it can (or when
    the box is not ticked) -- the settings and a driver that cannot measure
    impedance. The PITT's own checks (pitt_start_problems) cover the rest."""
    from spec_echem.ereis import ereis_enabled, ereis_problems
    from spec_echem.potentiostat import ereis_supported
    if not ereis_enabled(settings):
        return []
    out = list(ereis_problems(settings))
    mode = (settings.get("potentiostat_mode") or "external").lower()
    if not ereis_supported(mode):
        why = {
            "external": "In External mode the sequence file owns the waveform, so "
                        "Python cannot run a sweep.",
            "autolab": "Impedance on the Autolab waits for its FRA32M to be repaired "
                       "(it failed NOVA's own test). Use the Gamry in Python mode.",
        }.get(mode, f"The {mode!r} driver cannot run one.")
        out.append(f"This potentiostat cannot sweep impedance. {why}")
    return out


def gitt_start_problems(settings):
    """Why a run with the GITT ticked cannot start, or [] when it can -- the
    settings, a driver that cannot run one, the pulse against the Autolab's
    ranges, and a missing h5py (HDF5 is the only copy)."""
    if not settings.get("gitt_enabled", False):
        return []
    from spec_echem.data import H5PY_AVAILABLE
    from spec_echem.gitt import gitt_current_a, gitt_problems, gitt_range_problem
    from spec_echem.potentiostat import (gitt_autolab_range, gitt_supported,
                                         range_full_scale_a)
    out = list(gitt_problems(settings))
    mode = (settings.get("potentiostat_mode") or "external").lower()
    if not gitt_supported(mode):
        why = {
            "external": "In External mode the sequence file owns the waveform, so "
                        "Python cannot set the current.",
        }.get(mode, f"The {mode!r} driver cannot run one.")
        out.append(f"This potentiostat cannot run a GITT. {why}")
    elif mode == "autolab" and gitt_current_a(settings) != 0:
        rng = gitt_autolab_range(settings)
        problem = gitt_range_problem(gitt_current_a(settings),
                                     range_full_scale_a(rng) if rng else 0.0)
        if rng is None:
            out.append("No Autolab current range carries a pulse this large.")
        elif problem:
            out.append(problem)
    if not H5PY_AVAILABLE:
        out.append("A GITT is saved to HDF5 only, and h5py is not installed in this "
                   "environment, so nothing would be saved.")
    return out


def gitt_start_concerns(settings):
    """Things the scientist should know before a GITT starts, but may accept. []
    when there are none. Never a reason to refuse."""
    if not settings.get("gitt_enabled", False):
        return []
    from spec_echem.gitt import autolab_offset_concern, gitt_current_a
    from spec_echem.potentiostat import gitt_autolab_range, range_full_scale_a
    out = []
    if (settings.get("potentiostat_mode") or "").lower() == "autolab":
        rng = gitt_autolab_range(settings)
        concern = autolab_offset_concern(
            gitt_current_a(settings), range_full_scale_a(rng) if rng else None,
            float(settings["gitt_pulse_s"]), float(settings["gitt_relax_s"]))
        if concern:
            out.append(concern)
    return out


def pitt_start_problems(settings):
    """Why a run with the PITT ticked cannot start, or [] when it can.

    Refused at Start rather than discovered mid-staircase: the settings themselves
    (pitt_problems), a potentiostat whose driver cannot hold the cell through a
    staircase yet, and a missing h5py -- HDF5 is the ONLY copy of a PITT, so without
    it the run would collect data and save none of it.
    """
    if not settings.get("pitt_enabled", False):
        return []
    from spec_echem.data import H5PY_AVAILABLE
    from spec_echem.pitt import pitt_problems
    from spec_echem.potentiostat import pitt_supported
    out = list(pitt_problems(settings))
    mode = (settings.get("potentiostat_mode") or "external").lower()
    if not pitt_supported(mode):
        why = {
            "external": "In External mode the sequence file owns the waveform, so "
                        "Python cannot step the potential.",
        }.get(mode, f"The {mode!r} driver cannot run one.")
        out.append(f"This potentiostat cannot run a PITT yet. {why}")
    if not H5PY_AVAILABLE:
        out.append("A PITT is saved to HDF5 only, and h5py is not installed in this "
                   "environment, so nothing would be saved.")
    return out


def _use_hardware_echem(record, potentiostat):
    """Save the INSTRUMENT'S points, when the driver kept them, not the loop's.

    The Gamry runs each step as a curve on its own 0.1 s clock and keeps every point
    it records; the loop only saw the newest one each tick, enough to decide when a
    step had settled but not the whole record. The step table follows: how many
    points each step has, and when its first one landed after the step began.
    """
    getter = getattr(potentiostat, "pitt_hardware_echem", None)
    points = getter() if getter is not None else None
    if not points:
        return
    record.echem_step = [p[0] for p in points]
    record.echem_t_in_step = [p[1] for p in points]
    record.echem_time = [p[2] for p in points]
    record.echem_potential = [p[3] for p in points]
    record.echem_current = [p[4] for p in points]
    for st in record.steps:
        mine = [p for p in points if p[0] == st["index"]]
        st["n_echem"] = len(mine)
        st["first_sample_s"] = float(min(p[1] for p in mine)) if mine else float("nan")
