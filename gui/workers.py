"""
Acquisition worker — Qt thread wrapper around the Qt-free experiment core.

Pattern: worker-object moved to a QThread (NOT a QThread subclass). The worker
emits signals carrying only plain data (str, ints, numpy/pandas objects) — never
widgets — so the GUI thread can update safely. Stop and Abort are threading.Events:
    - Stop  : checked between segments; the current segment finishes and is saved.
    - Abort : checked between segments AND inside the measure poll loop; the
              current segment is abandoned with no file written.
"""
import logging
import threading
import time

from qtpy.QtCore import QObject, Signal

from spec_echem.data import segment_potential_text
from spec_echem.data import DATA_TYPE_GITT, DATA_TYPE_PITT
from spec_echem.experiment import (run_gitt_segment, run_one_segment,
                                   run_pitt_segment)
from spec_echem.pitt import PittRecord
from spec_echem.potentiostat import ConfigurationError
from spec_echem.logging_config import get_run_logger

# Longest the worker waits for the GUI to finish drawing a segment before starting the
# next one. The wait normally ends in well under 1 s; this only bounds a GUI that
# never answers, so a display fault can delay a run but never hang it.
GUI_SETTLE_TIMEOUT_S = 5.0


class QtLogHandler(logging.Handler):
    """
    Bridges logging records to a Qt signal so the GUI status pane mirrors the
    log. Lives here (not in logging_config) to keep the core Qt-free. The sink
    is a bound Qt signal's emit, which is thread-safe across the worker thread.
    """

    def __init__(self, emit_func, level=logging.INFO):
        super().__init__(level)
        self._emit = emit_func
        self.setFormatter(logging.Formatter("%(message)s"))

    def emit(self, record):
        self._emit(self.format(record))


