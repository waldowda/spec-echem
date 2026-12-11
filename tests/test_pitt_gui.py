"""The PITT section on the Parameters tab, and Start refusing a PITT it cannot run."""
import os

import numpy as np
import pytest

pytest.importorskip("qtpy")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qtpy.QtWidgets import QApplication, QGroupBox, QMessageBox   # noqa: E402

from gui.main_window import MainWindow                              # noqa: E402

PITT_KEYS = ("pitt_enabled", "pitt_start_v", "pitt_stop_v", "pitt_step_mv",
             "pitt_return", "pitt_cutoff_pct", "pitt_min_hold_s", "pitt_max_hold_s",
             "pitt_fast_s", "pitt_slow_interval_s", "pitt_end_dedope",
             "pitt_end_dedope_v", "pitt_end_dedope_time_s", "pitt_peak_settled",
             "pitt_cutoff_enabled")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app):
    import gui.main_window as _mw
    from unittest.mock import patch
    with patch.object(_mw, "load_bench_defaults", lambda *a, **k: ({}, [])):
        win = MainWindow()
    win.show()
    yield win
    win.close()


def test_every_pitt_setting_has_a_field_and_round_trips(window):
    tab = window.parameters_tab
    assert all(key in tab._widgets for key in PITT_KEYS)
    chosen = {"pitt_enabled": True, "pitt_start_v": -0.4, "pitt_stop_v": 0.6,
              "pitt_step_mv": 20.0, "pitt_return": True, "pitt_cutoff_pct": 2.5,
              "pitt_min_hold_s": 3.0, "pitt_max_hold_s": 90.0, "pitt_fast_s": 4.0,
              "pitt_slow_interval_s": 2.0, "pitt_end_dedope": True,
              "pitt_end_dedope_v": -0.6, "pitt_end_dedope_time_s": 45.0,
              "pitt_peak_settled": False, "pitt_cutoff_enabled": True}
    tab.populate_from(chosen)
    out = {}
    tab.collect_into(out)
    for key, value in chosen.items():
        assert out[key] == pytest.approx(value), key


def test_the_section_says_it_is_python_mode_only_and_hdf5_only(window):
    group = next(b for b in window.parameters_tab.findChildren(QGroupBox)
                 if b.title().startswith("PITT"))
    assert "Python mode only" in group.title()
    assert "External = reference" not in group.title()
    from qtpy.QtWidgets import QLabel
    assert any("HDF5 only" in lab.text() for lab in group.findChildren(QLabel))


def test_the_estimate_counts_steps_and_brackets_the_time(window):
    tab = window.parameters_tab
    tab.populate_from({"pitt_start_v": 0.0, "pitt_stop_v": 0.2, "pitt_step_mv": 100.0,
                       "pitt_min_hold_s": 60.0, "pitt_max_hold_s": 120.0,
                       "pitt_return": False, "pitt_end_dedope": False,
                       "pitt_cutoff_enabled": True})
    text = tab.pitt_estimate.text()
    assert text.startswith("3 steps") and "3 min" in text and "6 min" in text
    assert "⚠" not in text


def test_stepping_back_down_warns_with_what_it_adds(window):
    tab = window.parameters_tab
    tab.populate_from({"pitt_start_v": 0.0, "pitt_stop_v": 0.2, "pitt_step_mv": 100.0,
                       "pitt_min_hold_s": 60.0, "pitt_max_hold_s": 120.0,
                       "pitt_end_dedope": False, "pitt_cutoff_enabled": True})
    tab._widgets["pitt_return"].setChecked(True)
    text = tab.pitt_estimate.text()
    assert "⚠" in text and "5 steps" in text
    assert "adds 2 min to 4 min" in text                 # the two extra steps


def test_impossible_settings_are_said_live_not_at_start(window):
    tab = window.parameters_tab
    tab._widgets["pitt_cutoff_enabled"].setChecked(True)
    tab._widgets["pitt_max_hold_s"].setValue(10.0)
    tab._widgets["pitt_min_hold_s"].setValue(50.0)
    assert "longer than its maximum" in tab.pitt_problems_label.text()
    assert tab.pitt_problems_label.isVisibleTo(tab)
    tab._widgets["pitt_min_hold_s"].setValue(5.0)
    assert not tab.pitt_problems_label.isVisibleTo(tab)


def test_the_end_dedope_fields_are_only_editable_when_it_will_run(window):
    tab = window.parameters_tab
    tab._widgets["pitt_end_dedope"].setChecked(False)
    for key in ("pitt_end_dedope_v", "pitt_end_dedope_time_s"):
        assert not tab._widgets[key].isEnabled(), key
    tab._widgets["pitt_end_dedope"].setChecked(True)
    for key in ("pitt_end_dedope_v", "pitt_end_dedope_time_s"):
        assert tab._widgets[key].isEnabled(), key


