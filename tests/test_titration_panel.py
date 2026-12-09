"""The PITT tab under the Analysis fit plot: a PITT staircase's dQ/dE, Q(E),
step current and impedance, drawn from the run's _pitt.h5 (spec_echem.pitt_analysis)."""
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("qtpy")
pytest.importorskip("h5py")

from qtpy.QtWidgets import QApplication                         # noqa: E402

from spec_echem import pitt_analysis as pa                       # noqa: E402
from spec_echem.acquisition import acquire_pitt                  # noqa: E402
from spec_echem.data import write_pitt_h5                        # noqa: E402
from spec_echem.fakes import FakeEreisPotentiostat, FakeSpectrometer  # noqa: E402
from spec_echem.pitt import pitt_plan                            # noqa: E402
from tests.test_pitt_run import Clock, ClockedSpectrometer, settings  # noqa: E402

C = 1e-3


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _staircase(tmp_path, folder):
    """0 -> 0.4 V in 0.1 V steps and back, impedance on every other potential."""
    s = settings(pitt_cutoff_enabled=False, pitt_max_hold_s=10.0, pitt_stop_v=0.4,
                 pitt_return=True, pitt_eis_enabled=True, pitt_eis_every_n=2,
                 pitt_eis_f_high_hz=1e4, pitt_eis_f_low_hz=1.0,
                 pitt_eis_points_per_decade=5)
    clock = Clock()
    pot = FakeEreisPotentiostat(s, point_s=0.5, clock=clock, r_series=1e3, c=C)
    record = acquire_pitt(ClockedSpectrometer(clock), pot, pitt_plan(s), s,
                          clock=clock, sleep=clock.sleep)
    wl = FakeSpectrometer().wavelengths()[1]
    return write_pitt_h5(record, np.full(wl.size, 100.0), np.full(wl.size, 4e4), wl,
                         tmp_path, folder, settings=s)


@pytest.fixture
def win(app, tmp_path):
    from unittest.mock import patch
    import gui.main_window as _mw
    with patch.object(_mw, "load_bench_defaults", lambda *a, **k: ({}, [])):
        w = _mw.MainWindow()
    folder = "20261117_pitt"
    _staircase(tmp_path, folder)
    w.run_folder = tmp_path / folder
    w.settings.update(film_thickness_nm=100.0, film_area_cm2=1.0)
    yield w
    w.close()


def _panel(w):
    panel = w.analysis_tab.titration_panel
    panel.refresh()
    return panel


def test_the_analysis_sub_tabs_are_one_per_experiment_with_fits_first(win):
    """Phase 2 (2026-12-09): one step's fit is shared; every plot across steps is
    in its experiment's tab, the PITT's impedance inside the PITT."""
    tab = win.analysis_tab

    def names(tabs):
        return [tabs.tabText(i) for i in range(tabs.count())]

    assert names(tab.sub_tabs) == ["Fits", "Ladder", "PITT", "GITT", "CV", "Film"]
    assert names(tab.ladder_tabs) == ["Kinetics", "Charge", "Modulation", "Band"]
    assert names(tab.pitt_tabs) == ["Steps", "Impedance"]
    assert tab.pitt_tabs.widget(0) is tab.titration_panel
    assert tab.ladder_tabs.widget(3) is win.band_tab
    assert [win.tabs.tabText(i) for i in range(win.tabs.count())] == [
        "1. Instrument", "2. Parameters", "3. Run", "4. Data", "5. Analysis"]


def test_the_table_has_a_row_per_step_and_the_rc_capacitance(win):
    panel = _panel(win)
    assert panel.table.rowCount() == 9 == len(panel.results)       # 5 up, 4 down
    rows = panel.rows()
    assert rows[0]["C_F"] is None                                   # the first step
    for row in rows[1:]:
        assert row["C_head_F"] == pytest.approx(C, rel=0.01)
        assert row["g_per_eV_cm3"] is not None                      # film size known


