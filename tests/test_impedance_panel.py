"""The Impedance and Compare tabs under the Analysis fit plot (2026-12-05): every
sweep fitted with every model for review, and GITT / PITT / impedance on one plot."""
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("qtpy")
pytest.importorskip("h5py")

from spec_echem import impedance as imp                          # noqa: E402
from tests.test_titration_panel import _staircase, app, win      # noqa: E402,F401


def _imp(w):
    panel = w.analysis_tab.impedance_panel
    panel.refresh()
    return panel


def test_only_the_swept_steps_are_listed_and_each_has_every_model(win):
    panel = _imp(win)
    swept = [r.index for r in win.analysis_tab.titration_panel.results
             if r.sweep is not None]
    assert swept[:3] == [0, 2, 4] and len(swept) < len(panel.tab.titration_panel.results)
    assert [panel.step_combo.itemData(i) for i in range(panel.step_combo.count())] \
        == swept
    rows = panel.rows()
    assert len(rows) == len(swept) * len(imp.MODELS) == panel.table.rowCount()
    for step in swept:
        mine = [r for r in rows if r["step"] == step]
        assert sum(r["best"] == "yes" for r in mine) == 1
        assert min(r["dAICc"] for r in mine) == 0.0


def test_the_fit_views_put_the_residuals_above_the_data(win):
    panel = _imp(win)
    for view in ("nyquist", "bode"):
        panel.view_combo.setCurrentIndex(panel.view_combo.findData(view))
        panel.step_combo.setCurrentIndex(1)
        panel.redraw()
        canvas = panel.canvas
        assert canvas.resid_ax.get_position().y0 > canvas.ax.get_position().y0
        labels = [ln.get_label() for ln in canvas.ax.get_lines()]
        assert "data" in labels
        assert sum(any(lab.startswith(imp.MODEL_LABELS[m]) for lab in labels)
                   for m in imp.MODELS) == len(imp.MODELS)
        # Export replays the same figure, and its data has every model's curve.
        assert canvas.last_draw() is not None
        frame = canvas.last_data()
        assert {"f_Hz", "Zre_ohm", "cpe_randles_Zre_ohm"} <= set(frame.columns)
        fig = canvas.render_to_figure(canvas.last_draw(), figsize=(6.5, 5), dpi=50)
        assert len(fig.axes) == len(canvas.fig.axes)


def test_one_model_can_be_drawn_alone(win):
    panel = _imp(win)
    panel.view_combo.setCurrentIndex(panel.view_combo.findData("nyquist"))
    panel.model_combo.setCurrentIndex(panel.model_combo.findData("cpe_randles"))
    panel.redraw()
    labels = [ln.get_label() for ln in panel.canvas.ax.get_lines()
              if not ln.get_label().startswith("_")]
    assert labels == [l for l in labels if l == "data"
                      or l.startswith("CPE Randles")]
    assert len(labels) == 2


def test_a_fit_figure_stays_on_the_page_and_its_legend_off_the_data(win):
    """2026-12-22: the footnote's height was added to the panels' top edge, so an
    exported fit lost its title and most of its residuals; and four models'
    parameters made a legend that covered the data."""
    panel = _imp(win)
    for view in ("nyquist", "bode"):
        panel.view_combo.setCurrentIndex(panel.view_combo.findData(view))
        panel.redraw()
        fig = panel.canvas.render_to_figure(panel.canvas.last_draw(),
                                            figsize=(6.4, 3.8), dpi=100)
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        agg = FigureCanvasAgg(fig)
        agg.draw()
        assert max(ax.get_tightbbox(agg.get_renderer()).y1
                   for ax in fig.axes) <= fig.bbox.height + 1
        labels = [t.get_text() for t in panel.canvas.ax.get_legend().get_texts()]
        assert not any("\n" in lab for lab in labels), labels
    panel.model_combo.setCurrentIndex(panel.model_combo.findData("cpe_randles"))
    panel.redraw()
    assert any("rct" in t.get_text()
               for t in panel.canvas.ax.get_legend().get_texts())


