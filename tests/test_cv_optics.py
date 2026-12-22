"""A CV's optics against potential and its cycles (requested 2026-12-14)."""
import numpy as np
import pytest

from spec_echem import cv_optics as co

E0, W, H = 0.15, 0.05, 0.2           # a polaron that grows as a logistic in E


def _triangle(start, vertices, step=0.01):
    """A staircase CV through the vertices, step V per point."""
    pts = [start]
    for target in vertices:
        n = int(round(abs(target - pts[-1]) / step))
        pts += list(np.linspace(pts[-1], target, n + 1)[1:])
    return np.asarray(pts)


def _film(e):
    """Absorbance (3 wavelengths x n) at E: 500 nm bleaches, 650 nm flat, 800 nm
    grows. dA/dE at 800 nm peaks at E0 with height H / (4 W)."""
    g = 1.0 / (1.0 + np.exp(-(e - E0) / W))
    return np.vstack([0.5 - 0.6 * H * g, np.full(e.shape, 0.3), 0.1 + H * g])


def _run(start, vertices, rate=0.05, dt=0.1, noise=0.0):
    v = _triangle(start, vertices)
    path = np.concatenate([[0.0], np.cumsum(np.abs(np.diff(v)))])
    t = np.arange(0.0, path[-1] / rate + 1e-9, dt)
    e = np.interp(t * rate, path, v)
    a = _film(e)
    if noise:
        a = a + np.random.default_rng(1).normal(0, noise, a.shape)
    return v, t + 3.0, a          # spectra times need not start at 0


WL = np.array([500.0, 650.0, 800.0])


def test_cycles_count_from_a_start_in_the_middle():
    v = _triangle(0.0, [-0.5, 0.5, -0.5, 0.5, -0.5, 0.0])
    c = co.cv_cycles(v)
    assert c.max() == 3 and c[0] == 1
    assert np.all(np.diff(c) >= 0)


def test_cycles_count_from_a_start_at_a_vertex():
    v = _triangle(-0.5, [0.5, -0.5, 0.5, -0.5])
    assert co.cv_cycles(v).max() == 2


def test_noise_at_the_start_potential_does_not_split_a_cycle():
    v = _triangle(0.0, [-0.5, 0.5, -0.5, 0.0])
    v = v + np.random.default_rng(0).normal(0, 0.0005, v.size)
    assert co.cv_cycles(v).max() == 2


def test_each_spectrum_gets_the_potential_it_was_taken_at():
    v, t, _a = _run(0.0, [-0.5, 0.5, 0.0])
    e, _near = co.spectra_potential(v, t, 0.05)
    assert abs(e[0] - 0.0) < 1e-9 and abs(e[-1] - 0.0) < 0.006
    assert abs(e.min() + 0.5) < 0.006 and abs(e.max() - 0.5) < 0.006


def test_a_and_dadE_recover_the_film_and_both_directions_agree():
    v, t, a = _run(0.0, [-0.5, 0.5, -0.5, 0.0])
    r = co.cv_optics(a, WL, t, v, 0.05, smooth_mv=20)
    assert r["auto"] and r["bands"] == {"bleach": 500.0, "polaron": 800.0}
    assert r["n_cycles"] == 2
    pol = [c for c in r["curves"] if c["band"] == "polaron"
           and (c["e"].max() - c["e"].min()) > 0.9]
    assert {c["direction"] for c in pol} == {"oxidizing", "reducing"}
    for c in pol:
        k = int(np.nanargmax(c["dadE"]))
        assert abs(c["e"][k] - E0) < 0.01
        assert abs(c["dadE"][k] - H / (4 * W)) / (H / (4 * W)) < 0.05
    bleach = [c for c in r["curves"] if c["band"] == "bleach"]
    assert all(np.nanmin(c["dadE"]) < 0 for c in bleach)


def test_chosen_wavelengths_are_used_as_given():
    v, t, a = _run(0.0, [-0.5, 0.5, 0.0])
    r = co.cv_optics(a, WL, t, v, 0.05, chosen_wl={"polaron": 790.0})
    assert not r["auto"] and r["bands"] == {"polaron": 800.0}
    assert {c["band"] for c in r["curves"]} == {"polaron"}