def test_every_view_draws_without_hiding_anything(win):
    panel = _panel(win)
    for i in range(panel.view_combo.count()):
        panel.view_combo.setCurrentIndex(i)
        for j in range(panel.step_combo.count()):
            panel.step_combo.setCurrentIndex(j)
            panel.redraw()
    panel.view_combo.setCurrentIndex(panel.view_combo.findData("dqde"))
    panel.redraw()
    labels = [line.get_label() for line in panel.canvas.ax.get_lines()]
    assert any("forward" in x for x in labels) and any("return" in x for x in labels)


def test_the_all_steps_views_draw_one_curve_per_step_in_run_order(win):
    """Requested 2026-11-20: every step on one plot, coloured in run order."""
    panel = _panel(win)
    for view in ("timeline", "overlay"):
        panel.view_combo.setCurrentIndex(panel.view_combo.findData(view))
        panel.redraw()
        lines = panel.canvas.ax.get_lines()
        assert len(lines) == len(panel.results), view
        assert len({line.get_color() if isinstance(line.get_color(), str)
                    else tuple(line.get_color()) for line in lines}) == len(lines)
        assert lines[0].get_label().startswith("0: +0.000 V")
        # Every step drawn; at most five named in the legend, first and last kept.
        named = [ln.get_label() for ln in lines if not ln.get_label().startswith("_")]
        assert len(named) <= 5 and named[-1] == lines[-1].get_label()
    panel.view_combo.setCurrentIndex(panel.view_combo.findData("timeline"))
    panel.redraw()
    # (The fake's first step, 0 V from 0 V, draws no current: nothing on a log axis.)
    xs = [x for x in (line.get_xdata() for line in panel.canvas.ax.get_lines())
          if len(x)]
    assert len(xs) >= len(panel.results) - 1
    # The run's clock: each step starts after the one before it ends.
    assert all(b[0] >= a[-1] for a, b in zip(xs, xs[1:]))


def test_the_all_steps_current_can_be_drawn_signed(win):
    """Requested 2026-12-09: |I| on a log axis hides direction; the every-step
    current views can draw the signed I, on a symmetric-log or a linear axis."""
    panel = _panel(win)
    combo = panel.scale_combo
    assert not combo.isVisibleTo(panel)                       # the default view
    assert combo.currentData() == "log"                       # log stays the default

    def ys():
        return np.concatenate([ln.get_ydata() for ln in panel.canvas.ax.get_lines()])

    for view in ("timeline", "overlay"):
        panel.view_combo.setCurrentIndex(panel.view_combo.findData(view))
        assert combo.isVisibleTo(panel)
        combo.setCurrentIndex(combo.findData("log"))
        panel.redraw()
        assert panel.canvas.ax.get_yscale() == "log"
        assert panel.canvas.ax.get_ylabel() == "|I| (A)"
        assert (ys() > 0).all()
        for key, yscale in (("symlog", "symlog"), ("linear", "linear")):
            combo.setCurrentIndex(combo.findData(key))
            assert panel.canvas.ax.get_yscale() == yscale, key
            assert panel.canvas.ax.get_ylabel() == "I (A)"
            # The return leg's current is cathodic: the sign survives.
            assert ys().min() < 0 < ys().max(), key
        combo.setCurrentIndex(combo.findData("log"))
    panel.view_combo.setCurrentIndex(panel.view_combo.findData("spectra"))
    assert not combo.isVisibleTo(panel)


def test_the_symlog_band_sits_a_decade_below_the_smallest_tail():
    from gui.tabs import staircase_draw as sd
    traces = [{"i": np.r_[1e-4, 1e-5, np.full(20, 3e-7)]},
              {"i": np.r_[-5e-3, -1e-4, np.full(20, -6e-6)]}]
    assert sd.symlog_threshold(traces, lambda tr: tr["i"]) == pytest.approx(1e-7)
    # A dead-flat tail cannot widen the band past 1e-6 of the peak.
    flat = [{"i": np.r_[1e-3, np.full(20, 1e-15)]}]
    assert sd.symlog_threshold(flat, lambda tr: tr["i"]) == pytest.approx(1e-9)


