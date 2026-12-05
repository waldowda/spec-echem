"""The PITT loop and its per-step HDF5, end to end on fakes with a simulated clock.

The clock is simulated so a staircase of many minutes runs in milliseconds, and so
every timing assertion is exact rather than at the mercy of a busy test machine.
"""
import numpy as np
import pytest

from spec_echem.acquisition import acquire_pitt
from spec_echem.data import (DATA_TYPE_PITT, discover_run_h5, h5_path,
                             read_segment_h5, write_pitt_h5)
from spec_echem.fakes import FakePittPotentiostat, FakeSpectrometer
from spec_echem.pitt import (END_ABORTED, END_CUTOFF, END_FIXED, END_MAX_HOLD,
                             END_STOPPED, ROLE_DEDOPE, ROLE_RETURN, SETTLE_SAMPLES,
                             pitt_plan)
from spec_echem.settings import DEFAULT_SETTINGS

h5py = pytest.importorskip("h5py")

SAMPLE_COST = 0.050      # an Ei pump, measured on the Autolab
EXPOSURE_COST = 0.030    # one spectrum


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, dt):
        self.t += dt


class ClockedSpectrometer(FakeSpectrometer):
    """The fake spectrometer, on the simulated clock, with an exposure cost."""

    def __init__(self, clock, abort_after=None):
        super().__init__()
        self.clock = clock
        self.calls = 0
        self.abort_after = abort_after

    def set_trigger_mode(self, mode, measconfig=None):
        pass

    def measure(self, abort_event=None, on_armed=None):
        self.calls += 1
        if self.abort_after is not None and self.calls > self.abort_after:
            abort_event.set()
        if abort_event is not None and abort_event.is_set():
            return None
        if on_armed is not None:
            on_armed()
        self.clock.sleep(EXPOSURE_COST)
        return self.clock() * 1e5, self._window(self._synthetic_spectrum())


class CostlyPot(FakePittPotentiostat):
    def pitt_sample(self):
        self.clock.sleep(SAMPLE_COST)
        return super().pitt_sample()


def settings(**over):
    s = dict(DEFAULT_SETTINGS)
    s.update(pitt_start_v=0.0, pitt_stop_v=0.2, pitt_step_mv=100.0,
             pitt_cutoff_pct=1.0, pitt_min_hold_s=2.0, pitt_max_hold_s=60.0,
             pitt_fast_s=2.0, pitt_slow_interval_s=1.0, pitt_return=False,
             pitt_end_dedope=False, chrono_delta_time=0.1, pitt_end_dedope_v=-0.5,
             pitt_cutoff_enabled=True)
    s.update(over)
    return s


def run(s, **pot_kw):
    clock = Clock()
    pot = CostlyPot(clock=clock, **pot_kw)
    spec = ClockedSpectrometer(clock)
    record = acquire_pitt(spec, pot, pitt_plan(s), s, clock=clock, sleep=clock.sleep)
    return record, pot, clock


# --- the waveform -----------------------------------------------------------

def test_the_cell_stays_on_for_the_whole_staircase():
    """The reason PITT is one segment: no open circuit between steps."""
    record, pot, _ = run(settings())
    assert [e for e, _t in pot.cell_events] == ["on", "off"]
    assert [v for v, _t in pot.setpoints] == pytest.approx([0.0, 0.1, 0.2])
    assert record.completed


def test_a_settling_step_ends_at_its_cutoff():
    record, _, _ = run(settings(), r_series=1e3, c=1e-3)     # tau = 1 s
    later = record.steps[1:]                                  # step 0 has no dV
    assert all(s["end_reason"] == END_CUTOFF for s in later)
    # 1% of the peak at tau ln 100 = 4.6 s -- but the peak is the largest SAMPLED
    # current, and the first sample lands a little after the change, so the cutoff
    # comes that much later.
    for s in later:
        assert s["first_sample_s"] == pytest.approx(SAMPLE_COST, abs=0.01)
        # ...and ends once SETTLE_SAMPLES ticks (0.1 s each) in a row stay below it.
        assert s["hold_s"] == pytest.approx(
            4.6 + s["first_sample_s"] + (SETTLE_SAMPLES - 1) * 0.1, abs=0.12)