def test_the_end_dedope_potential_defaults_to_minus_half_a_volt(window):
    tab = window.parameters_tab
    tab.populate_from(dict(window.settings))
    assert tab._widgets["pitt_end_dedope_v"].value() == -0.5


@pytest.mark.parametrize("mode", ["external"])
def test_start_refuses_a_pitt_this_potentiostat_cannot_run(window, tmp_path,
                                                          monkeypatch, mode):
    """Refused at Start with the reason, never discovered mid-staircase -- and the
    run does not begin."""
    from qtpy.QtCore import QThread
    from spec_echem.fakes import FakeSpectrometer
    spec = FakeSpectrometer()
    spec.init()
    _, wl = spec.wavelengths()
    window.spec, window.wavelengths = spec, wl
    window.dark, window.ref = np.full(len(wl), 100.0), np.full(len(wl), 5000.0)
    window.settings.update(data_root=str(tmp_path), data_folder="20261004_pitt",
                           potentiostat_mode=mode, pitt_enabled=True)
    monkeypatch.setattr(window, "collect_settings", lambda: dict(window.settings))
    started, warnings = [], []
    monkeypatch.setattr(QThread, "start", lambda self, *a, **k: started.append(self))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, "warning",
                        lambda parent, title, text, *a, **k: warnings.append((title, text)))

    window.run_tab.on_start()

    assert started == []
    assert warnings and warnings[0][0] == "PITT cannot run"
    assert "cannot run a PITT yet" in warnings[0][1]
    assert "Untick PITT" in warnings[0][1]


def test_start_is_unaffected_when_the_pitt_is_not_ticked(window, tmp_path, monkeypatch):
    from qtpy.QtCore import QThread
    from spec_echem.fakes import FakeSpectrometer
    spec = FakeSpectrometer()
    spec.init()
    _, wl = spec.wavelengths()
    window.spec, window.wavelengths = spec, wl
    window.dark, window.ref = np.full(len(wl), 100.0), np.full(len(wl), 5000.0)
    window.settings.update(data_root=str(tmp_path), data_folder="20261004_plain",
                           potentiostat_mode="external", pitt_enabled=False)
    monkeypatch.setattr(window, "collect_settings", lambda: dict(window.settings))
    started = []
    monkeypatch.setattr(QThread, "start", lambda self, *a, **k: started.append(self))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Ok)
    window.run_tab.on_start()
    assert len(started) == 1


def test_a_text_run_still_shows_its_pitt_steps(window, monkeypatch):
    """A PITT exists ONLY in HDF5. When Load Run prefers the text files -- data_format
    'ascii', or a run written that way -- the ladder comes from text, and the PITT
    must still come from its .h5 rather than silently vanish."""
    from pathlib import Path
    import gui.tabs.results_tab as rt
    from spec_echem.data import (DATA_TYPE_DEDOPING, DATA_TYPE_DOPING,
                                 DATA_TYPE_PITT)
    txt, h5 = Path("spectra(0).txt"), Path("run_doping.h5")
    pitt = Path("run_pitt.h5")
    monkeypatch.setattr(rt, "discover_run_segments", lambda folder: [
        ("Doping 0", DATA_TYPE_DOPING, 0, txt),
        ("Dedoping 0", DATA_TYPE_DEDOPING, 0, Path("dedopingspectra(0).txt"))])
    monkeypatch.setattr(rt, "discover_run_h5", lambda folder: [
        ("Doping 0", DATA_TYPE_DOPING, 0, h5),
        ("Dedoping 0", DATA_TYPE_DEDOPING, 0, Path("run_dedoping.h5")),
        ("PITT 0", DATA_TYPE_PITT, 0, pitt), ("PITT 1", DATA_TYPE_PITT, 1, pitt)])
    window.settings["data_format"] = "ascii"

    segs, source = window.results_tab._discover(Path("."))

    assert source == "text"
    assert [s[0] for s in segs] == ["Doping 0", "Dedoping 0", "PITT 0", "PITT 1"]
    assert segs[0][3] == txt                            # the ladder stays text
    assert segs[2][3] == pitt                           # the PITT comes from .h5


