"""
Potentiostat control — Phase 2 (EchemToolkitPy migration).

Two interchangeable implementations sit behind one small interface so the rest
of the pipeline (acquire -> compute -> write) is unchanged regardless of *who
starts the Gamry*:

    ExternalPotentiostat  — the proven Phase-1 path. The human starts a
                            `.GSequence` in Gamry Framework; this object does
                            nothing. Behavior is byte-identical to before.
    ToolkitPotentiostat   — Phase-2 path. Python drives the Gamry through the
                            `toolkitpy` (EchemToolkitPy) library and fires
                            DIGOUT0 itself, so no manual start is needed.

Both reproduce the SAME experiment recipe encoded in
`gamry/Spec_Echem_20250714.GSequence` (CV -> pre-dedoping -> N doping/dedoping
cycles with the doping potential incrementing each cycle); that recipe lives
once in `experiment.build_segments()`, and ToolkitPotentiostat translates each
Segment into the matching toolkitpy signal.

The hardware import is optional and guarded (same pattern as avaspec in
``spectrometer.py``): on a dev machine without the 32-bit Gamry stack,
``import toolkitpy`` fails and ``TOOLKITPY_AVAILABLE`` is False — the GUI then
disables the Python option and only ExternalPotentiostat is offered.

Hardware finding (SpecEchem32, 2026-07-05): a toolkitpy curve DIES within ~50 ms
if the thread that ran it does anything other than poll it in an uninterrupted
loop — sharing a thread with the spectrometer's acquisition loop kills it. So the
Gamry runs on its OWN dedicated thread (one per segment, owning a fresh toolkitpy
session end to end), synchronized to the spectrometer via an "armed" event:
``prepare()`` launches the thread (it opens the session and builds the signal, then
blocks), ``fire()`` releases it the instant the spectrometer is armed (DIGOUT0
high, then run + clean poll loop), and ``finish()`` joins it and picks up the
captured data. The spectrometer keeps its own thread, so their timing is
independent; t=0 is still synced by the hardware trigger.
"""
import os
import re
import math
import threading
import time

import numpy as np

from spec_echem.data import (
    DATA_TYPE_CV, DATA_TYPE_DOPING, DATA_TYPE_DEDOPING, DATA_TYPE_PREDEDOPING,
    EchemData, _echem_dta_path, segment_potential,
)
from spec_echem.logging_config import get_run_logger
from spec_echem.settings import parse_dio_mask

try:
    import toolkitpy as tkp
    TOOLKITPY_AVAILABLE = True
    TOOLKITPY_IMPORT_ERROR = None
except ImportError as exc:
    tkp = None
    TOOLKITPY_AVAILABLE = False
    # Kept so the launch banner and the greyed-out radio can say WHY, mirroring
    # avaspec's AVASPEC_IMPORT_ERROR. "toolkitpy not available" is the same words for
    # a 64-bit env (toolkitpy is 32-bit only) and for a Gamry DLL the wrapper could
    # not find, and those are fixed differently. Discarding the message meant the
    # answer only existed in a shell nobody keeps.
    TOOLKITPY_IMPORT_ERROR = str(exc)

# Generous curve buffer; the Gamry manual caps a signal at < 262143 points.
MAX_CURVE_SIZE = 200000

# Small margin so AVS_Measure() finishes arming before fire() raises DIGOUT0 — the
# edge must land while the spectrometer is waiting (diag_trigger_timing.py showed an
# edge fired before arming is missed). It delays BOTH instruments together, so it
# does not desync them; tune/remove once the bench confirms the arm is instant.
_FIRE_ARM_MARGIN_S = 0.005


# The Reference 600/620 I/E ladder, from toolkitpy's own IERANGE table
# (Help/hardwarespecificsettings_ierange.html). Values are FULL SCALE in amperes and
# are what gets stored; the instrument is asked to map one to a range index via
# test_ie_range(), so the ladder here never has to agree with a model's internals.
# "auto" is first and is the default: it is what External mode (Gamry Framework) has
# always done on this rig.
GAMRY_CURRENT_RANGES = [
    (6.0e-11, "60 pA"), (6.0e-10, "600 pA"), (6.0e-9, "6 nA"), (6.0e-8, "60 nA"),
    (6.0e-7, "600 nA"), (6.0e-6, "6 µA"), (6.0e-5, "60 µA"), (6.0e-4, "600 µA"),
    (6.0e-3, "6 mA"), (6.0e-2, "60 mA"), (6.0e-1, "600 mA"),
]

# Above this the range is far past anything an OMIEC film draws, and an oversized
# range both coarsens the quantum and removes the protection an overload would give
# the sample. Same principle as the Autolab's is_high_current_range.
GAMRY_HIGH_CURRENT_RANGE_A = 1.0e-2


# Decade EXPONENTS, not multipliers: 100 * 1e-6 is 9.999999999999999e-05, which is
# not the 1e-4 the rest of the code compares against. float("100e-6") is exact.
_CURRENT_DECADES = {"p": -12, "n": -9, "u": -6, "\u00b5": -6, "\u03bc": -6,
                    "m": -3, "": 0}


def parse_current_label(text):
    """'600 uA' -> 6e-4. None if it is not a current."""
    m = re.match(r"\s*([0-9.]+)\s*([pnu\u00b5\u03bcm]?)\s*A\b",
                 str(text).strip(), re.IGNORECASE)
    if not m:
        return None
    try:
        return float(f"{m.group(1)}e{_CURRENT_DECADES[m.group(2).lower()]}")
    except (ValueError, KeyError):
        return None


def read_gamry_ladder(pstat):
    """The I/E ladder the INSTRUMENT reports: [(index, full_scale_a, label)], or None.

    Why this is not a nicety: the documented ladders differ BY MODEL. A Reference
    600/620 runs 60 pA..600 mA, so IERange 8 is 600 uA -- but an Interface 1010 runs
    10 nA..1 A in 1/10/100 decades, where IERange 8 is 100 uA. Hardcoding one model's
    table would silently mis-state every "% of full scale" on the other, which is the
    same class of error as the range that was never set at all.

    Returns None whenever the instrument cannot answer, and every caller falls back to
    the documented Reference 600 table -- so this can only improve on a guess, never
    replace a working path with a broken one.
    """
    try:
        values = list(pstat.ie_range_value_list() or ())
        labels = list(pstat.ie_range_label_list() or ())
    except Exception:   # noqa: BLE001 — an unsupported call must not stop a run
        return None
    if not values or len(values) != len(labels):
        return None
    ladder = []
    for index, label in zip(values, labels):
        amps = parse_current_label(label)
        if amps is None:
            amps = gamry_range_full_scale(index)    # documented fallback, per rung
        if amps is not None:
            ladder.append((int(index), float(amps), str(label)))
    return ladder or None


def gamry_range_full_scale(ie_range):
    """Full scale in amperes for an IERange index, or None if it is off the ladder.

    CONFIRMED on a Reference 600 2026-09-25: asking for 6 mA set IERange 10 and
    asking for 60 uA set IERange 8, which are 60 mA and 600 uA in toolkitpy's table —
    so the documented ladder holds for this model, and test_ie_range() deliberately
    returns a range ONE RUNG ABOVE the current asked for. What you pick is therefore
    the peak you expect, not the range you get.
    """
    idx = int(ie_range) - 1
    if 0 <= idx < len(GAMRY_CURRENT_RANGES):
        return GAMRY_CURRENT_RANGES[idx][0]
    return None


def suggest_gamry_current_range(peak_a, headroom=0.8, ladder=None):
    """The finest Gamry range whose full scale still covers `peak_a` with headroom.

    Same headroom argument as the Autolab's: a healthier film draws MORE than a
    degraded one, so a range chosen to fit today's peak exactly clips tomorrow's.

    `ladder` is the instrument's own [(index, full_a, label)] when it reported one.
    MEASURED 2026-10-09: an Interface 1010E reports 10 nA..1 A in decades at IERange
    4..12, so the Reference 600 table would advise ranges that model does not have.
    """
    if not peak_a or peak_a <= 0:
        return None
    fulls = (sorted(a for _i, a, _l in ladder) if ladder
             else [full for full, _label in GAMRY_CURRENT_RANGES])
    for full in fulls:
        if peak_a <= full * headroom:
            return full
    return None


# acq_data()'s field for the per-point overload flags, whose name is not documented
# in the toolkitpy help. Tried in order; if none is present the check stays silent
# rather than inventing an alarm. The .dta always carries the `Over` column
# regardless, so the record on disk is complete either way.
_GAMRY_OVERLOAD_FIELDS = ("overload", "over", "ovl", "overld")


def gamry_overload_count(acq):
    """(flagged, total, distinct_values) from acq_data's flag field, or None.

    The caller must NOT treat a nonzero count as an overload on its own -- see
    _report_current_range. The field's meaning is undocumented and, measured on a
    Reference 600, does not agree with the .dta's `Over` column.

    Two encodings are handled because the field's type is undocumented: the `.dta`
    writes a dot-per-bit string (`..ch.....v.`), where any non-dot means a bit is
    set, while a structured array is more likely to carry an integer bitmask.
    """
    if acq is None:
        return None
    names = getattr(acq.dtype, "names", None) or ()
    field = next((n for n in _GAMRY_OVERLOAD_FIELDS if n in names), None)
    if field is None:
        return None
    flagged = 0
    values = list(acq[field])
    distinct = set()
    for v in values:
        if isinstance(v, (bytes, str)):
            text = v.decode() if isinstance(v, bytes) else v
            distinct.add(text)
            if text.strip(". ") != "":
                flagged += 1
        else:
            distinct.add(v)
            if v:
                flagged += 1
    return flagged, len(values), sorted(distinct, key=repr)[:8]


def apply_gamry_current_range(pstat, current_range):
    """Set the I/E (current) range, and return a phrase naming what was done.

    MEASURED 2026-09-25, and the reason this function exists: `initialize_pstat`
    never touched the I/E range, so every Python-mode run inherited whatever the
    instrument powered up on — `IERange 11` = **600 mA** on a Reference 600 — on
    every point of every segment. Currents of 5-740 uA were therefore measured on a
    600 mA scale. On a 10 kOhm dummy that put a **+35 uA offset** at 0.000 V and
    2.5-2.9 uA of noise on a +-50 uA sweep; on two film runs the point-to-point
    noise was 1.0-2.0 uA against settled currents of 1-26 uA, i.e. 40-200% of the
    signal. Nothing flagged it: no overload bit ever set.

    External mode never had the problem, because Gamry Framework auto-ranges — its
    own `.DTA` files from this rig show the range walking 8->1 over the first points
    and then settling, at the SAME 10 points/s we use. So "auto" here is not a guess;
    it is what the proven path has always done on this instrument.

    `current_range` is a number — the largest current in amperes the segment is
    expected to draw, pinning one range for the whole segment — or "auto".

    **A fixed range is the default, and "auto" is not recommended at our sampling
    rate.** Gamry documents auto-ranging as unsuitable above 1 point/s with default
    filter settings, and we sample at 10. External-mode files from 2026-06-16 appeared
    to show healthy auto-ranging at 10 points/s and were briefly cited here as
    evidence otherwise; they are not valid measurements — all 171 points carry
    overload bits and Vf sits at -2.0 to -2.6 V against a -0.5..+0.7 V window, i.e. an
    open cell. There is no good evidence that Gamry auto-ranging behaves at 10
    points/s, so the deliberate range is the default, matching the Autolab.
    """
    if current_range is None or str(current_range).strip().lower() == "auto":
        pstat.set_ie_range_mode(True)
        return "AUTO (not recommended above 1 point/s; we sample at 10)", None
    amps = float(current_range)
    if amps <= 0:
        raise ConfigurationError(
            "gamry_current_range must be 'auto' or a positive current in amperes "
            f"(the largest the segment should draw); got {current_range!r}.")
    pstat.set_ie_range_mode(False)
    # A value ON the ladder means "use THIS range", so set the index directly.
    # test_ie_range() answers a different question -- "what range holds a peak of
    # I?" -- and returns the rung ABOVE, because a range's own full scale is not a
    # current it can comfortably hold. MEASURED three times on a Reference 600
    # 2026-09-25: 6 mA -> IERange 10 (60 mA), 60 uA -> IERange 8 (600 uA), 6 uA ->
    # IERange 7 (60 uA). Asking for 6 uA and receiving 60 uA is a mislabelled
    # control, and it cost a clipped CV (plateau at ~64 uA) to notice.
    # Prefer the ladder the INSTRUMENT reports over the documented Reference 600
    # table: an Interface 1010's rungs are 1/10/100 decades, so the same index means
    # a different current there.
    ladder = read_gamry_ladder(pstat)
    if ladder:
        index = next((i for i, full_a, _ in ladder
                      if abs(full_a - amps) <= full_a * 1e-6), None)
    else:
        index = next((i + 1 for i, (full_a, _) in enumerate(GAMRY_CURRENT_RANGES)
                      if abs(full_a - amps) <= full_a * 1e-6), None)
    if index is not None:
        pstat.set_ie_range(index)
    else:
        index = pstat.test_ie_range(amps)    # an off-ladder current: ask for a fit
        pstat.set_ie_range(index)
    # Read back rather than trust: if a model's ladder differs from the documented
    # one, the log says so on the first segment instead of after a day of files.
    try:
        chosen = int(pstat.ie_range())
    except Exception:   # noqa: BLE001 — readback is a check, not a requirement
        chosen = index
    full = next((a for i, a, _ in (ladder or ()) if i == chosen), None)
    if full is None:
        full = gamry_range_full_scale(chosen)
    # Name the range that was SET, not just the peak that was asked for: they differ
    # by a rung, and reporting only the request made a 12%-of-range CV read as 118%.
    return (f"IERange {chosen}"
            + (f" = {full:.3g} A full scale" if full else "")
            + ("" if full and abs(full - amps) <= full * 1e-6
               else f" (requested {amps:.3g} A)")), full


def initialize_pstat(pstat, current_range=6.0e-3, sample_period_s=0.1):
    """
    Hardware ranges / modes — the "Advanced Pstat Setup". Lifted verbatim from
    the bundled toolkitpy examples (cyclic_voltammetery.py / chronoamperometry.py)
    so we start from Gamry's known-good defaults. The .GSequence's per-test
    fields (Max Current / Sampling Mode / I-E range mode / IRComp) map onto these
    set_* calls — tune on the bench if a run needs the .GSequence's exact ranges.

    The I/E range is NOT one of the toolkitpy examples' settings and was missing
    here entirely — see apply_gamry_current_range for what that cost. It defaults
    to 6 mA -- coarse enough to clip nothing seen on these rigs, ~100x finer than
    the 600 mA it was silently using -- so every caller, including the bench scripts
    in examples/, gets a sane range. The per-segment advisory then names a finer one
    for the sample actually in the cell.

    The current and voltage channel FILTERS are not in the examples either, and were
    left at the instrument's index 1 = 200 kHz, i.e. wide open. MEASURED 2026-10-17:
    on an Interface 1010E that let pickup through which 10 points/s folded into a
    3.36 Hz, +-80-114 nA wave on the current (2 kOhm dummy, `20261017_test3`/`_test5`)
    that Gamry Framework's own chrono on the same instrument did not show. Framework
    sets each filter to `test_*_filter(1 / sample period)` -- 1 kHz on BOTH the
    Reference 600 (index 2) and the 1010E (index 3) at 10-100 points/s, so an index
    must never be hard-coded. Framework's Noise Reject at 0.1 s then read the same
    holds to ~4-5 nA sd on both instruments.
    """
    pstat.set_ach_select(tkp.ACHSELECT_GND)
    pstat.set_ie_stability(tkp.STABILITY_NORM)
    pstat.set_ca_speed(tkp.CASPEED_NORM)
    pstat.set_ground(tkp.FLOAT)
    pstat.set_ich_range(3.0)
    pstat.set_ich_range_mode(False)
    pstat.set_ich_offset_enable(False)
    pstat.set_vch_range(10.0)
    pstat.set_vch_range_mode(True)
    pstat.set_vch_offset_enable(False)
    rate_hz = 1.0 / float(sample_period_s)
    ich_filter = pstat.test_ich_filter(rate_hz)
    pstat.set_ich_filter(ich_filter)
    pstat.set_vch_filter(pstat.test_vch_filter(rate_hz))
    pstat.set_ach_range(3.0)
    pstat.set_ie_range_lower_limit(0)  # none
    pstat.set_pos_feed_enable(False)
    pstat.set_analog_out(0.0)
    pstat.set_voltage(0.0)
    pstat.set_pos_feed_resistance(0.0)
    how, full = apply_gamry_current_range(pstat, current_range)
    try:
        filt = pstat.ich_filter_label(ich_filter)
    except Exception:  # noqa: BLE001 -- the label is for the log only
        filt = f"index {ich_filter}"
    return f"{how}; I/V filter {filt}", full


def list_gamry_instruments():
    """[(section, label)] for every Gamry on this PC; label is the name given to it
    in Gamry's software ('' if it cannot be read). Each is opened briefly, read-only,
    to ask -- requested 2026-10-09 so the Connect popup can show the names people
    know the instruments by, not only model-serial.

    The toolkit must be initialised first: called cold, enum_sections() killed the
    process with no output at all (2026-10-09). [] when toolkitpy is missing or the
    call fails, which every caller treats as "use the default instrument"."""
    if not TOOLKITPY_AVAILABLE:
        return []
    _refuse_if_gamry_stuck()   # opening the toolkit under a stuck curve thread
    try:
        tkp.toolkitpy_init("spec-echem-list")
    except Exception:   # noqa: BLE001
        return []
    found = []
    try:
        for sec in [str(s) for s in (tkp.enum_sections() or [])]:
            label, pstat = "", None
            try:
                pstat = tkp.Pstat("PSTAT", sec)
                label = str(pstat.label() or "").strip()
            except Exception:   # noqa: BLE001 -- a name is a nicety
                pass
            finally:
                if pstat is not None:
                    try:
                        pstat.close()
                    except Exception:   # noqa: BLE001
                        pass
                    del pstat
            found.append((sec, label))
    except Exception:   # noqa: BLE001 -- an older toolkitpy may lack enum_sections
        return []
    finally:
        try:
            tkp.toolkitpy_close()
        except Exception:   # noqa: BLE001
            pass
    return found


def open_gamry_pstat(section=None):
    """Open the CHOSEN Gamry, or the toolkit's default when none was chosen.

    tkp.Pstat("PSTAT") alone is documented by Gamry for a single connected
    instrument. With a Reference 600 and an Interface 1010E both on USB (2026-10-09)
    the GUI opened the Reference 600 and nothing said it had picked. A section that
    is not connected is an ERROR naming what is, never a quiet fall back to another
    instrument -- a run on the wrong potentiostat is worse than no run.
    """
    try:
        present = [str(s) for s in (tkp.enum_sections() or [])]
    except Exception:   # noqa: BLE001 -- cannot check; let Pstat() itself say
        present = None
    if not section:
        # The safety net: a CV meant for an Interface 1010E ran on the Reference 600
        # (2026-10-09) because the choice made at Connect never reached the run.
        if present is not None and len(present) > 1:
            raise RuntimeError(
                f"{len(present)} Gamrys are connected ({', '.join(present)}) and none "
                f"was chosen. Press Connect on the Instrument tab and pick one.")
        return tkp.Pstat("PSTAT")
    if present is not None and section not in present:
        raise RuntimeError(
            f"The chosen Gamry '{section}' is not connected (found: "
            f"{', '.join(present) or 'none'}). Connect again on the Instrument tab "
            f"and choose one.")
    return tkp.Pstat("PSTAT", section)


def probe_identity(section=None):
    """
    Open the Gamry briefly, read its label (user-assigned custom name) and serial
    number, and close. Returns (label, serial). Backs a GUI "Identify" button so
    the user can confirm the potentiostat is reachable and recognize which unit it
    is before committing to a run. Raises if toolkitpy or the hardware is unavailable.
    """
    if not TOOLKITPY_AVAILABLE:
        raise RuntimeError("toolkitpy is not importable — Python potentiostat control unavailable.")
    _refuse_if_gamry_stuck()
    tkp.toolkitpy_init("spec-echem-identify")
    try:
        pstat = open_gamry_pstat(section)
        return pstat.label(), pstat.serial_no()
    finally:
        tkp.toolkitpy_close()


def probe_gamry_ladder(section=None):
    """Open the Gamry briefly and return its I/E ladder, or None.

    Separate from probe_identity() rather than folded into it: that returns a pair
    and two callers unpack it, and a signature change is a poor trade for a read
    that is allowed to fail. Never raises for an instrument that cannot answer --
    the documented Reference 600 table remains the fallback everywhere.
    """
    if not TOOLKITPY_AVAILABLE:
        return None
    try:
        _refuse_if_gamry_stuck()
        tkp.toolkitpy_init("spec-echem-ladder")
    except Exception:   # noqa: BLE001
        return None
    try:
        return read_gamry_ladder(open_gamry_pstat(section))
    except Exception:   # noqa: BLE001
        return None
    finally:
        try:
            tkp.toolkitpy_close()
        except Exception:   # noqa: BLE001
            pass