def test_a_step_with_no_current_ends_at_its_minimum_hold():
    """Peak zero means nothing relaxed, so there is nothing to wait for. On a real
    cell this is the noise floor, which is what the Start check warns about."""
    record, _, _ = run(settings(pitt_stop_v=0.0), r_series=200.0, c=1e-6,
                       r_leak=3210.0)                        # one step, at 0 V
    assert record.steps[0]["end_reason"] == END_CUTOFF
    assert record.steps[0]["hold_s"] == pytest.approx(2.0, abs=0.12)


def test_the_udc4_case_ends_every_step_at_the_max_hold():
    """A DC path keeps the current up, so only the cap ends a step."""
    # Starts at +0.1 V: at 0 V the leak carries nothing, the peak is zero, and the
    # cutoff is met trivially -- correct, there is nothing to wait for.
    record, _, _ = run(settings(pitt_start_v=0.1, pitt_stop_v=0.3, pitt_max_hold_s=10.0),
                       r_series=200.0, c=1e-6, r_leak=3210.0)
    assert {s["end_reason"] for s in record.steps} == {END_MAX_HOLD}
    assert all(s["hold_s"] == pytest.approx(10.0, abs=0.15) for s in record.steps)


def test_the_current_is_sampled_every_tick_even_when_spectra_slow_down():
    """In Ei mode the sample IS the electrochemistry: thinning it with the spectra
    would leave dQ and the cutoff working from one point a second."""
    record, _, _ = run(settings(pitt_start_v=0.1, pitt_stop_v=0.3, pitt_max_hold_s=10.0),
                       r_series=200.0, c=1e-6, r_leak=3210.0)
    for s in record.steps:
        assert s["n_echem"] == pytest.approx(10.0 / 0.1, abs=3)
        # 2 s at full rate, then one a second for the other 8 s
        assert s["n_spectra"] == pytest.approx(20 + 8, abs=2)


def test_the_charge_of_each_step_is_recovered():
    """dQ = C * dV for an RC step held to completion. A check on the sampling, the
    tagging and the integration together -- the UDC4 gives the same kind of check
    on the bench, with a known resistor instead of a known capacitor."""
    s = settings(pitt_cutoff_pct=0.1)                      # hold to ~7 tau
    record, _, _ = run(s, r_series=1e3, c=1e-3)
    t = np.asarray(record.echem_t_in_step)
    i = np.asarray(record.echem_current)
    k = np.asarray(record.echem_step)
    for step in (1, 2):
        sel = k == step
        ti, ii = t[sel], i[sel]
        q = float(np.sum((ii[1:] + ii[:-1]) / 2 * np.diff(ti)))   # trapezoid; np.trapz is gone in numpy 2
        # The first sample lands one sample-cost after the setpoint change, so the
        # integral misses the start of the transient: exp(-0.05) ~ 5% of dQ.
        assert q == pytest.approx(1e-3 * 0.1 * np.exp(-SAMPLE_COST), rel=0.03)


def test_the_return_leg_and_the_end_dedope_run_in_order():
    s = settings(pitt_return=True, pitt_end_dedope=True, pitt_end_dedope_time_s=5.0)
    record, pot, _ = run(s)
    assert [v for v, _t in pot.setpoints] == pytest.approx(
        [0.0, 0.1, 0.2, 0.1, 0.0, -0.5])
    assert record.steps[-1]["role"] == ROLE_DEDOPE
    assert record.steps[-1]["end_reason"] == END_FIXED
    assert record.steps[-1]["hold_s"] == pytest.approx(5.0, abs=0.15)
    assert [s["role"] for s in record.steps[3:5]] == [ROLE_RETURN, ROLE_RETURN]