def test_a_saved_pitt_loads_and_every_step_is_labelled_with_its_potential(
        window, tmp_path):
    """End to end: a staircase written by the real writer, opened the way Load Run
    opens a folder, and each step named in the dropdown with its setpoint."""
    from spec_echem.acquisition import acquire_pitt
    from spec_echem.data import write_pitt_h5
    from spec_echem.fakes import FakePittPotentiostat, FakeSpectrometer
    from spec_echem.pitt import pitt_plan
    from spec_echem.settings import DEFAULT_SETTINGS
    from gui.segment_labels import segment_display

    s = dict(DEFAULT_SETTINGS, pitt_enabled=True, pitt_start_v=0.1, pitt_stop_v=0.3,
             pitt_step_mv=100.0, pitt_min_hold_s=0.1, pitt_max_hold_s=0.2,
             pitt_fast_s=0.1, pitt_slow_interval_s=0.1, chrono_delta_time=0.05)
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    record = acquire_pitt(spec, FakePittPotentiostat(r_leak=3210.0), pitt_plan(s), s)
    write_pitt_h5(record, np.full(wl.size, 100.0), np.full(wl.size, 40000.0), wl,
                  tmp_path, "20261004_pitt", settings=s)
    folder = tmp_path / "20261004_pitt"

    tab = window.results_tab
    segs, source = tab._discover(folder)
    results, by_label, errors, _stopped = tab._read_segments(segs)
    assert errors == []
    assert list(results) == ["PITT 0", "PITT 1", "PITT 2"]

    window.results = results
    window.segments_by_label = by_label
    window.run_folder = folder
    window.loaded_run_settings = s
    window._potential_cache.clear()
    labels = [segment_display(window, label) for label in results]
    assert labels == ["PITT 0  (+0.10 V)", "PITT 1  (+0.20 V)", "PITT 2  (+0.30 V)"]


def test_a_pitt_steps_current_is_drawn_from_its_hdf5(window, tmp_path):
    """A PITT has no text echem file, ever. Its current is in the step's .h5 group,
    and the Results tab draws it from there -- the same fallback an 'HDF5 only' run
    of the ordinary segments now gets, which had no echem plot at all before."""
    from spec_echem.acquisition import acquire_pitt
    from spec_echem.data import (DATA_TYPE_PITT, echem_txt_path,
                                 read_segment_echem_h5, write_pitt_h5, h5_path)
    from spec_echem.experiment import Segment
    from spec_echem.fakes import FakePittPotentiostat, FakeSpectrometer
    from spec_echem.pitt import pitt_plan
    from spec_echem.settings import DEFAULT_SETTINGS

    s = dict(DEFAULT_SETTINGS, pitt_enabled=True, pitt_start_v=0.1, pitt_stop_v=0.2,
             pitt_step_mv=100.0, pitt_min_hold_s=0.1, pitt_max_hold_s=0.2,
             pitt_fast_s=0.1, pitt_slow_interval_s=0.1, chrono_delta_time=0.05)
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    record = acquire_pitt(spec, FakePittPotentiostat(r_leak=3210.0), pitt_plan(s), s)
    write_pitt_h5(record, np.full(wl.size, 100.0), np.full(wl.size, 40000.0), wl,
                  tmp_path, "20261004_pitt", settings=s)
    folder = tmp_path / "20261004_pitt"

    assert echem_txt_path(folder, DATA_TYPE_PITT, 1) is None      # never text
    df = read_segment_echem_h5(h5_path(folder, DATA_TYPE_PITT), 1)
    assert list(df.columns) == ["Time (s)", "Corrected time (s)",
                                "WE(1).Potential (V)", "WE(1).Current (A)", "Index"]
    # Still decaying toward the leak's 0.2 V / 3210 Ohm: the fake's RC (tau = 1 s)
    # has had only the 0.2 s hold.
    current = df["WE(1).Current (A)"].to_numpy()
    assert np.all(current > 0.2 / 3210.0) and np.all(np.diff(current) < 0)

    window.run_folder = folder
    window.segments_by_label = {"PITT 1": Segment("PITT 1", DATA_TYPE_PITT, 1, 0,
                                                  0.05, False)}
    tab = window.results_tab
    tab._has_echem = False
    tab._plot_echem("PITT 1")
    assert tab._has_echem