def test_the_plot_list_is_grouped_and_its_headings_draw_nothing(win):
    """Requested 2026-12-05: views grouped by what they tell you; the impedance
    views moved to their own tab."""
    panel = _panel(win)
    combo = panel.view_combo
    headings = [combo.itemText(i) for i in range(combo.count())
                if combo.itemData(i) is None]
    assert headings == ["CHARGE", "TRANSPORT", "ONE STEP", "ALL STEPS"]
    assert combo.currentData() == "dqde"
    assert combo.findData("nyquist") == -1 and combo.findData("d") > 0
    combo.setCurrentIndex(0)                        # a heading: no view, no crash
    panel.redraw()


def test_d_uses_the_sweep_where_there_is_one_and_the_typed_r_elsewhere(win):
    panel = _panel(win)
    r_spin = win.analysis_tab.film_bar.r_spin
    r_spin.setValue(750.0)
    panel.refresh()
    with_d = [r for r in panel.results if r.k_long is not None and r.c is not None]
    assert with_d
    for r in with_d:
        if r.sweep is not None:
            assert "sweep" in r.r_source
        else:
            assert r.r_used == 750.0 and r.r_source == "typed"
    panel.view_combo.setCurrentIndex(panel.view_combo.findData("d"))
    panel.redraw()
    assert r_spin.isVisibleTo(win.analysis_tab)      # on the film bar, every view
    panel.view_combo.setCurrentIndex(panel.view_combo.findData("step"))
    panel.step_combo.setCurrentIndex(panel.step_combo.findData(with_d[0].index))
    panel.redraw()
    labels = [ln.get_label() for ln in panel.canvas.ax.get_lines()]
    assert any(lab.startswith("long-time fit") for lab in labels)
    r_spin.setValue(0.0)
    panel.refresh()
    assert panel.r_typed() is None


def test_a_flagged_step_keeps_its_number_with_a_question_mark(win):
    panel = _panel(win)
    panel.results[2].reasons.append("a test concern")
    panel._fill_table()
    names = [n for n, _u in pa.TABLE_COLUMNS]
    item = panel.table.item(2, names.index("C_F"))
    assert item.text().startswith("? ")
    assert panel.table.item(2, names.index("reasons")).text() == "a test concern"
    # Step 2 was swept: the impedance's own concern is beside it, not on its dQ.
    assert "resistive" in panel.table.item(2, names.index("Z_concerns")).text()
    assert not panel.table.item(4, names.index("C_F")).text().startswith("? ")


def test_the_csv_carries_its_provenance_and_every_column(win, tmp_path, monkeypatch):
    import pandas as pd
    from qtpy.QtWidgets import QFileDialog
    panel = _panel(win)
    out = tmp_path / "t.csv"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(out), "")))
    panel.on_save_table()
    text = out.read_text(encoding="utf-8")
    assert text.startswith("# run: 20261117_pitt")
    assert "# hysteresis:" in text and "film 100 nm x 1 cm2" in text
    frame = pd.read_csv(out, comment="#")
    assert list(frame.columns) == [n for n, _u in pa.TABLE_COLUMNS]
    assert len(frame) == 9


def test_a_run_without_a_pitt_says_so(app, tmp_path):
    from unittest.mock import patch
    import gui.main_window as _mw
    with patch.object(_mw, "load_bench_defaults", lambda *a, **k: ({}, [])):
        w = _mw.MainWindow()
    try:
        w.run_folder = tmp_path / "20261117_cv"
        panel = _panel(w)
        assert panel.results == [] and panel.table.rowCount() == 0
    finally:
        w.close()