def test_stop_ends_the_staircase_keeps_the_data_and_switches_the_cell_off():
    import threading
    stop = threading.Event()
    clock = Clock()
    pot = CostlyPot(clock=clock)
    spec = ClockedSpectrometer(clock)
    s = settings()
    steps_seen = []

    def on_step(k, _step):
        steps_seen.append(k)
        if k == 1:
            stop.set()

    record = acquire_pitt(spec, pot, pitt_plan(s), s, stop_event=stop,
                          clock=clock, sleep=clock.sleep, on_step=on_step)
    assert steps_seen == [0, 1]
    assert record.steps[-1]["end_reason"] == END_STOPPED
    assert not record.completed
    assert record.spectra                                   # kept
    assert [e for e, _t in pot.cell_events] == ["on", "off"]


def test_abort_mid_exposure_still_switches_the_cell_off():
    import threading
    clock = Clock()
    pot = CostlyPot(clock=clock)
    spec = ClockedSpectrometer(clock, abort_after=5)
    s = settings()
    record = acquire_pitt(spec, pot, pitt_plan(s), s, abort_event=threading.Event(),
                          clock=clock, sleep=clock.sleep)
    assert record.steps[-1]["end_reason"] == END_ABORTED
    assert len(record.spectra) == 5                          # what was taken, kept
    assert pot.cell_events[-1][0] == "off"


def test_an_exception_mid_staircase_still_switches_the_cell_off():
    clock = Clock()

    class Breaks(CostlyPot):
        def pitt_set_potential(self, v):
            raise RuntimeError("instrument went away")

    pot = Breaks(clock=clock)
    s = settings()
    with pytest.raises(RuntimeError):
        acquire_pitt(ClockedSpectrometer(clock), pot, pitt_plan(s), s,
                     clock=clock, sleep=clock.sleep)
    assert pot.cell_events[-1][0] == "off"


# --- the file ---------------------------------------------------------------

def _written(tmp_path, s=None, **pot_kw):
    s = s or settings()
    record, _, _ = run(s, **pot_kw)
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    dark = np.full(wl.size, 100.0)
    ref = np.full(wl.size, 40000.0)
    path = write_pitt_h5(record, dark, ref, wl, tmp_path, "20261004_pitt", settings=s)
    return record, path


def test_each_step_is_its_own_group_with_its_setpoint(tmp_path):
    record, path = _written(tmp_path)
    assert path == h5_path(tmp_path / "20261004_pitt", DATA_TYPE_PITT)
    with h5py.File(path, "r") as f:
        groups = sorted(int(k) for k in f if k != "wavelength")
        assert groups == [0, 1, 2]
        for k, v in zip(groups, (0.0, 0.1, 0.2)):
            g = f[str(k)]
            assert g.attrs["potential_set"] == pytest.approx(v)
            assert g.attrs["label"] == f"PITT {k}"
            assert g.attrs["end_reason"] in (END_CUTOFF, END_MAX_HOLD)
            assert g.attrs["n_spectra"] == g["absorbance_vs_time"].shape[1]
            assert "time_potentiostat" in g["echem"]
        assert f.attrs["data_type_name"] == "PITT"
        assert bool(f.attrs["pitt_completed"])
        import json
        assert [st["index"] for st in json.loads(f.attrs["pitt_steps_json"])] == [0, 1, 2]


def test_the_potentiostat_clock_runs_on_across_steps(tmp_path):
    _, path = _written(tmp_path)
    with h5py.File(path, "r") as f:
        ends = [f[str(k)]["echem"]["time_potentiostat"][-1] for k in (0, 1)]
        starts = [f[str(k)]["echem"]["time_potentiostat"][0] for k in (1, 2)]
        per_step = [f[str(k)]["echem"]["time"][0] for k in (1, 2)]
    assert all(b > a for a, b in zip(ends, starts))          # continuous, increasing
    assert all(t < 0.2 for t in per_step)                    # rebased per step


def test_no_text_files_are_written(tmp_path):
    """HDF5 only, and nothing named like 'spectra(' for the downstream reader."""
    _written(tmp_path)
    files = sorted(p.name for p in (tmp_path / "20261004_pitt").iterdir())
    assert files == ["20261004_pitt_pitt.h5"]