def test_the_analysis_tab_reads_a_pitt_steps_current_and_charge_from_hdf5(
        window, tmp_path):
    """Tab 5 showed a PITT step's absorbance with no current or charge (2026-10-17):
    it read echem from the text files only, and a PITT is never text."""
    from spec_echem.acquisition import acquire_pitt
    from spec_echem.data import DATA_TYPE_PITT, write_pitt_h5
    from spec_echem.experiment import Segment
    from spec_echem.fakes import FakePittPotentiostat, FakeSpectrometer
    from spec_echem.pitt import pitt_plan
    from spec_echem.settings import DEFAULT_SETTINGS

    s = dict(DEFAULT_SETTINGS, pitt_enabled=True, pitt_start_v=0.1, pitt_stop_v=0.2,
             pitt_step_mv=100.0, pitt_min_hold_s=0.1, pitt_max_hold_s=0.2,
             pitt_fast_s=0.1, pitt_slow_interval_s=0.1, chrono_delta_time=0.05)
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    record = acquire_pitt(spec, FakePittPotentiostat(r_leak=3210.0), pitt_plan(s), s)
    write_pitt_h5(record, np.full(wl.size, 100.0), np.full(wl.size, 40000.0), wl,
                  tmp_path, "20261004_pitt", settings=s)

    window.run_folder = tmp_path / "20261004_pitt"
    window.segments_by_label = {"PITT 1": Segment("PITT 1", DATA_TYPE_PITT, 1, 0,
                                                  0.05, False)}
    t, i, q = window.analysis_tab._echem_traces("PITT 1")
    assert t is not None and len(t) == len(i) == len(q) > 1
    assert np.all(i > 0) and q[-1] > 0          # charge accumulates from the current
    assert "current" in window.analysis_tab._all_traces("PITT 1")


def test_the_analysis_tab_fits_a_swept_step_over_its_hold_only(window, tmp_path):
    """Reported 2026-12-04: on a step swept for impedance the current trace carried
    the samples taken after the sweep, the charge integrated across the sweep's gap,
    and the absorbance ran through the sweep -- all fitted as the step."""
    import pandas as pd
    from spec_echem.data import DATA_TYPE_PITT, h5_path
    from spec_echem.experiment import Segment
    h5py = pytest.importorskip("h5py")

    folder = tmp_path / "20261204_pitt"
    folder.mkdir()
    t_e = np.concatenate([np.arange(1, 101) * 0.1, [30.0, 30.1, 30.2]])
    with h5py.File(h5_path(folder, DATA_TYPE_PITT), "w") as f:
        g = f.create_group("1")
        g.attrs["hold_s"], g.attrs["sweep_end"] = 10.0, "complete"
        g["echem/time"], g["echem/potential"] = t_e, t_e * 0 + 0.2
        g["echem/current"] = t_e * 0 + 1e-6
    t_s = np.concatenate([np.arange(0, 101) * 0.1, np.arange(11, 30)])
    wl = np.array([500.0, 600.0, 700.0])
    window.results = {"PITT 1": pd.DataFrame(np.ones((3, t_s.size)), index=wl,
                                             columns=t_s)}
    window.run_folder = folder
    window.segments_by_label = {"PITT 1": Segment("PITT 1", DATA_TYPE_PITT, 1, 0,
                                                  0.05, False)}
    tab = window.analysis_tab
    tab.wl_auto.setChecked(False)
    t, i, q = tab._echem_traces("PITT 1")
    assert t[-1] == pytest.approx(10.0) and len(i) == 100
    assert q[-1] == pytest.approx(1e-6 * (10.0 - 0.1))  # no charge across the gap
    traces = tab._all_traces("PITT 1")
    assert traces["absorbance"][0][-1] == pytest.approx(10.0)
    assert traces["current"][0][-1] == pytest.approx(10.0)


def test_fit_all_fits_every_pitt_step(window, tmp_path):
    """Reported 2026-12-04: Fit all segments skipped every segment without a place
    on the Kinetics ladder -- every PITT step -- and said none had usable data."""
    from unittest.mock import patch
    from qtpy.QtWidgets import QMessageBox
    from spec_echem.acquisition import acquire_pitt
    from spec_echem.data import write_pitt_h5
    from spec_echem.fakes import FakePittPotentiostat, FakeSpectrometer
    from spec_echem.pitt import pitt_plan
    from spec_echem.settings import DEFAULT_SETTINGS

    s = dict(DEFAULT_SETTINGS, pitt_enabled=True, pitt_start_v=0.1, pitt_stop_v=0.2,
             pitt_step_mv=100.0, pitt_min_hold_s=1.0, pitt_max_hold_s=1.0,
             pitt_fast_s=0.1, pitt_slow_interval_s=0.1, chrono_delta_time=0.05)
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    record = acquire_pitt(spec, FakePittPotentiostat(r_leak=3210.0), pitt_plan(s), s)
    write_pitt_h5(record, np.full(wl.size, 100.0), np.full(wl.size, 40000.0), wl,
                  tmp_path, "20261204_pitt", settings=s)
    folder = tmp_path / "20261204_pitt"
    results, by_label, errors, _ = window.results_tab._read_segments(
        window.results_tab._discover(folder)[0])
    assert errors == []
    window.results, window.segments_by_label = results, by_label
    window.run_folder, window.loaded_run_settings = folder, s
    tab = window.analysis_tab
    tab.refresh_segments()
    warned = []
    with patch.object(QMessageBox, "warning", lambda *a: warned.append(a)):
        tab.on_fit_all()
    assert warned == []
    assert sorted(tab._fits) == sorted(results)