def echem_from_acq_data(acq):
    """toolkitpy's ``acq_data()`` structured array -> the vendor-neutral EchemData.

    The Gamry field names (`vf`, `im`, `time`) stop HERE. `write_echem_file` used to
    read them straight out of the array, which meant any non-Gamry driver had to
    fabricate Gamry field names just to be writable — the one thing that had to change
    before a second potentiostat could exist.

    Returns None when there is nothing yet (no array, or one with no dtype fields);
    raises when a real structured array is missing a field we need, since that is a
    broken contract rather than an empty one.
    """
    if acq is None:
        return None
    names = getattr(acq.dtype, "names", None) or ()
    if not names:
        return None
    missing = [n for n in ("time", "vf", "im") if n not in names]
    if missing:
        raise ValueError(
            f"acq_data missing field(s) {missing}; got {list(names)}")
    return EchemData(
        time=np.asarray(acq["time"]),
        potential=np.asarray(acq["vf"]),
        current=np.asarray(acq["im"]),
    )


class Potentiostat:
    """
    No-op base / interface. ExternalPotentiostat is exactly this: the Gamry runs
    standalone from a sequence file, so every hook does nothing.

    Lifecycle, per run:
        open()               once, before the first segment
        for each segment:
            prepare(segment) before the spectrometer is armed — slow setup
                             (build the signal, create the curve)
            fire()           at the exact instant the spectrometer is armed and
                             polling for the trigger (acquire_segment passes this
                             as measure()'s on_armed for spectrum 0) — raise
                             DIGOUT0 + start the waveform
            finish(aborted)  after the segment's spectra are in
        close()              once, after the last segment

    prepare/fire are split so the DIGOUT0 edge is raised ONLY after AVS_Measure()
    has armed the spectrometer — examples/diag_trigger_timing.py proved an edge
    fired before arming is missed. This mirrors the legacy order: spectrometer
    armed and waiting, THEN the trigger.

    `python_paced`: True when Python fires the trigger, so the software decides when
    each segment starts and may wait between segments. False for External mode: the
    sequence file fires on its own clock, and a pause there would miss a trigger.
    """

    python_paced = False
    # Can this driver run a PITT staircase -- hold the cell on through many setpoint
    # changes and be sampled between them (pitt_prepare / pitt_sample /
    # pitt_set_potential / pitt_end)? None can yet: the Autolab needs a bench check
    # that its Ei setpoint changes cleanly with the cell on, and the Gamry waits for
    # the 64-bit toolkit. External mode never can -- its waveform is the sequence
    # file's. The run is refused at Start rather than failing mid-staircase.
    supports_pitt = False

    def open(self):
        pass

    def prepare(self, segment):
        pass

    def fire(self):
        pass

    def finish(self, aborted=False):
        pass

    def stop(self):
        """Request an in-progress segment to halt early (abort path)."""
        pass

    def pump(self):
        """
        Called once per spectrum during acquisition. In Python-controlled mode
        this services the running Gamry curve so the framework accumulates its
        data; External/no-op does nothing.
        """
        pass

    def note_first_spectrum(self, t_perf):
        """Called with time.perf_counter() when spectrum 0 LANDED.

        The one fact that ties the optical side to the electrical one. The Avantes
        stamps its spectra on its OWN device clock, which has no known offset to
        Python's, so without this mark the run can never say whether the detector
        waited for the trigger edge or was already holding data. Backends that do
        not raise the edge themselves have nothing to compare it to and ignore it.
        """
        pass

    def device_lost(self):
        """
        True if the instrument stopped responding partway through the last segment,
        so its echem data is truncated even though the segment otherwise completed.
        The caller uses this to stop the run at the segment that actually failed
        rather than at the next one. External/no-op can never know — always False.
        """
        return False

    def last_data(self):
        """
        Echem data (data.EchemData) captured from the just-finished segment, or
        None. External/no-op has none — Python never touches the potentiostat.
        """
        return None

    def live_data(self):
        """
        Snapshot of the echem data captured SO FAR in the current segment
        (data.EchemData), or None — lets the GUI draw a live plot mid-run so the
        user can watch a CV/hold and abort early. External/no-op has none.
        """
        return None

    def close(self):
        pass


# ---------------------------------------------------------------------------
# Metrohm Autolab
#
# Everything below follows docs/autolab-run-api.md, which records what the SDK
# actually did on the PGSTAT302N — the run-API on 2026-08-31, then all of §4 (CV/CA
# maps, abort, lifecycle, fault behavior, trigger skew) on the rig 2026-09-03.
# The one remaining bench check is positional command-list indexing, used only by
# _neutralise_extra_ca_steps and guarded there. See docs/autolab-driver-finishing.md.
#
# The import guard mirrors toolkitpy's: pythonnet's `clr` is the cheap
# yes/no. The SDK assembly itself is referenced in open(), from settings paths,
# because those are per-rig.
try:
    import clr as _clr                     # pythonnet
    AUTOLAB_AVAILABLE = True
except ImportError:
    _clr = None
    AUTOLAB_AVAILABLE = False

# Standard-CV command IdNames (autolab-run-api.md §1; re-confirmed on the rig
# 2026-09-03, bench_autolab_cv.py phase 0).
AUTOLAB_CV_COMMAND = "FHCyclicVoltammetry2"

# Diagnostic only, and OFF unless this is set to 1 in the environment.
# The Run tab's live echem plot is drawn from live_data() — the pump() latch stream —
# while the saved echem file comes from the recorder. So when the live plot shows a
# point the recorded data does not (TODO.md, "Live CV plot shows points the recorded
# data does not"), the offending points exist only in memory and vanish with the run.
# MEASURED 2026-09-24: 20260924_test1 put nine glitches on screen, logged zero dropped
# samples, and left a CV.txt with zero points off the line out of 480 on a 10 kOhm
# dummy — no evidence of the glitch survived anywhere. This writes that stream out so
# it can be analysed after the fact. It adds a file NEXT TO the data and changes no
# existing format; docs/data-format.md is untouched.
LIVE_DUMP_ENV = "SPECECHEM_LIVE_DUMP"
AUTOLAB_WAIT_COMMAND = "FHWait"

# CV staircase CommandParameters, by index. Parameters have no name property on
# this SDK, so the index IS the address and this table is the only map there is.
# All six confirmed against recorded data (bench_autolab_cv.py, 2026-09-03).
CV_IDX_START = 0
CV_IDX_UPPER = 1
CV_IDX_LOWER = 2
CV_IDX_STEP = 3
CV_IDX_CROSSINGS = 4      # Int; 2 per full cycle (phase 3: 4 -> 2 cycles, points doubled)
CV_IDX_STOP = 5
CV_IDX_SCANRATE = 6       # V/s in the SDK, even though NOVA's UI shows mV/s

# Parameter KEYS from the Autolab SDK manual §6.2 ("Input command parameter names",
# the copy shipped with SDK 2.1), each paired with the index MEASURED on the rig
# 2026-09-03. The INDEX is what gets written; the key is what checks it against the
# command's own IdNames, so a template edit that moves a parameter is caught instead
# of silently followed. See _resolve_param for why that direction and not the other.
#
# NOTE the manual's list order is NOT the index order — it shows eight parameters
# with "Interval time" fifth, while this instrument reports seven and index 4 is
# demonstrably the crossing count (setting it to 4 doubled the points and drove
# ScanNumber to 2). So the keys are adopted; the ordering is not.
CV_PARAMS = {
    "start":     ("Start value",       CV_IDX_START),
    "upper":     ("Upper vertex",      CV_IDX_UPPER),
    "lower":     ("Lower vertex",      CV_IDX_LOWER),
    "step":      ("Step",              CV_IDX_STEP),
    "crossings": ("NrOfStopCrossings", CV_IDX_CROSSINGS),
    "stop":      ("Stop value",        CV_IDX_STOP),
    "scanrate":  ("Scanrate",          CV_IDX_SCANRATE),
}

# Chronoamperometry (doping / dedoping / pre-dedoping) — CONFIRMED on the rig
# 2026-09-03 (bench_autolab_ca.py, each index verified against recorded data).
# `Chrono amperometry.nox` is a THREE-step template:
#   (FHSetSetpointPotential -> FHLevel "Record signals" -> PlotsIvst) x3
# spec-echem needs ONE hold per segment, so the driver drives step 1 and
# neutralises the extra FHLevel steps (see _neutralise_extra_ca_steps). The hold
# POTENTIAL is on the FHSetSetpointPotential command, NOT the FHLevel recorder —
# same split as the CV template. `Commands["FHLevel"]` returns the FIRST of the
# three (bench-confirmed), which is step 1.
# Consecutive failed recorder reads before the live plot is reported as stopped. The
# Run tab polls every 400 ms, so 5 is ~2 s with no new frame; ONE failure is the
# recorder appending mid-enumeration and is expected (see _recorder_snapshot).
LIVE_READ_WARN_AFTER = 5
CA_RECORDER_COMMAND = "FHLevel"                  # holds duration + interval; owns .Signals
CA_SETPOINT_COMMAND = "FHSetSetpointPotential"   # holds the potential
CA_IDX_POTENTIAL = 0     # on FHSetSetpointPotential
CA_IDX_DURATION = 1      # on FHLevel  (default 5.0 s)
CA_IDX_INTERVAL = 0      # on FHLevel  (default 0.01 s)
CA_IDX_FAST = 2          # on FHLevel  ('UseFastOptions', a bool, ships False)

# Parameter KEYS — READ OFF THE RIG 2026-09-09 (examples/autolab_api_report.txt and
# autolab_api_report_chrono_amperometry.txt), no longer guesses. Every one agrees
# with the index measured on 2026-09-03, so the cross-check confirms rather than
# corrects. Confirmed on BOTH templates where the command appears in both.
CA_KEY_POTENTIAL = "Setpoint value"     # on FHSetSetpointPotential (CV + CA .nox)
WAIT_KEY_DURATION = "Time"              # on FHWait                 (CV + CA .nox)
CA_KEY_DURATION = "Duration"            # on FHLevel
CA_KEY_FAST = "UseFastOptions"          # on FHLevel; NOVA calls it "Use fast options"
CA_KEY_INTERVAL = "Interval time in µs"   # on FHLevel

# That key is MICRO SIGN (U+00B5), not Greek small mu (U+03BC) — verified from the
# report's bytes. Get it wrong and the cross-check reports a spurious MISMATCH.
#
# And do not believe the name: the IdName says microseconds, the display name
# ('Interval time (s)') says seconds, and the template ships 0.01 — which is 10 ms
# as seconds and an impossible 10 ps as microseconds. The driver writes
# segment.delta_time in SECONDS, which is what the recorded data agrees with
# (2026-09-03/04). The vendor's IdName is simply mislabeled.

# EI.EICurrentRange, enumerated from the SDK assembly on this rig 2026-09-11, in
# ASCENDING CURRENT order (the member numbers run the other way, which is the trap:
# CR10_1mA -> CR09_10mA -> CR08_100mA).
#
# Hardcoded rather than read from the SDK because the GUI has to offer the list on a
# machine with no instrument attached. _set_current_range() still validates against
# the real enum at use, so a stale entry here fails loudly on the rig rather than
# silently applying the wrong range.
AUTOLAB_CURRENT_RANGES = [
    ("CR19_1pA", "1 pA"), ("CR18_10pA", "10 pA"), ("CR17_100pA", "100 pA"),
    ("CR16_1nA", "1 nA"), ("CR15_10nA", "10 nA"), ("CR14_100nA", "100 nA"),
    ("CR13_1uA", "1 µA"), ("CR12_10uA", "10 µA"), ("CR11_100uA", "100 µA"),
    ("CR10_1mA", "1 mA"), ("CR09_10mA", "10 mA"), ("CR08_100mA", "100 mA"),
    ("CR07_1A", "1 A"), ("CR06_10A", "10 A"), ("CR05_20A", "20 A"),
    ("CR04_40A", "40 A"), ("CR03_50A", "50 A"), ("CR02_80A", "80 A"),
    ("CR01_100A", "100 A"), ("CR00_1000A", "1000 A"),
]

# Full scale above which a current range deserves a warning in the UI.
#
# An OMIEC film draws mA to uA. 10 mA is already the top of that; MEASURED on real
# films 2026-09-11, the largest transient anywhere was 625 uA. Everything above this
# exists for other electrochemistry entirely -- and on THIS instrument the SDK accepts
# ranges up to 20 A full scale (probed 2026-09-16), which is not a current any polymer
# film survives being offered.
#
# The danger is indirect and worth stating plainly: a current range does not itself
# drive anything. It sets what the instrument will source before it declares an
# overload. So an oversized range does not merely measure coarsely -- it REMOVES the
# protection that an overload would otherwise give the sample, letting a fault or a
# short deliver current that a correctly chosen range would have flagged and clipped.
HIGH_CURRENT_RANGE_A = 1.0e-2


def is_high_current_range(member):
    """True if this range's full scale is above what an OMIEC experiment should need.

    Used to mark a range in the UI, never to forbid one: the right range depends on
    the system being measured, and that is the scientist's call.
    """
    full = range_full_scale_a(member)
    return full is not None and full > HIGH_CURRENT_RANGE_A


# How far Ei.Setpoint may land from what was asked before it counts as a failure.
#
# The procedure path verifies parameter writes at 1e-9 because those are software
# values in a Python-visible object: they round-trip exactly, and any difference at
# all means the SDK ignored the write. Ei.Setpoint is a hardware DAC. It SNAPS to
# its nearest step, so an exact comparison rejects a perfectly good write — on the
# rig 2026-09-09 it refused 0.1 V because the instrument applied 0.09994506835937.
#
# 2 mV is comfortably above any plausible DAC step (a 16-bit converter over +-10 V
# is 305 uV) and far below any potential difference that matters electrochemically,
# so this still catches the failure worth catching: a write that was ignored outright.
AUTOLAB_SETPOINT_TOL_V = 0.002

# Consecutive unreadable samples (NaN) that end a GITT pulse on the Autolab: with no
# potential there is no E window. One or two are normal (a straddled pair).
AUTOLAB_GITT_MAX_BAD_SAMPLES = 10

# One count of the current reading, as a fraction of the range's full scale. MEASURED
# on the PGSTAT302N 2026-10-05: every current logged on CR10_1mA was a whole multiple
# of 3.0518 nA (1, 4, 18, 19, 33, 34 counts) = 1 mA / 327,680. Used so a PITT cutoff
# finer than one count is never judged met by readings of exactly zero.
AUTOLAB_COUNT_FRACTION = 1.0 / 327_680

# Pulse the trigger this long, and give up on a segment after this.
AUTOLAB_PULSE_WIDTH_S = 0.002
AUTOLAB_MAX_WAIT_MARGIN_S = 30.0

# bench_autolab_coacquire.py (2026-09-03): on the standard CV template the
# staircase starts ~1 s AFTER FHWait ends (FHPreCurrentRangingCV + cell settle),
# so pulsing at the raw FHWait leaves the spectra ~1 s ahead of the echem. The gap
# is variable, so the real fix is an FHDIO step inside the .nox
# (autolab_trigger_in_procedure = True); until then set a measured
# autolab_pulse_delay_s in config/bench.ini. This is only a log-time hint.
AUTOLAB_STANDARD_TEMPLATE_EXTRA_LAG_S = 1.0

# How long after FHWait each template actually starts RECORDING. Both stock
# templates spend ~1 s on setup after the wait expires — the CV on
# FHPreCurrentRangingCV plus settle, the CA on cell/setpoint settle and starting
# the sampler — so pulsing at the raw FHWait fires about a second early.
#
# MEASURED on this rig against CalcTime[0] — the procedure clock at the first
# recorded sample — with FHWait = 5.0 s (2026-09-04, 10 kOhm dummy, repeats):
#   stock CA   6.084 / 5.885 / 5.962 s  -> lag 0.977 s, spread 199 ms
#   stock CV   5.859 / 5.795 / 5.745 s  -> lag 0.800 s, spread 115 ms
#   spectro CV 5.684 / 5.579 / 5.608 / 5.534 s -> lag 0.602 s, spread 150 ms
#
# Three things that follow, and they bound what this rig can do:
#   * The templates differ by ~180 ms, so ONE absolute delay cannot serve both —
#     a CV-derived 5.95 s fires ~170 ms early on every chrono segment.
#   * The CV's lag is CONDITION-dependent: 0.80 s sweeping +/-0.05 V here but
#     0.99 s at +/-1 V on 2026-09-03, because FHPreCurrentRangingCV's search
#     depends on the current it finds. The value below is the +/-1 V one, since
#     real experiments look more like that than like a 5 uA dummy sweep.
#   * The RUN-TO-RUN SPREAD (115-199 ms) is as large as the correction. Removing
#     the ranging step (spectro CV) drops the mean to 0.602 s but leaves the
#     spread at 150 ms, so the scatter is in the host->instrument start path, not
#     in ranging, and no .nox edit reaches it.
# Net: these constants remove the BIAS. The residual is +/-0.1-0.2 s of jitter,
# irreducible while Python emits the edge. Only a digital-output step inside the
# procedure would fix it, and 2026-09-04's probe found none available through the
# SDK (examples/probe_nox_dio.py) — NOVA's P1.A pulse lives inside
# ExecCommandSpectroTriggered, which exposes no parameters and drives NOVA's own
# spectrometer, the one thing spec-echem cannot share.
# Procedure start -> the recorder's FIRST SAMPLE, i.e. CalcTime[0]. MEASURED with
# FHWait = 0 on 2026-09-09 (20260909_test6, cell-on-anchored):
#   CA  0.974 0.906 0.901 0.914 0.955  -> mean 0.930
#   CV  1.162
# The earlier 0.98 / 0.99 pair was measured at FHWait = 5.0 and is stale for a zero
# wait; note the two moved in OPPOSITE directions, which is why one number cannot
# serve both templates. The ~0.23 s that CV costs above CA is one extra command,
# FHPreCurrentRangingCV ("Optimize current range") — so this lag is a sum of
# per-command overheads, and deleting commands is what shortens it.
AUTOLAB_SETUP_LAG_CV_S = 1.16      # stock CV, FHWait 0
AUTOLAB_SETUP_LAG_CA_S = 0.93      # stock CA, FHWait 0, mean of five
AUTOLAB_SETUP_LAG_SPECTRO_CV_S = 0.60   # the rig's spectro CV, if autolab_nox_cv points there


class ConfigurationError(RuntimeError):
    """A run was set up wrongly — a missing path, a template that cannot fire, a
    parameter index nobody has filled in yet.

    Separate from an ordinary failure because the remedy is different and so is the
    presentation: this is a sentence the operator can act on ("set X in bench.ini"),
    not a defect, so the worker logs it as a plain message rather than a traceback.
    Subclasses RuntimeError so existing handlers keep working.
    """


def open_instrument(settings):
    """Connect to the Autolab and return the SDK Instrument.

    A module-level function so tests can substitute a FakeAutolab, the same way
    the toolkitpy tests substitute `tkp`.
    """
    sdk = settings.get("autolab_sdk")
    if not sdk:
        raise ConfigurationError(
            "autolab_sdk is not set. The Autolab needs sdk/adx/hdw paths in "
            "config/bench.ini — they are machine-specific, like data_root. "
            "Start from config/bench.example.ini, or restore the bench.ini "
            "this machine had.")
    import sys
    sdk_dir = os.path.dirname(sdk)
    if sdk_dir and sdk_dir not in sys.path:
        sys.path.append(sdk_dir)
    _clr.AddReference(sdk)
    from EcoChemie.Autolab.Sdk import Instrument

    inst = Instrument()
    inst.AutolabConnection.EmbeddedExeFileToStart = settings.get("autolab_adx")
    inst.set_HardwareSetupFile(settings.get("autolab_hdw"))
    inst.Connect()
    if not inst.AutolabConnection.IsConnected:
        raise RuntimeError(
            "Autolab did not connect. Is NOVA holding the link, or is the "
            "hardware-setup file wrong for this instrument?")
    return inst


def open_trigger_port(inst, index=0):
    """DioPortsP1[index] as an output, driven low. Index 0 is P1.A — the line
    query_avantes_trigger.py proved reaches the Avantes."""
    from EcoChemie.Autolab.Sdk import DIO
    from System import Enum
    dio = inst.Dio
    dir_type = _clr.GetClrType(DIO).GetProperty("DioPortDirection").PropertyType
    output = Enum.Parse(dir_type, "Output")
    port = dio.DioPortsP1[index]
    try:
        port.PortDirection = output
    except Exception:  # noqa: BLE001 — some builds set direction at the DIO level
        dio.DioPortDirection = output
    port.Value = 0
    return port


def _set_cell(inst, on):
    """The cell needs the nested enum member; pythonnet 3.0 rejects a bare bool."""
    from EcoChemie.Autolab.Sdk import EI
    inst.Ei.CellOnOff = EI.EICellOnOff.On if on else EI.EICellOnOff.Off


def _cell_reads_off(inst):
    """True if Ei.CellOnOff reads Off, False if it reads anything else, None if it
    cannot be read. Whether the SDK reports the relay's real state or only echoes
    the last write is unconfirmed on the rig (2026-12-16)."""
    try:
        from EcoChemie.Autolab.Sdk import EI
        return inst.Ei.CellOnOff == EI.EICellOnOff.Off
    except Exception:  # noqa: BLE001
        return None