def test_the_steps_are_found_and_read_like_segments(tmp_path):
    _written(tmp_path)
    found = discover_run_h5(tmp_path / "20261004_pitt")
    assert [(label, n) for label, _t, n, _p in found] == [
        ("PITT 0", 0), ("PITT 1", 1), ("PITT 2", 2)]
    df = read_segment_h5(found[1][3], 1)
    assert df.shape[0] > 1000 and df.shape[1] > 1


def test_a_second_staircase_replaces_rather_than_merges(tmp_path):
    _written(tmp_path, s=settings(pitt_stop_v=0.3))           # 4 steps
    _, path = _written(tmp_path, s=settings(pitt_stop_v=0.1))  # then 2
    with h5py.File(path, "r") as f:
        assert sorted(int(k) for k in f if k != "wavelength") == [0, 1]


# --- wiring into a run -------------------------------------------------------

from spec_echem.experiment import (build_segments, pitt_start_problems,   # noqa: E402
                                   pitt_step_segments, run_pitt_segment)


def test_the_pitt_runs_after_the_whole_ladder_as_one_segment():
    s = settings(pitt_enabled=True, cv_enabled=True, prededoping_enabled=True,
                 doping_enabled=True, doping_potential_start=0.3,
                 doping_potential_end=0.5, doping_potential_step=0.1)
    labels = [seg.label for seg in build_segments(s)]
    assert labels[-1] == "PITT" and labels.count("PITT") == 1
    assert labels.index("PITT") > labels.index("Dedoping 2")
    assert build_segments(s)[-1].num_points == 3           # steps, not spectra


def test_no_pitt_segment_unless_ticked():
    assert "PITT" not in [seg.label for seg in build_segments(settings())]
    assert pitt_step_segments(settings()) == []


def test_each_step_is_registered_by_label():
    segs = pitt_step_segments(settings(pitt_enabled=True))
    assert [seg.label for seg in segs] == ["PITT 0", "PITT 1", "PITT 2"]
    assert [seg.run_number for seg in segs] == [0, 1, 2]
    assert {seg.data_type for seg in segs} == {DATA_TYPE_PITT}


@pytest.mark.parametrize("mode, words", [
    ("external", "sequence file owns the waveform"),
])
def test_start_says_plainly_which_potentiostat_cannot_run_it(mode, words):
    problems = pitt_start_problems(settings(pitt_enabled=True, potentiostat_mode=mode))
    assert any("cannot run a PITT yet" in p and words in p for p in problems), problems


def test_start_refuses_without_h5py_because_nothing_would_be_saved(monkeypatch):
    import spec_echem.data as data
    monkeypatch.setattr(data, "H5PY_AVAILABLE", False)
    problems = pitt_start_problems(settings(pitt_enabled=True))
    assert any("HDF5 only" in p for p in problems)


def test_start_is_untouched_when_the_pitt_is_not_ticked():
    assert pitt_start_problems(settings(potentiostat_mode="external")) == []


def _quick():
    """Real time, so kept to about a second."""
    return settings(pitt_enabled=True, cv_enabled=False, prededoping_enabled=False,
                    doping_enabled=False, pitt_start_v=0.0, pitt_stop_v=0.1,
                    pitt_step_mv=100.0, pitt_min_hold_s=0.2, pitt_max_hold_s=0.4,
                    pitt_fast_s=0.2, pitt_slow_interval_s=0.1, chrono_delta_time=0.05)


def test_run_pitt_segment_writes_the_file_and_returns_every_step(tmp_path):
    s = _quick()
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    seg = build_segments(s)[-1]
    steps, path, record = run_pitt_segment(
        spec, seg, np.full(wl.size, 100.0), np.full(wl.size, 40000.0), wl,
        tmp_path, "20261004_pitt", s, FakePittPotentiostat(r_leak=3210.0))
    assert [label for label, _df in steps] == ["PITT 0", "PITT 1"]
    assert path is not None and path.exists()
    assert record.completed