def test_kinetics_plots_each_pitt_leg_at_its_steps_potentials(window, tmp_path):
    """Requested 2026-12-04: PITT steps on the Kinetics plot, the forward and return
    legs as separate series (joined, they would zigzag); the end dedope has no rung
    and is named as left out."""
    from unittest.mock import patch
    from qtpy.QtWidgets import QMessageBox
    from spec_echem.acquisition import acquire_pitt
    from spec_echem.data import write_pitt_h5
    from spec_echem.fakes import FakePittPotentiostat, FakeSpectrometer
    from spec_echem.pitt import pitt_plan
    from spec_echem.settings import DEFAULT_SETTINGS

    s = dict(DEFAULT_SETTINGS, pitt_enabled=True, pitt_start_v=0.1, pitt_stop_v=0.3,
             pitt_step_mv=100.0, pitt_return=True, pitt_end_dedope=True,
             pitt_end_dedope_v=0.0, pitt_end_dedope_time_s=1.0,
             pitt_min_hold_s=1.0, pitt_max_hold_s=1.0, pitt_fast_s=0.1,
             pitt_slow_interval_s=0.1, chrono_delta_time=0.05)
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    record = acquire_pitt(spec, FakePittPotentiostat(r_leak=3210.0), pitt_plan(s), s)
    write_pitt_h5(record, np.full(wl.size, 100.0), np.full(wl.size, 40000.0), wl,
                  tmp_path, "20261204_pitt", settings=s)
    folder = tmp_path / "20261204_pitt"
    results, by_label, _e, _ = window.results_tab._read_segments(
        window.results_tab._discover(folder)[0])
    window.results, window.segments_by_label = results, by_label
    window.run_folder, window.loaded_run_settings = folder, s
    window._potential_cache.clear()
    tab = window.analysis_tab
    tab.refresh_segments()
    legs = {label: (tab._direction_for(seg), tab._ladder_potential(seg))
            for label, seg in by_label.items()}
    fwd = sorted(round(v, 3) for d, v in legs.values() if d == "PITT forward")
    ret = sorted(round(v, 3) for d, v in legs.values() if d == "PITT return")
    assert fwd == [0.1, 0.2, 0.3] and ret == [0.1, 0.2]
    assert [v for d, v in legs.values() if d == "PITT dedope"] == [None]

    # Requested 2026-12-04: the end dedope is listed last, labelled, and Fit all
    # leaves it out as it does the pre-dedope.
    dedope = [label for label, (d, _v) in legs.items() if d == "PITT dedope"][0]
    last = tab.segment_combo.count() - 1
    assert tab.segment_combo.itemData(last) == dedope
    assert tab.segment_combo.itemText(last).endswith("\u2014 end dedope")
    with patch.object(QMessageBox, "warning", lambda *a: None):
        tab.on_fit_all()
    assert dedope not in tab._fits and len(tab._fits) == 5
    tab._draw_ladder()
    ax = tab.ladder_canvas.ax
    names = [t.get_text() for t in ax.get_legend().get_texts()]
    assert "current (PITT forward)" in names and "current (PITT return)" in names
    assert ax.get_xlabel() == "PITT step potential (V)"
    notes = " ".join(t.get_text() for t in tab.ladder_canvas.fig.texts)
    assert dedope in notes


def test_the_pitt_row_is_ticked_when_its_steps_report(window):
    """The list has one 'PITT' row; the steps report as 'PITT 0', 'PITT 1', ... so
    the row never got its tick, though the run had finished (2026-10-17)."""
    import pandas as pd
    from spec_echem.experiment import build_segments, pitt_step_segments
    from spec_echem.settings import DEFAULT_SETTINGS

    s = dict(DEFAULT_SETTINGS, pitt_enabled=True, pitt_start_v=0.1, pitt_stop_v=0.2,
             pitt_step_mv=100.0)
    tab = window.run_tab
    segments = build_segments(s)
    tab._fill_sequence(segments, s)
    window.segments_by_label = {seg.label: seg for seg in segments}
    for seg in pitt_step_segments(s):
        window.segments_by_label[seg.label] = seg
    tab.show_segment = lambda *a, **k: None       # the plot is not under test
    row = tab._row_for_label["PITT"]
    assert not tab.sequence_list.item(row).text().startswith("✓")
    # Steps now report as each one ends, so a middle step counts, not ticks...
    tab._show_finished_segment("PITT 0", pd.DataFrame())
    text = tab.sequence_list.item(row).text()
    assert text.startswith("●") and text.endswith("step 1 of 2 done")
    # ...and the last planned step ticks it.
    tab._show_finished_segment("PITT 1", pd.DataFrame())
    assert tab.sequence_list.item(row).text().startswith("✓")