def _kept_on_abort(name, segment, read, fallback=None, fallback_note=""):
    """The echem recorded before an Abort, or None -- logged either way.

    Requested 2026-12-15: an Abort used to discard the whole segment, so a CV's
    completed cycles were lost with the one in progress. Reading after a stop is
    unproven on hardware, so any failure here is a warning, never an error.
    """
    label = getattr(segment, "label", "?")
    data, source = None, "the recorded trace"
    for reader, what in ((read, source), (fallback, fallback_note)):
        if reader is None:
            continue
        try:
            data = reader()
        except Exception as exc:  # noqa: BLE001 -- best effort after an abort
            get_run_logger().warning("%s: after the abort, %s could not be read (%s).",
                                     label, what, exc)
            data = None
        if data is not None and len(data.current):
            source = what
            break
        data = None
    if data is None:
        get_run_logger().warning("%s: ABORTED -- %s kept no echem data; the spectra "
                                 "are kept regardless.", label, name)
    else:
        get_run_logger().info("%s: ABORTED -- %s echem kept up to the abort: %d points "
                              "from %s.", label, name, len(data.current), source)
    return data


def echem_from_signals(cmd, align=False):
    """command.Signals -> EchemData.

    CalcTime is wall-clock from procedure start and begins at roughly the
    procedure's wait duration, so it is rebased here. CalcPotential is the MEASURED
    potential — SetpointApplied is what was commanded, which is not what the data
    file should carry. Current is already amps.

    `align` is for reading the arrays WHILE the run is going (MEASURED 2026-09-24:
    they fill as it proceeds, 0 points at 1.2 s to 1040 at 118 s). A snapshot can
    catch one channel a sample ahead of another, so align truncates all three to the
    shortest. At the end of a run they are equal and it changes nothing — which is
    why the saved-data path does not pass it: there, a length mismatch is a fault to
    hear about, not something to paper over.
    """
    sigs = getattr(cmd, "Signals", None)
    if sigs is None:
        return None
    idnames = list(getattr(sigs, "IdNames", []) or [])
    if not idnames:
        return None
    channels = {}
    for i, sg in enumerate(sigs):
        if i < len(idnames):
            channels[idnames[i]] = list(sg.ValueAsObject)

    missing = [n for n in ("CalcTime", "EI_0.CalcPotential", "EI_0.CalcCurrent")
               if not channels.get(n)]
    if missing:
        raise ValueError(
            f"Autolab .Signals missing {missing}; got {list(channels)}")

    names = ("CalcTime", "EI_0.CalcPotential", "EI_0.CalcCurrent")
    if align:
        n = min(len(channels[name]) for name in names)
        channels = {name: channels[name][:n] for name in names}

    t = np.asarray(channels["CalcTime"], dtype=float)
    return EchemData(
        time=t - t[0] if len(t) else t,
        potential=np.asarray(channels["EI_0.CalcPotential"], dtype=float),
        current=np.asarray(channels["EI_0.CalcCurrent"], dtype=float),
    )


def echem_from_live_samples(samples):
    """[(t, E, I)] collected by pump() -> EchemData, or None if empty.

    The Ei path's counterpart to echem_from_signals(). Time is rebased to the first
    sample exactly as the .Signals path rebases CalcTime, so both modes produce the
    same file. These are instantaneous scalar reads rather than the recorder's own
    buffer, which is the trade: Python owns t=0 and there is no procedure startup,
    but each point costs a USB round trip and the grid is Python's, not the
    instrument's.
    """
    if not samples:
        return None
    t = np.asarray([s[0] for s in samples], dtype=float)
    return EchemData(
        time=t - t[0] if len(t) else t,
        potential=np.asarray([s[1] for s in samples], dtype=float),
        current=np.asarray([s[2] for s in samples], dtype=float),
    )


def sample_ei(inst):
    """Refresh Ei's readings. WITHOUT THIS, EVERY READ RETURNS A STALE VALUE.

    Ei.Current / Ei.Potential / the overload flags are not live properties — they are
    a latch, and Ei.Sampler.Sample() is what reloads it. PROVEN on the rig 2026-09-09
    (examples/probe_ei_live_report.txt): held at 0.1 V then 0.2 V across a 10 kOhm
    dummy, a bare read at the SECOND potential returned exactly the FIRST one's value
    (9.9304e-06 A, 0.099884 V), while Sample()-then-read gave 2.0035e-05 A, 0.2% off
    Ohm's law at both.

    That is what made 20260909_test11 record 0.000125 V and -4.18 nA for every sample
    of every segment: the latch still held whatever was in it at connect time.

    One Sample() refreshes ALL signals, so potential and current come from the same
    instant — preferred over Instrument.GetSignal(), which also works but would take
    each channel in a separate call and could straddle two samples.

    Best-effort: a failed refresh is a stale reading, not a reason to sink a segment.
    """
    try:
        inst.Ei.Sampler.Sample()
        return True
    except Exception:  # noqa: BLE001
        return False


def _set_ei_mode(ei, potentiostatic=True):
    """Put the potentiostat in potentiostatic mode. Module level and thin, so the
    suite (which has no EcoChemie assembly to import) can replace it, exactly as it
    already replaces _set_cell."""
    from EcoChemie.Autolab.Sdk import EI
    ei.Mode = EI.EIMode.Potentiostatic if potentiostatic else EI.EIMode.Galvanostatic


_RANGE_UNITS = {"pA": 1e-12, "nA": 1e-9, "uA": 1e-6, "mA": 1e-3, "A": 1.0}


def range_full_scale_a(member):
    """Full-scale amps for an EICurrentRange member name, or None if unparseable.

    "CR10_1mA" -> 1e-3. Parsed from the name rather than tabulated separately so the
    two cannot drift apart.
    """
    tail = str(member).split("_", 1)[-1]
    for suffix, scale in sorted(_RANGE_UNITS.items(), key=lambda kv: -len(kv[0])):
        if tail.endswith(suffix):
            try:
                return float(tail[: -len(suffix)]) * scale
            except ValueError:
                return None
    return None


def suggest_current_range(peak_a, headroom=0.8):
    """The finest range whose full scale still covers `peak_a` with headroom.

    Headroom matters more than resolution here: a healthier film draws MORE than a
    degraded one, so a range chosen to fit today's peak exactly will clip tomorrow's.
    """
    if not peak_a or peak_a <= 0:
        return None
    best = None
    for member, _label in AUTOLAB_CURRENT_RANGES:
        full = range_full_scale_a(member)
        if full is not None and peak_a <= full * headroom:
            best = member
            break
    return best


def gitt_autolab_range(settings):
    """The Autolab current range for a GITT: the finest that carries the pulse with
    the usual headroom. Chosen from the pulse, not autolab_current_range, because
    in a galvanostat the range IS the applied current's scale -- it is part of the
    experiment, not a measuring choice."""
    from spec_echem.gitt import gitt_current_a
    return suggest_current_range(abs(gitt_current_a(settings)))


def _set_current_range(ei, name):
    """Fix the current range, or leave the instrument's own if not configured.

    In Ei mode this is the ONLY thing setting the range — there is no procedure and
    no autoranging, so it is a first-class experimental parameter and gets logged on
    success as well as failure. The member names run BACKWARDS relative to the
    current (CR10_1mA, CR09_10mA, CR08_100mA), which is easy to get wrong by guessing.

    An unknown name is a warning rather than a failed run — the instrument's existing
    range still measures — but the warning names the valid members, because on a real
    sample the difference between 1 mA and 10 mA is a clipped transient.
    """
    if not name:
        return
    try:
        from EcoChemie.Autolab.Sdk import EI
        ei.CurrentRange = getattr(EI.EICurrentRange, str(name))
    except Exception as exc:  # noqa: BLE001
        members = ""
        try:
            from EcoChemie.Autolab.Sdk import EI as _EI
            from System import Enum as _Enum
            members = "; valid: " + ", ".join(
                _Enum.GetNames(type(_EI.EICurrentRange.CR10_1mA)))
        except Exception:  # noqa: BLE001
            pass
        get_run_logger().warning(
            "Autolab: current range %r not accepted (%s); leaving the instrument's "
            "own range in place — which on a real sample may clip%s.",
            name, exc, members)
        return
    get_run_logger().info("Autolab: current range fixed at %s (no autoranging in "
                          "Ei mode).", name)


def raw_first_calctime(cmd):
    """CalcTime[0] as the instrument reported it, BEFORE echem_from_signals rebases
    the trace to start at zero.

    That rebase is right for the data file and wrong for diagnostics: this number is
    the recorder's own account of how long after the procedure started it took its
    first sample, which is the quantity the 5-6 s question turns on. Returns None if
    the signal is not there.
    """
    sigs = getattr(cmd, "Signals", None)
    if sigs is None:
        return None
    idnames = list(getattr(sigs, "IdNames", []) or [])
    for i, sg in enumerate(sigs):
        if i < len(idnames) and idnames[i] == "CalcTime":
            vals = list(sg.ValueAsObject)
            return float(vals[0]) if vals else None
    return None


def autolab_identity(settings):
    """Connect to the Autolab briefly, report what answered, and disconnect.

    Backs the GUI's "Connect Potentiostat" button in Autolab mode, the same way
    probe_identity() backs it for the Gamry — so the user can confirm WHICH
    instrument is on the other end before committing a sample to a run.

    CELL-SAFE: connecting and switching the cell on are separate operations in this
    SDK, and this only connects. Returns a human-readable description.
    """
    inst = open_instrument(settings)          # raises with a readable message
    try:
        hdw = settings.get("autolab_hdw") or ""
        # The hardware-setup file is model-specific and is the closest thing the SDK
        # offers to "which instrument is this" without touching the cell.
        model = os.path.basename(os.path.dirname(hdw)) or "unknown model"
        setup = os.path.basename(hdw) or "no setup file"
        return f"Autolab {model} ({setup})"
    finally:
        try:
            inst.Disconnect()
        except Exception:  # noqa: BLE001 — never leave the link held by a probe
            pass