def test_a_fault_in_the_step_summary_does_not_cost_the_file(tmp_path, monkeypatch):
    """The log lines run between the staircase and the write; an oddly shaped row
    must not replace the run's outcome or skip the only copy of the data."""
    import spec_echem.experiment as experiment
    real = experiment.acquire_pitt

    def odd_row(*a, **kw):
        record = real(*a, **kw)
        del record.steps[0]["n_spectra"]       # only the summary reads it
        return record

    monkeypatch.setattr(experiment, "acquire_pitt", odd_row)
    s = _quick()
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    _steps, path, _record = run_pitt_segment(
        spec, build_segments(s)[-1], np.full(wl.size, 100.0),
        np.full(wl.size, 40000.0), wl, tmp_path, "20261004_pitt", s,
        FakePittPotentiostat(r_leak=3210.0))
    assert path is not None and path.exists()


def test_the_worker_emits_each_step_then_finishes(tmp_path):
    pytest.importorskip("qtpy")
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from qtpy.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from gui.workers import AcquisitionWorker

    s = _quick()
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]

    class Pot(FakePittPotentiostat):
        python_paced = True
        settings = s
        def open(self): pass
        def close(self): pass
        def stop(self): pass
        def device_lost(self): return False

    w = AcquisitionWorker(spec, build_segments(s), np.full(wl.size, 100.0),
                          np.full(wl.size, 40000.0), wl, tmp_path, "20261004_pitt",
                          potentiostat=Pot(r_leak=3210.0), settings=s)
    done, finished = [], []
    w.segment_done.connect(lambda label, df: done.append(label))
    w.finished.connect(finished.append)
    w.gui_idle.set()
    w.run()
    assert done == ["PITT 0", "PITT 1"]
    assert finished == ["done"]



def _pitt_worker(tmp_path, pot_cls, segments=None):
    pytest.importorskip("qtpy")
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from qtpy.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from gui.workers import AcquisitionWorker

    s = _quick()
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    pot_cls.settings = s
    w = AcquisitionWorker(spec, segments or build_segments(s), np.full(wl.size, 100.0),
                          np.full(wl.size, 40000.0), wl, tmp_path, "20261004_pitt",
                          potentiostat=pot_cls(r_leak=3210.0), settings=s)
    finished = []
    w.finished.connect(finished.append)
    w.gui_idle.set()
    return w, finished


def test_an_abort_the_thread_outlasted_ends_the_run_as_an_error(tmp_path):
    """Abort mid-ReadZ, and the curve thread did not stop: the cell may still be on.
    That is an error, not the ordinary "aborted" banner (found 2026-11-15)."""
    holder = {}

    class Pot(FakePittPotentiostat):
        python_paced = True
        lost = False
        def open(self): pass
        def close(self): pass
        def stop(self): pass
        def device_lost(self): return self.lost

        def pitt_end(self):
            super().pitt_end()
            holder["w"].abort_event.set()
            self.lost = True

    w, finished = _pitt_worker(tmp_path, Pot)
    holder["w"] = w
    w.run()
    assert finished == ["error"]


def test_the_next_segment_waits_for_the_gui_after_a_staircase(tmp_path, monkeypatch):
    class Pot(FakePittPotentiostat):
        python_paced = True
        def open(self): pass
        def close(self): pass
        def stop(self): pass
        def device_lost(self): return False

    segs = build_segments(_quick())
    w, finished = _pitt_worker(tmp_path, Pot, segments=segs + segs)
    waits = []
    monkeypatch.setattr(w, "_wait_for_gui", lambda logger: waits.append(1))
    w.run()
    assert finished == ["done"] and len(waits) >= 1

# --- showing each step as it ends (2026-10-17) -------------------------------

def _run_held(s, ready_after=None, stop_on_hold=False, timeout=5.0):
    """Run with an on_step_done that is ready after `ready_after` polls (None:
    never). Records, per hold, the spectra taken and setpoints applied."""
    import threading
    clock = Clock()
    stop = threading.Event()
    spec = ClockedSpectrometer(clock)

    class Watched(CostlyPot):
        def pitt_set_potential(self, v):
            self.set_at_calls = getattr(self, "set_at_calls", []) + [spec.calls]
            return super().pitt_set_potential(v)

    pot = Watched(clock=clock)
    holds = []

    def on_step_done(row):
        hold = {"index": row["index"], "spectra_at_start": spec.calls,
                "setpoints_at_start": len(pot.setpoints), "polls": 0}
        holds.append(hold)
        if stop_on_hold:
            stop.set()

        def ready():
            hold["polls"] += 1
            return ready_after is not None and hold["polls"] > ready_after
        return ready

    record = acquire_pitt(spec, pot, pitt_plan(s), s, stop_event=stop, clock=clock,
                          sleep=clock.sleep, on_step_done=on_step_done,
                          display_timeout_s=timeout)
    return record, pot, holds


