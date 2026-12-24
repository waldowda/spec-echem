"""
When in each staircase step does a Gamry CV sample its current?

Why (2026-12-22): a CV is a staircase, and after each step a slow film's current
decays. A point averaged over the END of a step misses the start of that decay, so the
CV's charge reads low, and lower the slower the scan. toolkitpy can set this (an ACQ_CTRL
with a mode and a duty cycle), but its help does not say what a CV signal starts with,
and spec-echem never sets it.

RESULT 2026-12-22, Reference 600: as spec-echem runs it, 0.0015 uA, 1% of C x rate, so
the current is sampled LATE in the step. It could not be changed: signal.acq_ctrl(),
signal.set_acq_ctrl() and signal_set_sampling_mode() all crash Python with an access
violation (toolkitpy 7.11.0), before or after the signal is given to the potentiostat.
--modes repeats those attempts, for a later toolkitpy: each in a process of its own,
always before the cell goes on. What is left is a smaller step: --step 1 read
0.0787 uA, 79%, as sampling the last 20% predicts for the dummy's own tau (about 1.2 s).
The vendor's help for SetAcquisitionControl gives that default: a duty cycle of 0.20.

--oversample avoids those calls: the same staircase as a signal_array2, each step held as
100 readings 0.1 s apart, averaged here. The PITT already drives the instrument this way.
RESULT 2026-12-22, Reference 600: 0.1073 uA, 107% of C x rate (the decay in a step gives
about 110 uF, so all of it); the last 20% of the same readings gives 0.0025 uA, 3%.

Dummy cell: 10 kOhm in SERIES with 100 uF (tau 1 s), WE one side, CE + RE the other.
At 1 mV/s in 10 mV steps each step lasts 10 s, so
    sampling late in the step   -> about 0 uA
    averaging the whole step    -> about C x rate = 0.1 uA

    conda activate SpecEchem32
    python examples/probe_gamry_cv_sampling.py            # as spec-echem runs it, ~4 min
    python examples/probe_gamry_cv_sampling.py --modes    # try to change it, up to ~17 min
    python examples/probe_gamry_cv_sampling.py --step 1   # 1 mV steps, ~4 min: reads ~80%
    python examples/probe_gamry_cv_sampling.py --oversample   # 100 readings a step, ~5 min

THE CELL IS SWITCHED ON, between -0.02 and +0.1 V. Close the GUI and Gamry Framework
first. No spectrometer needed. Copy the whole printout back. If Python crashes during a
CV, check that the cell light is off.
"""
import argparse
import faulthandler
import subprocess
import sys
import time

import numpy as np

faulthandler.enable()
sys.stdout.reconfigure(line_buffering=True)   # a crash must not lose what was printed

VERTICES = [0.0, 0.1, -0.02, 0.0]
RATE = 1.0e-3            # V/s
STEP = 0.010             # V
C_FARAD = 100e-6
READ_S = 0.1             # s between readings with --oversample (the vendor's shortest)
DSP_PERIOD = 1.66667e-5  # s, toolkitpy's PC5/PC6_ACQ_MODE_DSP_SAMPLE_RATE


def by_sampling_mode(tkp, signal):
    """SAMPLING_MODE_SURFACE, "continuous sampling"."""
    tkp.signal_set_sampling_mode(signal, tkp.SAMPLING_MODE_SURFACE)


def by_acq_ctrl(tkp, signal):
    """DSP with a duty cycle of 1, "samples as quickly as possible"."""
    signal.set_acq_ctrl(tkp.ACQ_MODE_DSP, DSP_PERIOD, 1.0, STEP / RATE)


# (the change, when): the signal is built, then "set" (given to the pstat), then "init"
ATTEMPTS = ((by_acq_ctrl, "built"), (by_acq_ctrl, "set"),
            (by_sampling_mode, "set"), (by_sampling_mode, "init"))
WHOLE = "the WHOLE step is averaged"


def capacitive_current(vf, im):
    """Half the gap between the sweeps up and down over +0.03..+0.09 V: C x rate,
    with any zero offset cancelled."""
    top = int(np.argmax(vf))
    up = (np.arange(vf.size) <= top) & (vf > 0.03) & (vf < 0.09)
    down = (np.arange(vf.size) > top) & (vf > 0.03) & (vf < 0.09)
    return 0.5 * (np.mean(im[up]) - np.mean(im[down]))


def verdict(i_cap, step=STEP):
    share = i_cap / (C_FARAD * RATE)
    text = "%.4f uA = %.0f%% of C x rate" % (1e6 * i_cap, 100 * share)
    if step != STEP:
        return text           # the labels below are for the 10 s steps of 10 mV only
    if share < 0.25:
        return text + ": sampled LATE in the step"
    if share > 0.75:
        return text + ": " + WHOLE
    return text + ": in between; send the printout"


def run_cv(tkp, pstat, change=None, when=None, step=STEP):
    """One CV; change None leaves the sampling as toolkitpy made it."""
    def at(stage):
        if change is not None and when == stage:
            change(tkp, signal)
            print("  the call returned; running the CV")

    curve = tkp.RcvCurve(pstat, 20000)
    signal = pstat.signal_r_up_dn_new(VERTICES, [RATE] * 3, [0.0] * 3, step / RATE, 1,
                                      tkp.PSTATMODE)
    at("built")
    pstat.set_signal_r_up_dn(signal)
    at("set")
    pstat.init_signal()
    at("init")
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
        print("  RESULT:", verdict(capacitive_current(vf, im), step))