class AutolabPotentiostat(Potentiostat):
    """Python drives a Metrohm Autolab through the SDK, firing the Avantes trigger.

    python_paced: the cell is switched OFF in finish(), so a wait between segments
    is time at open circuit, not extra hold time at the last potential.

    Simpler than ToolkitPotentiostat, and for one reason: Measure() is
    NON-BLOCKING. The Gamry needed a dedicated per-segment thread because a
    toolkitpy curve dies within ~50 ms if its thread does anything else; here the
    caller starts the run and polls, so there is no thread, no arm/fire event pair,
    and no stillborn-curve hazard.

    Per segment: prepare() loads the procedure fresh and writes the parameters,
    fire() switches the cell on and calls Measure(), then either pulses P1.A itself
    inside the procedure's wait window (default) or leaves it to an FHDIO step in
    the .nox (autolab_trigger_in_procedure); finish() polls to completion and reads
    the trace.

    Ordering is unchanged from the Gamry path: fire() is called from INSIDE the
    spectrometer's measure(), after AVS_Measure has armed it, so the edge always
    lands on an armed detector. Late is safe; early is silently missed.

    On the trigger: the cable (Autolab P1.A -> Avantes hardware trigger input)
    gives a jitter-free spectrometer start (~0.5 ms after the edge, bench-measured
    2026-09-03). What still has host-timing slop is *when Python fires the edge* —
    bench_autolab_coacquire.py measured +988 ms because Python pulses on a
    wall-clock delay targeting the variable FHPreCurrentRangingCV gap. The fix is
    autolab_trigger_in_procedure: an FHDIO step in the .nox fires P1.A on the
    Autolab's own clock, after ranging, and Python drops out of the timing path
    (see docs/autolab-run-api.md §4.5). The Python-pulse path stays as the fallback
    and for templates without the step.

    WHY THIS DRIVES A NOVA PROCEDURE rather than generating a waveform in Python:
    the same reason ToolkitPotentiostat calls toolkitpy's signal_r_up_dn_new /
    signal_d_step_new instead of stepping potentials itself — the staircase and its
    sampling are firmware-timed, and a Python loop inherits OS jitter on both the
    potential and the time axis. The vendor supplies the waveform; we supply the
    numbers. See docs/autolab-run-api.md §0. It is also why the CV_IDX_* / CA_IDX_*
    tables matter so much: with no name property on a CommandParameter, the index is
    the only handle there is on a potential.
    """

    python_paced = True

    def __init__(self, settings):
        if not AUTOLAB_AVAILABLE:
            raise RuntimeError(
                "pythonnet (clr) is not importable — Autolab control needs the "
                "Metrohm SDK and `pip install pythonnet`. Use External mode.")
        self.settings = settings
        self._inst = None
        self._port = None
        self._proc = None
        self._cmd = None            # the measurement command for this segment
        self._segment = None
        self._last_data = None
        # Set per segment in prepare(), but read by live_data(), which the Run tab
        # polls from the moment a segment STARTS. A slow or failed prepare (another
        # program holding the instrument) left it unset, and the AttributeError in
        # the timer closed the whole GUI (2026-10-10).
        self._ei_mode = False
        self._gitt = None           # a GITT's pulse in progress (gitt_prepare)
        self.gitt_pulses = {}       # step index -> the pulse as applied, s
        self._live_samples = []     # (t, E, I) scalars accumulated by pump()
        self._bad_samples = 0       # refresh failed, or the pair straddled one
        self._pre_latch_samples = 0  # read before the latch had ever been loaded
        self._latch_loaded = False
        self._live_read_errors = 0  # consecutive failed recorder reads (live plot)
        self._t0 = None
        self._overloaded = False
        self._device_lost = False
        self._aborted = False
        self._dio_step_present = None
        self._named_params = set()     # keys already reported in the run log
        self._pulse_delay = 0.0
        self._max_wait = 60.0
        # When the .nox carries its own FHDIO step (the eventual design — see
        # docs/autolab-run-api.md §4.5), the Autolab fires P1.A itself on its own
        # clock and Python must NOT pulse. fire() then just starts the procedure.
        self._trigger_in_procedure = bool(
            self.settings.get("autolab_trigger_in_procedure", False))
        # Which pins the pulse drives. Resolved HERE, at construction, and not in
        # _pulse_trigger(): by the time that runs the spectrometer is already armed
        # and waiting for an edge, which is the worst moment to discover the mask
        # cannot produce one. A bad value should stop the run before it starts.
        self._dio_mask = parse_dio_mask(
            self.settings.get("autolab_dio_mask", 0xFF))
        # "ei" (the default) drives chrono holds from Python and leaves CV on the
        # procedure; "procedure" runs the .nox for every segment.
        self._ca_mode = str(self.settings.get("autolab_ca_mode") or "ei").lower()
        if self._ca_mode not in ("procedure", "ei"):
            raise ValueError(
                f"autolab_ca_mode must be 'procedure' or 'ei', got {self._ca_mode!r}")

    # --- lifecycle ------------------------------------------------------

    def open(self):
        self._inst = open_instrument(self.settings)
        # Claim the DIO port even when the procedure is meant to fire its own edge.
        # Claiming it only sets the direction and drives it low, and fire() falls back
        # to pulsing from Python if the loaded .nox turns out to have no DIO step —
        # a fallback that needs the port already open. Cheaper than the alternative,
        # which is a spectrometer armed for an edge nobody sends.
        self._port = open_trigger_port(
            self._inst, int(self.settings.get("autolab_dio_port", 0)))

    def close(self):
        if self._inst is None:
            return
        try:
            _set_cell(self._inst, False)
        except Exception:  # noqa: BLE001 — never raise on the way out
            pass
        if self._port is not None:
            try:
                self._port.Value = 0
                self._port.Release()
            except Exception:  # noqa: BLE001
                pass
        try:
            self._inst.Disconnect()
        except Exception as exc:  # noqa: BLE001
            get_run_logger().warning("Autolab disconnect failed: %s", exc)
        self._inst = None

    # --- per-segment ----------------------------------------------------

    def prepare(self, segment):
        """Load the procedure FRESH for every segment and write its parameters.

        Reloading each time is REQUIRED, not just tidy: bench_autolab_cv.py /
        bench_autolab_ca.py (2026-09-03) showed a second Measure() on an already-run
        procedure object is INERT — it returns instantly, IsMeasuring never goes
        True, nothing runs, and .Signals still holds the previous run. Only a fresh
        LoadProcedure() gives a clean run (and a clean buffer), so there is no
        Ei.Sampler.Reset() to call.
        """
        self._refuse_if_cell_left_on(getattr(segment, "label", "segment"))
        self._gitt = None               # see pitt_prepare
        self._segment = segment
        self._dio_step_present = None   # re-checked per procedure
        self._last_data = None
        self._live_samples = []
        self._bad_samples = 0
        self._pre_latch_samples = 0
        self._latch_loaded = False
        self._live_read_errors = 0  # consecutive failed recorder reads (live plot)
        self._t0 = None
        self._overloaded = False
        self._device_lost = False
        self._aborted = False
        # Fresh marks per segment: a stale one would have _report_timing
        # describing the PREVIOUS segment's handshake as this one's.
        self._t_cell_on = self._t_measure_returned = self._t_edge = None
        self._t_spectrum0 = None
        self._t_sample_origin = None
        self._ei_mode = False
        self._max_wait = segment.num_points * segment.delta_time * 3.0 + \
            AUTOLAB_MAX_WAIT_MARGIN_S

        # Ei mode: Python IS the experiment for a chrono hold. No LoadProcedure, so
        # none of the ~0.93 s the procedure spends walking FHGetSetValues ->
        # FHSetSetpointPotential -> FHSwitchCell before FHLevel ever records
        # (MEASURED 20260909_test6/7; UseFastOptions changed it by nothing, test8).
        # CV keeps the procedure: the staircase is a real waveform worth having the
        # instrument generate, and its path already meets spec.
        self._ei_mode = (self._ca_mode == "ei"
                         and segment.data_type != DATA_TYPE_CV)
        if self._ei_mode:
            self._proc = None
            self._cmd = None
            self._prepare_ei(segment)
            self._pulse_delay = 0.0     # Python owns t=0; nothing to wait for
            return

        self._proc = self._inst.LoadProcedure(self._nox_for(segment))
        self._cmd = self._command_for(segment)
        self._apply_wait()          # before _wait_window() reads FHWait back
        self._apply_parameters(segment)
        # Check the trigger arrangement BEFORE working out a pulse delay: when the
        # procedure fires its own edge there is no Python pulse to schedule, and
        # _wait_window()'s advice about tuning the delay would be noise in front of
        # the real problem.
        if self._trigger_in_procedure:
            self._require_dio_step()
        self._pulse_delay = self._wait_window(segment)

    def fire(self):
        """The spectrometer is armed and waiting for the edge right now.

        Every wall-clock mark the handshake has is taken here, so the run log can
        state the alignment rather than have it inferred from the template. Cell-on
        is the origin because that is the moment the experiment starts happening to
        the sample — everything the recorder misses is measured from here.
        """
        if self._ei_mode:
            return self._fire_ei()
        _set_cell(self._inst, True)
        # perf_counter for the diagnostics, not time.time(): both read in 58 ns on
        # this box (measured), but time.time() is adjustable and non-monotonic, so an
        # NTP correction mid-segment would silently corrupt a six-second measurement.
        # _t0 stays wall-clock — it is the .dta file's absolute start stamp.
        self._t_cell_on = time.perf_counter()
        self._t0 = time.time()
        self._t_sample_origin = self._t_cell_on
        self._proc.Measure()          # returns immediately
        self._t_measure_returned = time.perf_counter()
        if self._trigger_in_procedure:
            return                    # the .nox's DIO step raises P1.A itself
        self._pulse_trigger()

    def _fire_ei(self):
        """Cell on, edge, sampling — three statements, nothing in between.

        The .nox route had to wait ~0.93 s for the procedure to reach its recorder,
        and fired the trigger at a PREDICTED time to match, which is why the residual
        could never beat the instrument's own +-35 ms startup scatter. Here there is
        nothing to predict: the same thread closes the cell and raises the edge.
        """
        _set_cell(self._inst, True)
        self._t_cell_on = time.perf_counter()
        self._t0 = time.time()
        self._t_measure_returned = self._t_cell_on     # nothing to call
        self._t_sample_origin = self._t_cell_on
        if not self._trigger_in_procedure:
            self._pulse_trigger()

    def finish(self, aborted=False):
        if self._ei_mode:
            return self._finish_ei(aborted)
        if aborted or self._aborted:
            self._stop_procedure()
        else:
            self._poll_to_completion()
        try:
            _set_cell(self._inst, False)
        except Exception as exc:  # noqa: BLE001
            get_run_logger().warning("Autolab: could not switch the cell off: %s", exc)

        if aborted or self._aborted:
            # Keep what was recorded up to the abort (2026-12-15). The recorder's
            # arrays fill as a run proceeds (MEASURED 2026-09-24), so they should
            # hold it; if they come back empty, the per-spectrum latch readings are
            # the only trace left -- they lag the recorder, and the log says so.
            self._last_data = _kept_on_abort(
                "Autolab", self._segment,
                lambda: echem_from_signals(self._cmd, align=True),
                fallback=lambda: echem_from_live_samples(self._live_samples),
                fallback_note="the per-spectrum readings (they lag the recorder "
                              "by ~0.3 s on a CV)")
            return
        try:
            self._last_data = echem_from_signals(self._cmd)
        except ValueError as exc:
            get_run_logger().warning("Autolab: %s", exc)
            self._last_data = None
        self._dump_live_samples()
        self._report_timing()
        self._report_segment_health()

    def _finish_ei(self, aborted=False):
        """Cell off, then the trace Python collected itself."""
        try:
            _set_cell(self._inst, False)
        except Exception as exc:  # noqa: BLE001
            get_run_logger().warning("Autolab: could not switch the cell off: %s", exc)
        if aborted or self._aborted:
            # Ei mode's trace IS the samples Python took: keep them (2026-12-15).
            self._last_data = _kept_on_abort(
                "Autolab", self._segment,
                lambda: echem_from_live_samples(self._live_samples))
            return
        self._last_data = echem_from_live_samples(self._live_samples)
        if self._last_data is None:
            get_run_logger().warning(
                "Autolab (Ei mode): no live samples were collected for this segment; "
                "no echem data written. pump() is what samples, so this means the "
                "acquisition loop never ran.")
        self._dump_live_samples()
        self._report_timing()
        self._report_segment_health()

    # --- PITT: one continuous staircase, the cell held ON throughout -----------
    #
    # The five methods acquire_pitt() needs. Always Ei -- whatever autolab_ca_mode
    # says -- because a staircase IS a setpoint changed from Python with the cell
    # left on, which is exactly what Ei is. The cell is switched on once by fire()
    # and off once by pitt_end(); nothing in between touches it.
    #
    # UNPROVEN ON HARDWARE until examples/probe_autolab_pitt.py has run on a dummy:
    # that probe drives these same methods, so its verdict is this code's verdict.
    supports_pitt = True

    def _refuse_if_cell_left_on(self, what):
        """A staircase that could not switch the cell off must not let the next run
        of any kind start on top of it (2026-11-15 review; CV and doping since
        2026-12-22). Cleared once Ei reads the cell Off,
        i.e. after it was switched off in NOVA or at the instrument."""
        if not getattr(self, "_cell_left_on", False):
            return
        if _cell_reads_off(self._inst):
            self._cell_left_on = False
            get_run_logger().info("Autolab: the cell now reads OFF; %s may start.", what)
            return
        raise RuntimeError(
            f"Autolab: the last PITT/GITT could not switch the cell off, and it does "
            f"not read off now, so this {what} will not start. Switch the cell off in "
            f"NOVA or at the instrument, then start again (if it still refuses, "
            f"Disconnect and Connect).")

    def pitt_prepare(self, potential):
        """Mode, range and the first setpoint, with the cell still OPEN."""
        if self._inst is None:
            raise RuntimeError("Autolab not open: call open() before a PITT.")
        self._refuse_if_cell_left_on("PITT")
        # A GITT whose cell-off failed keeps its pulse state (pitt_end returns early);
        # left here, pitt_sample() would "end" that pulse by writing 0 -- volts, now --
        # over this PITT's first step.
        self._gitt = None
        self._ei_mode = True
        self._aborted = False
        self._overloaded = False
        self._bad_run = 0           # a streak from an earlier staircase is not this one's
        self._t_cell_on = None
        ei = self._inst.Ei
        _set_ei_mode(ei)
        _set_current_range(ei, self.settings.get("autolab_current_range"))
        back = self._pitt_write_setpoint(potential)
        get_run_logger().info(
            "Autolab PITT: first step at %+.6f V (asked %+.6f V), range %s, cell "
            "still open.", back, potential,
            self.settings.get("autolab_current_range") or "as the instrument has it")

    def _pitt_write_setpoint(self, potential):
        """Write and READ BACK. Ei.Setpoint is a DAC and snaps (~55 uV), so the check
        is AUTOLAB_SETPOINT_TOL_V, never 1e-9; a miss larger than that is not
        rounding and stops the staircase (its finally switches the cell off)."""
        ei = self._inst.Ei
        ei.Setpoint = float(potential)
        back = float(ei.Setpoint)
        if abs(back - float(potential)) > AUTOLAB_SETPOINT_TOL_V:
            raise RuntimeError(
                f"Autolab Ei.Setpoint did not take: wrote {potential}, read back "
                f"{back} (further than {AUTOLAB_SETPOINT_TOL_V} V).")
        return back

    def pitt_sample(self):
        """One fresh (t, potential, current). t is seconds since cell-on.

        sample_ei() FIRST: Ei's readings are a latch, and without it every read
        returns whatever was last loaded (20260909_test11). A straddled pair --
        the potential moved between the two reads, which a setpoint change can
        cause -- comes back as NaN rather than as a point describing no instant.
        """
        inst = self._inst
        origin = self._t_cell_on
        if self._gitt is not None:
            self._gitt_end_pulse_if_due()
        refreshed = sample_ei(inst)
        pair = self._read_ei_pair(inst) if refreshed else None
        t = time.perf_counter() - origin if origin is not None else 0.0
        try:
            cur_over = bool(inst.Ei.CurrentOverload)
            pot_over = bool(inst.Ei.PotentialOverload)
        except Exception:  # noqa: BLE001 -- a diagnostic must not stop the staircase
            cur_over = pot_over = False
        if (cur_over or pot_over) and not self._overloaded:
            self._overloaded = True
            get_run_logger().warning(
                "Autolab PITT: %s OVERLOAD at t=%.1f s. In Ei mode nothing autoranges,"
                " so this will persist: ABORT and raise autolab_current_range.",
                " and ".join(w for w, f in (("CURRENT", cur_over),
                                            ("POTENTIAL", pot_over)) if f), t)
        if pair is None:
            self._bad_samples += 1
            self._bad_run = getattr(self, "_bad_run", 0) + 1
            if (self._gitt is not None and self._gitt.get("on")
                    and self._bad_run >= AUTOLAB_GITT_MAX_BAD_SAMPLES):
                # A galvanostat pulsing with no readable potential has no E window.
                self._device_lost = True
                raise RuntimeError(
                    f"Autolab: no readable sample for {self._bad_run} ticks in a row "
                    "during a GITT pulse, so the potential window could not be "
                    "checked. Stopping.")
            return t, float("nan"), float("nan")
        self._bad_run = 0
        e, i = pair
        return t, float(e), float(i)

    def pitt_set_potential(self, potential):
        """The next step: a new setpoint with the cell LEFT ON."""
        self._pitt_write_setpoint(potential)

    def current_resolution_a(self):
        """One count of the configured current range, in amperes, or None when no
        range is set (the instrument keeps its own, which Python cannot name)."""
        full = range_full_scale_a(self.settings.get("autolab_current_range") or "")
        return full * AUTOLAB_COUNT_FRACTION if full else None

    def pitt_end(self):
        """Cell off. Called from acquire_pitt()'s finally, so it runs on every exit."""
        if self._inst is None:
            return
        zero_failed = None
        if self._gitt is not None:
            # 0 A first: if the cell-off below fails, the galvanostat is at least
            # not left driving a pulse.
            try:
                self._inst.Ei.Setpoint = 0.0
            except Exception as exc:  # noqa: BLE001
                zero_failed = exc
                get_run_logger().warning("Autolab: could not write 0 A: %s", exc)
        try:
            _set_cell(self._inst, False)
        except Exception as exc:  # noqa: BLE001
            # Stay galvanostatic at 0 A: switching to potentiostatic with the cell
            # still on would put the last Setpoint, read as volts, on the film.
            if self._gitt is None:
                state = ("The cell is still ON, held at the last step's potential.")
            elif zero_failed is None:
                state = ("The cell is still ON, galvanostatic at 0 A (that write "
                         "succeeded), so no current should flow.")
            else:
                state = (f"The 0 A write ALSO failed ({zero_failed}): CURRENT MAY STILL "
                         f"BE FLOWING through the film at the last pulse setpoint.")
            get_run_logger().error(
                "Autolab: could not switch the cell OFF (%s). %s Switch it off in "
                "NOVA or at the instrument NOW. The next run will not start "
                "until the cell reads off.", exc, state)
            self._device_lost = True
            self._cell_left_on = True
            return
        if self._gitt is not None:
            # Back to potentiostatic, cell already off, so nothing after a GITT
            # inherits a galvanostat.
            self._gitt = None
            try:
                _set_ei_mode(self._inst.Ei, potentiostatic=True)
            except Exception as exc:  # noqa: BLE001
                get_run_logger().warning(
                    "Autolab: could not set Ei back to potentiostatic after the GITT: "
                    "%s", exc)

    # --- GITT: the same loop, galvanostatic -----------------------------------
    #
    # Ei in GALVANOSTATIC mode: Setpoint is then a current in amperes (read back in
    # amps on the PGSTAT302N, 9.9945 uA for 10, 2026-10-26). Each step writes the
    # pulse current; the first pitt_sample() at or after pulse_s writes 0 A, cell
    # still on, so the pulse is timed by this loop to within one tick -- the actual
    # length is kept in gitt_pulses. The Autolab has no instrument-side potential
    # stop here: the window is Python's, checked on every sample (gitt.GittStepEnd),
    # and pitt_end() switches the cell off.
    supports_gitt = True

    def gitt_prepare(self, step):
        """Galvanostatic mode, the range for the pulse, the first setpoint: cell OPEN."""
        if self._inst is None:
            raise RuntimeError("Autolab not open: call open() before a GITT.")
        self._refuse_if_cell_left_on("GITT")
        self._ei_mode = True
        self._aborted = False
        self._overloaded = False
        self._bad_run = 0           # a streak from an earlier staircase is not this one's
        self._t_cell_on = None
        self.gitt_pulses = {}
        rng = gitt_autolab_range(self.settings)
        self._gitt = {"range": rng, "full": range_full_scale_a(rng or "")}
        ei = self._inst.Ei
        _set_ei_mode(ei, potentiostatic=False)
        _set_current_range(ei, rng)
        # The cell opens at 0 A and the first pulse waits for gitt_begin(), called
        # once spectrum 0 has come back (decided 2026-12-16). Until then nothing reads
        # E -- the loop is inside the spectrometer's wait -- so a pulse started at
        # cell-on ran unguarded, its whole length and more if the trigger never
        # arrived. Now a missing trigger costs a cell at 0 A, never a current.
        self._gitt_write_current(0.0)
        self._gitt.update(step=step, t0=None, on=False, pending=step)
        from spec_echem.gitt import ROLE_REST
        # A rest first has no pulse: "+0 A for 0 s" read like a broken step (rig,
        # 2026-12-18), so name the rest instead.
        first = ("the rest at 0 A before the first pulse" if step.role == ROLE_REST
                 else "the first pulse, %+.4g A for %g s" % (step.current, step.pulse_s))
        get_run_logger().info(
            "Autolab GITT: galvanostatic, range %s; the cell opens at 0 A and %s "
            "starts once spectrum 0 proves the trigger; cell still open.", rng, first)

    def gitt_begin(self):
        """Spectrum 0 is back, so the trigger works: start the first step's pulse."""
        step = self._gitt.pop("pending", None) if self._gitt else None
        if step is not None:
            self._gitt_start(step, t0=time.perf_counter())

    def gitt_next(self, step):
        """The next titration step: its pulse current, the cell LEFT ON."""
        self._gitt_start(step, t0=time.perf_counter())

    def _gitt_start(self, step, t0):
        """Write the step's opening current. A step with no pulse opens at 0 A."""
        amps = step.current if step.pulse_s > 0 else 0.0
        back = self._gitt_write_current(amps)
        # t0 None would time the pulse from cell-on; every caller now passes one.
        self._gitt.update(step=step, t0=t0, on=step.pulse_s > 0)
        return back

    def _gitt_write_current(self, amps):
        """Write and READ BACK a current. The DAC snaps, so the check is 1% of the
        current or 0.1% of full scale, whichever is larger; a miss beyond that is an
        ignored write and stops the run (its finally switches the cell off)."""
        ei = self._inst.Ei
        ei.Setpoint = float(amps)
        back = float(ei.Setpoint)
        full = self._gitt.get("full") or 0.0
        tol = max(0.01 * abs(amps), 1e-3 * full, 1e-12)
        if abs(back - float(amps)) > tol:
            raise RuntimeError(
                f"Autolab Ei.Setpoint did not take: wrote {amps:g} A, read back "
                f"{back:g} A (further than {tol:.2g} A).")
        return back

    def _gitt_end_pulse_if_due(self):
        g = self._gitt
        if not g.get("on"):
            return
        t0 = g["t0"] if g["t0"] is not None else self._t_cell_on
        if t0 is None:
            return                          # cell not on yet
        now = time.perf_counter()
        if now - t0 >= g["step"].pulse_s:
            self._gitt_write_current(0.0)
            g["on"] = False
            self.gitt_pulses[g["step"].index] = time.perf_counter() - t0

    def gitt_pulse_overdue_s(self):
        """Seconds the running pulse is past its planned end, 0 when none is on.
        Python ends an Autolab pulse in pitt_sample(), so the loop asks this while it
        waits on the spectrometer (acquire_pitt's _PulseGuard): arithmetic only, no
        instrument call."""
        g = self._gitt
        if not g or not g.get("on"):
            return 0.0
        t0 = g["t0"] if g["t0"] is not None else self._t_cell_on
        if t0 is None:
            return 0.0                      # cell not on yet
        return max(0.0, time.perf_counter() - t0 - g["step"].pulse_s)

    def gitt_pulse_actual(self):
        """{step index: the pulse as applied, s}, setpoint write to setpoint write."""
        return dict(self.gitt_pulses)

    def stop(self):
        self._aborted = True
        self._stop_procedure()

    def _read_ei_pair(self, inst):
        """One MATCHED (potential, current) from the latch, or None.

        `Ei.Potential` and `Ei.Current` are two separate reads of a single latch. In
        procedure mode the running .nox refreshes that latch on its own schedule, so a
        refresh landing between the two reads pairs sample N's potential with sample
        N+1's current — a point that describes no instant. That is the wedge in
        20260916_test1's live CV: the potential is read first, so it is the older half,
        and on a negative-going sweep the point lands to the RIGHT of the trace.

        Reading the potential again afterwards is what detects it. An unchanged value
        means nothing moved underneath the pair. One re-read costs a single extra
        property access per spectrum, which is why the check is here rather than in a
        diagnostic mode: `pump()` already spends ~50 ms of a 100 ms slot.

        Ei mode holds ONE potential for the whole segment, so `before == after` there
        whether or not anything refreshed — this cannot cost Ei mode a sample except
        during a genuine step transition.
        """
        for _ in range(2):   # one re-take; two refreshes across three reads is absurd
            before = float(inst.Ei.Potential)
            current = float(inst.Ei.Current)
            after = float(inst.Ei.Potential)
            if before == after:
                return after, current
        return None

    def pump(self):
        """Once per spectrum. Two jobs, and the first one matters most.

        An overloaded or open-cell run finishes looking exactly like a good one —
        IsMeasuring goes False, .Signals fills, nothing complains. The overload
        flags are only readable WHILE the run is going, so if nothing samples them
        here, a meaningless segment is written as though it were fine.

        It also accumulates the live scalars, since the Autolab exposes instantaneous
        values rather than a growing array; the authoritative trace still comes from
        .Signals at the end.
        """
        inst = self._inst
        if inst is None:
            return
        try:
            # FIRST, always. Everything below reads the latch that this refreshes —
            # including the overload flags, which means that check has never actually
            # been able to fire in EITHER mode. See sample_ei().
            refreshed = sample_ei(inst)
            pot_over = bool(inst.Ei.PotentialOverload)
            cur_over = bool(inst.Ei.CurrentOverload)
            if pot_over or cur_over:
                # Say it NOW, not in _report_segment_health() at the end. A chrono
                # step that overloads does so at t=0 — the current spikes and decays —
                # so waiting for the segment boundary means 30 s of clipped data
                # before anyone is told, and then the remaining segments run at the
                # same wrong range. Told at t~=0.1 s, the run can be aborted and the
                # range fixed before the sample has been through the whole ladder.
                # Once per segment: this fires every 100 ms while it persists.
                if not self._overloaded:
                    which = " and ".join(
                        [w for w, f in (("CURRENT", cur_over),
                                        ("POTENTIAL", pot_over)) if f])
                    # Mode-specific advice. autolab_current_range applies ONLY in Ei
                    # mode; a CV runs the procedure, whose FHGetSetValues sets its own
                    # range and whose FHPreCurrentRangingCV auto-ranges — so telling a
                    # CV to raise that setting is wrong, which is what it did on
                    # 2026-09-11.
                    if self._ei_mode:
                        advice = ("In Ei mode nothing autoranges, so this will "
                                  "persist: ABORT and raise autolab_current_range "
                                  "(members run backwards, e.g. CR09_10mA -> "
                                  "CR08_100mA).")
                    else:
                        advice = ("This segment runs the .nox, which sets and "
                                  "auto-ranges its own current range — "
                                  "autolab_current_range does NOT apply here. A brief "
                                  "flag with clean recorded data can be a transient "
                                  "the recorder never sampled; a persistent one means "
                                  "the procedure's range is wrong, which is a NOVA "
                                  "edit.")
                    get_run_logger().warning(
                        "%s: %s OVERLOAD at t=%.1f s — the electrochemistry from here "
                        "may be CLIPPED rather than measured. %s",
                        getattr(self._segment, "label", "?"), which,
                        (time.perf_counter() - self._t_sample_origin)
                        if self._t_sample_origin else 0.0, advice)
                self._overloaded = True
            if not inst.AutolabConnection.IsConnected:
                self._device_lost = True
                return
            origin = self._t_sample_origin
            if origin is not None:
                # perf_counter against the cell-on mark. In Ei mode these samples ARE
                # the segment's echem data, not a diagnostic sideline, so they get the
                # monotonic clock rather than wall time.
                pair = self._read_ei_pair(inst) if refreshed else None
                if pair is None:
                    # Either the refresh failed (the latch still holds the PREVIOUS
                    # sample) or the pair straddled one. Appending anyway is what put
                    # the wedge in the live CV, and in Ei mode it would reach
                    # steps(N).txt, so drop the sample and say so once.
                    self._bad_samples += 1
                    if self._bad_samples == 1:
                        get_run_logger().warning(
                            "%s: dropped a live sample — %s. The plotted trace loses a "
                            "point; the recorded data does not straddle.",
                            getattr(self._segment, "label", "?"),
                            "the Ei refresh failed" if not refreshed
                            else "potential and current came from different instants")
                else:
                    potential, current = pair
                    if not self._latch_loaded:
                        # MEASURED 2026-09-24 (20260924_test2): samples 0-3 read
                        # E = 0.0000 V and I = 0.0000e+00 A — exactly zero, four
                        # times, from t = 1.114 s — because pump() runs before the
                        # latch has ever been loaded. Ei mode writes these to
                        # steps(N).txt; procedure mode drew a point at the origin.
                        # Only LEADING zeros are dropped: once anything real has
                        # arrived, a genuine zero reading is data.
                        if potential == 0.0 and current == 0.0:
                            self._pre_latch_samples += 1
                            return
                        self._latch_loaded = True
                    self._live_samples.append(
                        (time.perf_counter() - origin, potential, current))
        except Exception:  # noqa: BLE001 — a live sample must never sink a segment
            pass

    def device_lost(self):
        return self._device_lost

    def last_data(self):
        return self._last_data

    def live_data(self):
        """What the Run tab plots mid-segment.

        PROCEDURE MODE READS THE RECORDER, NOT THE LATCH. MEASURED 2026-09-24: the
        latch stream lags — seven wedge points in 20260924_test2 sat ~3 staircase
        steps (~31 mV, 0.31 s at 100 mV/s) off the resistor line, sign following the
        sweep, because the potential arrives persistently behind the current. The
        recorder's own arrays over the same run had 0 points off the line out of 480,
        and they fill as the run proceeds, so drawing from them cannot lag by
        construction. It is also the same source `CV.txt` is written from, so the
        live plot and the saved file finally agree.

        `pump()` keeps sampling the latch regardless — the overload flags are only
        readable while the run is going, which is its first and most important job.

        Ei mode keeps the latch: there `_live_samples` IS the segment's saved data,
        no procedure is loaded to have a recorder, and a lag cannot draw a wedge
        anyway because the potential is held constant across the segment.
        """
        if not self._ei_mode:
            return self._recorder_snapshot()
        if not self._live_samples:
            return None
        t, e, i = zip(*self._live_samples)
        return EchemData(time=np.asarray(t), potential=np.asarray(e),
                         current=np.asarray(i))

    def _recorder_snapshot(self):
        """The recorder's arrays as they stand right now, or None.

        None means "nothing new to draw", which the Run tab handles by leaving the
        last frame (or its "waiting for data…" message) up. Deliberately NOT falling
        back to `_live_samples`: that fallback is the lagging stream this exists to
        stop drawing, and a silently wrong plot is worse than a late one.

        A single failed read is EXPECTED, not a fault. MEASURED 2026-09-25
        (`20260925_test2`): the SDK raised "Collection was modified; enumeration
        operation may not execute" — the recorder appended a point while this was
        iterating its list. The next tick reads fine, so one failure only skips a
        frame. Only a run of consecutive failures means the trace really has
        stopped, and only that is worth a warning.
        """
        if self._cmd is None:
            return None
        try:
            data = echem_from_signals(self._cmd, align=True)
        except ValueError:
            return None            # channels not populated yet — normal early on
        except Exception as exc:   # noqa: BLE001 — a live plot must never sink a run
            self._live_read_errors += 1
            get_run_logger().debug(
                "Autolab: live recorder read failed (%d in a row): %s",
                self._live_read_errors, exc)
            if self._live_read_errors == LIVE_READ_WARN_AFTER:
                get_run_logger().warning(
                    "Autolab: %d consecutive reads of the recorder for the live plot "
                    "failed (%s). The run and the saved data are unaffected, but the "
                    "live trace has stopped updating.", self._live_read_errors, exc)
            return None
        self._live_read_errors = 0
        return data

    # --- internals ------------------------------------------------------

    def _nox_for(self, segment):
        key = ("autolab_nox_cv" if segment.data_type == DATA_TYPE_CV
               else "autolab_nox_ca")
        path = self.settings.get(key)
        if not path:
            raise ConfigurationError(
                f"{key} is not set — Autolab mode needs a NOVA procedure template "
                "for this segment type (see config/bench.ini).")
        return path

    def _command_for(self, segment):
        """The command whose .Signals holds the recorded trace for this segment —
        the CV staircase, or the (first) FHLevel recorder for a chrono hold."""
        if segment.data_type == DATA_TYPE_CV:
            return self._proc.Commands[AUTOLAB_CV_COMMAND]
        return self._proc.Commands[CA_RECORDER_COMMAND]

    def _prepare_ei(self, segment):
        """Configure the potentiostat BEFORE the cell closes.

        This is the work the procedure's FHGetSetValues / FHSetSetpointPotential
        commands do, and doing it here is the whole point: it happens while the cell
        is still open, off the clock, instead of costing ~0.7 s inside the run. When
        the cell then closes it is already at the segment's potential, which is the
        shape the Gamry driver has always had:

            set_cell(True); set_digital_out(...); curve.run(True)
        """
        ei = self._inst.Ei
        v = self._chrono_potential(segment)
        t0 = time.perf_counter()
        _set_ei_mode(ei)
        _set_current_range(ei, self.settings.get("autolab_current_range"))
        ei.Setpoint = float(v)
        back = float(ei.Setpoint)
        if abs(back - float(v)) > AUTOLAB_SETPOINT_TOL_V:
            raise RuntimeError(
                f"Autolab Ei.Setpoint did not take: wrote {v}, read back {back} "
                f"(further than {AUTOLAB_SETPOINT_TOL_V} V, so this is not DAC "
                f"rounding).")
        get_run_logger().info(
            "Autolab (Ei mode): %s configured at %+.6f V (asked %+.6f V, DAC step "
            "%.0f uV) in %.1f ms, before the cell closes. No procedure is loaded "
            "for this segment.",
            segment.label, back, v, abs(back - v) * 1e6,
            (time.perf_counter() - t0) * 1000.0)

    def _apply_fast_options(self):
        """FHLevel's 'UseFastOptions' bool, which ships False and has never been
        touched here.

        Worth trying because two separate things track the RECORDER starting, not
        the cell switching on: the ~0.93 s from procedure start to the first sample
        (measured 20260909_test6/7), and a ~110 nA offset on the first five samples
        that survived cell-on moving five seconds closer (test5 -> test7). Both look
        like the current amplifier being reconfigured as FHLevel arms, and this is
        the one documented parameter plausibly aimed at that path.

        Left alone (None) unless a rig asks, and a refusal is a warning rather than
        a failed run: this is an optimisation, not a potential that must be right.
        """
        want = self.settings.get("autolab_ca_fast_options")
        if want is None:
            return
        try:
            self._set(self._cmd, CA_IDX_FAST, bool(want), key=CA_KEY_FAST)
        except Exception as exc:  # noqa: BLE001
            get_run_logger().warning(
                "Autolab: could not set FHLevel %s to %s (%s); the template's own "
                "value stands.", CA_KEY_FAST, bool(want), exc)
            return
        get_run_logger().info(
            "Autolab: FHLevel %s = %s. Watch CalcTime[0] and the first five "
            "samples' offset — both track the recorder starting.",
            CA_KEY_FAST, bool(want))

    def _apply_wait(self):
        """Write the template's FHWait, if this rig asks for a different one.

        Why it matters for chrono: the driver writes the DOPING potential into the
        setpoint command at position 2, and the cell switches on at position 3 —
        BEFORE this wait. So the stock 5 s is not a settling period at rest, it is
        five seconds of the actual experiment happening with nothing recording, and
        on a film that is the steepest part of the doping transient.

        Left alone (None) the .nox keeps whatever NOVA saved. _wait_window() reads
        FHWait back afterwards, so the trigger delay follows this automatically.
        """
        want = self.settings.get("autolab_wait_s")
        if want is None:
            return
        try:
            wait = self._proc.Commands[AUTOLAB_WAIT_COMMAND]
        except Exception as exc:  # noqa: BLE001
            get_run_logger().warning(
                "Autolab: autolab_wait_s is set but this procedure has no %s "
                "command (%s); leaving the template's own timing alone.",
                AUTOLAB_WAIT_COMMAND, exc)
            return
        self._set(wait, 0, float(want), key=WAIT_KEY_DURATION)
        get_run_logger().info(
            "Autolab: FHWait set to %.3f s (was the template's own value). The cell "
            "is live at the segment potential for this long before recording starts.",
            float(want))

    def _apply_parameters(self, segment):
        s = self.settings
        if segment.data_type == DATA_TYPE_CV:
            self._set(self._cmd, CV_IDX_START, s["cv_initial_v"], key=CV_PARAMS["start"][0])
            self._set(self._cmd, CV_IDX_UPPER, s["cv_limit1_v"], key=CV_PARAMS["upper"][0])
            self._set(self._cmd, CV_IDX_LOWER, s["cv_limit2_v"], key=CV_PARAMS["lower"][0])
            self._set(self._cmd, CV_IDX_STOP, s["cv_final_v"], key=CV_PARAMS["stop"][0])
            self._set(self._cmd, CV_IDX_STEP, s["cv_step_size"] / 1000.0,
                      key=CV_PARAMS["step"][0])                    # mV -> V
            self._set(self._cmd, CV_IDX_SCANRATE, s["cv_scan_rate"] / 1000.0,
                      key=CV_PARAMS["scanrate"][0])                # mV/s -> V/s
            # 2 crossings per full cycle — bench_autolab_cv.py phase 3 confirms.
            self._set(self._cmd, CV_IDX_CROSSINGS, 2 * int(s["cv_cycles"]),
                      key=CV_PARAMS["crossings"][0])
            return
        # Chrono hold: potential on the SETPOINT command, duration + interval on the
        # FHLevel recorder (self._cmd). Potentials are the same settings as the Gamry
        # path — a doping cycle is start + run_number * step.
        setpoint = self._proc.Commands[CA_SETPOINT_COMMAND]
        self._set(setpoint, CA_IDX_POTENTIAL, self._chrono_potential(segment),
                  key=CA_KEY_POTENTIAL)
        hold = (s["prededoping_time"] if segment.data_type == DATA_TYPE_PREDEDOPING
                else s["chrono_time"])
        self._set(self._cmd, CA_IDX_DURATION, hold, key=CA_KEY_DURATION)
        self._set(self._cmd, CA_IDX_INTERVAL, segment.delta_time,
                  key=CA_KEY_INTERVAL)
        self._apply_fast_options()
        self._neutralise_extra_ca_steps(segment)

    def _neutralise_extra_ca_steps(self, segment):
        """`Chrono amperometry.nox` has THREE FHLevel hold steps; spec-echem wants
        one. Zero the duration of every FHLevel after the first so only step 1
        holds — otherwise a real sample gets driven to steps 2-3's default 0 V for
        ~10 s after every segment (partial de-doping).

        Finds the extra steps by IdName position rather than a hardcoded index, so a
        purpose-built single-step template makes this a clean no-op. Positional
        command-list access is the one part of the SDK not yet bench-verified (only
        iteration is), so this is defensive and logs what it did.
        """
        try:
            idnames = list(getattr(self._proc.Commands, "IdNames", []) or [])
            commands = list(self._proc.Commands)
        except Exception as exc:  # noqa: BLE001
            get_run_logger().warning(
                "Autolab: could not enumerate commands to neutralise extra CA "
                "hold steps (%s). If this is the 3-step stock template, segments "
                "2-3 will run at 0 V — use a single-step CA .nox.", exc)
            return
        levels = [i for i, idn in enumerate(idnames) if idn == CA_RECORDER_COMMAND]
        extras = levels[1:]                       # keep step 1, zero the rest
        zeroed = 0
        for pos in extras:
            try:
                prm = self._resolve_param(
                    commands[pos], CA_KEY_DURATION, CA_IDX_DURATION)
                prm.ValueAsObject = 0.0
                zeroed += 1
            except Exception as exc:  # noqa: BLE001
                get_run_logger().warning(
                    "Autolab: extra CA hold step at position %d not neutralised: "
                    "%s", pos, exc)

        # Zeroing the RECORDERS is not enough. Each extra hold has its own setpoint
        # command (+0.5 V and -0.5 V in the stock template), and those still execute
        # with the cell on — so a film got two unrecorded half-volt excursions after
        # every doping cycle, writing nothing because the recorders are zero-length.
        # Invisible on a resistor, which is why it survived this long. Park them at
        # the segment's own potential so the cell simply does not move.
        held = self._chrono_potential(segment)
        setpoints = [i for i, idn in enumerate(idnames) if idn == CA_SETPOINT_COMMAND]
        parked = 0
        for pos in setpoints[1:]:
            try:
                prm = self._resolve_param(
                    commands[pos], CA_KEY_POTENTIAL, CA_IDX_POTENTIAL)
                prm.ValueAsObject = held
                parked += 1
            except Exception as exc:  # noqa: BLE001
                get_run_logger().warning(
                    "Autolab: extra CA setpoint at position %d not parked (%s); the "
                    "cell may be driven to the template's own potential after this "
                    "segment.", pos, exc)
        if parked:
            get_run_logger().info(
                "Autolab: parked %d trailing setpoint(s) at %+.3f V so the ignored "
                "steps cannot move the cell.", parked, held)
        if zeroed:
            get_run_logger().info(
                "Autolab: neutralised %d extra CA hold step(s) so only step 1 runs.",
                zeroed)

    def _id_names(self, cmd):
        """This command's parameter keys, in list order, or None if it has none.

        The one authoritative source for what each position IS. The SDK manual's
        §6.2 table is not: it lists eight parameters for the staircase with
        "Interval time" fifth, and this instrument reports seven.
        """
        try:
            names = [str(n) for n in cmd.CommandParameters.IdNames]
        except Exception:  # noqa: BLE001 — plenty of SDKs expose no such member
            return None
        return names or None

    def _resolve_param(self, cmd, key, index):
        """The parameter object at the MEASURED index, with the key used to CHECK it.

        The tempting design is the other way round — prefer the documented name,
        fall back to the index — on the grounds that an index is a position and a
        template edit can move a position silently. The goal is right; the direction
        is wrong, for two reasons:

        1. The indices are the trustworthy half. Each was verified against recorded
           data on this rig 2026-09-03 (setting CV_IDX_CROSSINGS to 4 doubled the
           points and drove ScanNumber to 2). The names come from a manual that
           demonstrably does not describe these commands, and the chrono keys are
           guesses from another project driving a DIFFERENT command.
        2. `_set()` cannot catch a bad name. It writes and reads back the SAME
           object, so a key that resolves to the wrong parameter verifies perfectly
           and runs the wrong experiment on a real film.

        A wrong key that RAISES is harmless. A wrong key that RESOLVES is silent.
        So: the write always lands where the bench measured, and `IdNames` is used to
        confirm the position still means what it meant — which is exactly the
        protection the name-first version was reaching for, failing loudly instead of
        quietly relocating the write.

        `list(cmd.CommandParameters)[index]`, not `[index]`: this SDK's
        CommandParameterList rejects a bare Python int in get_Item ("No method matches
        given arguments"), proven on the rig 2026-09-03. Iteration works.
        """
        names = self._id_names(cmd)

        # No measured index: the name is all there is. Only correct because it is
        # checked against IdNames rather than handed blindly to the SDK.
        if index is None:
            if names is not None and key in names:
                self._log_route(key, "resolved by NAME (no measured index)")
                return list(cmd.CommandParameters)[names.index(key)]
            raise NotImplementedError(
                f"Autolab parameter {key!r} has no known index and the name did not "
                "resolve — see docs/autolab-driver-finishing.md.")

        if key is not None and names is not None:
            at_index = names[index] if index < len(names) else None
            if at_index == key:
                self._log_route(
                    key, f"confirmed by IdNames at the measured index {index}")
            else:
                # Loud, and once per key: the template moved under us, or the key is
                # wrong. Either way the measured index is the half that was checked
                # against real data, so it still wins — but nobody should find this
                # out by reading a strange voltammogram.
                elsewhere = (f"the key sits at index {names.index(key)}"
                             if key in names else "the key is not in this list at all")
                self._log_route(
                    key,
                    f"MISMATCH: index {index} is named {at_index!r}, not {key!r} "
                    f"({elsewhere}). Using the bench-measured index {index}. If the "
                    f".nox template was edited, re-measure before trusting this run.",
                    warn=True)
        elif key is not None:
            self._log_route(
                key, f"no IdNames on this command; using the measured index {index}")

        return list(cmd.CommandParameters)[index]

    def _log_route(self, key, message, warn=False):
        """Say how each parameter was resolved — once per key, per run.

        Per KEY and not once per run: name support is a property of each command's
        parameter list, so "the CV staircase carries IdNames" says nothing about
        FHWait. A single global flag would report the first success as though it had
        settled the whole question.
        """
        if key in self._named_params:
            return
        self._named_params.add(key)
        log = get_run_logger()
        (log.warning if warn else log.info)(
            "Autolab: parameter %r — %s", key, message)

    def _set(self, cmd, index, value, key=None):
        """Write one parameter and verify it stuck — a silently ignored potential
        would run the wrong experiment on a real sample.

        Note what this check CANNOT do: it writes and reads back the same object, so
        it proves the SDK accepted the value, never that the object was the right
        parameter. Guarding the position is _resolve_param's job.
        """
        prm = self._resolve_param(cmd, key, index)
        prm.ValueAsObject = value
        back = prm.ValueAsObject
        if abs(float(back) - float(value)) > 1e-9:
            raise RuntimeError(
                f"Autolab parameter {key or index!r} did not take: wrote {value}, "
                f"read back {back}.")

    def _chrono_potential(self, segment):
        v = segment_potential(self.settings, segment.data_type, segment.run_number)
        if v is None:
            raise ValueError(
                f"No chrono potential for data_type {segment.data_type}")
        return v

    def _setup_lag(self, segment):
        """Seconds between FHWait expiring and the template's first recorded sample.

        Per template, because they differ: the CV spends the gap on
        FHPreCurrentRangingCV plus settle, the CA on cell/setpoint settle and
        starting the sampler. Measured values and provenance are on
        AUTOLAB_SETUP_LAG_CV_S / _CA_S above. Overridable per rig, since it is an
        instrument-and-template property rather than a universal constant.
        """
        if segment is not None and segment.data_type == DATA_TYPE_CV:
            key, default = "autolab_setup_lag_cv_s", AUTOLAB_SETUP_LAG_CV_S
        else:
            key, default = "autolab_setup_lag_ca_s", AUTOLAB_SETUP_LAG_CA_S
        value = self.settings.get(key)
        return float(default if value is None else value)

    def _wait_window(self, segment=None):
        """When to pulse P1.A, measured from Measure().

        The procedure's own FHWait, read live so a NOVA edit is picked up, PLUS
        this template's measured setup lag — the ~1 s it spends between the wait
        expiring and its first recorded sample. Pulsing at the raw FHWait fires
        that much early.

        `autolab_pulse_delay_s` still wins if set, as a manual escape hatch, but it
        is no longer the recommended way: it is a single absolute number, and one
        number cannot serve both templates (a CV-derived 5.95 s fires 172 ms early
        on every chrono segment). Prefer leaving it unset and tuning the per-
        template lags.

        Unused when autolab_trigger_in_procedure is set — the .nox fires its own
        edge then.
        """
        override = self.settings.get("autolab_pulse_delay_s")
        if override is not None and self.settings.get("autolab_wait_s") is not None:
            # These two contradict each other. autolab_pulse_delay_s is an absolute
            # number measured against whatever FHWait the template had at the time;
            # once the wait is rewritten it is stale by exactly the amount it moved,
            # and honoring it would fire the trigger seconds away from the recorder.
            # The derived value is self-consistent by construction, so it wins.
            get_run_logger().warning(
                "Autolab: ignoring autolab_pulse_delay_s (%.3f s) because "
                "autolab_wait_s (%.3f s) rewrites the wait it was measured against. "
                "Using FHWait + the measured setup lag instead.",
                float(override), float(self.settings["autolab_wait_s"]))
            override = None
        if override is not None:
            get_run_logger().info(
                "Autolab: pulsing at the manual autolab_pulse_delay_s (%.3f s). "
                "Unset it to use FHWait + this template's measured setup lag, "
                "which is per-template and follows a NOVA edit to the wait.",
                float(override))
            return float(override)
        try:
            wait = self._proc.Commands[AUTOLAB_WAIT_COMMAND]
            base = float(self._resolve_param(
                wait, WAIT_KEY_DURATION, 0).ValueAsObject)
        except Exception:  # noqa: BLE001
            get_run_logger().warning(
                "Autolab: no wait command in this procedure — pulsing the trigger "
                "immediately, so the spectra lead the electrochemistry.")
            return 0.0
        lag = self._setup_lag(segment)
        get_run_logger().info(
            "Autolab: pulsing at %.3f s (FHWait %.2f s + %.2f s measured setup lag "
            "for this template).", base + lag, base, lag)
        return base + lag

    def _require_dio_step(self):
        """With autolab_trigger_in_procedure set, refuse a .nox that cannot fire.

        The flag says the procedure raises P1.A on its own clock. If the template has
        no digital-output step, nothing raises the edge: the spectrometer sits armed
        for a trigger that never comes and the run hangs.

        This RAISES rather than quietly pulsing from Python instead. A fallback would
        keep the run alive but silently change what the data means — the Python path
        needs a measured `autolab_pulse_delay_s`, and someone who configured the
        procedure to fire has no reason to have tuned one, so the fallback would emit
        the edge at whatever stale delay is in bench.ini (the untuned value skews by
        ~1 s). Producing plausible, mistimed data while reporting success is worse
        than stopping.

        Called from prepare(), which runs BEFORE the cell is switched on and before
        the spectrometer arms — so this costs a clear error, not a hung run or a
        disturbed sample.

        Matched loosely on the IdName: NOVA renders this step as `Dio_0` / `HDio`
        (see docs/metrohm-rig-status.md) and the IdName the SDK reports for a
        hand-added one is not yet known.
        """
        try:
            idnames = list(getattr(self._proc.Commands, "IdNames", []) or [])
        except Exception:  # noqa: BLE001
            idnames = []
        found = [n for n in idnames if "dio" in str(n).lower()]
        if found:
            get_run_logger().info(
                "Autolab: procedure fires its own trigger (%s) — Python stays out "
                "of the timing path.", ", ".join(str(n) for n in found))
            return
        raise ConfigurationError(
            "autolab_trigger_in_procedure is set, but "
            f"'{os.path.basename(self._nox_for(self._segment))}' has no "
            "digital-output step, so nothing would raise the Avantes trigger. "
            f"Commands found: {', '.join(str(n) for n in idnames) or 'none'}. "
            "Add the P1.A step in NOVA (copy it from a PC_Spectral* procedure), or "
            "clear autolab_trigger_in_procedure in config/bench.ini to pulse from "
            "Python instead.")

    def _pulse_trigger(self):
        """Pulse the trigger bit(s) after the wait window, so the optical and echem
        clocks start together. Sleeping here is harmless: the spectrometer is already
        armed and doing nothing but waiting for this edge. Chunked so an abort lands.

        Which bits go high is `autolab_dio_mask`. It defaults to 0xFF — ALL EIGHT pins
        of the port — which is how this has always worked and is why the wired pin
        never had to be identified. That is safe only while nothing else lives on the
        port. The AvaLight-Mini2 shutter is TTL-controlled and its line is expected on
        the Autolab DIO (see metrohm-rig-status.md), so once that is wired, 0xFF would
        toggle the shutter on every segment — mid-run. Run
        examples/probe_dio_pin.py to find the real bit, then set the mask.
        """
        # Anchored on cell ON — the same origin the delay was MEASURED against —
        # not on entry to this function. Measure() returns 0.128-0.287 s after cell
        # ON (test6, six segments), and anchoring here added every bit of that on
        # top: the edge landed ~0.21 s AFTER the recorder's first sample on every
        # chrono segment. That is spectra trailing echem, written into real files.
        origin = getattr(self, "_t_cell_on", None) or time.perf_counter()
        deadline = origin + self._pulse_delay
        while time.perf_counter() < deadline and not self._aborted:
            time.sleep(min(0.05, max(0.0, deadline - time.perf_counter())))
        if self._aborted:
            return
        port = self._port
        mask = self._dio_mask
        port.Value = 0
        time.sleep(0.001)
        port.Value = mask          # rising edge -> the armed Avantes fires
        self._t_edge = time.perf_counter()
        time.sleep(AUTOLAB_PULSE_WIDTH_S)
        port.Value = 0

    def _poll_to_completion(self):
        started = self._t0 or time.time()
        deadline = started + self._max_wait
        while time.time() < deadline:
            try:
                if not self._proc.IsMeasuring:
                    return
            except Exception:  # noqa: BLE001 — a vanished instrument reads as lost
                self._device_lost = True
                return
            if not self._inst.AutolabConnection.IsConnected:
                self._device_lost = True
                return
            time.sleep(0.05)
        get_run_logger().warning(
            "%s: the Autolab was still running after %.0f s and was stopped at the "
            "safety limit. Its echem data may be truncated.",
            getattr(self._segment, "label", "?"), self._max_wait)
        self._stop_procedure()

    def _stop_procedure(self):
        try:
            if self._proc is not None:
                self._proc.Abort()
        except Exception as exc:  # noqa: BLE001
            get_run_logger().warning("Autolab Abort() failed: %s", exc)

    def note_first_spectrum(self, t_perf):
        self._t_spectrum0 = t_perf

    def _report_timing(self):
        """State the handshake in wall-clock, from cell-on.

        Written because every claim about the 5-6 s gap so far has been INFERRED
        from the template's FHWait plus a measured setup-lag constant, which is
        exactly the reasoning examples/diag_trigger_timing.py exists to refuse. The
        numbers here are taken, not derived, and CalcTime[0] is the instrument's own
        account of when its recorder started — so the two can be checked against
        each other on any run.
        """
        t0 = getattr(self, "_t_cell_on", None)
        if t0 is None:
            return
        parts = []
        edge = getattr(self, "_t_edge", None)
        spec0 = getattr(self, "_t_spectrum0", None)
        for label, mark in (("Measure() returned", getattr(self, "_t_measure_returned", None)),
                            ("trigger edge", edge),
                            ("spectrum 0 landed", spec0)):
            if mark is not None:
                parts.append(f"{label} +{mark - t0:.3f} s")
        if edge is not None and spec0 is not None:
            # The decisive one. A few ms means the detector genuinely sat waiting for
            # the edge; ~0 or negative means it was already holding a scan and the
            # alignment is luck, not hardware.
            parts.append(f"EDGE -> spectrum 0 {(spec0 - edge) * 1000:+.1f} ms")
        if self._bad_samples:
            parts.append(f"{self._bad_samples} live sample(s) dropped")
        if self._pre_latch_samples:
            parts.append(f"{self._pre_latch_samples} sample(s) before the latch loaded")
        if self._ei_mode:
            if self._live_samples:
                parts.append(f"first Ei sample +{self._live_samples[0][0]:.3f} s")
        else:
            raw = None
            try:
                raw = raw_first_calctime(self._cmd)
            except Exception:  # noqa: BLE001 — diagnostics must never break a run
                pass
            if raw is not None:
                parts.append(f"recorder's own CalcTime[0] {raw:.3f} s")
        if not parts:
            return
        get_run_logger().info(
            "%s timing, from cell ON: %s.",
            getattr(self._segment, "label", "?"), " | ".join(parts))

    def _dump_live_samples(self):
        """Write the live (t, E, I) stream beside the data, when asked to.

        Never on by default: see LIVE_DUMP_ENV. A failure here must not cost the run
        its data, so everything is swallowed — this is evidence-gathering, not output.
        """
        if os.environ.get(LIVE_DUMP_ENV, "").strip().lower() not in ("1", "true", "yes"):
            return
        if not self._live_samples:
            return
        label = str(getattr(self._segment, "label", "segment"))
        safe_label = "".join(c if (c.isalnum() or c in "-_") else "_" for c in label)
        try:
            folder = os.path.join(str(self.settings["data_root"]),
                                  str(self.settings["data_folder"]))
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, f"{safe_label}_live_samples.csv")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("t_s,potential_V,current_A\n")
                for t, e, i in self._live_samples:
                    fh.write(f"{t:.6f},{e:.9g},{i:.9g}\n")
            get_run_logger().info(
                "%s: wrote %d live sample(s) to %s (%s is set). This is the stream the "
                "live plot draws, not the recorded data.",
                label, len(self._live_samples), os.path.basename(path), LIVE_DUMP_ENV)
        except Exception as exc:  # noqa: BLE001 — a diagnostic must never sink a run
            get_run_logger().warning(
                "%s: could not write the live-sample dump: %s", label, exc)

    def _report_segment_health(self):
        """Say so when a segment finished but should not be trusted. The Gamry
        equivalent of this silence wrote a truncated file with nothing to show it."""
        label = getattr(self._segment, "label", "?")
        if self._overloaded:
            get_run_logger().warning(
                "%s: the Autolab reported a potential or current OVERLOAD during "
                "this segment. It completed normally and the data looks ordinary, "
                "but the electrochemistry is not trustworthy — check the cell "
                "connections and the current range.", label)
        if self._device_lost:
            get_run_logger().warning(
                "%s: the Autolab stopped responding during this segment; its echem "
                "data is truncated while the spectra are complete.", label)
        self._warn_if_current_never_rose(label)
        self._advise_current_range(label)

    def _advise_current_range(self, label):
        """Say, per segment, whether the current range actually fitted the current.

        On 2026-09-11 four films ran on CR09_10mA while nothing anywhere exceeded
        625 µA — a range 30x too coarse, costing a +1.6 µA zero offset that is
        5-100% of the settled currents. Nothing said so at the time, and it took a
        day of files to notice. One line per segment would have caught it on run 1.

        Advisory only: it reports and never changes the range mid-run, because the
        peak of a chrono transient arrives in the first samples and a switch after
        that would land on the part that already mattered.
        """
        if not self._ei_mode or self._last_data is None:
            return                       # the range setting applies to Ei mode only
        current = np.asarray(self._last_data.current, dtype=float)
        if not len(current):
            return
        peak = float(np.nanmax(np.abs(current)))
        member = self.settings.get("autolab_current_range")
        full = range_full_scale_a(member) if member else None
        if full is None or peak <= 0:
            return

        used = peak / full
        better = suggest_current_range(peak)
        better_full = range_full_scale_a(better) if better else None
        if used > 0.9:
            # 2026-11-20: dedoping steps reached 116-275% of CR10_1mA. Say so plainly
            # and name the range that fits, not just "raise it".
            get_run_logger().warning(
                "%s: peak current %.3g A is %.0f%% of the %s full scale — %s. %s",
                label, peak, used * 100, member,
                "past full scale, so the first samples may be clipped" if used > 1
                else "close to clipping",
                "%s would fit with headroom." % better if better
                else "Use a coarser range.")
        elif better and better_full is not None and better_full < full:
            get_run_logger().info(
                "%s: peak current %.3g A used %.1f%% of the %s full scale. %s would "
                "fit with headroom and give ~%.0fx finer resolution.",
                label, peak, used * 100, member, better, full / better_full)
        elif better and better_full is not None and better_full > full:
            # Before 2026-11-20 this case fell into the line above and printed
            # "~0x finer resolution" (86% of CR10_1mA).
            get_run_logger().info(
                "%s: peak current %.3g A used %.1f%% of the %s full scale, which "
                "leaves little headroom; %s would give more.",
                label, peak, used * 100, member, better)

    def _warn_if_current_never_rose(self, label):
        """bench_autolab_fault.py (2026-09-03): an open cell / loose lead is
        INVISIBLE to every status signal — IsMeasuring goes False, no overload
        fires, .Signals fills normally. The only tell is that the current stays in
        the noise (22 nA seen for a fully open cell vs ~100 uA connected). So check
        the trace we just built and say so, since nothing else will.
        """
        data = self._last_data
        if data is None or not len(data.current):
            return
        floor = float(self.settings.get("autolab_min_current_a", 1e-7))
        peak = float(np.nanmax(np.abs(np.asarray(data.current, dtype=float))))
        if peak < floor:
            get_run_logger().warning(
                "%s: the measured current never exceeded %.1e A (peak %.1e A). The "
                "cell is probably open or a lead is loose — this segment ran to "
                "completion and the file looks normal, but it carries no "
                "electrochemistry.", label, floor, peak)