def test_each_step_but_the_last_is_handed_over_before_the_next_setpoint():
    record, pot, holds = _run_held(settings(), ready_after=3)
    assert [h["index"] for h in holds] == [0, 1]             # 3 steps; not the last
    # Handed over while the cell still sits at the step that just ended.
    assert [h["setpoints_at_start"] for h in holds] == [1, 2]
    assert record.completed
    assert [v for v, _t in pot.setpoints] == pytest.approx([0.0, 0.1, 0.2])


def test_the_hold_keeps_sampling_current_and_takes_no_spectra():
    record, pot, holds = _run_held(settings(), ready_after=3)
    # No spectrum between the hand-over and the next setpoint.
    assert [h["spectra_at_start"] for h in holds] == pot.set_at_calls
    for st in record.steps[:-1]:
        k = st["index"]
        t_after = [t for t, j in zip(record.echem_t_in_step, record.echem_step)
                   if j == k and t > st["hold_s"]]
        # One current sample per tick of the hold, labelled with the step just
        # ended, so its charge has no gap; the hold time is recorded.
        assert len(t_after) == 3
        assert st["display_wait_s"] == pytest.approx(3 * 0.1, abs=0.1)
        assert st["n_echem"] == sum(1 for j in record.echem_step if j == k)
    assert "display_wait_s" not in record.steps[-1]


def test_a_display_that_never_answers_holds_only_until_the_timeout():
    record, _pot, _holds = _run_held(settings(), ready_after=None, timeout=1.0)
    assert record.completed
    for st in record.steps[:-1]:
        assert 1.0 <= st["display_wait_s"] < 1.0 + 0.1 + SAMPLE_COST + 1e-9


def test_stop_during_the_hold_ends_without_starting_the_next_step():
    record, pot, holds = _run_held(settings(), ready_after=3, stop_on_hold=True)
    assert len(holds) == 1
    assert [v for v, _t in pot.setpoints] == pytest.approx([0.0])   # never stepped
    assert not record.completed
    assert [st["index"] for st in record.steps] == [0]
    assert record.steps[0]["end_reason"] != END_STOPPED     # it ended on its own
    assert [e for e, _t in pot.cell_events] == ["on", "off"]


def test_without_a_display_hook_the_staircase_is_unchanged():
    plain, _, _ = run(settings())
    held, _, _ = _run_held(settings(), ready_after=0)
    assert [st["hold_s"] for st in plain.steps] == pytest.approx(
        [st["hold_s"] for st in held.steps])
    assert [st["n_spectra"] for st in plain.steps] == [st["n_spectra"]
                                                       for st in held.steps]


def test_the_live_readout_shows_the_running_step_only():
    from spec_echem.experiment import pitt_live
    from spec_echem.pitt import PittRecord
    assert pitt_live(None, 3) is None
    rec = PittRecord()
    assert pitt_live(rec, 3) is None
    rec.echem_step += [0, 0, 1, 1, 1]
    rec.echem_t_in_step += [0.1, 0.2, 0.0, 0.1, 0.2]
    rec.echem_potential += [0.0, 0.0, 0.1, 0.1, 0.1]
    rec.echem_current += [1e-6, 5e-7]     # mid-append: shorter than the rest
    t, i, status = pitt_live(rec, 3)
    # Sliced to the shortest list (2): still step 0.
    assert list(t) == pytest.approx([0.1, 0.2]) and status.startswith("Step 1 of 3")
    rec.echem_current += [float("nan"), 3e-6, 2e-6]
    t, i, status = pitt_live(rec, 3)
    assert list(t) == pytest.approx([0.1, 0.2])            # NaN sample dropped
    assert list(i) == pytest.approx([3e-6, 2e-6])
    assert status.splitlines() == ["Step 2 of 3", "t = 0.2 s", "E = +0.100 V",
                                   "I = +2 µA"]