def test_run_pitt_segment_hands_over_every_step_but_the_last(tmp_path):
    from spec_echem.experiment import Segment, run_pitt_segment
    from spec_echem.data import DATA_TYPE_PITT
    from spec_echem.fakes import FakePittPotentiostat, FakeSpectrometer
    from spec_echem.settings import DEFAULT_SETTINGS

    pytest.importorskip("h5py")
    s = dict(DEFAULT_SETTINGS, pitt_enabled=True, pitt_start_v=0.1, pitt_stop_v=0.3,
             pitt_step_mv=100.0, pitt_min_hold_s=0.1, pitt_max_hold_s=0.2,
             pitt_fast_s=0.1, pitt_slow_interval_s=0.1, chrono_delta_time=0.05)
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    handed = []

    def on_step_result(label, absorb):
        handed.append((label, absorb.shape[1]))
        return lambda: True

    steps, path, record = run_pitt_segment(
        spec, Segment("PITT", DATA_TYPE_PITT, 0, 3, 0.05, False),
        np.full(wl.size, 100.0), np.full(wl.size, 40000.0), wl, tmp_path,
        "20261017_pitt", s, FakePittPotentiostat(r_leak=3210.0),
        on_step_result=on_step_result)
    assert [label for label, _n in handed] == ["PITT 0", "PITT 1"]
    assert all(n > 0 for _l, n in handed)                 # spectra, not empties
    assert [label for label, _df in steps] == ["PITT 0", "PITT 1", "PITT 2"]
    assert path is not None and path.exists()
    assert all("display_wait_s" in st for st in record.steps[:-1])


def test_the_live_plot_draws_the_running_pitt_step(window):
    """It drew nothing during a PITT (2026-10-17): the Gamry's live_data() still
    held the previous segment's curve, and nothing fed it the staircase."""
    from types import SimpleNamespace
    from spec_echem.data import DATA_TYPE_PITT
    from spec_echem.experiment import Segment
    from spec_echem.pitt import PittRecord

    rec = PittRecord()
    rec.echem_step += [0, 0, 0]
    rec.echem_t_in_step += [0.1, 0.2, 0.3]
    rec.echem_potential += [0.1, 0.1, 0.1]
    rec.echem_current += [3e-6, 2e-6, 1e-6]

    class Stale:
        def live_data(self):
            raise AssertionError("a PITT must not read the previous segment's curve")

    tab = window.run_tab
    tab._worker = SimpleNamespace(potentiostat=Stale(), pitt_record=rec)
    tab._current_segment = Segment("PITT", DATA_TYPE_PITT, 0, 21, 0.1, True)
    drawn = []
    tab.live_canvas.update_live_line = lambda *a, **k: drawn.append(k.get("status"))
    try:
        tab._update_live_echem()
    finally:
        tab._worker = None
    assert drawn and drawn[0].startswith("Step 1 of 21")


def test_the_cutoff_is_off_by_default_and_every_step_holds_the_full_time(window):
    """Unticked, the current never ends a step: the % and the minimum hold do
    nothing, so they are greyed, and the hold row says what it now means."""
    from spec_echem.settings import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["pitt_cutoff_enabled"] is False
    tab = window.parameters_tab
    tab.populate_from(dict(DEFAULT_SETTINGS))
    assert not tab._widgets["pitt_cutoff_enabled"].isChecked()
    for key in ("pitt_cutoff_pct", "pitt_min_hold_s", "pitt_peak_settled"):
        assert not tab._widgets[key].isEnabledTo(tab), key
    assert tab._pitt_max_label.text() == "Hold each step for:"
    tab.populate_from({"pitt_start_v": 0.0, "pitt_stop_v": 0.2, "pitt_step_mv": 100.0,
                       "pitt_min_hold_s": 60.0, "pitt_max_hold_s": 120.0,
                       "pitt_return": False, "pitt_end_dedope": False})
    # Three steps of exactly 2 min: no range to bracket.
    assert "between 6 min and 6 min" in tab.pitt_estimate.text()
    # A minimum longer than the hold means nothing here, so it is not a problem.
    tab._widgets["pitt_min_hold_s"].setValue(500.0)
    assert not tab.pitt_problems_label.isVisibleTo(tab)

    tab._widgets["pitt_cutoff_enabled"].setChecked(True)
    for key in ("pitt_cutoff_pct", "pitt_min_hold_s", "pitt_peak_settled"):
        assert tab._widgets[key].isEnabledTo(tab), key
    assert tab._pitt_max_label.text() == "Maximum hold:"