def test_the_nyquist_fills_the_page_and_every_model_shows(win):
    """2026-12-22, on the rig: the main graph had 40% of the height with an empty band
    over it, and three models that fit alike showed as one line."""
    panel = _imp(win)
    panel.view_combo.setCurrentIndex(panel.view_combo.findData("nyquist"))
    panel.redraw()
    canvas = panel.canvas
    fig = canvas.render_to_figure(canvas.last_draw(), figsize=(7, 4.8), dpi=100)
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    FigureCanvasAgg(fig).draw()
    main = min(fig.axes, key=lambda a: a.get_position().y0)
    assert main.get_position().height > 0.48
    models = [ln for ln in canvas.ax.get_lines() if ln.get_label() != "data"]
    assert len(models) == len(imp.MODELS)
    assert len({ln.get_linewidth() for ln in models}) == 1       # none looks heavier
    # Where the first three coincide each color must be seen: look at the pixels.
    x, y = models[0].get_data()
    for ln in models[1:3]:
        ln.set_data(x, y)
    from matplotlib.colors import to_rgb
    canvas.ax.get_legend().remove()
    canvas.resid_ax.set_visible(False)
    agg = FigureCanvasAgg(canvas.fig)
    agg.draw()
    px = np.asarray(agg.buffer_rgba())[..., :3].reshape(-1, 3).astype(float) / 255
    for ln in models[:3]:
        near = np.abs(px - np.array(to_rgb(ln.get_color()))).max(axis=1) < 0.08
        assert near.sum() > 20, ln.get_label()


def test_enlarging_the_window_leaves_no_gap_over_the_footnote(win):
    """matplotlib < 3.6 only: the panels kept the small window's footnote band."""
    panel = _imp(win)
    panel.view_combo.setCurrentIndex(panel.view_combo.findData("nyquist"))
    canvas = panel.canvas

    def bottom():
        canvas.fig.canvas.draw()
        return min(ax.get_position().y0 for ax in canvas.fig.axes)
    canvas.fig.set_size_inches(4.5, 2.6)
    panel.redraw()
    small = bottom()
    canvas.fig.set_size_inches(7, 4.8)
    canvas._on_resize(None)
    grown = bottom()
    panel.redraw()
    assert grown == pytest.approx(bottom(), abs=0.01) and grown < small - 0.05


def test_every_view_draws_and_the_kk_view_states_its_verdict(win):
    panel = _imp(win)
    for i in range(panel.view_combo.count()):
        panel.view_combo.setCurrentIndex(i)
        panel.redraw()
    panel.view_combo.setCurrentIndex(panel.view_combo.findData("kk"))
    panel.redraw()
    text = " ".join(" ".join(t.get_text().split()) for t in panel.canvas.fig.texts)
    assert "passes" in text


def test_a_run_without_sweeps_says_where_they_come_from(win, monkeypatch):
    panel = win.analysis_tab.impedance_panel
    for r in win.analysis_tab.titration_panel.compute():
        monkeypatch.setattr(r, "sweep", None)
    panel.compute()
    panel.redraw()
    text = " ".join(" ".join(t.get_text().split()) for t in panel.canvas.ax.texts
                    + panel.canvas.fig.texts)
    assert "impedance box" in text


# --- Compare ---------------------------------------------------------------------

def test_compare_draws_every_technique_and_takes_added_runs(win, tmp_path):
    from tests.test_gitt_run import _run, quick
    panel = win.analysis_tab.compare_panel
    panel.refresh()
    methods = {p["method"] for p in panel.points}
    assert "PITT" in methods and "impedance Rs + Rct" in methods
    _steps, gitt_path, _record = _run(tmp_path / "gitt", quick())
    panel.add_run(gitt_path.parent)
    assert any(p["method"] == "GITT" for p in panel.points)
    assert len({p["run"] for p in panel.points}) == 2
    for i in range(panel.quantity_combo.count()):
        panel.quantity_combo.setCurrentIndex(i)
        panel.redraw()
    panel.quantity_combo.setCurrentIndex(panel.quantity_combo.findData("C"))
    panel.redraw()
    labels = [ln.get_label() for ln in panel.canvas.ax.get_lines()]
    assert any(lab.startswith("GITT") for lab in labels)
    assert any(lab.startswith("PITT") for lab in labels)
    assert panel.table.rowCount() == len(panel.points)
    panel.on_clear()
    assert all(p["method"] != "GITT" for p in panel.points)


