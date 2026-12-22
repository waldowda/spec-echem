"""
When in each staircase step does a Gamry CV sample its current?

Why (2026-12-22): a CV is a staircase, and after each step a slow film's current
decays. A point averaged over the END of a step misses the start of that decay, so the
CV's charge reads low, and lower the slower the scan. toolkitpy can set this (an ACQ_CTRL
with a mode and a duty cycle), but its help does not say what a CV signal starts with,
and spec-echem never sets it.

RESULT 2026-12-22, Reference 600: as spec-echem runs it, 0.0015 uA, 1% of C x rate, so
the current is sampled LATE in the step. --modes tries the two ways found to change it.
Neither has a help page. signal.acq_ctrl(), which should READ the setting, crashes Python
with an access violation (toolkitpy 7.11.0), so it is never called.

Dummy cell: 10 kOhm in SERIES with 100 uF (tau 1 s), WE one side, CE + RE the other.
At 1 mV/s in 10 mV steps each step lasts 10 s, so
    sampling late in the step   -> about 0 uA
    averaging the whole step    -> about C x rate = 0.1 uA

    conda activate SpecEchem32
    python examples/probe_gamry_cv_sampling.py            # as spec-echem runs it, ~4 min
    python examples/probe_gamry_cv_sampling.py --modes    # two ways to change it, ~8 min

THE CELL IS SWITCHED ON, between -0.02 and +0.1 V. Close the GUI and Gamry Framework
first. No spectrometer needed. Copy the whole printout back. If Python crashes during a
CV, check that the cell light is off.
"""
import argparse
import faulthandler
import sys
import time

import numpy as np

faulthandler.enable()
sys.stdout.reconfigure(line_buffering=True)   # a crash must not lose what was printed

VERTICES = [0.0, 0.1, -0.02, 0.0]
RATE = 1.0e-3            # V/s
STEP = 0.010             # V
C_FARAD = 100e-6
DSP_PERIOD = 1.66667e-5  # s, toolkitpy's PC5/PC6_ACQ_MODE_DSP_SAMPLE_RATE


def by_sampling_mode(tkp, pstat, signal):
    """SAMPLING_MODE_SURFACE, "continuous sampling"."""
    func, mode = tkp.signal_set_sampling_mode, tkp.SAMPLING_MODE_SURFACE
    print("  help:", func.__doc__)
    # The argument order is not documented; a wrong one is a TypeError, cell off.
    for args in ((signal, mode), (pstat, signal, mode), (signal, mode, STEP / RATE),
                 (signal, STEP / RATE, mode)):
        try:
            print("  accepted %d arguments ->" % len(args), func(*args))
            return
        except TypeError as exc:
            error = exc
    raise error


def by_acq_ctrl(tkp, pstat, signal):
    """set_acq_ctrl with DSP and a duty cycle of 1, "samples as quickly as possible"."""
    print("  set_acq_ctrl ->", signal.set_acq_ctrl(tkp.ACQ_MODE_DSP, DSP_PERIOD, 1.0,
                                                   STEP / RATE))


def capacitive_current(vf, im):
    """Half the gap between the sweeps up and down over +0.03..+0.09 V: C x rate,
    with any zero offset cancelled."""
    top = int(np.argmax(vf))
    up = (np.arange(vf.size) <= top) & (vf > 0.03) & (vf < 0.09)
    down = (np.arange(vf.size) > top) & (vf > 0.03) & (vf < 0.09)
    return 0.5 * (np.mean(im[up]) - np.mean(im[down]))


def verdict(i_cap):
    share = i_cap / (C_FARAD * RATE)
    text = "%.4f uA = %.0f%% of C x rate" % (1e6 * i_cap, 100 * share)
    if share < 0.25:
        return text + ": sampled LATE in the step"
    if share > 0.75:
        return text + ": the WHOLE step is averaged"
    return text + ": in between; send the printout"


def run_cv(tkp, pstat, change=None):
    """One CV; change None leaves the sampling as toolkitpy made it."""
    curve = tkp.RcvCurve(pstat, 20000)
    signal = pstat.signal_r_up_dn_new(VERTICES, [RATE] * 3, [0.0] * 3, STEP / RATE, 1,
                                      tkp.PSTATMODE)
    if change is not None:
        change(tkp, pstat, signal)
    pstat.set_signal_r_up_dn(signal)
    pstat.init_signal()
    try:
        pstat.set_cell(True)
        curve.run(True)
        while tkp.pstat_is_valid(pstat) and curve.running():
            time.sleep(0.1)
    finally:
        pstat.set_cell(False)
    data = curve.acq_data()
    vf, im = np.atleast_1d(data["vf"]), np.atleast_1d(data["im"])
    print("  %d points" % vf.size)
    for v, i in zip(vf, im):
        print("    %+.4f V  %+.4f uA" % (v, 1e6 * i))
    if vf.size > 10:
        print("  RESULT:", verdict(capacitive_current(vf, im)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--modes", action="store_true",
                        help="run a CV with each way of averaging the whole step")
    args = parser.parse_args()
    try:
        import toolkitpy as tkp
    except ImportError as exc:
        raise SystemExit("toolkitpy is not importable: %s (SpecEchem32?)" % exc)
    from spec_echem.potentiostat import initialize_pstat

    tkp.toolkitpy_init("spec-echem-cv-sampling")
    try:
        pstat = tkp.Pstat("PSTAT")
        pstat.set_ctrl_mode(tkp.PSTATMODE)
        initialize_pstat(pstat, current_range=6.0e-6, sample_period_s=STEP / RATE)
        if not args.modes:
            print("As spec-echem runs a CV today:")
            run_cv(tkp, pstat)
        for change in (by_sampling_mode, by_acq_ctrl) if args.modes else ():
            print("\nAsked to average the whole step, %s:" % change.__name__)
            try:
                run_cv(tkp, pstat, change)
            except Exception as exc:  # noqa: BLE001 -- report it, try the next
                print("  <%s: %s>" % (type(exc).__name__, exc))
    finally:
        tkp.toolkitpy_close()
    print("\nDone; the cell is off.")


if __name__ == "__main__":
    main()