def test_the_window_smooths_noise_without_moving_the_peak():
    v, t, a = _run(0.0, [-0.5, 0.5, 0.0], noise=0.002)
    r = co.cv_optics(a, WL, t, v, 0.05, smooth_mv=40)
    up = next(c for c in r["curves"] if c["band"] == "polaron"
              and c["direction"] == "oxidizing" and c["e"].max() > 0.4)
    k = int(np.nanargmax(up["dadE"]))
    assert abs(up["e"][k] - E0) < 0.03


# --- Analysis > CV: the optics views ---------------------------------------------

def _optics_window(window, tmp_path):
    """The loaded run holds a CV on disk (two full cycles and a partial third,
    counted through 0 V going down) and its spectra in memory."""
    import pandas as pd
    from spec_echem.data import DATA_TYPE_CV, write_echem_file, EchemData
    from spec_echem.experiment import Segment
    v, t, a = _run(0.0, [-0.5, 0.5, -0.5, 0.5, -0.5, 0.0])
    write_echem_file(EchemData(time=np.arange(v.size) * 0.2, potential=v,
                               current=np.zeros(v.size)), DATA_TYPE_CV, 0, tmp_path, "run")
    window.results = {"CV": pd.DataFrame(a, index=WL, columns=t)}
    window.segments_by_label = {"CV": Segment("CV", DATA_TYPE_CV, 0, t.size, 0.1, True)}
    window.run_folder = tmp_path / "run"
    window.loaded_run_settings = {"cv_scan_rate": 50.0}
    window._potential_cache.clear()
    return window.analysis_tab.cv_panel


def test_the_cv_tab_draws_a_vs_e_and_dadE_a_colour_per_cycle(window, tmp_path):
    pytest.importorskip("qtpy")
    panel = _optics_window(window, tmp_path)
    combo = panel.view_combo
    combo.setCurrentIndex(combo.findData("a_e"))
    assert panel.optics_row.isVisibleTo(panel) and not panel.dos_row.isVisibleTo(panel)
    assert not panel.smooth_spin.isVisibleTo(panel)
    ax = panel.canvas.ax
    assert ax.get_xlabel() == "Potential (V)" and ax.get_ylabel() == "Absorbance"
    # Range and scan rate in the title, worded as on the current CV's title.
    assert ax.get_title().endswith("\n-0.500 to +0.500 V, 50 mV/s")
    assert panel.wl_spin.value() == 800.0                 # auto found the polaron
    legend = [ln.get_label() for ln in ax.get_lines()
              if not ln.get_label().startswith("_")]
    assert legend == ["cycle 1", "cycle 2", "cycle 3"]   # the last one partial
    colours = {ln.get_label().lstrip("_"): ln.get_color() for ln in ax.get_lines()}
    from matplotlib.colors import to_hex
    from gui.styles import CYCLE_COLORS
    assert {k: to_hex(v) for k, v in colours.items()} == {
        f"cycle {c}": CYCLE_COLORS[c - 1] for c in (1, 2, 3)}   # fixed per cycle
    styles = {ln.get_linestyle() for ln in ax.get_lines()}
    assert styles == {"-", "--"}
    # The direction key is the legend's FIRST row, so the line styles read without
    # the footnote: "── E ↑  - - E ↓", then one row per cycle.
    shown = ax.get_legend()
    assert [t.get_text() for t in shown.get_texts()] == ["E ↓", "cycle 1", "cycle 2",
                                                         "cycle 3"]
    panel.canvas.draw()
    texts = [a for a in shown.findobj()
             if hasattr(a, "get_text") and a.get_text() == "E ↑"]
    assert texts, "the key must name the solid sample E ↑"
    assert shown._loc == 2                                # upper left, every time

    combo.setCurrentIndex(combo.findData("dade"))
    assert panel.smooth_spin.isVisibleTo(panel)
    full = [ln for ln in panel.canvas.ax.get_lines()
            if np.ptp(ln.get_xdata()) > 0.9]
    for ln in full:
        y = np.asarray(ln.get_ydata(), float)
        k = int(np.nanargmax(y))
        assert abs(ln.get_xdata()[k] - E0) < 0.02
    # the bleach, and a typed wavelength turns auto off
    panel.band_combo.setCurrentIndex(panel.band_combo.findData("bleach"))
    assert panel.wl_spin.value() == 500.0
    bleach = np.concatenate([np.asarray(ln.get_ydata(), float)
                             for ln in panel.canvas.ax.get_lines()])
    assert np.nanmax(bleach) < 0                          # a bleach falls with E
    panel.wl_spin.setValue(650.0)
    assert not panel.wl_auto.isChecked()
    assert "650 nm" in panel.canvas.ax.get_title()
    assert panel.canvas.ax.get_title().endswith(", 50 mV/s")   # dA/dE too
    assert panel._export_name() == "cv_dade_650nm"   # two bands never share a file
    # A typed wavelength names no band: the Band box only steers the auto pick.
    assert panel._notes[0] == "650 nm (typed)"
    assert not any("π–π*" in n or "polaron" in n for n in panel._notes)
    # A bleach's A falls with E, filling the upper left: the legend moves right.
    panel.wl_auto.setChecked(True)
    combo.setCurrentIndex(combo.findData("a_e"))
    assert panel.wl_spin.value() == 500.0
    assert panel.canvas.ax.get_legend()._loc == 1         # upper right
    # back to the DOS: its own controls again
    combo.setCurrentIndex(combo.findData("dos"))
    assert panel._export_name() == "cv_dos"               # the DOS has no wavelength
    assert panel.dos_row.isVisibleTo(panel) and not panel.optics_row.isVisibleTo(panel)