def test_each_step_records_what_was_left_out_of_its_peak():
    """The fake holds the setpoint exactly, so nothing is left out -- but the fields
    are there for the analysis, on every step."""
    record, _, _ = run(settings(), r_series=1e3, c=1e-3)
    for s in record.steps:
        assert s["n_unsettled"] == 0 and s["settle_fallback"] is False
        assert s["peak_all_A"] == pytest.approx(s["peak_current_A"])



def test_with_the_cutoff_off_every_step_runs_the_full_hold():
    """The default. A cell that settles fast still holds every step for the hold
    time, and the steps say 'fixed' -- not 'max_hold', which would read as a step
    that failed to settle and log a warning for each."""
    from spec_echem.pitt import END_FIXED
    s = settings(pitt_cutoff_enabled=False, pitt_max_hold_s=4.0)
    record, _, _ = run(s, r_series=1e3, c=1e-4)              # tau = 0.1 s
    assert [st["end_reason"] for st in record.steps] == [END_FIXED] * 3
    for st in record.steps:
        assert st["hold_s"] == pytest.approx(4.0, abs=0.12)


def test_a_setup_that_fails_part_way_still_reaches_pitt_end():
    """A driver's prepare can leave state behind (the Autolab galvanostatic, a Gamry
    curve thread waiting to be armed); pitt_end is what undoes it."""
    clock = Clock()

    class SetupFails(CostlyPot):
        ended = 0

        def pitt_prepare(self, potential):
            raise RuntimeError("setpoint did not take")

        def pitt_end(self):
            self.ended += 1
            super().pitt_end()

    pot = SetupFails(clock=clock)
    s = settings()
    with pytest.raises(RuntimeError, match="did not take"):
        acquire_pitt(ClockedSpectrometer(clock), pot, pitt_plan(s), s,
                     clock=clock, sleep=clock.sleep)
    assert pot.ended == 1



def test_a_step_change_that_fails_closes_no_step_that_never_started():
    """The instrument refused step 1's setpoint (an Autolab readback miss). Step 0 is
    complete and kept as it ended; no row is written for step 1 carrying step 0's
    clock and peak (found 2026-11-15)."""
    from spec_echem.pitt import PittRecord
    clock = Clock()

    class StepRefused(CostlyPot):
        def pitt_set_potential(self, potential):
            raise RuntimeError("setpoint readback missed")

    s = settings(pitt_cutoff_enabled=False, pitt_max_hold_s=1.0)
    record = PittRecord()
    with pytest.raises(RuntimeError, match="readback"):
        acquire_pitt(ClockedSpectrometer(clock), StepRefused(clock=clock),
                     pitt_plan(s), s, clock=clock, sleep=clock.sleep, record=record)
    assert [st["index"] for st in record.steps] == [0]
    assert record.steps[0]["end_reason"] == END_FIXED
    assert "readback" in record.error
    assert set(record.echem_step) == {0}


def test_an_error_before_the_first_step_is_raised_not_returned_empty(tmp_path):
    """Nothing to write, so nothing written -- but the run must still hear of it."""
    class SetupFails(FakePittPotentiostat):
        def pitt_prepare(self, potential):
            raise RuntimeError("setpoint did not take")

    s = _quick()
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    with pytest.raises(RuntimeError, match="did not take"):
        run_pitt_segment(spec, build_segments(s)[-1], np.full(wl.size, 100.0),
                         np.full(wl.size, 40000.0), wl, tmp_path, "20261004_pitt", s,
                         SetupFails(r_leak=3210.0))


