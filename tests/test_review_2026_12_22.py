"""The 2026-12-22 review's GUI findings: a data file that cannot be read must neither
close the app nor leave another run's numbers on screen, an export must match the
screen, and what Save and Abort say must be true."""
import os
import shutil

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("qtpy")
pytest.importorskip("h5py")

from tests.test_staircase_views import gitt_win                  # noqa: E402,F401
from tests.test_titration_panel import _staircase, app, win      # noqa: E402,F401


def _text(canvas):
    return " ".join(" ".join(t.get_text().split())
                    for t in canvas.ax.texts + canvas.fig.texts)


def _show(panel, view):
    panel.view_combo.setCurrentIndex(panel.view_combo.findData(view))
    panel.redraw()


def _panel(w, kind):
    panel = getattr(w.analysis_tab, kind)
    panel.refresh()
    assert panel.results
    return panel


def _truncate(path):
    path.write_bytes(path.read_bytes()[:3000])


@pytest.mark.parametrize("view", ["timeline", "overlay", "spectra", "bands"])
def test_a_pitt_view_of_an_unreadable_file_says_so(win, view):
    panel = _panel(win, "titration_panel")
    _truncate(panel._path())
    _show(panel, view)                              # raised in a slot: app closed
    assert "could not be read" in _text(panel.canvas)


@pytest.mark.parametrize("view", ["timeline", "step", "spectra"])
def test_a_gitt_view_of_an_unreadable_file_says_so(gitt_win, view):
    panel = _panel(gitt_win, "gitt_panel")
    _truncate(panel._path())
    _show(panel, view)
    assert "could not be read" in _text(panel.canvas)


@pytest.mark.parametrize("which, suffix", [("titration_panel", "_pitt.h5"),
                                           ("gitt_panel", "_gitt.h5")])
def test_another_runs_numbers_never_stand_under_an_unreadable_one(
        request, tmp_path, which, suffix):
    w = request.getfixturevalue("win" if which == "titration_panel" else "gitt_win")
    panel = _panel(w, which)
    n, old = len(panel.results), panel._path()
    keep = tmp_path / "keep.h5"
    shutil.copy(old, keep)
    _truncate(old)                                  # the SAME run, busy: kept
    os.utime(old, (1, 1))
    panel.refresh()
    assert len(panel.results) == n
    shutil.copy(keep, old)
    other = tmp_path / "other_run"
    other.mkdir()
    (other / ("other_run" + suffix)).write_bytes(b"not an h5")
    w.run_folder = other                            # ANOTHER run: cleared, and said
    panel.refresh()
    assert panel.results == [] and panel.table.rowCount() == 0
    assert "other_run" in _text(panel.canvas) and "could not be read" in _text(panel.canvas)
    w.run_folder = old.parent
    panel.refresh()
    assert len(panel.results) == n


def test_a_pitt_step_with_no_steady_current_still_draws(win):
    panel = _panel(win, "titration_panel")
    panel.results[1].i_ss = None                    # under 3 samples: Abort just after
    panel.step_combo.setCurrentIndex(1)
    _show(panel, "step")
    assert "I_ss not available" in _text(panel.canvas)


def test_an_unreadable_film_file_does_not_keep_the_last_runs_r(win, tmp_path):
    bar = win.analysis_tab.film_bar
    bar.r_spin.setValue(85.0)
    other = tmp_path / "other_run"
    other.mkdir()
    (other / "other_run_film.json").write_text("{bad")
    win.run_folder = other
    bar.refresh()
    assert bar.error and bar.r_typed() is None


@pytest.mark.parametrize("view", ["kk", "cprime"])
def test_exported_impedance_figures_keep_the_log_frequency_axis(win, view):
    panel = win.analysis_tab.impedance_panel
    panel.refresh()
    _show(panel, view)
    assert panel.canvas.ax.get_xscale() == "log"
    fig = panel.canvas.render_to_figure(panel.canvas.last_draw(), figsize=(6.5, 4.5),
                                        dpi=50)
    assert fig.axes[0].get_xscale() == "log"


def test_exported_plots_keep_their_guide_lines():
    from gui.widgets.plot_canvas import MplCanvas
    from qtpy.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])
    canvas = MplCanvas()
    canvas.plot_multi_xy([([0, 1], [1, 2], "a")], "x", "y", zero_line=True,
                         mark_x=(0.5, " current off"))
    fig = canvas.render_to_figure(canvas.last_draw(), figsize=(6.5, 4.5), dpi=50)
    lines = [ln.get_xydata().tolist() for ln in fig.axes[0].get_lines()]
    assert [[0, 0], [1, 0]] in lines and [[0.5, 0], [0.5, 1]] in lines
    assert any("current off" in t.get_text() for t in fig.axes[0].texts)


class _Worker:
    def __init__(self, **settings):
        self.settings = settings


def test_the_abort_question_says_what_happens_to_the_cell(win):
    from spec_echem.data import DATA_TYPE_CV, DATA_TYPE_PITT
    from spec_echem.experiment import Segment
    from spec_echem.settings import DEFAULT_SETTINGS
    tab = win.run_tab
    pitt = Segment("PITT", DATA_TYPE_PITT, 0, 5, 0.1, True)
    try:
        tab._worker = _Worker(**dict(DEFAULT_SETTINGS, potentiostat_mode="external"))
        text = tab._abort_text()
        assert "cannot switch the cell" in text and "goes off now" not in text
        on = dict(DEFAULT_SETTINGS, potentiostat_mode="python", pitt_enabled=True,
                  pitt_eis_enabled=True)
        tab._worker, tab._current_segment = _Worker(**on), pitt
        assert "frequency in hand" in tab._abort_text()
        tab._current_segment = Segment("CV", DATA_TYPE_CV, 0, 5, 0.1, True)
        text = tab._abort_text()
        assert "goes off now" in text and "frequency" not in text
    finally:
        tab._worker = tab._current_segment = None


def test_a_saved_test_scan_keeps_the_dark_and_reference_it_was_taken_with(
        win, tmp_path, monkeypatch):
    from qtpy.QtWidgets import QFileDialog
    from tests.test_gui_layout import _connected_with_dark_ref
    tab = _connected_with_dark_ref(win, tmp_path)
    tab.on_measure_test()
    dark, ref = win.dark.copy(), win.ref.copy()
    first, second = tmp_path / "one.txt", tmp_path / "two.txt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(first), ""))
    win.dark, win.ref = dark + 50.0, ref * 0.5      # re-collected after the scan
    tab.on_save_test()
    data = np.loadtxt(first)
    np.testing.assert_allclose(data[:, 3], dark)
    np.testing.assert_allclose(data[:, 4], ref)
    # Loaded and saved again: still the file's own.
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(first), ""))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(second), ""))
    tab.on_load_test()
    tab.on_save_test()
    np.testing.assert_allclose(np.loadtxt(second), data)


def test_connecting_without_the_avantes_library_says_so(win, monkeypatch):
    from spec_echem import spectrometer
    monkeypatch.setattr(spectrometer, "AVASPEC_AVAILABLE", False)
    monkeypatch.setattr(spectrometer, "AVASPEC_IMPORT_ERROR", "No module named 'avaspec'")
    tab = win.instrument_tab
    tab.simulated_check.setChecked(False)
    tab.on_connect()
    text = tab.spec_detail.text()
    assert "Avantes library" in text and "No module named 'avaspec'" in text
    assert "Simulated" in text and "AVS_Init" not in text
