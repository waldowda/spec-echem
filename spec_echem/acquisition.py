"""
Hardware acquisition loop for Avantes spectrometer.
No Qt imports. No vendor SDK imports — spec is injected.
"""
import logging
import time

logger = logging.getLogger(__name__)


# What one spectrum costs BEYOND integration x scan averages: the USB round trip
# to fetch it, plus the per-spectrum work in the loop below (on_tick pumps the
# potentiostat, which is itself an instrument call).
#
# MEASURED 2026-09-04 on the Metrohm rig (AvaSpec-ULS2048L, 2.6439 ms integration):
# free-running measure() cost 8.5 / 23.1 / 36.2 / 62.9 / 142.7 ms at 1 / 5 / 10 /
# 20 / 50 averages — i.e. a FLAT ~10 ms above integration x averages, not a
# proportional one. In-run, a CV segment asking for 10 ms achieved 29.9 ms, so the
# loop's own per-spectrum work adds roughly another 20 ms. 30 ms is that total,
# rounded to one conservative number.
#
# It exists so the warning below is honest. Nothing paces on it and no timing
# depends on it — the acquisition loop is unchanged.
SPECTRUM_OVERHEAD_S = 0.030

# What polling the potentiostat costs per spectrum, by potentiostat_mode.
#
# MEASURED for the Autolab 2026-09-09 (examples/bench_ei_sampling_report.txt):
# Sampler.Sample() is 25.0 ms and each latch read is 5.0 ms -- the reads are NOT free,
# because Ei's scalars are a latch and touching one is a round trip. pump() does a
# sample plus five reads, so ~50 ms, which is HALF a 100 ms slot.
#
# OBSERVED in a real run 2026-09-16 (20260916_test1): 1.1 ms x 20 averages into a
# 100 ms slot ran at a mean of 103.9-106.0 ms across all five chrono segments. The
# arithmetic closes -- the logs put EDGE -> spectrum 0 at 56 ms, and 56 + 50 is ~106 --
# and before this constant existed the advisory reported 52 ms against that slot and
# called it comfortable.
#
# The Gamry path polls its own curve rather than a latch and has never been measured,
# so it is left at zero rather than guessed at: a wrong number here would be worse than
# a missing one, because it would be quoted to the user as though it were known.
POTENTIOSTAT_POLL_S = {
    "autolab": 0.050,
    "python": 0.0,
    "external": 0.0,
}


def potentiostat_poll_seconds(potentiostat_mode):
    """Per-spectrum cost of polling this potentiostat, in seconds. 0 if unknown.

    In Ei mode this is not a side job -- pump() IS the echem acquisition -- so it
    belongs in any budget that claims to say whether a grid fits.
    """
    if not potentiostat_mode:
        return 0.0
    return POTENTIOSTAT_POLL_S.get(str(potentiostat_mode).strip().lower(), 0.0)


def spectrum_cost_seconds(integration_ms, scan_averages, potentiostat_mode=None):
    """What one loop iteration really costs: integration x averages, plus overhead,
    plus whatever polling the potentiostat costs.

    The number that has to fit inside a segment's delta_time. Pure arithmetic so the
    GUI can call it from its spin boxes, before any hardware exists.

    `potentiostat_mode` is optional and defaults to charging nothing, which is what
    this function did before it existed -- but omitting it on a rig that polls a
    potentiostat UNDERSTATES the cost by ~50 ms, which was enough to approve a grid
    that could not hold. See POTENTIOSTAT_POLL_S.
    """
    return ((float(integration_ms) * int(scan_averages)) / 1000.0
            + SPECTRUM_OVERHEAD_S
            + potentiostat_poll_seconds(potentiostat_mode))