def test_compare_follows_the_typed_r(win):
    panel = win.analysis_tab.compare_panel
    win.analysis_tab.film_bar.r_spin.setValue(0.0)
    panel.refresh()
    before = {p["method"] for p in panel.points if p["quantity"] == "D"}
    win.analysis_tab.film_bar.r_spin.setValue(900.0)
    panel.refresh()
    after = {p["method"] for p in panel.points if p["quantity"] == "D"}
    assert any("lower bound" in m for m in before)
    assert "PITT" in after


# --- log / linear on every log-axis plot (requested 2026-12-13) -------------------

def _pick(combo, key):
    combo.setCurrentIndex(combo.findData(key))


def test_pitt_d_and_one_step_switch_between_log_and_linear(win):
    panel = win.analysis_tab.titration_panel
    win.analysis_tab.film_bar.r_spin.setValue(750.0)
    panel.refresh()
    _pick(panel.view_combo, "d")
    panel.redraw()
    assert panel.d_scale_combo.isVisibleTo(panel)
    assert not panel.scale_combo.isVisibleTo(panel)
    assert panel.canvas.ax.get_yscale() == "log"
    _pick(panel.d_scale_combo, "linear")
    assert panel.canvas.ax.get_yscale() == "linear"
    # One step: the current axis's three choices, and signed means signed.
    _pick(panel.view_combo, "step")
    # step 0 sits at the starting potential: no current to draw
    step = next(r.index for r in panel.results if r.k_long is not None and r.index > 0)
    _pick(panel.step_combo, step)
    _pick(panel.scale_combo, "log")
    panel.redraw()
    assert panel.scale_combo.isVisibleTo(panel)
    assert not panel.d_scale_combo.isVisibleTo(panel)
    assert panel.canvas.ax.get_yscale() == "log"
    assert panel.canvas.ax.get_ylabel().startswith("|I - I_ss|")
    _pick(panel.scale_combo, "linear")
    assert panel.canvas.ax.get_yscale() == "linear"
    assert panel.canvas.ax.get_ylabel().startswith("I - I_ss")
    _pick(panel.scale_combo, "symlog")
    assert panel.canvas.ax.get_yscale() == "symlog"
    # Signed is signed: a return step's current is cathodic, below zero.
    back = next(r.index for r in panel.results if r.role == "return")
    _pick(panel.step_combo, back)
    _pick(panel.scale_combo, "linear")
    data = next(ln for ln in panel.canvas.ax.get_lines()
                if ln.get_label().endswith("the hold"))
    assert min(data.get_ydata()) < 0


def test_impedance_bode_and_cprime_switch_the_value_axis_not_frequency(win):
    panel = _imp(win)
    _pick(panel.view_combo, "nyquist")
    panel.redraw()
    assert not panel.scale_combo.isVisibleTo(panel)
    for view in ("bode", "cprime"):
        _pick(panel.view_combo, view)
        _pick(panel.scale_combo, "log")
        panel.redraw()
        assert panel.scale_combo.isVisibleTo(panel)
        assert panel.canvas.ax.get_yscale() == "log"
        _pick(panel.scale_combo, "linear")
        assert panel.canvas.ax.get_yscale() == "linear"
        assert panel.canvas.ax.get_xscale() == "log"


def test_compare_offers_the_axis_only_for_log_quantities(win):
    panel = win.analysis_tab.compare_panel
    panel.refresh()
    _pick(panel.quantity_combo, "C")
    assert not panel.scale_combo.isVisibleTo(panel)
    _pick(panel.quantity_combo, "D")
    _pick(panel.scale_combo, "log")
    panel.redraw()
    assert panel.scale_combo.isVisibleTo(panel)
    assert panel.canvas.ax.get_yscale() == "log"
    _pick(panel.scale_combo, "linear")
    assert panel.canvas.ax.get_yscale() == "linear"