def gitt_supported(mode):
    """Can the driver for this potentiostat_mode run a GITT? From the CLASS, as
    pitt_supported is."""
    cls = {"external": ExternalPotentiostat, "python": ToolkitPotentiostat,
           "autolab": AutolabPotentiostat}.get((mode or "external").lower())
    return bool(getattr(cls, "supports_gitt", False))


def ereis_supported(mode):
    """Can the driver for this potentiostat_mode sweep impedance in a PITT? From
    the CLASS, as pitt_supported is. The Gamry only, for now: the Autolab's FRA is
    under repair."""
    cls = {"external": ExternalPotentiostat, "python": ToolkitPotentiostat,
           "autolab": AutolabPotentiostat}.get((mode or "external").lower())
    return bool(getattr(cls, "supports_ereis", False))


def pitt_supported(mode):
    """Can the driver for this potentiostat_mode run a PITT staircase? Answered
    from the CLASS, so it never constructs a driver -- the Gamry one refuses to exist
    where toolkitpy is absent, and a Start check must not need it to."""
    cls = {"external": ExternalPotentiostat, "python": ToolkitPotentiostat,
           "autolab": AutolabPotentiostat}.get((mode or "external").lower())
    return bool(getattr(cls, "supports_pitt", False))


def make_potentiostat(settings):
    """Build the driver named by settings["potentiostat_mode"].

    One place decides which potentiostat a run uses. It was a ternary at the GUI's
    construction site; a second vendor is coming (see docs/metrohm-rig-status.md),
    and an unknown mode should fail here with a readable message rather than
    silently falling back to "nobody is driving the cell".
    """
    mode = (settings.get("potentiostat_mode") or "external").lower()
    if mode == "external":
        return ExternalPotentiostat()
    if mode == "python":
        return ToolkitPotentiostat(settings)
    if mode == "autolab":
        return AutolabPotentiostat(settings)
    raise ValueError(
        f"Unknown potentiostat_mode {mode!r}; expected 'external', 'python' "
        "or 'autolab'.")


