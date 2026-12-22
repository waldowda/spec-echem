"""The "not yet validated" labels (2026-12-22): under the plot, so an exported figure
carries them, and in the saved tables' notes; never in place of a result."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("qtpy")
pytest.importorskip("h5py")

from gui.styles import NOT_VALIDATED, NOT_VALIDATED_TIP          # noqa: E402
from tests.test_staircase_views import gitt_win                  # noqa: E402,F401
from tests.test_titration_panel import app, win                  # noqa: E402,F401


def _shown(fig):
    return " ".join(" ".join(t.get_text().split()) for t in fig.texts)


def _check(panel, combo, view, line):
    combo.setCurrentIndex(combo.findData(view))
    panel.redraw()
    assert line in _shown(panel.canvas.fig)
    fig = panel.canvas.render_to_figure(panel.canvas.last_draw(), figsize=(6.5, 4.5),
                                        dpi=50)
    assert line in _shown(fig)                      # exported too
    assert line in panel._notes


def test_the_pitt_d_says_so_and_its_charge_views_do_not(win):
    panel = win.analysis_tab.titration_panel
    win.analysis_tab.film_bar.r_spin.setValue(900.0)
    panel.refresh()
    _check(panel, panel.view_combo, "d", NOT_VALIDATED["d"])
    assert panel.view_combo.toolTip() == NOT_VALIDATED_TIP["pitt_d"]
    panel.view_combo.setCurrentIndex(panel.view_combo.findData("dqde"))
    panel.redraw()
    assert NOT_VALIDATED["d"] not in _shown(panel.canvas.fig)


def test_the_gitt_d_says_so(gitt_win):
    panel = gitt_win.analysis_tab.gitt_panel
    panel.refresh()
    for r in panel.results:                         # the fake film has no D of its own
        r.d = r.d or 1e-10
    _check(panel, panel.view_combo, "d", NOT_VALIDATED["d"])
    assert panel.view_combo.toolTip() == NOT_VALIDATED_TIP["gitt_d"]


@pytest.mark.parametrize("view", ["nyquist", "bode"])
def test_the_impedance_fits_say_so_and_the_data_check_does_not(win, view):
    panel = win.analysis_tab.impedance_panel
    panel.refresh()
    _check(panel, panel.view_combo, view, NOT_VALIDATED["impedance"])
    panel.view_combo.setCurrentIndex(panel.view_combo.findData("kk"))
    panel.redraw()
    assert NOT_VALIDATED["impedance"] not in _shown(panel.canvas.fig)


def test_the_comparison_says_so(win):
    panel = win.analysis_tab.compare_panel
    panel.refresh()
    _check(panel, panel.quantity_combo, "D", NOT_VALIDATED["compare"])


def test_the_impedance_box_is_marked_experimental(win):
    assert "experimental" in win.parameters_tab._widgets["pitt_eis_enabled"].text()