def test_the_optics_views_say_what_is_missing(window, tmp_path):
    pytest.importorskip("qtpy")
    panel = _optics_window(window, tmp_path)
    window.results = {}
    panel.view_combo.setCurrentIndex(panel.view_combo.findData("a_e"))
    text = " ".join(t.get_text() for t in panel.canvas.ax.texts + panel.canvas.fig.texts)
    assert "no CV spectra" in text


@pytest.fixture
def window(app_qt):
    import gui.main_window as _mw
    from unittest.mock import patch
    with patch.object(_mw, "load_bench_defaults", lambda *a, **k: ({}, [])):
        win = _mw.MainWindow()
    win.show()
    yield win
    win.close()
    win.deleteLater()


@pytest.fixture(scope="module")
def app_qt():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("qtpy")
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_the_results_tab_colours_each_cv_cycle(window, tmp_path):
    """I vs E and the CV's absorbance vs time: each cycle number its FIXED colour,
    reducing dashed (2026-12-14; fixed colours and dashes 2026-12-16)."""
    pytest.importorskip("qtpy")
    from matplotlib.colors import to_hex
    from spec_echem.gamry_data import read_cv
    from spec_echem.data import echem_txt_path, DATA_TYPE_CV
    from gui.styles import CYCLE_COLORS
    _optics_window(window, tmp_path)
    r = window.results_tab
    df = read_cv(echem_txt_path(tmp_path / "run", DATA_TYPE_CV, 0))
    r.echem_canvas.show_cv(df)

    def by_cycle(ax):
        out = {}
        for ln in ax.get_lines():
            out.setdefault(to_hex(ln.get_color()), set()).add(ln.get_linestyle())
        return out

    lines = r.echem_canvas.ax.get_lines()
    assert [ln.get_label() for ln in lines
            if not ln.get_label().startswith("_")] == ["cycle 1", "cycle 2", "cycle 3"]
    named = {ln.get_label(): to_hex(ln.get_color()) for ln in lines
             if not ln.get_label().startswith("_")}
    assert named == {f"cycle {c}": CYCLE_COLORS[c - 1] for c in (1, 2, 3)}
    assert all(ln.get_linestyle() == "-" for ln in lines
               if not ln.get_label().startswith("_"))   # the legend shows colour only
    styles = by_cycle(r.echem_canvas.ax)
    assert styles[CYCLE_COLORS[0]] == {"-", "--"}         # cycle 1 swept both ways
    assert r.echem_canvas.ax.get_legend()._loc == 2       # upper left
    # Fewer cycles: cycle 2 keeps cycle 2's colour (viridis over n moved it).
    cut = df.iloc[:int(len(df) * 0.55)]
    r.echem_canvas.show_cv(cut)
    named2 = {ln.get_label(): to_hex(ln.get_color())
              for ln in r.echem_canvas.ax.get_lines()
              if not ln.get_label().startswith("_")}
    assert named2["cycle 2"] == CYCLE_COLORS[1] and "cycle 3" not in named2
    r.wl_auto.setChecked(False)
    r.analysis_wl.setValue(800.0)
    r._plot_kinetics("CV", window.results["CV"])
    names = [ln.get_label() for ln in r.canvas.ax.get_lines()
             if not ln.get_label().startswith("_")]
    assert names == ["800 nm, cycle 1", "800 nm, cycle 2", "800 nm, cycle 3"]
    kin = by_cycle(r.canvas.ax)
    assert kin[CYCLE_COLORS[0]] == {"-", "--"} and kin[CYCLE_COLORS[1]] == {"-", "--"}