def _shown(panel):
    return " ".join(" ".join(t.get_text().split()) for t in panel.canvas.ax.texts
                    + panel.canvas.fig.texts)


def test_mid_run_the_staircase_tabs_say_when_they_fill_in(win, tmp_path):
    """Seen on the rig 2026-12-04: mid-PITT the tab read "This run has no PITT
    staircase", because the .h5 is written only when the run ends."""
    running = tmp_path / "20261204_running"
    running.mkdir()
    win.run_folder = running
    pitt, gitt = win.analysis_tab.titration_panel, win.analysis_tab.gitt_panel
    win.set_dataset(running, "Running")
    for panel, name in ((pitt, "PITT"), (gitt, "GITT")):
        panel.refresh()
        assert "saved when the next one ends" in _shown(panel), name
    win.set_dataset(running, "Last run")
    pitt.refresh()
    gitt.refresh()
    assert "has no PITT staircase" in _shown(pitt)
    assert "has no GITT" in _shown(gitt)


def test_a_busy_file_mid_run_keeps_what_is_shown(win, monkeypatch):
    """Mid-run the file is written as each step ends (2026-12-04); a refresh that
    catches it busy keeps the table it has and tries again next time, instead of
    raising out of a Qt slot."""
    import os
    import spec_echem.pitt_analysis as pa
    panel = _panel(win)
    before = len(panel.results)
    assert before == 9
    path = panel._path()
    os.utime(path, (path.stat().st_atime, path.stat().st_mtime + 5))   # "rewritten"

    def busy(*a, **kw):
        raise OSError("unable to lock file")
    monkeypatch.setattr(pa, "analyse_staircase", busy)
    panel.refresh()
    assert len(panel.results) == before and panel.table.rowCount() == before
    monkeypatch.undo()
    panel.refresh()                                  # retried: the key was not taken
    assert len(panel.results) == before


def test_the_pitt_and_gitt_tabs_have_a_cursor(win):
    """Requested 2026-12-04: read values off the PITT and GITT plots, as off the fit
    plot above them."""
    tab = win.analysis_tab
    for panel in (tab.titration_panel, tab.gitt_panel):
        assert not panel.canvas.readout_on()
        panel.cursor_check.setChecked(True)
        assert panel.canvas.readout_on()
        panel.cursor_check.setChecked(False)
        assert not panel.canvas.readout_on()


def test_dqde_can_show_the_interval_each_step_averages_over(win):
    """Requested 2026-12-04: a dQ/dE point sits at its step's midpoint, half a step
    from either setpoint. A faint line, on by default, spans the interval; not an x
    error bar, which is how it read with caps (2026-12-07)."""
    from matplotlib.collections import LineCollection
    panel = _panel(win)
    panel.view_combo.setCurrentIndex(panel.view_combo.findData("dqde"))
    panel.redraw()

    def spans():
        out = []
        assert not any(getattr(c, "has_xerr", False)
                       for c in panel.canvas.ax.containers)
        for c in panel.canvas.ax.collections:
            if isinstance(c, LineCollection) and c.get_alpha() == 0.45:
                out += [abs(seg[1][0] - seg[0][0]) for seg in c.get_segments()]
        return out

    assert panel.span_check.isChecked()
    got = spans()
    assert got and all(w == pytest.approx(0.1, abs=0.01) for w in got)  # 0.1 V steps
    panel.span_check.setChecked(False)
    assert spans() == []


def test_the_dqde_checkboxes_show_only_on_dqde(win):
    """Reported 2026-12-04: both boxes act on dQ/dE only but showed on every view."""
    panel = _panel(win)
    for i in range(panel.view_combo.count()):
        panel.view_combo.setCurrentIndex(i)
        panel.redraw()
        on = panel.view_combo.currentData() == "dqde"
        assert panel.head_check.isHidden() != on
        assert panel.span_check.isHidden() != on