def staircase():
    """The CV's step potentials, 25 of them, as signal_r_up_dn_new makes them."""
    out = [VERTICES[0]]
    for end in VERTICES[1:]:
        start = out[-1]
        n = int(round(abs(end - start) / STEP))
        out += [start + (end - start) * (k + 1) / n for k in range(n)]
    return out


def run_oversampled(tkp, pstat):
    """The same CV with many readings in each step, averaged over the whole step."""
    levels = staircase()
    per_step = int(round(STEP / RATE / READ_S))
    expected = per_step * len(levels)
    signal = pstat.signal_array2_new(0.0, 1, READ_S, levels, [per_step] * len(levels),
                                     tkp.BIAS_NONE, tkp.PSTATMODE)
    pstat.set_signal_array2(signal)
    pstat.init_signal()
    # acq_data() returns only the last (size - 1000) points: toolkitcurves._extra_buffer.
    curve = tkp.ChronoCurve(pstat, expected + 1100)
    print("  %d steps x %d readings, %.0f s" % (len(levels), per_step, expected * READ_S))
    deadline = time.time() + expected * READ_S + 30
    try:
        pstat.set_cell(True)
        curve.run(True)
        while tkp.pstat_is_valid(pstat) and curve.running():
            if time.time() > deadline:
                print("  still running 30 s past its time: stopped")
                curve.stop()
                break
            time.sleep(0.1)
    finally:
        pstat.set_cell(False)
    data = curve.acq_data()
    vf, im = np.atleast_1d(data["vf"]), np.atleast_1d(data["im"])
    print("  %d points, %d expected" % (vf.size, expected))
    if vf.size < expected:
        print("  too few points to split into steps: send the printout")
        return
    vf, im = (x[-expected:].reshape(len(levels), per_step) for x in (vf, im))
    print("  largest spread of E within a step: %.2f mV (a few tenths = the steps line up)"
          % (1000 * np.max(np.ptp(vf[:, 1:], axis=1))))
    late = im[:, -per_step // 5:].mean(axis=1)
    print("    E set       E read      whole step    last 20%")
    for k, level in enumerate(levels):
        print("    %+.4f V  %+.4f V  %+.4f uA  %+.4f uA"
              % (level, vf[k].mean(), 1e6 * im[k].mean(), 1e6 * late[k]))
    print("  step to %+.2f V, uA every 0.5 s:" % levels[5],
          " ".join("%.3f" % (1e6 * i) for i in im[5, ::5]))
    e = np.array(levels)
    print("  RESULT, whole step:", verdict(capacitive_current(e, im.mean(axis=1))))
    print("  RESULT, last 20% only (what a CV reads today):",
          verdict(capacitive_current(e, late)))


def try_each():
    """Every attempt in its own process, until one averages the whole step."""
    for k, (change, when) in enumerate(ATTEMPTS):
        print("\nAttempt %d: %s, once the signal is %s" % (k + 1, change.__name__, when))
        child = subprocess.Popen([sys.executable, __file__, "--attempt", str(k)],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 universal_newlines=True)
        worked = False
        for line in child.stdout:
            print(line, end="")
            worked = worked or WHOLE in line
        code = child.wait()
        if code:
            print("  Python CRASHED or failed (exit code %d): is the cell light off?" % code)
        if worked:
            print("\nThis one works; the rest are not needed.")
            return
        time.sleep(5)      # let the instrument be released before the next process
    print("\nNone of them averaged the whole step.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--modes", action="store_true",
                        help="try each way of averaging the whole step")
    parser.add_argument("--step", type=float, default=1000 * STEP,
                        help="staircase step, mV (default %(default)g)")
    parser.add_argument("--oversample", action="store_true",
                        help="100 readings in each 10 mV step, averaged here")
    parser.add_argument("--attempt", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.modes:
        try_each()
        return
    try:
        import toolkitpy as tkp
    except ImportError as exc:
        raise SystemExit("toolkitpy is not importable: %s (SpecEchem32?)" % exc)
    from spec_echem.potentiostat import initialize_pstat

    tkp.toolkitpy_init("spec-echem-cv-sampling")
    try:
        pstat = tkp.Pstat("PSTAT")
        pstat.set_ctrl_mode(tkp.PSTATMODE)
        initialize_pstat(pstat, current_range=6.0e-6, sample_period_s=READ_S if args.oversample
                         else args.step / 1000.0 / RATE)
        if args.oversample:
            print("The CV with many readings in each step:")
            run_oversampled(tkp, pstat)
        elif args.attempt is None:
            print("As spec-echem runs a CV today, %g mV steps:" % args.step)
            run_cv(tkp, pstat, step=args.step / 1000.0)
        else:
            run_cv(tkp, pstat, *ATTEMPTS[args.attempt])
    finally:
        tkp.toolkitpy_close()
    print("  Done; the cell is off.")


if __name__ == "__main__":
    main()