class AcquisitionWorker(QObject):
    segment_started = Signal(str, int, int)   # label, index (1-based), total
    segment_done = Signal(str, object)        # label, absorbance DataFrame
    status = Signal(str)
    finished = Signal(str)                    # 'done' | 'stopped' | 'aborted' | 'error'

    def __init__(self, spec, segments, dark, ref, wavelengths, data_root, added_path,
                 potentiostat=None, settings=None):
        super().__init__()
        self.spec = spec
        # The run's own settings, for anything run_one_segment needs that is not a
        # segment property -- which formats to write, in particular. External mode
        # has no potentiostat to carry them.
        self.settings = settings or {}
        self.segments = segments
        self.dark = dark
        self.ref = ref
        self.wavelengths = wavelengths
        self.data_root = data_root
        self.added_path = added_path
        self.potentiostat = potentiostat
        self.stop_event = threading.Event()
        self.abort_event = threading.Event()
        # Set by the GUI once it has finished drawing a completed segment.
        self.gui_idle = threading.Event()
        # The running PITT or GITT samples, filled in place, for the live plot.
        self.pitt_record = None

    def request_stop(self):
        self.stop_event.set()

    def request_abort(self):
        self.abort_event.set()
        if self.potentiostat is not None:
            self.potentiostat.stop()

    def _wait_for_gui(self, logger):
        """Hold the next segment until the GUI has drawn the one just finished.

        MEASURED 2026-09-25 (`20260925_test4`): drawing a finished segment on the GUI
        thread overlapped the NEXT segment's first ~2 s and left 260-463 ms gaps in its
        spectra, because the draw and the acquisition take turns on the GIL. Those
        first seconds are the doping transient. Waiting here moves that cost into
        the gap between segments, where the cell is already off.

        Only for python_paced drivers; in External mode the sequence file keeps its
        own clock and a pause would miss its trigger. Abort and Stop both end the
        wait at once: the run is ending either way, and a display that has wedged
        must not make the button the user is pressing feel dead for 5 s.
        """
        t0 = time.perf_counter()
        deadline = t0 + GUI_SETTLE_TIMEOUT_S
        while not self.gui_idle.wait(0.02):
            if self.abort_event.is_set() or self.stop_event.is_set():
                return
            if time.perf_counter() > deadline:
                logger.warning(
                    "The display was still busy %.1f s after the last segment; "
                    "starting the next one anyway. Its first spectra may be "
                    "unevenly spaced.", GUI_SETTLE_TIMEOUT_S)
                return
        logger.info("Waited %.0f ms for the display before the next segment (cell off).",
                    (time.perf_counter() - t0) * 1000.0)

    def run(self):
        logger = get_run_logger()
        ui_handler = QtLogHandler(self.status.emit)
        logger.addHandler(ui_handler)
        reason = "done"
        try:
            if self.potentiostat is not None:
                self.potentiostat.open()
            total = len(self.segments)
            logger.info("Run started: %d segments.", total)
            for i, seg in enumerate(self.segments):
                if self.abort_event.is_set():
                    reason = "aborted"
                    break
                if self.stop_event.is_set():
                    reason = "stopped"
                    break

                self.segment_started.emit(seg.label, i + 1, total)
                # Logged BEFORE run_one_segment, which does the Gamry setup first and
                # only then arms — so this states intent, not that arming has happened.
                logger.info("Starting %s (%d/%d) — potentiostat setup, then arm and "
                            "wait for trigger", seg.label, i + 1, total)
                # The potential the driver is about to apply, from the SAME function
                # it uses -- requested, since the log never said what each step was
                # held at. External mode has no driver settings: the .GSequence sets
                # the potentials there, so the log says that instead of guessing.
                pot_settings = getattr(self.potentiostat, "settings", None)
                if seg.data_type == DATA_TYPE_PITT:
                    ps = self.settings
                    logger.info("PITT: %d steps, %+.3f to %+.3f V in %g mV%s%s",
                                seg.num_points, ps["pitt_start_v"], ps["pitt_stop_v"],
                                ps["pitt_step_mv"],
                                ", and back" if ps.get("pitt_return") else "",
                                ", then dedope" if ps.get("pitt_end_dedope") else "")
                    if ps.get("pitt_eis_enabled"):
                        logger.info("PITT impedance: every %d potential(s), %g Hz to "
                                    "%g Hz, %d per decade, %g mV AC",
                                    int(ps["pitt_eis_every_n"]), ps["pitt_eis_f_high_hz"],
                                    ps["pitt_eis_f_low_hz"],
                                    ps["pitt_eis_points_per_decade"], ps["pitt_eis_vac_mv"])
                elif seg.data_type == DATA_TYPE_GITT:
                    gs = self.settings
                    logger.info("GITT: %d steps, %+g \u00b5A for %g s then %g s at 0 A, "
                                "window %+.3f to %+.3f V", seg.num_points,
                                gs["gitt_current_ua"], gs["gitt_pulse_s"],
                                gs["gitt_relax_s"], gs["gitt_e_min_v"],
                                gs["gitt_e_max_v"])
                elif pot_settings:
                    text = segment_potential_text(pot_settings, seg.data_type,
                                                  seg.run_number)
                    logger.info("%s potential: %s", seg.label, text or "not defined")
                else:
                    logger.info("%s potential: set by the Gamry sequence (external "
                                "mode)", seg.label)
                logger.debug("%s: %d points @ %.4gs, trigger=%s",
                             seg.label, seg.num_points, seg.delta_time, seg.trigger)

                if seg.data_type in (DATA_TYPE_PITT, DATA_TYPE_GITT):
                    # One waveform, many steps, and possibly hours long, so each
                    # step is shown as it ENDS -- never mid-step: drawing on the GUI
                    # thread then is what opened 260-463 ms spectra gaps on
                    # 2026-09-25. The staircase holds the setpoint, still sampling
                    # current, until the drawing is done (acquire_pitt), so the
                    # draw lands where nothing is being timed. The last step is
                    # emitted after the staircase, like any segment.
                    shown = set()

                    def show_step(label, absorb_df):
                        shown.add(label)
                        self.gui_idle.clear()
                        self.segment_done.emit(label, absorb_df)
                        return self.gui_idle.is_set

                    self.pitt_record = PittRecord()
                    run_steps = (run_gitt_segment if seg.data_type == DATA_TYPE_GITT
                                 else run_pitt_segment)
                    steps, path, _record = run_steps(
                        self.spec, seg, self.dark, self.ref, self.wavelengths,
                        self.data_root, self.added_path, self.settings,
                        self.potentiostat, self.abort_event, self.stop_event,
                        on_step_result=show_step, record=self.pitt_record)
                    for label, absorb_df in steps:
                        if label in shown:
                            continue
                        self.gui_idle.clear()
                        self.segment_done.emit(label, absorb_df)
                    logger.info("%s complete: %d steps -> %s", seg.label, len(steps),
                                path.name if path is not None else "NOT SAVED")
                    # A lost device first: an Abort that a slow impedance point
                    # outlasted leaves the cell maybe ON, and must not end the run
                    # under the ordinary "aborted" banner.
                    if getattr(self.potentiostat, "device_lost", lambda: False)():
                        logger.error(
                            "Stopping the run: the potentiostat was lost (or did not "
                            "stop) during '%s'. Every step up to then is written.",
                            seg.label)
                        reason = "error"
                        break
                    # Kept either way; the run still ends as the user asked it to.
                    if self.abort_event.is_set():
                        reason = "aborted"
                        break
                    if self.stop_event.is_set():
                        reason = "stopped"
                        break
                    # As after any segment: the next one (a GITT after a PITT) must
                    # not start while the GUI is drawing this one's last step.
                    if i + 1 < total and getattr(self.potentiostat, "python_paced",
                                                 False):
                        self._wait_for_gui(logger)
                    continue

                result = run_one_segment(
                    self.spec, seg, self.dark, self.ref, self.wavelengths,
                    self.data_root, self.added_path, self.abort_event,
                    self.potentiostat, settings=self.settings,
                )
                if result is None:
                    reason = "aborted"
                    break

                absorb_df, path = result
                self.gui_idle.clear()
                self.segment_done.emit(seg.label, absorb_df)
                where = path.name if path is not None else "discarded (not saved)"
                if self.abort_event.is_set():
                    # Kept up to the abort (2026-12-15), shown, then the run ends.
                    logger.info("%s kept up to the abort → %s", seg.label, where)
                    reason = "aborted"
                    break
                logger.info("%s complete → %s", seg.label, where)

                # Stop HERE if the potentiostat vanished during this segment, rather
                # than letting the next segment fail at setup and report the wrong
                # one. The segment is written first — the spectra are complete and the
                # partial echem is real data — and this is a controlled break rather
                # than an exception, so it can't mask a genuine failure the way raising
                # from run_one_segment's finally would.
                if self.potentiostat is not None and self.potentiostat.device_lost():
                    logger.error(
                        "Stopping the run: the potentiostat was lost during '%s'. That "
                        "segment's files are written (spectra complete, echem "
                        "truncated); no further segments will run without it.",
                        seg.label)
                    reason = "error"
                    break

                if i + 1 < total and getattr(self.potentiostat, "python_paced", False):
                    self._wait_for_gui(logger)
        except ConfigurationError as exc:
            # A setup mistake, not a defect: the message names what to change, so it
            # reads as one line in the status pane instead of a stack trace nobody
            # can act on. Cleanup below is identical either way.
            logger.error("Cannot start: %s", exc)
            reason = "error"
        except Exception:  # noqa: BLE001 — surface any failure to the log + UI
            logger.exception("Acquisition error")
            reason = "error"
        finally:
            if self.potentiostat is not None:
                try:
                    self.potentiostat.close()
                except Exception:  # noqa: BLE001 — never let cleanup mask the run result
                    logger.exception("Potentiostat close error")
            logger.info("Run finished: %s.", reason)
            logger.removeHandler(ui_handler)
            self.finished.emit(reason)