def test_a_ladder_and_a_pitt_on_one_plot_stay_joined_and_distinct(window, tmp_path):
    """2026-12-07: with doping rungs and PITT steps on one Kinetics plot, both
    series were padded onto the union of their MEASURED potentials, so each was
    NaN at the other's x and its line broke at every point; doping and PITT
    forward were also drawn alike. Each series now keeps its own x, and each leg
    has a marker of its own."""
    from unittest.mock import patch
    from qtpy.QtWidgets import QMessageBox
    from spec_echem.acquisition import acquire_pitt
    from spec_echem.data import write_pitt_h5
    from spec_echem.fakes import FakePittPotentiostat, FakeSpectrometer
    from spec_echem.pitt import pitt_plan
    from spec_echem.settings import DEFAULT_SETTINGS

    s = dict(DEFAULT_SETTINGS, pitt_enabled=True, pitt_start_v=0.1, pitt_stop_v=0.3,
             pitt_step_mv=100.0, pitt_return=True, pitt_end_dedope=False,
             pitt_min_hold_s=1.0, pitt_max_hold_s=1.0, pitt_fast_s=0.1,
             pitt_slow_interval_s=0.1, chrono_delta_time=0.05)
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    record = acquire_pitt(spec, FakePittPotentiostat(r_leak=3210.0), pitt_plan(s), s)
    write_pitt_h5(record, np.full(wl.size, 100.0), np.full(wl.size, 40000.0), wl,
                  tmp_path, "20261204_pitt", settings=s)
    folder = tmp_path / "20261204_pitt"
    results, by_label, _e, _ = window.results_tab._read_segments(
        window.results_tab._discover(folder)[0])
    window.results, window.segments_by_label = results, by_label
    window.run_folder, window.loaded_run_settings = folder, s
    window._potential_cache.clear()
    tab = window.analysis_tab
    tab.refresh_segments()
    with patch.object(QMessageBox, "warning", lambda *a: None):
        tab.on_fit_all()
    # The return steps stand in for doping rungs measured a hair off the PITT's.
    legs = {label: (tab._direction_for(seg), tab._ladder_potential(seg))
            for label, seg in by_label.items()}

    def direction(seg):
        d = legs[seg.label][0]
        return "doping" if d == "PITT return" else d

    def potential(seg):
        d, x = legs[seg.label]
        return x + 0.0004 if d == "PITT return" else x

    with patch.object(tab, "_direction_for", direction), \
            patch.object(tab, "_ladder_potential", potential):
        tab._draw_ladder()
    # Error-bar plots carry their label on the container; its first line is the data.
    lines = {c.get_label(): c.lines[0] for c in tab.ladder_canvas.ax.containers}
    fwd, dop = lines["current (PITT forward)"], lines["current (doping)"]
    assert np.isfinite(fwd.get_ydata()).all() and len(fwd.get_ydata()) == 3
    assert np.isfinite(dop.get_ydata()).all() and len(dop.get_ydata()) == 2
    assert fwd.get_marker() != dop.get_marker()
    assert fwd.get_linestyle() != dop.get_linestyle()
    # Color says the trace (2026-12-08), so the same trace shares it; the
    # experiment is told by marker and line, asserted above.
    assert fwd.get_color() == dop.get_color()
    # Markers are small, so weight tells them apart too (2026-12-08).
    assert fwd.get_linewidth() > dop.get_linewidth()
    # The CSV export keeps one row per potential, each series where it has one.
    frame = tab.ladder_canvas.last_data()
    assert len(frame) == 5
    assert frame["current (PITT forward)"].notna().sum() == 3


def _ladder_and_pitt(window, tmp_path):
    """A loaded run holding a PITT (from the fakes) plus two doping-ladder steps and
    a pre-dedope, as a run with both experiments has."""
    import pandas as pd
    from spec_echem.acquisition import acquire_pitt
    from spec_echem.data import (DATA_TYPE_DEDOPING, DATA_TYPE_DOPING,
                                 DATA_TYPE_PREDEDOPING, write_pitt_h5)
    from spec_echem.experiment import Segment
    from spec_echem.fakes import FakePittPotentiostat, FakeSpectrometer
    from spec_echem.pitt import pitt_plan
    from spec_echem.settings import DEFAULT_SETTINGS

    s = dict(DEFAULT_SETTINGS, pitt_enabled=True, pitt_start_v=0.1, pitt_stop_v=0.2,
             pitt_step_mv=100.0, pitt_return=False, pitt_end_dedope=False,
             pitt_min_hold_s=1.0, pitt_max_hold_s=1.0, pitt_fast_s=0.1,
             pitt_slow_interval_s=0.1, chrono_delta_time=0.05)
    spec = FakeSpectrometer()
    wl = spec.wavelengths()[1]
    record = acquire_pitt(spec, FakePittPotentiostat(r_leak=3210.0), pitt_plan(s), s)
    write_pitt_h5(record, np.full(wl.size, 100.0), np.full(wl.size, 40000.0), wl,
                  tmp_path, "20261211_both", settings=s)
    folder = tmp_path / "20261211_both"
    results, by_label, _e, _ = window.results_tab._read_segments(
        window.results_tab._discover(folder)[0])
    t = np.linspace(0.0, 20.0, 40)
    frame = pd.DataFrame(np.outer(np.ones(wl.size), 1.0 - np.exp(-t / 4.0)),
                         index=wl, columns=t)
    for label, kind in (("Pre-dedoping 0", DATA_TYPE_PREDEDOPING),
                        ("Doping 0", DATA_TYPE_DOPING), ("Dedoping 0", DATA_TYPE_DEDOPING)):
        results[label] = frame
        by_label[label] = Segment(label, kind, 0, 40, 0.5, True)
    window.results, window.segments_by_label = results, by_label
    window.run_folder, window.loaded_run_settings = folder, s
    window._potential_cache.clear()
    tab = window.analysis_tab
    tab.refresh_segments()
    return tab