class ExternalPotentiostat(Potentiostat):
    """Phase-1 behavior: a human starts the Gamry sequence. Pure no-op."""
    pass


# The shortest curve sample period a Gamry PITT uses. The manual recommends >= 0.1 s,
# and a 0.05 s run on 2026-10-05 ended in a reply timeout and a power cycle (possibly
# from a probe bug that ran beside it; not separated). Tests lower it.
GAMRY_PITT_MIN_PERIOD_S = 0.1

# The most points one Gamry curve is built for. MEASURED on the Reference 600
# (2026-12-04, 20261204_PITT1): curves built for 1250 points at 0.1 s handed back
# 1000 and no more -- every step's samples ended at 100 s while the hold ran on, and
# the curve was never seen to end, so it was never restarted. Whether the limit is
# the toolkit's buffer or the curve's is not known; below it, either way, a curve
# ENDS and the runner chains the next one at the same setpoint, cell on.
GAMRY_CURVE_MAX_POINTS = 900


# Gamry curve threads that did not stop when asked (see pitt_end). While one lives it
# may hold the cell on and its toolkitpy session open, so no new Gamry run starts.
_STUCK_GAMRY_THREADS = []


def _refuse_if_gamry_stuck():
    _STUCK_GAMRY_THREADS[:] = [t for t in _STUCK_GAMRY_THREADS if t.is_alive()]
    if _STUCK_GAMRY_THREADS:
        raise RuntimeError(
            "An earlier Gamry curve thread is still running and may hold the cell on. "
            "Switch the cell off at the instrument and restart spec-echem.")


class _GamryPittRunner:
    """The Gamry side of a PITT: one session, the cell on once, one curve per step.

    Owns its thread end to end, as the chrono driver's per-segment thread does --
    toolkitpy objects are made, used and closed on it, and it does nothing but poll
    and swap curves. The PITT loop talks to it through sample() and next_step().
    """

    LABEL = "PITT"      # in its log lines; the GITT runner inherits them

    def __init__(self, settings):
        self.settings = settings
        self.period = max(float(settings.get("chrono_delta_time", 0.1)),
                          GAMRY_PITT_MIN_PERIOD_S)
        # A curve is ended by Python's step-end rule, or runs out and is restarted
        # in place. A hold longer than GAMRY_CURVE_MAX_POINTS periods is several
        # curves end to end: past that, the points stopped arriving (2026-12-04).
        hold = max(float(settings.get("pitt_max_hold_s", 120.0)),
                   float(settings.get("pitt_end_dedope_time_s", 30.0)))
        self.repeats = min(int(math.ceil((hold + 5.0) / self.period)),
                           GAMRY_CURVE_MAX_POINTS)
        self.cond = threading.Condition()
        self.points = []           # (step, t_in_step, t_since_on, vf, im)
        self.served = 0
        self.step = 0              # the step Python has asked for
        self.want = None           # (step, potential) not yet started
        self.armed = threading.Event()
        self.built = threading.Event()
        self.stop_flag = threading.Event()
        self.error = None
        self.lost = False
        self.how = "?"
        self.range_full = None
        self.t_on = None
        self._overload_said = False
        self._flag_noted = set()   # steps whose uncorroborated flag is logged
        self.thread = threading.Thread(target=self._run, name="gamry-pitt", daemon=True)

    # --- called from the PITT loop's thread -----------------------------------

    def start(self, v0):
        self.v0 = v0
        self.thread.start()
        if not self.built.wait(timeout=30.0):
            self.stop_flag.set()
            raise RuntimeError("Gamry PITT setup did not complete within 30 s.")
        if self.error is not None:
            self.thread.join(timeout=10.0)
            raise RuntimeError("Gamry PITT setup failed: %s" % self.error)

    def sample(self, timeout=0.5):
        """The newest point of the CURRENT step, waiting up to `timeout` for one.

        Only the current step's points are served: a late point from the step just
        left must not feed the new step's rule. In the ~80 ms + first-sample gap
        after a change there is none, and the sample is NaN, which the step-end rule
        ignores. The full record keeps every point either way.
        """
        deadline = time.perf_counter() + timeout
        with self.cond:
            while True:
                if self.error is not None:
                    raise RuntimeError("Gamry PITT stopped: %s" % self.error)
                mine = [p for p in self.points[self.served:] if p[0] == self.step]
                self.served = len(self.points)
                if mine:
                    _k, _ts, t_on, vf, im = mine[-1]
                    return t_on, vf, im
                left = deadline - time.perf_counter()
                if left <= 0:
                    t = time.perf_counter() - self.t_on if self.t_on else 0.0
                    return t, float("nan"), float("nan")
                self.cond.wait(left)

    def next_step(self, potential):
        with self.cond:
            self.step += 1
            self.want = (self.step, potential)

    def join_timeout_s(self):
        """How long finish() waits for the thread to stop the curve and switch the
        cell off."""
        return 15.0

    def finish(self):
        """Stop the thread. -> True once it has ended (cell off, session closed);
        False if it is STILL RUNNING after join_timeout_s(), cell possibly on."""
        self.stop_flag.set()
        self.armed.set()                       # release it if never fired
        self.thread.join(timeout=self.join_timeout_s())
        return not self.thread.is_alive()

    # --- the curve thread ----------------------------------------------------

    def _setup(self, pstat):
        """Control mode, hardware setup and the first potential, cell still off."""
        pstat.set_ctrl_mode(tkp.PSTATMODE)
        self.how, self.range_full = initialize_pstat(
            pstat, self.settings.get("gamry_current_range", 6.0e-3),
            sample_period_s=self.period)
        pstat.set_voltage(self.v0)

    def _service_due(self):
        """Has the loop asked for work on this thread between curves? (an impedance sweep)"""
        return False

    def _service(self, pstat, step, v):
        """That work, with no curve running and the cell on."""

    def _after_curve_ended(self, pstat, curve, v):
        """What to run when a curve ends before Python ended its step: the same
        target, so the hold carries on. None runs nothing more."""
        return v

    def _new_curve(self, pstat, v):
        signal = pstat.signal_array2_new(
            0.0, 1, self.period, [float(v)], [self.repeats],
            getattr(tkp, "BIAS_NONE", 0), tkp.PSTATMODE)
        pstat.set_signal_array2(signal)
        pstat.init_signal()
        curve = tkp.ChronoCurve(pstat, self.repeats + 50)
        t_run = time.perf_counter()
        curve.run(True)
        return curve, signal, t_run          # the signal must outlive the curve

    def _stop_curve(self, curve):
        if curve is None:
            return
        try:
            if curve.running():
                curve.stop()
                deadline = time.perf_counter() + 5.0
                while curve.running() and time.perf_counter() < deadline:
                    time.sleep(0.01)
        except Exception:  # noqa: BLE001 -- teardown must not mask the real result
            pass

    def _harvest(self, curve, step, t_run, t_step0, seen):
        if curve is None:
            return seen
        data = curve.acq_data()
        if data is None or getattr(data, "dtype", None) is None or not data.dtype.names:
            return seen
        n = len(data)
        if n <= seen:
            return seen
        rows = data[seen:n]
        names = data.dtype.names
        over = rows["overload"] if "overload" in names else None
        if over is not None and not self._overload_said and any(int(x) for x in over):
            # Believed only when the CURRENT corroborates it, as the chrono driver
            # learned (20260925_test5: the flag set on 721 of 721 points at 1.24% of
            # full scale). The first PITT on the Reference 600 (2026-10-05) repeated
            # that mistake: OVERLOAD at step 0, at ~0.1 uA on a 6 mA range.
            peak = max(abs(float(r["im"])) for r in rows)
            full = self.range_full or 0.0
            if full and peak > 0.9 * full:
                self._overload_said = True
                get_run_logger().warning(
                    "Gamry %s: OVERLOAD at step %d, the current at %.0f%% of the "
                    "%.3g A range. Raise gamry_current_range.",
                    self.LABEL, step, peak / full * 100, full)
            elif step not in self._flag_noted:
                # Once per step: it is set on every point, and logging each harvest
                # wrote 1,112 identical lines into one run log (20261017_test4).
                self._flag_noted.add(step)
                get_run_logger().debug(
                    "Gamry %s step %d: acq_data flag field set at %.2g A (%.2f%% of "
                    "range) -- not corroborated by the current, not warned; values %s.",
                    self.LABEL, step, peak, (peak / full * 100) if full else float("nan"),
                    sorted(set(int(x) for x in over)))
        with self.cond:
            for r in rows:
                t_curve = float(r["time"])
                self.points.append((step, (t_run - t_step0) + t_curve,
                                    (t_run - self.t_on) + t_curve,
                                    float(r["vf"]), float(r["im"])))
            self.cond.notify_all()
        return n

    def _run(self):
        pstat = curve = None
        keep = None                              # the live signal reference
        try:
            tkp.toolkitpy_init("spec-echem-pitt")
            pstat = open_gamry_pstat(self.settings.get("gamry_section") or None)
            self._setup(pstat)
            self.built.set()
            self.armed.wait()
            if self.stop_flag.is_set():
                return
            time.sleep(_FIRE_ARM_MARGIN_S)       # let AVS_Measure() finish arming
            pstat.set_cell(True)
            self.t_on = time.perf_counter()
            pstat.set_digital_out(0x1, 0x1)      # DIGOUT0 HIGH -> armed Avantes fires
            step, v = 0, self.v0
            curve, keep, t_run = self._new_curve(pstat, v)
            t_step0, seen = t_run, 0
            while not self.stop_flag.is_set():
                if not tkp.pstat_is_valid(pstat):
                    self.lost = True
                    raise RuntimeError("the instrument stopped responding mid-PITT")
                seen = self._harvest(curve, step, t_run, t_step0, seen)
                if self._service_due():
                    # Work only this thread may do (an impedance sweep): the curve is
                    # stopped and kept, the work done, and the hold resumed at the
                    # same potential, same step, its clock carried on.
                    self._stop_curve(curve)
                    self._harvest(curve, step, t_run, t_step0, seen)
                    curve = None
                    self._service(pstat, step, v)
                    if self.stop_flag.is_set():
                        break
                    curve, keep, t_run = self._new_curve(pstat, v)
                    seen = 0
                    continue
                with self.cond:
                    want, self.want = self.want, None
                if want is not None:
                    self._stop_curve(curve)
                    self._harvest(curve, step, t_run, t_step0, seen)
                    step, v = want
                    curve, keep, t_run = self._new_curve(pstat, v)
                    t_step0, seen = t_run, 0
                elif curve is not None and not curve.running():
                    # Ran out before Python ended the step: hold on, same potential,
                    # same step, its clock carried on through t_step0.
                    self._harvest(curve, step, t_run, t_step0, seen)
                    v = self._after_curve_ended(pstat, curve, v)
                    if v is None:
                        curve = None                 # nothing more to run
                    else:
                        curve, keep, t_run = self._new_curve(pstat, v)
                    seen = 0
                time.sleep(0.02)
            self._stop_curve(curve)
            self._harvest(curve, step, t_run, t_step0, seen)
        except Exception as exc:  # noqa: BLE001 -- surfaced through sample()
            self.error = exc
            get_run_logger().exception("Gamry PITT thread failed")
        finally:
            if pstat is not None:
                # The cell first: on a failing link each call below can cost a
                # timeout, and none of them may stand between an error and cell-off.
                try:
                    pstat.set_cell(False)
                except Exception:  # noqa: BLE001
                    get_run_logger().error("Gamry: could not switch the cell OFF; switch it "
                                           "off at the instrument.", exc_info=True)
                try:
                    pstat.set_digital_out(0x0, 0x1)     # DIGOUT0 LOW
                except Exception:  # noqa: BLE001
                    pass
            self._stop_curve(curve)
            try:
                tkp.toolkitpy_close()
            except Exception:  # noqa: BLE001
                pass
            del keep
            self.built.set()                     # never leave start() waiting
            with self.cond:
                self.cond.notify_all()