def test_cycle_colours_repeat_past_the_list():
    pytest.importorskip("qtpy")
    from gui.styles import CYCLE_COLORS, cycle_color
    n = len(CYCLE_COLORS)
    assert [cycle_color(c) for c in range(1, n + 1)] == list(CYCLE_COLORS)
    assert cycle_color(n + 1) == cycle_color(1) and cycle_color(n + 2) == cycle_color(2)


def test_cv_rising_marks_each_sweep_and_ignores_vertex_jitter():
    from spec_echem.cv_optics import cv_rising
    up = np.linspace(0.0, 1.0, 101)
    down = up[::-1]
    v = np.concatenate([up, down[1:], up[1:51]])
    r = cv_rising(v)
    assert r[:100].all() and not r[102:200].any() and r[202:].all()
    # A 10 mV wobble near the top vertex is a pause, not a sweep: the style holds
    # dashed through it instead of flickering back to solid.
    wob = np.concatenate([np.linspace(0.995, 0.985, 5), np.linspace(0.987, 0.995, 5)])
    j = np.concatenate([up, down[1:2], wob, np.linspace(0.98, 0.0, 99)])
    rj = cv_rising(j)
    assert rj[:100].all() and not rj[102:].any()
    # A CV that starts by reducing starts dashed.
    assert not cv_rising(np.concatenate([down, up[1:]]))[:100].any()


def test_the_legend_goes_to_the_emptiest_corner():
    """A polaron rises with E (upper left free), a bleach falls (upper right free),
    a bleach's dA/dE dips (the lower corners free). 2026-12-14."""
    pytest.importorskip("qtpy")
    from gui.widgets.plot_canvas import _emptiest_corner
    e = np.linspace(-0.5, 0.8, 200)
    rise = 1 / (1 + np.exp(-(e - 0.2) / 0.05))
    assert _emptiest_corner([(e, rise)]) == "upper left"
    assert _emptiest_corner([(e, 1 - rise)]) == "upper right"
    assert _emptiest_corner([(e, -np.exp(-((e - 0.15) / 0.1) ** 2))]) == "lower left"
    assert _emptiest_corner([]) == "upper left"


def test_the_data_tab_cursor_reads_kinetics_and_echem_never_spectra(window, tmp_path):
    """Requested 2026-12-15: one Cursor box on the Data tab. The spectra view keeps
    its click-to-pick wavelength, so the readout is never on it."""
    pytest.importorskip("qtpy")
    _optics_window(window, tmp_path)
    r = window.results_tab
    combo = r.view_combo
    assert not r.cursor_check.isChecked()                 # off by default
    assert not r.canvas.readout_on() and not r.echem_canvas.readout_on()
    combo.setCurrentIndex(combo.findData("spectra"))
    r.cursor_check.setChecked(True)
    assert r.echem_canvas.readout_on() and not r.canvas.readout_on()
    combo.setCurrentIndex(combo.findData("kinetics"))
    assert r.canvas.readout_on() and r.echem_canvas.readout_on()
    combo.setCurrentIndex(combo.findData("spectra"))
    assert not r.canvas.readout_on()
    r.cursor_check.setChecked(False)
    assert not r.canvas.readout_on() and not r.echem_canvas.readout_on()