def suggest_scan_averages(integration_ms, delta_time, potentiostat_mode=None):
    """The largest scan-averages count that still fits inside delta_time.

    Returns 0 when even a single average cannot fit — then the integration time
    or the slot itself has to change, and no averaging choice rescues it.

    Takes the potentiostat's polling cost out of the room available, for the same
    reason spectrum_cost_seconds adds it: a suggestion that ignores half the budget
    is a suggestion that does not fit.
    """
    room = (float(delta_time) - SPECTRUM_OVERHEAD_S
            - potentiostat_poll_seconds(potentiostat_mode))
    if float(integration_ms) <= 0 or room <= 0:
        return 0
    return max(0, int(room * 1000.0 // float(integration_ms)))


def next_deadline(anchor, index, delta_time, measure_cost):
    """Host time at which measurement `index + 1` must START to LAND on the grid.

    Absolute, not relative: every deadline is computed from the one anchor, so a
    slow measurement is absorbed rather than pushing everything after it back.
    Subtracting `measure_cost` schedules the *completion* — a spectrum's recorded
    timestamp is written when the scan lands, not when it was asked for.

    Replaces a per-iteration "wait delta_time from the top of this pass", which
    added each measurement's own duration to the period. MEASURED 2026-09-04:
    that ran at 100.5-101.3 ms against a 100 ms target and put the optical series
    303 ms behind a 30 s hold whose Autolab clock was exact (0.000-29.900 s), with
    the error growing linearly — 54 ms a quarter in, 105 ms at half, 303 ms at the
    end. Over a 10-minute segment it would be seconds.
    """
    return anchor + (index + 1) * delta_time - measure_cost


def _warn_if_cadence_unachievable(spec, delta_time, num_points):
    """Say so when one spectrum takes longer than the gap between spectra.

    The loop below only paces DOWN to delta_time; when a measurement is slower it
    simply runs slower, silently. The result is not just a slow run — the spectra
    land further apart than requested, so the segment outlives the electrochemistry
    and the later spectra record a cell that has already stopped. The file looks
    completely normal.

    Invisible on the original rig (0.088 ms x 200 averages + overhead = ~48 ms,
    well inside a 100 ms delta_time). A detector with a ~1 ms integration floor
    makes the same 200 averages take ~530 ms, and the arithmetic inverts.

    Counts SPECTRUM_OVERHEAD_S, without which this stays silent through exactly the
    case it exists to catch: 2026-09-04, a CV segment asked for 10 ms and got
    29.9 ms, because integration x averages was only 2.6 ms and the rest was
    overhead. Two thirds of that file recorded a cell that had already stopped.
    """
    try:
        per_spectrum = float(spec.per_spectrum_seconds()) + SPECTRUM_OVERHEAD_S
    except Exception:  # noqa: BLE001 — a diagnostic must never stop a run
        return
    if per_spectrum <= 0 or per_spectrum < delta_time:
        return

    advice = "Reduce scan averages or the integration time."
    try:
        integration_ms, averages = spec.integration_and_averages()
        fits = suggest_scan_averages(integration_ms, delta_time)
        if fits >= 1:
            advice = (f"About {fits} scan averages would fit here "
                      f"(currently {averages}).")
        else:
            advice = (f"Even 1 scan average does not fit at {integration_ms:.4g} ms "
                      f"integration — lengthen the step instead (a coarser CV step "
                      f"or a longer delta time).")
    except Exception:  # noqa: BLE001 — advice is optional, the warning is not
        pass

    logger.warning(
        "Spectra cannot keep the requested cadence: one spectrum takes %.0f ms "
        "(integration x scan averages + ~%.0f ms overhead) but delta_time is "
        "%.0f ms. They will be collected every ~%.0f ms instead, so this segment "
        "takes ~%.0f s rather than ~%.0f s and its later spectra may fall after "
        "the electrochemistry has finished. %s",
        per_spectrum * 1000, SPECTRUM_OVERHEAD_S * 1000, delta_time * 1000,
        per_spectrum * 1000, per_spectrum * num_points, delta_time * num_points,
        advice)




# How long the spectrometer may sit armed after the potentiostat was told to fire
# before the run says so. Python-driven modes only (External passes no on_armed):
# there the edge follows the arming within ~1 s on both rigs, while in External a
# person starts the sequence and minutes of waiting are normal.
NO_TRIGGER_WARN_S = 10.0


# How far past its planned end a GITT pulse timed by Python (the Autolab) may run
# while the loop waits on the spectrometer, beyond a few exposures, before the wait
# is cut and the run stopped. A normal spectrum overruns by one exposure at most.
GITT_PULSE_GRACE_S = 1.0


class _PulseGuard:
    """The abort event spec.measure() polls, also SET once a Python-timed GITT pulse
    is overdue by more than `grace` s: the wait for a spectrum (a missing trigger, a
    stalled detector) must not leave a galvanostat driving the pulse unwatched."""

    def __init__(self, abort_event, overdue, grace):
        self.abort_event, self.overdue, self.grace = abort_event, overdue, grace
        self.tripped = False

    def is_set(self):
        if self.abort_event is not None and self.abort_event.is_set():
            return True
        if self.overdue() > self.grace:
            self.tripped = True
        return self.tripped


def _armed_with_watchdog(on_armed):
    """(on_armed wrapped to start a watchdog, a function that stops it).

    2026-10-09: an Interface 1010E ran a whole CV while the Avantes waited for an
    edge that went out on the 1010E's digital output -- the trigger cable was on the
    Reference 600 -- and the GUI sat at 'Collecting' saying nothing. A warning, not
    a stop: the user may be about to fix the cable, and Abort is theirs.
    """
    if on_armed is None:
        return None, lambda: None
    import threading
    from spec_echem.logging_config import get_run_logger

    def warn():
        get_run_logger().warning(
            "No trigger after %.0f s: the spectrometer is armed and waiting for the "
            "potentiostat's trigger edge, and none has arrived. Is the trigger cable "
            "connected to the potentiostat driving this run? Abort to stop.",
            NO_TRIGGER_WARN_S)

    timer = threading.Timer(NO_TRIGGER_WARN_S, warn)
    timer.daemon = True

    def armed():
        try:
            on_armed()
        finally:
            timer.start()
    return armed, timer.cancel


def acquire_segment(spec, num_echem_points, delta_time=0.100, trigger=False,
                    abort_event=None, on_armed=None, on_tick=None,
                    on_first_spectrum=None):
    """
    Collect a segment of spectra from the spectrometer.

    Args:
        spec: AvantesSpectrometer instance
        num_echem_points: Number of spectra to collect
        delta_time: Target seconds between spectrum acquisitions
        trigger: If True, wait for hardware trigger on first measurement
        abort_event: threading.Event — if set, stops acquisition immediately
        on_first_spectrum: optional callable, given time.perf_counter() at the
            instant spectrum 0 LANDED. The potentiostat marks the trigger edge on
            the same clock, so the difference answers whether the spectrometer
            really waited for that edge or was already holding data. Nothing else
            in the system relates the Avantes device clock to Python's.
        on_armed: optional callable passed into measure() for spectrum 0, so it
            fires from INSIDE measure() — right after AVS_Measure() has armed the
            device and before it polls. In Python-controlled mode this raises
            DIGOUT0 + starts the Gamry, so the edge lands while the spectrometer
            is waiting (an edge fired before AVS_Measure() is missed — see
            examples/diag_trigger_timing.py). None in external mode → no-op.
        on_tick: optional callable invoked once per spectrum, in the idle gap
            after each measurement. In Python mode this pumps the Gamry curve
            (curve.running()) so the framework accumulates its data DURING the
            run — without it, acq_data() comes back empty (the curve is only
            serviced on this, the curve-owning, thread). Same-thread by design:
            no second thread, so it can't contend with the spectrometer timing.
            None in external mode → no-op.

    Returns:
        (spectra, timestamps): spectra is list of 1D arrays, timestamps are
        Avantes SDK timestamps converted to seconds
    """
    _warn_if_cadence_unachievable(spec, delta_time, num_echem_points)

    trigger_mode = 1 if trigger else 0
    spec.set_trigger_mode(trigger_mode)

    spectra = []
    timestamps = []

    # The schedule is anchored on spectrum 0, once the trigger has actually fired
    # (below) — NOT on the top of each pass. Anchoring per pass had two costs, both
    # MEASURED on the Metrohm rig 2026-09-04 and both invisible in a file that looks
    # normal:
    #   * spectrum 1 arrived one measurement after spectrum 0 instead of one
    #     delta_time (37-72 ms against a 100 ms target), because the pass began
    #     BEFORE measure() blocked ~6 s waiting for the trigger, so its wait was
    #     already satisfied;
    #   * the period was delta_time PLUS each measurement's own duration, so the
    #     optical series drifted +303 ms over a 30 s hold and kept going.
    anchor = None
    # What one measurement costs, so a scan is started early enough to LAND on the
    # grid. Estimated before the first one, then measured from the real thing.
    try:
        measure_cost = float(spec.per_spectrum_seconds()) + SPECTRUM_OVERHEAD_S
    except Exception:  # noqa: BLE001 — a spectrometer that cannot say still runs
        measure_cost = 0.0

    armed0, stop_watchdog = _armed_with_watchdog(on_armed)
    for j in range(num_echem_points):
        if abort_event is not None and abort_event.is_set():
            break

        started = time.time_ns() / 1e9
        # Fire the trigger (on_armed) only for spectrum 0, from inside measure()
        # so the DIGOUT0 edge lands after AVS_Measure() has armed the device.
        try:
            result = spec.measure(abort_event, armed0 if j == 0 else None)
        finally:
            if j == 0:
                stop_watchdog()
        if result is None:  # aborted while waiting for the trigger / data
            break
        finished = time.time_ns() / 1e9
        timestamp_av, data = result
        pretime = timestamp_av / 1e5  # Avantes units to seconds
        spectra.append(data)
        timestamps.append(pretime)

        if j == 0 and on_first_spectrum is not None:
            on_first_spectrum(time.perf_counter())
        if j == 0:
            spec.set_trigger_mode(0)  # disable trigger after first measurement fires
            # Anchor here: spectrum 0 has landed, so this instant is the trigger plus
            # one measurement — the same relationship every later spectrum will have
            # to its own slot. Anchoring before the trigger wait is what made
            # spectrum 1 early.
            anchor = finished
        else:
            # Refine from the real thing; it drifts with integration time, averaging
            # and USB latency, and only the most recent value is relevant.
            measure_cost = finished - started

        if on_tick is not None:
            on_tick()  # pump the Gamry curve so its data accumulates during the run

        deadline = next_deadline(anchor, j, delta_time, measure_cost)
        while True:
            if abort_event is not None and abort_event.is_set():
                break
            now = time.time_ns() / 1e9
            if now >= deadline:
                break  # already late (see the cadence warning) — go straight on
            time.sleep(min(0.5e-3, deadline - now))

    return spectra, timestamps


def acquire_pitt(spec, pot, plan, settings, trigger=True, abort_event=None,
                 stop_event=None, clock=time.monotonic, sleep=time.sleep,
                 on_step=None, on_step_done=None, record=None,
                 display_timeout_s=5.0, kind="pitt"):
    """Run a whole PITT staircase as ONE continuous waveform. -> PittRecord

    `kind="gitt"` runs a GITT (spec_echem/gitt.py) through the same loop: the plan
    is GittSteps, each step ends by its GittStepEnd, spectra follow
    gitt_spectrum_due, and the driver is told each step through gitt_prepare(step)
    and gitt_next(step) in place of a potential. A step ending END_E_LIMIT ends the
    run, as Stop does, keeping everything collected.

    A PITT with the impedance box ticked (`pitt_eis_enabled`, spec_echem/ereis.py)
    sweeps impedance on the steps ereis_sweep_steps names: once such a step's hold
    has ended normally, a frequency sweep runs at the same potential with the cell
    on -- the driver's ereis_sweep_start(step), polled through ereis_poll() (new
    impedance points) and ereis_sweep_done(). Spectra carry on at the slow rate
    through the sweep; the current is not sampled, since the instrument is busy
    measuring impedance. Stop lets the frequency in hand finish (ereis_sweep_cancel)
    and ends the run there; Abort ends it at once. The driver then starts with
    ereis_prepare(v) in place of pitt_prepare(v).

    A loop of its own rather than acquire_segment with options. That loop pumps the
    potentiostat once per SPECTRUM, and in Ei mode the pump IS the electrochemistry
    -- so slowing the spectra to one a second through a long hold would slow the
    current sampling with them, too coarse to integrate dQ or to see the cutoff.
    Here the loop ticks at chrono_delta_time and samples the current on EVERY tick;
    a spectrum is taken only on the ticks where one is due (pitt.spectrum_due).

    The cell is never switched off between steps -- the reason a staircase is not
    built from separate segments -- and is always switched off at the end, however
    the loop ends. A step ends by its StepEnd rule, by Stop or by Abort; Stop and
    Abort keep everything collected so far, the interrupted step included.

    `pot` provides five things: pitt_prepare(v), fire(), pitt_sample() ->
    (t, potential, current), pitt_set_potential(v) and pitt_end(). `clock` and
    `sleep` are injectable so a test can run an hour-long staircase in milliseconds.

    `on_step_done(step_row)` is called when a step that is not the last has ended,
    with its row of record.steps. It may return a `ready()` callable: the loop then
    HOLDS the setpoint until ready() is true (at most `display_timeout_s`) before the
    next step, so the GUI can draw that step's spectra while nothing is being timed --
    a staircase can run for hours, and drawing mid-step is what opened 260-463 ms
    spectra gaps on 2026-09-25. The CURRENT keeps being sampled on every tick through
    the hold (no spectra), labelled with the step just ended, so the step's charge
    has no gap in it; the hold is recorded as the row's `display_wait_s`. Its
    `hold_s` stays the time the end rule fired. `record`, when given, is filled in
    place, so another thread can read the samples as they arrive.
    """
    from spec_echem.ereis import (SWEEP_ABORTED, SWEEP_COMPLETE, SWEEP_ERROR,
                                  SWEEP_STOPPED, ereis_sweep_steps)
    from spec_echem.gitt import END_E_LIMIT, gitt_spectrum_due, gitt_step_end_for
    from spec_echem.pitt import (END_ABORTED, END_ERROR, END_STOPPED, PittRecord,
                                 spectrum_due, step_end_for)

    record = record if record is not None else PittRecord()
    if not plan:
        return record
    delta = float(settings["chrono_delta_time"])
    # One count of the potentiostat's current range, when its driver can say. Below
    # it no cutoff can be expressed (see StepEnd.resolution).
    resolution = getattr(pot, "current_resolution_a", lambda: None)()
    sweeps = set()                     # PITT steps with an impedance sweep
    if kind == "gitt":
        fast_s = float(settings["gitt_fast_s"])
        slow_s = float(settings["gitt_slow_interval_s"])
        end_for = gitt_step_end_for
        prepare, advance = pot.gitt_prepare, pot.gitt_next
        # The instrument's own potential stop (the Gamry's CiivCurve), when it has
        # one: it ends the run even if no sample beyond the window reached the loop.
        halted = getattr(pot, "gitt_e_stopped", lambda: False)

        def due(step, t_in, t_last):
            return gitt_spectrum_due(step, t_in, t_last, delta, fast_s, slow_s)
    else:
        fast_s = float(settings["pitt_fast_s"])
        slow_s = float(settings["pitt_slow_interval_s"])
        end_for = step_end_for
        sweeps = ereis_sweep_steps(settings, plan)

        def halted():
            return False

        def prepare(step):
            if sweeps:
                pot.ereis_prepare(step.potential)
            else:
                pot.pitt_prepare(step.potential)

        def advance(step):
            pot.pitt_set_potential(step.potential)

        def due(step, t_in, t_last):
            return spectrum_due(t_in, t_last, delta, fast_s, slow_s)

    def _cut(flag):
        return flag is not None and flag.is_set()

    def _sweep(k, step):
        """Step k's impedance sweep at its hold potential, cell on. Spectra
        carry on at the slow rate; the current is not sampled. -> SWEEP_*

        An exception (a failed range restore, a lost instrument) still records what
        the sweep collected, marked SWEEP_ERROR, before it propagates."""
        t0 = clock()
        try:
            end = _sweep_loop(k, step)
        except Exception:
            _sweep_row(k, t0, SWEEP_ERROR)
            raise
        _sweep_row(k, t0, end)
        return end

    def _sweep_loop(k, step):
        nonlocal tick, last_spectrum
        end = SWEEP_COMPLETE
        cancelled = False
        pot.ereis_sweep_start(step)
        while True:
            for point in pot.ereis_poll():
                record.impedance.append(dict(point, step=k))
            if pot.ereis_sweep_done():
                break
            if _cut(abort_event):
                end = SWEEP_ABORTED
                break
            if _cut(stop_event) and not cancelled:
                pot.ereis_sweep_cancel()       # the frequency in hand finishes
                cancelled, end = True, SWEEP_STOPPED
            t_in = clock() - step_start
            if last_spectrum is None or t_in - last_spectrum >= slow_s - 0.5 * delta:
                result = spec.measure(abort_event, None)
                if result is None:            # abort arrived during the exposure
                    end = SWEEP_ABORTED
                    break
                timestamp_av, data = result
                record.spectra.append(data)
                record.timestamps.append(timestamp_av / 1e5)
                record.spectrum_step.append(k)
                last_spectrum = t_in
            tick += 1
            deadline = anchor + tick * delta
            while not _cut(abort_event):
                remaining = deadline - clock()
                if remaining <= 0:
                    break
                sleep(min(0.5e-3, remaining))
        for point in pot.ereis_poll():
            record.impedance.append(dict(point, step=k))
        return end

    def _sweep_row(k, t0, end):
        row = record.steps[-1]
        row["sweep_s"] = float(clock() - t0)
        row["sweep_end"] = end
        row["n_freq"] = sum(1 for p in record.impedance
                            if p["step"] == k and p.get("ok"))
        row["n_spectra"] = sum(1 for j in record.spectrum_step if j == k)

    overdue = getattr(pot, "gitt_pulse_overdue_s", None) if kind == "gitt" else None
    grace = GITT_PULSE_GRACE_S + 3e-3 * float(settings.get("integration_time_ms", 0)) \
        * int(settings.get("scan_averages", 1))

    def measure(on_armed):
        """spec.measure(); for a Python-timed GITT pulse, bounded by _PulseGuard."""
        if overdue is None:
            return spec.measure(abort_event, on_armed)
        guard = _PulseGuard(abort_event, overdue, grace)
        result = spec.measure(guard, on_armed)
        if result is None and guard.tripped:
            raise RuntimeError(
                "No spectrum came back while a GITT pulse was on, and the pulse is "
                "%.1f s past its end, so it was cut and the run stopped (cell off). "
                "Is the trigger reaching the spectrometer?" % overdue())
        return result

    tick = 0
    anchor = step_start = last_spectrum = None
    k = step = rule = None
    try:
        # Inside the try, so a setup that fails part-way still reaches pitt_end().
        prepare(plan[0])
        # Spectrum 0 is triggered exactly as a segment's is: fire() switches the cell
        # on and raises the edge from INSIDE measure(), after the detector is armed.
        spec.set_trigger_mode(1 if trigger else 0)
        armed0, stop_watchdog = _armed_with_watchdog(pot.fire)
        try:
            result = measure(armed0)
        finally:
            stop_watchdog()
            spec.set_trigger_mode(0)           # also when the pulse guard cut it
        if result is None:
            return record                      # aborted before anything ran
        if kind == "gitt" and hasattr(pot, "gitt_begin"):
            # A Python-timed GITT (the Autolab) sat at 0 A until now: spectrum 0 is
            # back, so the trigger works, and the first pulse may start.
            pot.gitt_begin()
        k = 0
        step = plan[0]
        step_start = anchor = clock()
        rule = end_for(step, settings, resolution)
        timestamp_av, data = result
        record.spectra.append(data)
        record.timestamps.append(timestamp_av / 1e5)
        record.spectrum_step.append(0)
        last_spectrum = 0.0
        if on_step is not None:
            on_step(0, step)

        tick = 0
        while True:
            t_pot, v, i = pot.pitt_sample()
            now = clock()
            record.echem_time.append(float(t_pot))
            record.echem_t_in_step.append(now - step_start)
            record.echem_potential.append(float(v))
            record.echem_current.append(float(i))
            record.echem_step.append(k)

            reason = rule.feed(now - step_start, i, v)
            if reason is None and halted():
                reason = END_E_LIMIT
            if _cut(abort_event):
                reason = END_ABORTED
            elif reason is None and _cut(stop_event):
                reason = END_STOPPED

            if reason is not None:
                record.close_step(step, step_start, now, reason, rule.peak,
                                  rule.unresolved, rule)
                if reason in (END_ABORTED, END_STOPPED, END_E_LIMIT):
                    break
                if k in sweeps and _sweep(k, step) != SWEEP_COMPLETE:
                    break
                if k == len(plan) - 1:
                    record.completed = True
                    break
                ready = on_step_done(record.steps[-1]) if on_step_done else None
                if ready is not None:
                    t_wait = clock()
                    while (not ready() and not _cut(abort_event)
                           and clock() - t_wait < display_timeout_s):
                        tick += 1
                        deadline = anchor + tick * delta
                        while not _cut(abort_event):
                            remaining = deadline - clock()
                            if remaining <= 0:
                                break
                            sleep(min(0.5e-3, remaining))
                        t_pot, v, i = pot.pitt_sample()
                        record.echem_time.append(float(t_pot))
                        record.echem_t_in_step.append(clock() - step_start)
                        record.echem_potential.append(float(v))
                        record.echem_current.append(float(i))
                        record.echem_step.append(k)
                    record.steps[-1]["display_wait_s"] = float(clock() - t_wait)
                    record.steps[-1]["n_echem"] = sum(
                        1 for j in record.echem_step if j == k)
                    # Stop or Abort during the hold: the step is complete, so end
                    # here rather than step the cell to a potential nobody wants.
                    if _cut(abort_event) or _cut(stop_event):
                        break
                # Moved to the new step only once the instrument took it: a failed
                # change must not leave the error handler closing a step that never
                # started, with the last one's clock and peak.
                advance(plan[k + 1])
                k += 1
                step = plan[k]
                step_start = clock()
                rule = end_for(step, settings, resolution)
                last_spectrum = None
                if on_step is not None:
                    on_step(k, step)
                # Straight back to the top: the next CURRENT sample comes first, with
                # no spectrum and no tick wait in between. dQ is integrated from the
                # samples, so everything before the first one is lost -- 1 - exp(-t/tau)
                # of the step's charge. Sampling first holds that to one sample's
                # cost (~50 ms in Ei mode, ~5% at tau = 1 s); waiting out a spectrum
                # and the tick first made it ~0.1 s, ~10%. The step's first spectrum
                # follows on that next pass, since it is always due.
                continue

            t_in = clock() - step_start
            if due(step, t_in, last_spectrum):
                result = measure(None)
                if result is None:            # abort arrived during the exposure
                    record.close_step(step, step_start, clock(), END_ABORTED, rule.peak,
                                      None if rule.unresolved is None else False,
                                      rule=rule)
                    break
                timestamp_av, data = result
                record.spectra.append(data)
                record.timestamps.append(timestamp_av / 1e5)
                record.spectrum_step.append(k)
                last_spectrum = t_in

            # Ticks on an absolute grid from spectrum 0, like acquire_segment, so a
            # slow tick is absorbed rather than pushing every later one back.
            tick += 1
            deadline = anchor + tick * delta
            while not _cut(abort_event):
                remaining = deadline - clock()
                if remaining <= 0:
                    break
                sleep(min(0.5e-3, remaining))
    except Exception as exc:
        # The step in hand is closed as END_ERROR so everything before it can still
        # be written (the caller saves, then re-raises): an error must not cost the
        # completed steps of an hours-long staircase, any more than Stop does.
        record.error = "%s: %s" % (type(exc).__name__, exc)
        if step_start is not None and not (record.steps
                                           and record.steps[-1]["index"] == k):
            record.close_step(step, step_start, clock(), END_ERROR, rule.peak,
                              None if rule.unresolved is None else False, rule=rule)
        raise
    finally:
        pot.pitt_end()                         # cell OFF, however the loop ended
    return record