# Points beyond the potential limit before CiivCurve's StopAt ends the curve. The
# dummy probe (2026-10-23, both Gamrys) used 3 and the pulse ended at 4 of 30.
GAMRY_GITT_STOP_DELAY_PTS = 3


class _GamryGittRunner(_GamryPittRunner):
    """The Gamry side of a GITT: the PITT runner in galvanostatic mode.

    One CiivCurve per titration step, built as [I] x n_pulse then [0 A] x n_tail, so
    the INSTRUMENT times the pulse on its own clock and the relaxation follows with
    no gap; Python ends the step after the relaxation. CiivCurve's StopAt on the
    potential ends a pulse in the instrument when E leaves the window -- found on
    both Gamrys 2026-10-23 (ChronoCurve's StopAt does not). When a curve ends early
    the cell is switched OFF here, on the curve thread, without waiting for the
    loop, and `e_stopped` tells the loop to end the run.
    """

    LABEL = "GITT"

    def __init__(self, settings):
        super().__init__(settings)
        from spec_echem.gitt import gitt_current_a
        self.pulse_a = gitt_current_a(settings)
        self.e_min = float(settings["gitt_e_min_v"])
        self.e_max = float(settings["gitt_e_max_v"])
        longest = max(float(settings.get("gitt_relax_s", 60.0)),
                      float(settings.get("gitt_initial_rest_s", 0.0)))
        self.n_tail = int(math.ceil((longest + 5.0) / self.period))
        self.expected = None        # points the running curve was built to record
        self.e_stopped = False
        self.e_stop_v = float("nan")
        self.gitt_pulses = {}       # step index -> the pulse as applied, s
        self._pulse = None          # (curve, step index, n_pulse) of the running pulse

    def _harvest(self, curve, step, t_run, t_step0, seen):
        """As the PITT's, and the pulse as APPLIED: the points the instrument
        recorded at the pulse current. A pulse the potential stop or a Stop cut short
        is that much shorter, not its planned length."""
        seen = super()._harvest(curve, step, t_run, t_step0, seen)
        if self._pulse is not None and curve is self._pulse[0]:
            _curve, index, n_pulse = self._pulse
            self.gitt_pulses[index] = min(seen, n_pulse) * self.period
        return seen

    def _setup(self, pstat):
        """Galvanostatic, a range for the pulse, and 0 A on the DAC before cell-on."""
        pstat.set_ctrl_mode(tkp.GSTATMODE)
        # 3 x the pulse, as the dummy probe ran it (applied within 0.2%); the
        # instrument takes the rung at or above that. The range is the applied
        # current's scale here, so it comes from the pulse, not gamry_current_range.
        self.how, self.range_full = initialize_pstat(
            pstat, 3.0 * abs(self.pulse_a), sample_period_s=self.period)
        self._zero_signal = self._signal(pstat, [0.0], [1])
        pstat.set_signal_array2(self._zero_signal)
        pstat.init_signal()

    def _signal(self, pstat, values, repeats):
        return pstat.signal_array2_new(
            0.0, 1, self.period, [float(x) for x in values], [int(n) for n in repeats],
            getattr(tkp, "BIAS_NONE", 0), tkp.GSTATMODE)

    def _new_curve(self, pstat, step):
        if self.e_stopped:
            return None, None, time.perf_counter()
        n_pulse = int(round(step.pulse_s / self.period)) if step.pulse_s > 0 else 0
        if n_pulse > GAMRY_CURVE_MAX_POINTS - 10:
            raise RuntimeError(
                "a %.0f s GITT pulse is %d points at %.3g s, more than one Gamry curve "
                "returns (%d); use a shorter pulse or a longer sample period." % (
                    step.pulse_s, n_pulse, self.period, GAMRY_CURVE_MAX_POINTS))
        # The relaxation is capped so the curve stays under the limit; one that runs
        # its full length carries on at 0 A in the next curve (_after_curve_ended).
        # Uncapped, a curve longer than the limit returned too few points and read
        # as the potential stop: cell off, run ended.
        n_tail = min(self.n_tail, GAMRY_CURVE_MAX_POINTS - n_pulse)
        values, repeats = [0.0], [n_tail]
        if n_pulse:
            values, repeats = [step.current, 0.0], [n_pulse, n_tail]
            self.gitt_pulses[step.index] = 0.0     # grows as _harvest sees points
        signal = self._signal(pstat, values, repeats)
        pstat.set_signal_array2(signal)
        pstat.init_signal()
        self.expected = sum(repeats)
        curve = tkp.CiivCurve(pstat, self.expected + 50)
        self._pulse = (curve, step.index, n_pulse) if n_pulse else None
        curve.set_stop_v_max(True, self.e_max)
        curve.set_stop_at_delay_v_max(GAMRY_GITT_STOP_DELAY_PTS)
        curve.set_stop_v_min(True, self.e_min)
        curve.set_stop_at_delay_v_min(GAMRY_GITT_STOP_DELAY_PTS)
        t_run = time.perf_counter()
        curve.run(True)
        return curve, signal, t_run

    def _after_curve_ended(self, pstat, curve, step):
        """Ran its full length: carry on at 0 A. Ended early: the potential stop --
        DAC to 0 A, cell OFF now, and the loop told."""
        data = curve.acq_data()
        n = 0 if data is None else len(data)
        if self.expected is not None and n >= self.expected - 1:
            from spec_echem.gitt import GittStep
            return GittStep(step.index, 0.0, 0.0, step.role)
        try:
            self.e_stop_v = float(data["vf"][-1]) if n else float("nan")
        except Exception:  # noqa: BLE001 -- the cell goes off whatever this says
            pass
        self.e_stopped = True
        try:
            pstat.set_signal_array2(self._zero_signal)
            pstat.init_signal()
        finally:
            pstat.set_cell(False)
        get_run_logger().warning(
            "Gamry GITT: the instrument ended step %d at %d of %d points, last E "
            "%+.4f V (window %+.3f to %+.3f V) -- the potential stop. Cell switched "
            "OFF.", step.index, n, self.expected, self.e_stop_v, self.e_min,
            self.e_max)
        return None


# What ReadZ changes on the current channel and does not put back. MEASURED on both
# Gamrys (2026-10-23, docs/bench-2026-10-26.md section 2): ie_range left two rungs down
# (8 -> 6 on the Reference 600, 9 -> 7 on the 1010E), the I-channel filter changed, and
# a DC hold afterwards clipped at ~109% of that smaller range, every point identical,
# with no error. Read before each sweep, written back after it, ie_range read back.
_GAMRY_SWEEP_STATE = ("ich_offset_enable", "ich_offset", "ie_range", "ich_range",
                      "ich_filter", "vch_filter")

# ReadZ's first guess at |Z|, used until a sweep has measured one. It only sets the
# starting range; ReadZ autoranges from there.
GAMRY_ZMOD_GUESS_OHM = 1.0e3


# How far the DC potential the instrument reports during a sweep may sit from the
# step's before it is a concern. The Reference 600 holds a step about +1 mV off; the
# fault this guards against was 100-200 mV.
GAMRY_SWEEP_VDC_TOL_V = 0.010


def _say_if_vdc_strayed(rows, v):
    """Warn when the instrument's own vdc during a sweep was not the step's
    potential: then the impedance was measured somewhere else."""
    vdc = [r["vdc"] for r in rows if r.get("ok") and math.isfinite(r.get("vdc", math.nan))]
    if not vdc:
        return
    worst = max(vdc, key=lambda x: abs(x - v))
    if abs(worst - v) > GAMRY_SWEEP_VDC_TOL_V:
        get_run_logger().warning(
            "Gamry impedance: the cell's DC potential during the sweep reached %+.4f V, "
            "not the step's %+.4f V, so these impedances are not at the step's "
            "potential and the film may have changed state.", worst, v)


class _GamryEreisRunner(_GamryPittRunner):
    """The Gamry side of a PITT with impedance sweeps: the PITT runner, plus a
    frequency sweep between two hold curves, on this thread, with the cell left on at the hold's potential.

    ReadZ one frequency at a time, high to low, as the probe ran it on the Randles
    dummy (2026-10-23: |Z| within 0.7%, phase within 0.1 deg, 10 kHz-1 Hz). The loop
    asks with request_sweep(), reads new points with new_z_points(), and waits for
    sweep_done. A cancel lets the frequency in hand finish: ReadZ.measure() blocks,
    and nothing known interrupts it.
    """

    def join_timeout_s(self):
        """ReadZ.measure() cannot be interrupted, so a Stop waits out the frequency
        in hand: twice its estimate (a floor), plus the base wait."""
        from spec_echem.ereis import ereis_point_s
        return 15.0 + 2.0 * ereis_point_s(min(self.freqs))

    def __init__(self, settings):
        super().__init__(settings)
        from spec_echem.ereis import ereis_frequencies, ereis_vac_v
        self.freqs = ereis_frequencies(settings)
        self.vac = ereis_vac_v(settings)
        self.sweep_req = None
        self.sweep_cancel = threading.Event()
        self.sweep_done = threading.Event()
        self.sweep_done.set()
        self.z_points = []
        self.z_served = 0
        self._zmod_first = None     # |Z| at the first frequency, last sweep

    # --- called from the loop's thread ---------------------------------------

    def request_sweep(self, index):
        with self.cond:
            self.sweep_cancel.clear()
            self.sweep_done.clear()
            self.sweep_req = int(index)

    def new_z_points(self):
        """Impedance points measured since the last call."""
        with self.cond:
            if self.error is not None:
                raise RuntimeError("Gamry impedance sweep stopped: %s" % self.error)
            new = self.z_points[self.z_served:]
            self.z_served = len(self.z_points)
        return new

    # --- the curve thread ----------------------------------------------------

    def _service_due(self):
        return self.sweep_req is not None

    def _service(self, pstat, step, v):
        try:
            self._sweep(pstat, float(v))
        finally:
            with self.cond:
                self.sweep_req = None
                self.cond.notify_all()
            self.sweep_done.set()

    def _dc_current(self):
        """The hold's newest current, for ReadZ's DC estimate."""
        with self.cond:
            for p in reversed(self.points):
                if p[0] == self.step and math.isfinite(p[4]):
                    return p[4]
        return 0.0

    def _sweep(self, pstat, v):
        state = {}
        for name in _GAMRY_SWEEP_STATE:
            getter = getattr(pstat, name, None)
            if getter is None:
                continue
            try:
                state[name] = getter()
            except Exception:  # noqa: BLE001 -- what cannot be read is not restored
                get_run_logger().debug("Gamry impedance: %s could not be read", name)
        try:
            f_max = max(self.freqs)
            pstat.set_ich_filter(pstat.test_ich_filter(f_max))
            pstat.set_vch_filter(pstat.test_vch_filter(f_max))
            try:
                temp = float(pstat.measure_temp())
            except Exception:  # noqa: BLE001 -- a column, not a reason to stop
                temp = float("nan")
            # The DC bias ReadZ holds is the potentiostat's set_voltage, NOT its
            # set_vdc (an estimate, as set_idc is). Left at the run's first-step
            # value, the Reference 600 measured the first frequency at the step's
            # potential and every later one at that first value: a doped film was
            # dedoped by every sweep (20261113_pitt-er-eis3 vdc; seen on a film
            # 2026-12-04 as the absorbance going back during each sweep).
            pstat.set_voltage(v)
            readz = tkp.ReadZ(pstat)
            for setter, value in (("set_gain", 1.0), ("set_inoise", 0.0),
                                  ("set_vnoise", 0.0), ("set_ienoise", 0.0),
                                  ("set_vdc", v), ("set_speed", 1),
                                  ("set_drift_cor", False),
                                  ("set_idc", self._dc_current())):
                getattr(readz, setter)(value)        # as the probe ran it
            zcurve = tkp.ZCurve(len(self.freqs) + 4)
            swept = []
            zmod = self._zmod_first or GAMRY_ZMOD_GUESS_OHM
            n_rows = 0
            for j, f in enumerate(self.freqs):
                if self.stop_flag.is_set() or self.sweep_cancel.is_set():
                    break
                readz.set_zmod(zmod)
                t0 = time.perf_counter()
                ok = bool(readz.measure(f, self.vac, v))
                row = {"frequency_set": float(f), "ok": ok,
                       "t_point": time.perf_counter() - t0,
                       "time_potentiostat": t0 - self.t_on}
                if ok:
                    zcurve.add_point(readz, 0.0 if math.isnan(temp) else temp)
                    data = zcurve.acq_data()
                    if data is not None and len(data) > n_rows:
                        n_rows = len(data)
                        rec = data[n_rows - 1]
                        for name in (data.dtype.names or ()):
                            try:
                                row[name] = float(rec[name])
                            except (TypeError, ValueError):
                                pass
                    z = row.get("zmod")
                    if z is None and "zreal" in row and "zimag" in row:
                        z = math.hypot(row["zreal"], row["zimag"])
                    if z and math.isfinite(z) and z > 0:
                        zmod = z
                        if j == 0:
                            self._zmod_first = z
                with self.cond:
                    self.z_points.append(row)
                    self.cond.notify_all()
                swept.append(row)
            _say_if_vdc_strayed(swept, v)
        finally:
            self._restore(pstat, state)

    def _restore(self, pstat, state):
        """Put back what ReadZ moved, and read ie_range back. A hold on the wrong
        range clips with no error, so a failure here ENDS the run."""
        problems = []
        for name in _GAMRY_SWEEP_STATE:
            if name not in state:
                continue
            try:
                getattr(pstat, "set_" + name)(state[name])
            except Exception as exc:  # noqa: BLE001 -- collected, then raised
                problems.append("%s: %s" % (name, exc))
        if "ie_range" in state:
            try:
                now = pstat.ie_range()
                if now != state["ie_range"]:
                    problems.append("ie_range reads %s after setting %s"
                                    % (now, state["ie_range"]))
            except Exception as exc:  # noqa: BLE001
                problems.append("ie_range could not be read back: %s" % exc)
        else:
            problems.append("ie_range could not be read before the sweep")
        if problems:
            raise RuntimeError(
                "the current range or filters could not be put back after the "
                "impedance sweep (%s). A hold on the wrong range clips with no error, "
                "so the run stops here." % "; ".join(problems))