def _listed(tab):
    return [tab.segment_combo.itemData(i) for i in range(tab.segment_combo.count())]


def test_one_experiment_at_a_time_on_fits_and_ladder(window, tmp_path):
    """Requested 2026-12-11: a run with a doping ladder AND a PITT listed every step
    of both together. One Experiment filter, the same on Fits and Ladder, picks
    which; the pre-dedope (the run's starting state) stays under every choice."""
    from spec_echem.data import DATA_TYPE_PITT
    tab = _ladder_and_pitt(window, tmp_path)
    by_label = window.segments_by_label
    pitt = [lb for lb, seg in by_label.items() if seg.data_type == DATA_TYPE_PITT]
    assert pitt and not tab.fits_experiment.isHidden()
    assert [tab.fits_experiment.itemData(i) for i in range(
        tab.fits_experiment.count())] == ["all", "ladder", "pitt"]
    assert set(_listed(tab)) == set(by_label)

    tab.fits_experiment.setCurrentIndex(tab.fits_experiment.findData("ladder"))
    assert set(_listed(tab)) == {"Pre-dedoping 0", "Doping 0", "Dedoping 0"}
    assert tab.ladder_experiment.currentData() == "ladder"       # one choice

    tab.ladder_experiment.setCurrentIndex(tab.ladder_experiment.findData("pitt"))
    assert set(_listed(tab)) == set(pitt) | {"Pre-dedoping 0"}
    assert tab.fits_experiment.currentData() == "pitt"


def test_the_ladder_follows_the_filter_and_says_so(window, tmp_path):
    from unittest.mock import patch
    from qtpy.QtWidgets import QMessageBox
    tab = _ladder_and_pitt(window, tmp_path)
    with patch.object(QMessageBox, "warning", lambda *a: None):
        tab.on_fit_all()

    def legend():
        return " ".join(c.get_label() for c in tab.ladder_canvas.ax.containers)

    def foot():
        return " ".join(t.get_text().replace("\n", " ")
                        for t in tab.ladder_canvas.fig.texts)

    assert "PITT forward" in legend() and "(doping)" in legend()
    tab.ladder_experiment.setCurrentIndex(tab.ladder_experiment.findData("pitt"))
    assert "PITT forward" in legend() and "(doping)" not in legend()
    assert "Experiment filter" in foot()
    tab.ladder_experiment.setCurrentIndex(tab.ladder_experiment.findData("all"))
    assert "(doping)" in legend() and "Experiment filter" not in foot()


def test_a_run_with_one_experiment_has_no_filter_and_a_new_run_resets_it(window, tmp_path):
    tab = _ladder_and_pitt(window, tmp_path)
    tab.fits_experiment.setCurrentIndex(tab.fits_experiment.findData("ladder"))
    # Load a run that is only a ladder: nothing to choose, everything listed.
    for label in [lb for lb, seg in window.segments_by_label.items()
                  if seg.data_type not in (2, 3, 4)]:
        del window.results[label], window.segments_by_label[label]
    tab.refresh_segments()
    assert tab.fits_experiment.isHidden() and tab.ladder_experiment.isHidden()
    assert set(_listed(tab)) == set(window.segments_by_label)
    # a hidden filter must not keep filtering, or the ladder footnote would claim
    # an exclusion the user cannot see or undo
    assert tab._experiment == "all"
    # And back to a two-experiment run after a PITT-only filter: All again.
    tab._experiment = "pitt"
    tab.refresh_segments()
    assert tab._experiment == "all" and tab.fits_experiment.currentData() == "all"