def test_the_spectrometer_leaves_trigger_mode_when_spectrum_0_fails():
    clock = Clock()

    class Fails(ClockedSpectrometer):
        modes = []

        def set_trigger_mode(self, mode, measconfig=None):
            self.modes.append(mode)

        def measure(self, abort_event=None, on_armed=None):
            raise RuntimeError("no spectrum came back")

    spec = Fails(clock)
    s = settings()
    with pytest.raises(RuntimeError, match="no spectrum"):
        acquire_pitt(spec, CostlyPot(clock=clock), pitt_plan(s), s, clock=clock,
                     sleep=clock.sleep)
    assert spec.modes == [1, 0]


# --- each step saved as the run goes (2026-12-04) ----------------------------------

def _three_steps():
    return settings(pitt_enabled=True, cv_enabled=False, prededoping_enabled=False,
                    doping_enabled=False, pitt_start_v=0.0, pitt_stop_v=0.2,
                    pitt_step_mv=100.0, pitt_min_hold_s=0.2, pitt_max_hold_s=0.3,
                    pitt_fast_s=0.2, pitt_slow_interval_s=0.1, chrono_delta_time=0.05)


def test_each_step_is_in_the_file_before_the_run_ends(tmp_path):
    """Requested 2026-12-04: a step's current and charge were only readable once the
    whole staircase had ended. Each finished step now goes into the file while the
    next runs; the end-of-run write replaces the file as before."""
    s = _three_steps()
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    seen = []

    def at_step_end(label, _absorb):
        path = h5_path(tmp_path / "20261204_pitt", DATA_TYPE_PITT)
        if path.exists():
            with h5py.File(path, "r") as f:
                seen.append((label, sorted(k for k in f if k.isdigit()),
                             bool(f.attrs.get("pitt_in_progress")),
                             bool(f.attrs.get("pitt_completed"))))
        else:
            seen.append((label, None, None, None))
        return None

    _steps, path, record = run_pitt_segment(
        spec, build_segments(s)[-1], np.full(wl.size, 100.0),
        np.full(wl.size, 40000.0), wl, tmp_path, "20261204_pitt", s,
        FakePittPotentiostat(r_leak=3210.0), on_step_result=at_step_end)
    # Step 0 ends: nothing yet (it is still sampled through its display hold).
    # Step 1 ends: step 0 is in the file, marked in progress.
    assert seen[0] == ("PITT 0", None, None, None)
    assert seen[1] == ("PITT 1", ["0"], True, False)
    with h5py.File(path, "r") as f:
        assert sorted(k for k in f if k.isdigit()) == ["0", "1", "2"]
        assert "pitt_in_progress" not in f.attrs and f.attrs["pitt_completed"]
        import json
        assert len(json.loads(f.attrs["pitt_steps_json"])) == 3
    assert record.completed
    assert not list((tmp_path / "20261204_pitt").glob("*.partial"))


def test_a_step_that_could_not_be_saved_is_caught_up_later(tmp_path, monkeypatch):
    """The Analysis tab reading the file at that instant can make the write fail.
    Those steps go in at the next step, and the final file has every step."""
    import spec_echem.experiment as experiment
    real, calls = experiment.write_pitt_h5, []

    def busy_once(*a, **kw):
        if kw.get("only_steps") is not None:
            calls.append(sorted(kw["only_steps"]))
            if len(calls) == 1:
                raise OSError("unable to lock file")
        return real(*a, **kw)
    monkeypatch.setattr(experiment, "write_pitt_h5", busy_once)
    s = settings(pitt_enabled=True, cv_enabled=False, prededoping_enabled=False,
                 doping_enabled=False, pitt_start_v=0.0, pitt_stop_v=0.3,
                 pitt_step_mv=100.0, pitt_min_hold_s=0.2, pitt_max_hold_s=0.3,
                 pitt_fast_s=0.2, pitt_slow_interval_s=0.1, chrono_delta_time=0.05)
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    _steps, path, _record = run_pitt_segment(
        spec, build_segments(s)[-1], np.full(wl.size, 100.0),
        np.full(wl.size, 40000.0), wl, tmp_path, "20261204_pitt", s,
        FakePittPotentiostat(r_leak=3210.0))
    assert calls == [[0], [0, 1]]       # the last step is in the end-of-run write
    with h5py.File(path, "r") as f:
        assert sorted(k for k in f if k.isdigit()) == ["0", "1", "2", "3"]