class ToolkitPotentiostat(Potentiostat):
    """
    Phase-2: drive the Gamry from Python via toolkitpy, firing DIGOUT0 so the
    Avantes hardware trigger fires exactly as it does from the .GSequence.

    Construct with the canonical settings dict — the per-segment potentials come
    from it (a doping cycle's potential is start + run_number * step), keyed off
    the Segment's data_type/run_number.
    """

    python_paced = True

    def __init__(self, settings):
        if not TOOLKITPY_AVAILABLE:
            raise RuntimeError(
                "toolkitpy is not importable — Python potentiostat control needs "
                "the 32-bit Gamry stack. Use External mode."
            )
        self.settings = settings
        self._last_data = None            # acq_data() captured from the last segment
        self._live_data = None            # acq_data() snapshot mid-run (for the live plot)
        self._thread = None               # the per-segment Gamry thread
        self._armed = threading.Event()   # set by fire() when the spectrometer is armed
        self._fired = threading.Event()   # set by fire() — distinguishes a real start
        self._built = threading.Event()   # set by the thread once the signal is built
        self._abort = threading.Event()   # set to stop a segment early
        self._error = None                # exception from the Gamry thread, if any
        self._device_lost = False         # instrument vanished partway through a segment
        self._max_wait = 60.0             # safety cap on the poll loop (set per segment)
        self._pitt_runner = None          # the PITT's curve thread, when one is running
        self._pitt_points = []

    # --- lifecycle ------------------------------------------------------

    def open(self):
        """No toolkit work on the caller's thread — each segment's Gamry thread
        opens and closes its OWN toolkitpy session (see _run_segment). A curve must
        be created, run, and polled all on one thread that does nothing else."""
        pass

    def close(self):
        """Ensure no Gamry thread is left running."""
        self._join_thread()

    # --- per-segment ----------------------------------------------------

    def prepare(self, segment):
        """
        Launch the Gamry on its OWN thread. That thread opens a fresh toolkitpy
        session, builds + initializes the signal, then BLOCKS until fire() signals
        the spectrometer is armed. A dedicated thread is REQUIRED: a toolkitpy curve
        that shares a thread with the spectrometer's acquisition loop dies within
        ~50 ms (hardware-confirmed 2026-07-05, examples/bench_fake_coacquire.py); it
        survives only on a thread running an uninterrupted poll loop.
        """
        _refuse_if_gamry_stuck()
        self._armed.clear()
        self._fired.clear()
        self._built.clear()
        self._abort.clear()
        self._last_data = None
        self._live_data = None
        self._error = None
        self._device_lost = False
        # Safety cap for the poll loop: comfortably longer than the real segment
        # (num_points * delta_time is ~the segment duration).
        self._max_wait = segment.num_points * segment.delta_time * 3.0 + 30.0
        self._thread = threading.Thread(
            target=self._run_segment, args=(segment,),
            name=f"gamry-{segment.label}", daemon=True)
        self._thread.start()
        # Block until the Gamry thread has opened its session and built the signal,
        # so that slow toolkitpy_init/build runs on a CLEAR thread — before the
        # caller arms the spectrometer and its acquisition loop starts hammering the
        # CPU. Building under that load leaves the curve stillborn (it runs ~50 ms
        # then dies with zero data); a clear runway is what bench_gamry_thread's
        # sleep(0.2) gave it. Bounded so a hung open can't wedge the caller.
        if not self._built.wait(timeout=30.0):
            # Setup never finished. Do NOT return — the caller would arm the
            # spectrometer for a trigger this dead/hung thread will never fire, and
            # the run would hang forever with no error shown.
            self._abort.set()
            raise RuntimeError(
                f"Gamry setup for '{segment.label}' did not complete within 30 s "
                "— aborting before arming the spectrometer.")
        if self._error is not None:
            # The thread raised during open/build and already exited via its error
            # path; surface it now rather than arming into a trigger that won't come.
            err = self._error
            self._join_thread()
            raise RuntimeError(
                f"Gamry setup for '{segment.label}' failed: {err}") from err

    def fire(self):
        """
        Called from inside measure() the instant the spectrometer is armed for
        spectrum 0. Release the Gamry thread — it raises DIGOUT0 (the edge the armed
        Avantes catches) and runs the waveform. Returns immediately; the Gamry runs
        concurrently on its own thread.
        """
        if self._pitt_runner is not None:
            self._pitt_runner.armed.set()     # its thread: cell on, edge, first curve
            return
        self._fired.set()   # record that the segment genuinely started (see finish)
        self._armed.set()

    def finish(self, aborted=False):
        """Wait for the Gamry thread to finish (or stop it on abort) and pick up the
        data it captured. On an abort after the waveform started, what the curve
        recorded up to then is kept (2026-12-15); before it started there is none.

        If fire() never happened — an early failure (e.g. the spectrometer failed to
        arm), not a normal finish — cancel the thread FIRST so that releasing it below
        makes it return WITHOUT running the waveform blind on the sample."""
        if aborted or not self._fired.is_set():
            if not aborted:
                # Say so: the segment was set up and the Gamry thread was waiting to
                # be released, and we are deliberately NOT releasing it. Without this
                # the safety net leaves no trace, so a log showing only the upstream
                # error can't tell you whether the waveform ran on the sample.
                get_run_logger().warning(
                    "Gamry cancelled before it started — the segment never armed, so "
                    "the waveform was NOT applied and no .dta was written.")
            self._abort.set()
        self._armed.set()   # unblock the thread; it now returns without running
        self._join_thread()
        if self._error is not None:
            get_run_logger().warning(
                "Gamry segment thread reported an error: %s", self._error)

    def stop(self):
        self._abort.set()

    # --- PITT: one continuous staircase, the cell held ON throughout -----------
    #
    # ONE CURVE PER STEP, on a dedicated thread, in one session with the cell left
    # on: dope, dope, dope ... then optionally back down and a dedope, the way the
    # chrono segments run, minus the cell going off between them. Established on
    # the Reference 600 (2026-10-05, examples/probe_gamry_*):
    #   * measure_v / measure_i take ~176 ms EACH, so reading the cell directly
    #     samples at ~5.6 Hz -- too slow; a curve samples on the instrument's own
    #     clock at exactly 0.100 s.
    #   * neither built-in staircase can end a step early (StopAt ends a whole
    #     array2 curve, and is ignored on m_step) -- so one curve per step.
    #   * between curves the cell stays ON at the previous step's potential, and
    #     the gap is ~80 ms to the next run().
    # The step-end decision stays in acquire_pitt (a % of each step's own peak, the
    # minimum hold, consecutive samples), fed live from the curve's points;
    # pitt_set_potential() then stops this curve and starts the next. The curve
    # thread does nothing but poll and swap curves -- the rule that keeps a curve
    # alive -- and everything it records is kept for the file.
    supports_pitt = True

    def pitt_prepare(self, potential):
        """Start the Gamry thread: session, hardware setup, first potential, cell OFF."""
        _refuse_if_gamry_stuck()
        self._pitt_points = []
        self._pitt_runner = _GamryPittRunner(self.settings)
        self._pitt_runner.start(float(potential))
        get_run_logger().info(
            "Gamry PITT on %s: first step %+.6f V, current range %s, one curve per "
            "step at %.3f s; cell still open.",
            self.settings.get("gamry_section") or "the default Gamry", float(potential),
            self._pitt_runner.how, self._pitt_runner.period)

    def pitt_sample(self):
        # Never wait for a point. Waiting for each new one cost a tick whenever the
        # spectrum loop got ahead of the curve thread: spectra 0.10 / 0.19-0.21 s
        # apart instead of 0.10 (20261005_pitt_test1). A NaN is skipped by the
        # step-end rule, and the saved echem is the instrument's own points anyway.
        return self._pitt_runner.sample(timeout=0.0)

    def pitt_set_potential(self, potential):
        """The next step: this curve stopped, the next one started, the cell left on."""
        self._pitt_runner.next_step(float(potential))

    def pitt_end(self):
        """Stop the thread: curve stopped, DIGOUT0 low, cell off, session closed."""
        runner, self._pitt_runner = self._pitt_runner, None
        if runner is None:
            return
        if not runner.finish():
            # Never report the run over while the thread may hold the cell on: it is
            # remembered, every later Gamry start refuses until it has ended, and
            # the run stops here as if the instrument were lost.
            _STUCK_GAMRY_THREADS.append(runner.thread)
            self._device_lost = True
            get_run_logger().error(
                "Gamry: the curve thread did not stop within %.0f s, so the CELL MAY "
                "STILL BE ON. Switch the cell off at the instrument (or in Framework) "
                "and restart spec-echem before another run.", runner.join_timeout_s())
        self._pitt_points = list(runner.points)
        self._gitt_pulses = dict(getattr(runner, "gitt_pulses", {}))
        self._device_lost = self._device_lost or runner.lost

    # --- PITT impedance sweeps: the PITT runner plus ReadZ after a hold ---------
    supports_ereis = True

    def ereis_prepare(self, potential):
        """Start the Gamry thread for a PITT with impedance sweeps: as pitt_prepare,
        cell OFF."""
        _refuse_if_gamry_stuck()
        self._pitt_points = []
        self._pitt_runner = _GamryEreisRunner(self.settings)
        self._pitt_runner.start(float(potential))
        r = self._pitt_runner
        get_run_logger().info(
            "Gamry PITT with impedance on %s: first step %+.6f V, current range %s for the holds, "
            "%d frequencies %.3g to %.3g Hz at %.3g V AC; cell still open.",
            self.settings.get("gamry_section") or "the default Gamry", float(potential),
            r.how, len(r.freqs), max(r.freqs), min(r.freqs), r.vac)

    def ereis_sweep_start(self, step):
        self._pitt_runner.request_sweep(step.index)

    def ereis_poll(self):
        return self._pitt_runner.new_z_points()

    def ereis_sweep_done(self):
        r = self._pitt_runner
        return (r.sweep_done.is_set() or r.error is not None
                or not r.thread.is_alive())

    def ereis_sweep_cancel(self):
        self._pitt_runner.sweep_cancel.set()

    # --- GITT: the PITT runner in galvanostatic mode ---------------------------
    supports_gitt = True

    def gitt_prepare(self, step):
        """Start the Gamry thread for a GITT: galvanostatic, 0 A, cell OFF."""
        _refuse_if_gamry_stuck()
        self._pitt_points = []
        self._gitt_pulses = {}
        self._pitt_runner = _GamryGittRunner(self.settings)
        self._pitt_runner.start(step)
        get_run_logger().info(
            "Gamry GITT on %s: galvanostatic, pulse %+.4g A, current range %s, one "
            "curve per step at %.3f s, potential stop %+.3f to %+.3f V in the "
            "instrument; cell still open.",
            self.settings.get("gamry_section") or "the default Gamry",
            self._pitt_runner.pulse_a, self._pitt_runner.how, self._pitt_runner.period,
            self._pitt_runner.e_min, self._pitt_runner.e_max)

    def gitt_next(self, step):
        """The next titration step: this curve stopped, the next one started."""
        self._pitt_runner.next_step(step)

    def gitt_e_stopped(self):
        """True once the instrument's potential stop has ended a curve."""
        runner = self._pitt_runner
        return bool(runner is not None and getattr(runner, "e_stopped", False))

    def gitt_pulse_actual(self):
        """{step index: the pulse as applied, s} -- whole sample periods, timed by
        the instrument."""
        runner = self._pitt_runner
        if runner is not None:
            return dict(getattr(runner, "gitt_pulses", {}))
        return dict(getattr(self, "_gitt_pulses", {}) or {})

    def pitt_hardware_echem(self):
        """Every point the curves recorded, as (step, t_in_step, t_since_cell_on,
        potential, current) -- the instrument's own 0.1 s clock, not the loop's
        samples. run_pitt_segment saves THIS."""
        runner = getattr(self, "_pitt_runner", None)
        if runner is not None:
            # Mid-run, for the steps written as the run goes (2026-12-04): a
            # snapshot under the runner's lock, since its thread is appending.
            with runner.cond:
                return list(runner.points)
        return list(getattr(self, "_pitt_points", []) or [])

    def device_lost(self):
        return self._device_lost

    def last_data(self):
        return self._last_data

    def live_data(self):
        # Reading the reference is atomic (GIL); acq_data() returns a fresh array
        # each poll, so the GUI thread always sees a consistent snapshot — no lock.
        return self._live_data

    # --- the Gamry thread ----------------------------------------------

    def _join_thread(self):
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=self._max_wait + 5.0)
            if t.is_alive():
                # As pitt_end: it may hold the cell on, so no later Gamry start.
                _STUCK_GAMRY_THREADS.append(t)
                self._device_lost = True
                get_run_logger().error(
                    "Gamry: the segment thread did not stop within %.0f s, so the "
                    "CELL MAY STILL BE ON. Switch the cell off at the instrument (or "
                    "in Framework) and restart spec-echem before another run.",
                    self._max_wait + 5.0)
        self._thread = None

    def _report_current_range(self, segment, acq):
        """Per segment: did the range fit, and did anything overload?

        The Autolab's _advise_current_range exists because a range 30x too coarse
        went unnoticed for a day of files. The Gamry's went unnoticed for MONTHS —
        no range was set at all — so the same one line per segment is worth more
        here, not less.

        Advisory only, and it never discards a point. An overload is a concern
        raised beside the data, not a reason to withhold it: a Gamry that overloads
        a little still returns usable numbers, and it is the scientist's call
        whether this segment is one of those.
        """
        label = getattr(segment, "label", "?")
        try:
            if self._last_data is None or not len(self._last_data.current):
                return
            peak = float(np.nanmax(np.abs(
                np.asarray(self._last_data.current, dtype=float))))
            # The range the instrument actually SET, not the peak we asked for.
            full = getattr(self, "_range_full_a", None)
            if peak <= 0 or not full:
                return
            full = float(full)
            used = peak / full

            # An overload is only believed when the CURRENT corroborates it. MEASURED
            # 2026-09-25 (`20260925_test5`): acq_data's flag field reported 721 of 721
            # points set while the cell drew 1.24% of full scale, and the same run's
            # .dta `Over` column was all-clear -- so that field does not mean what the
            # .dta's does, and warning on it alone is a false alarm on every segment.
            # A real current overload pins the reading near full scale, so requiring
            # that costs nothing and cannot cry wolf. The raw values go to the run log
            # at DEBUG so the encoding can be decoded from a real run rather than
            # guessed at again.
            counts = gamry_overload_count(acq)
            if counts and counts[0]:
                get_run_logger().debug(
                    "%s: acq_data flag field set on %d of %d points at %.2f%% of full "
                    "scale; distinct values %s. Encoding NOT yet validated on this "
                    "instrument -- the .dta Over column is the record.",
                    label, counts[0], counts[1], used * 100, counts[2])
                if used > 0.9:
                    get_run_logger().warning(
                        "%s: %d of %d points flagged OVERLOAD and the peak reached "
                        "%.0f%% of the %.3g A full scale — the range is too small for "
                        "what the cell drew. The data is KEPT and is often still "
                        "usable; treat those points with care and consider a coarser "
                        "gamry_current_range.",
                        label, counts[0], counts[1], used * 100, full)
            better = suggest_gamry_current_range(peak,
                                                 ladder=getattr(self, "_ladder", None))
            # ALWAYS one line per segment. On 20260925_test6 a doping step that sat
            # comfortably inside its range printed nothing at all, which reads as
            # "not checked" rather than "fine" — and silence about the range is what
            # let 600 mA go unnoticed for months in the first place.
            if used > 0.9:
                get_run_logger().warning(
                    "%s: peak current %.3g A is %.0f%% of the %.3g A range — %s. %s",
                    label, peak, used * 100, full,
                    "past full scale, so the first samples may be clipped" if used > 1
                    else "close to clipping",
                    "A %.3g A setting would fit with headroom." % better
                    if better and better > full else "Use a coarser range.")
            elif better and better < full:
                get_run_logger().info(
                    "%s: peak current %.3g A used %.2f%% of the %.3g A range. A "
                    "%.3g A peak setting would fit with headroom and give ~%.0fx "
                    "finer resolution.", label, peak, used * 100, full, better,
                    full / better)
            else:
                get_run_logger().info(
                    "%s: peak current %.3g A used %.1f%% of the %.3g A range — a good "
                    "fit.", label, peak, used * 100, full)
        except Exception:   # noqa: BLE001 — advice must never sink a segment
            get_run_logger().debug("%s: could not assess the current range.",
                                   label, exc_info=True)

    def _note_early_exit(self, pstat, segment, elapsed):
        """Warn if the Gamry poll loop ended for any reason other than the waveform
        finishing, so a truncated echem file is never written silently.

        Runs AFTER the loop, on the Gamry thread — not in the per-spectrum path, so it
        costs the acquisition timing nothing.
        """
        points = 0 if self._last_data is None else len(self._last_data.current)
        if not tkp.pstat_is_valid(pstat):
            self._device_lost = True
            get_run_logger().warning(
                "%s: the Gamry stopped responding %.1f s into the step (cable, power, "
                "or the instrument taken by other software). Its echem data is "
                "TRUNCATED — %d points — while the spectra for this segment are "
                "complete. Treat this segment's electrochemistry as partial.",
                segment.label, elapsed, points)
        elif elapsed >= self._max_wait:
            get_run_logger().warning(
                "%s: the Gamry was still running after %.0f s and was stopped at the "
                "safety limit. Echem data may be truncated — %d points.",
                segment.label, elapsed, points)

    def _run_segment(self, segment):
        """
        The ENTIRE toolkitpy lifecycle for one segment, alone on this thread: open a
        fresh session, build + init the signal, wait until the spectrometer is armed,
        then set_cell + DIGOUT0-high + run, poll the curve in a clean UNINTERRUPTED
        loop (the only pattern that keeps a curve alive), capture acq_data, write the
        native .dta, and close. A fresh session per segment sidesteps the
        multi-curve-in-one-session hazard.
        """
        pstat = None
        curve = None
        try:
            tkp.toolkitpy_init("spec-echem")
            pstat = open_gamry_pstat(self.settings.get("gamry_section") or None)
            pstat.set_ctrl_mode(tkp.PSTATMODE)
            # Log the range EVERY segment. It was wrong for months precisely because
            # nothing ever said what it was, and no overload bit fires to announce a
            # range that is merely too coarse. The .dta carries it per point; this
            # puts it where a run log is read.
            how, self._range_full_a = initialize_pstat(
                pstat, self.settings.get("gamry_current_range", 6.0e-3),
                sample_period_s=self._sample_period(segment))
            self._ladder = read_gamry_ladder(pstat)   # this model's, for the advice
            get_run_logger().info("%s: Gamry %s, current range %s.", segment.label,
                                  self.settings.get("gamry_section") or "(default)",
                                  how)
            # Hold `signal` as a live local for the WHOLE segment. The toolkitpy
            # signal object must outlive curve.run(): if its last Python reference
            # drops, CPython frees it immediately (refcount, no GC needed) and the
            # curve is left with a degenerate waveform — it starts (running()==True)
            # then dies with zero data in ~50 ms. This was THE stillborn-curve bug:
            # _build_signal used to return only the curve, dropping `signal` on
            # return. Bench survived only because it kept `signal` as a local.
            curve, signal = self._build_signal(pstat, segment)
            self._built.set()                # release prepare(): build done on a clear thread

            self._armed.wait()               # block until the spectrometer is armed
            if self._abort.is_set():
                return

            time.sleep(_FIRE_ARM_MARGIN_S)   # let AVS_Measure() finish arming
            pstat.set_cell(True)
            pstat.set_digital_out(0x1, 0x1)  # DIGOUT0 HIGH -> armed Avantes fires
            curve.run(True)

            started = time.time()
            deadline = started + self._max_wait
            while (tkp.pstat_is_valid(pstat) and curve.running()
                   and not self._abort.is_set() and time.time() < deadline):
                # Poll acq_data() during the run and stash it as the live snapshot so
                # the GUI can draw the curve mid-run. (This poll was already here from
                # the validated path; feeding the live plot now also gives it a clear
                # purpose — still flagged for the two-thread simplification follow-up.)
                self._live_data = echem_from_acq_data(curve.acq_data())
                time.sleep(0.05)
            elapsed = time.time() - started
            if curve.running():
                try:
                    curve.stop()
                except Exception:  # noqa: BLE001
                    pass

            if not self._abort.is_set():
                acq = curve.acq_data()
                self._last_data = echem_from_acq_data(acq)
                self._report_current_range(segment, acq)
                self._write_dta(curve, pstat, segment)
                # WHY the poll loop ended matters, and used to be thrown away: leaving
                # early because the instrument vanished looked exactly like finishing
                # the step. The spectrometer runs its own loop and knows nothing of
                # this, so the segment still completed with a full spectra file next to
                # a truncated echem file, marked done, with nothing saying so. Bench-
                # reproduced 2026-07-27 by pulling the Gamry USB mid-segment: the error
                # only surfaced one segment later, and named the wrong segment.
                self._note_early_exit(pstat, segment, elapsed)
            else:
                # Aborted mid-waveform: keep what the curve recorded up to the abort
                # (requested 2026-12-15; a CV's completed cycles were being lost).
                # No .dta: the toolkit's writer is for a finished curve. If the
                # stopped curve cannot be read, the live plot's copy (refreshed
                # every 50 ms above) is the same data, at most ~50 ms short.
                # The cell goes off BEFORE the read: Abort protects the film, and a
                # slow read must not hold it at potential. `finally` does it again.
                try:
                    pstat.set_cell(False)
                except Exception:  # noqa: BLE001 -- finally retries, and says so
                    pass
                self._last_data = _kept_on_abort(
                    "Gamry", segment, lambda: echem_from_acq_data(curve.acq_data()),
                    fallback=lambda: self._live_data,
                    fallback_note="the live plot's copy (at most ~50 ms short)")
        except Exception as exc:  # noqa: BLE001 — surface via _error, never crash the thread
            self._error = exc
            get_run_logger().exception(
                "Gamry segment '%s' failed", getattr(segment, "label", "?"))
        finally:
            self._built.set()   # never leave prepare() blocked, even on a build error
            if pstat is not None:
                # The cell first, then the edge, each in its own try: a failed or
                # slow DIGOUT write must never skip or delay the cell-off.
                try:
                    pstat.set_cell(False)
                except Exception:  # noqa: BLE001
                    get_run_logger().error("Gamry: could not switch the cell OFF; switch it "
                                           "off at the instrument.", exc_info=True)
                try:
                    pstat.set_digital_out(0x0, 0x1)  # DIGOUT0 LOW
                except Exception:  # noqa: BLE001
                    pass
            try:
                tkp.toolkitpy_close()
            except Exception:  # noqa: BLE001
                pass

    def _write_dta(self, curve, pstat, segment):
        """Optionally emit a native Gamry .dta via the toolkit (dta/ subfolder).
        Opt-out via settings['save_dta']; a failure must not sink the run."""
        if not getattr(segment, "save", True):
            return          # discarded segment: it ran, but it leaves nothing behind
        if not self.settings.get("save_dta", True):
            return
        if not hasattr(tkp, "print_default_dta_file"):
            get_run_logger().info(
                "toolkitpy has no print_default_dta_file — skipping native .dta.")
            return
        kind = "CV" if segment.data_type == DATA_TYPE_CV else "CHRONOA"
        path = _echem_dta_path(segment.data_type, segment.run_number,
                               self.settings["data_root"], self.settings["data_folder"])
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tkp.print_default_dta_file(curve, pstat, str(path), kind)
        except Exception as exc:  # noqa: BLE001
            get_run_logger().warning(
                "Native .dta write failed for %s: %s", segment.label, exc)

    # --- signal building (runs on the Gamry thread) --------------------

    def _build_signal(self, pstat, segment):
        """
        Build + arm the signal, returning ``(curve, signal)``. The caller MUST keep
        a live reference to `signal` until curve.run() has finished — the toolkitpy
        signal object owns the waveform, and if it is freed the curve runs empty and
        dies (see _run_segment). The curve is created BEFORE the signal is set (it
        registers as the data sink at construction), and init_signal() must be
        contiguous with the run() that follows on this thread.
        """
        s = self.settings
        if segment.data_type == DATA_TYPE_CV:
            curve = tkp.RcvCurve(pstat, MAX_CURVE_SIZE)
            signal = self._cv_signal(pstat, segment)
            pstat.set_signal_r_up_dn(signal)
            pstat.init_signal()
            return curve, signal

        # Non-CV steps are constant-potential holds: a double-step with the pre-step
        # and step-2 times zeroed, i.e. a single hold at `potential` for chrono_time s.
        curve = tkp.ChronoCurve(pstat, MAX_CURVE_SIZE)
        potential = self._chrono_potential(segment)
        # Pre-dedoping holds for its OWN duration; doping/dedoping use chrono_time.
        hold = (s["prededoping_time"] if segment.data_type == DATA_TYPE_PREDEDOPING
                else s["chrono_time"])
        signal = pstat.signal_d_step_new(
            potential, 0.0,                 # pre-step voltage, pre-step time
            potential, hold,                # step-1 voltage, step-1 time (the hold)
            potential, 0.0,                 # step-2 voltage, step-2 time
            segment.delta_time, tkp.PSTATMODE,
        )
        pstat.set_signal_d_step(signal)
        pstat.init_signal()
        return curve, signal

    def _chrono_potential(self, segment):
        # The incrementing doping ladder matches the Gamry "Loop (Variable)" that
        # bumps DopingPotInitial each cycle. Defined once in data.py, because the
        # Results tab needs the same number for its graph titles.
        v = segment_potential(self.settings, segment.data_type, segment.run_number)
        if v is None:
            raise ValueError(
                f"No chrono potential for data_type {segment.data_type}")
        return v

    def _sample_period(self, segment):
        """Seconds per echem point: step/rate for a CV, delta_time for a hold."""
        if segment.data_type == DATA_TYPE_CV:
            s = self.settings
            return (s["cv_step_size"] / 1000.0) / (s["cv_scan_rate"] / 1000.0)
        return segment.delta_time

    def _cv_signal(self, pstat, segment):
        # Vertices map straight onto the .GSequence VINIT/VLIMIT1/VLIMIT2/VFINAL.
        # toolkitpy's extra knobs are derived: one scan rate per leg (the single
        # rate repeated), zero apex/final holds, sample_time = step/rate. Arg
        # order matches the bundled cyclic_voltammetery.py.
        s = self.settings
        scan_rate = s["cv_scan_rate"] / 1000.0   # mV/s -> V/s
        step = s["cv_step_size"] / 1000.0        # mV   -> V
        sample_time = step / scan_rate
        return pstat.signal_r_up_dn_new(
            [s["cv_initial_v"], s["cv_limit1_v"], s["cv_limit2_v"], s["cv_final_v"]],
            [scan_rate, scan_rate, scan_rate],   # one rate per leg
            [0.0, 0.0, 0.0],                     # apex1 / apex2 / final holds
            sample_time, int(s["cv_cycles"]), tkp.PSTATMODE,
        )
