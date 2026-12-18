"""
Offscreen figure rendering: a saved figure must not inherit the window it was
drawn in.

This is the groundwork for figure export. The bug it forecloses is a real one --
three attempts at the linearity-plot legend in September 2026 failed because they
were developed against a wide Mac canvas and broke at the Win11 rig's ~6.4x3.8 in,
and the same cause makes a figure saved on one machine differ from the same figure
saved on the other.

Headless: forces the offscreen Qt platform, so it runs with no display.
"""
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("qtpy")

from qtpy.QtWidgets import QApplication            # noqa: E402
from gui.widgets.plot_canvas import MplCanvas      # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def canvas(app):
    return MplCanvas(xlabel="Time (s)", ylabel="Absorbance")


def test_the_rendered_figure_has_the_size_asked_for_not_the_widgets(canvas):
    """The whole point: output geometry is chosen, not inherited."""
    canvas.fig.set_size_inches(12.0, 3.0)          # a wide window, as on the Mac
    wl = np.linspace(400.0, 1100.0, 50)

    fig = canvas.render_to_figure(
        lambda: canvas.show_spectrum(wl, np.sin(wl / 100.0)),
        figsize=(6.5, 4.5), dpi=300)

    assert tuple(fig.get_size_inches()) == (6.5, 4.5)
    assert fig.dpi == 300
    # ...and the widget keeps the size it had.
    assert tuple(canvas.fig.get_size_inches()) == (12.0, 3.0)
    assert fig is not canvas.fig


def test_rendering_offscreen_leaves_the_on_screen_plot_alone(canvas):
    """A save must not disturb what the user is looking at."""
    wl = np.linspace(400.0, 1100.0, 50)
    canvas.show_spectrum(wl, np.ones_like(wl), title="on screen")
    before_ax = canvas.ax
    before_lines = len(canvas.ax.lines)

    canvas.render_to_figure(
        lambda: canvas.show_spectrum(wl, np.zeros_like(wl), title="offscreen"),
        figsize=(3.25, 2.4))

    assert canvas.ax is before_ax
    assert len(canvas.ax.lines) == before_lines
    assert canvas.ax.get_title() == "on screen"


def test_rendering_a_fit_restores_the_axis_labels_it_overwrites(canvas):
    """plot_fit assigns self._xlabel/_ylabel and creates resid_ax. Rendering one
    offscreen must not leave the widget relabeled or carrying stray axes."""
    t = np.linspace(0.0, 10.0, 40)
    y = 1.0 - np.exp(-t / 2.0)

    assert not hasattr(canvas, "resid_ax")
    canvas.render_to_figure(
        lambda: canvas.plot_fit(t, y, y, "Time (s)", "Charge (C)"),
        figsize=(6.5, 4.5))

    assert canvas._xlabel == "Time (s)" and canvas._ylabel == "Absorbance"
    assert not hasattr(canvas, "resid_ax")


def test_the_footnote_wraps_to_the_output_width_not_the_widgets(canvas):
    """The footnote is wrapped by the canvas because only it knows the width. That
    width must be the OUTPUT figure's, or a provenance line laid out for a wide Mac
    window runs off the edge of a narrow saved figure."""
    canvas.fig.set_size_inches(20.0, 4.0)          # absurdly wide widget
    note = ("run 20250710 — " + "measured at a fixed integration time ") * 3

    wide = canvas.render_to_figure(
        lambda: canvas.plot_multi_xy(
            [(np.arange(5.0), np.arange(5.0), "a")], "x", "y", footnote=note),
        figsize=(13.0, 4.5))
    narrow = canvas.render_to_figure(
        lambda: canvas.plot_multi_xy(
            [(np.arange(5.0), np.arange(5.0), "a")], "x", "y", footnote=note),
        figsize=(3.25, 4.5))

    lines = lambda fig: len(fig.texts[-1].get_text().splitlines())   # noqa: E731
    assert lines(narrow) > lines(wide), (
        f"narrow wrapped to {lines(narrow)} lines, wide to {lines(wide)} — the "
        "footnote is not following the output width")


def test_a_warning_footnote_stays_inside_every_export_preset(canvas):
    """Reported 2026-11-21: the bold red concern line on an exported Charge plot was
    cut off at both edges. The wrap guessed a character width too narrow for bold
    text; it must hold for the text as actually drawn, at every preset."""
    import matplotlib
    from gui.widgets.figure_dialog import PRESETS, preset_rc
    note = ("film 125 nm x 2.25 cm2 (measured 2026-11-21), volume +-4.6% not in the "
            "bars; bars: background model, integration, noise; largest bars: y "
            "+-1.5e+19; Q leaves out the charge before the first current sample "
            "(Q_head_max in the table); 7 step(s) ringed: not at equilibrium "
            "(reason in the table)")
    for label, size, pt in PRESETS:
        with matplotlib.rc_context(preset_rc(pt)):
            fig = canvas.render_to_figure(
                lambda: canvas.plot_multi_xy(
                    [(np.arange(5.0), np.arange(5.0), "a")], "x", "y",
                    footnote=note, footnote_warn=True),
                figsize=size, dpi=300)
            from matplotlib.backends.backend_agg import FigureCanvasAgg
            FigureCanvasAgg(fig).draw()
            r = fig.canvas.get_renderer()
            box = [t for t in fig.texts if t.get_text()][-1].get_window_extent(r)
            frame = fig.get_window_extent(r)
        assert box.x0 >= frame.x0 and box.x1 <= frame.x1, (
            f"{label}: footnote spans {box.x0:.0f}..{box.x1:.0f} px of "
            f"{frame.x0:.0f}..{frame.x1:.0f}")


def test_a_stamped_fit_figure_collides_with_neither_its_title_nor_its_footnote(app):
    """plot_fit builds a shared-x gridspec under CONSTRAINED layout, which
    tight_layout cannot handle: it warns and does nothing, so the footnote band was
    never reserved and provenance landed on top of the x-axis label. Reserving it
    through the engine then exposed the other end -- the engine does not treat a
    suptitle as part of the rect, so the residual panel climbed over the title.
    Both ends are checked here because fixing one is what revealed the other.
    """
    import warnings
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    canvas = MplCanvas(xlabel="Time (s)", ylabel="Absorbance")
    t = np.linspace(0.0, 20.0, 60)
    y = 0.5 * (1.0 - np.exp(-t / 4.0))

    fig = Figure(figsize=(6.5, 4.5), dpi=100, tight_layout=True)
    # RECORDED, not raised: turning the warning into an error makes tight_layout
    # abort instead of running, which hides the bug -- in production it runs, warns,
    # and repositions the axes anyway. An earlier version of this test did that and
    # passed against the broken code.
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with canvas._retarget(fig):
            canvas.plot_fit(t, y, y, "Time (s)", "Absorbance", title="A title")
            canvas._draw_footnote("20250710 · spec-echem 0.3.1")
    assert not [w for w in caught if "tight_layout" in str(w.message)], \
        "tight_layout was applied to a constrained gridspec"
    FigureCanvasAgg(fig)
    fig.canvas.draw()

    tops = [ax.get_position().y1 for ax in fig.axes]
    bottoms = [ax.get_position().y0 for ax in fig.axes]
    suptitle_y = max(tx.get_position()[1] for tx in fig.texts)
    footnote_y = min(tx.get_position()[1] for tx in fig.texts)

    assert max(tops) < suptitle_y - 0.01, "the panel climbed over the title"
    assert min(bottoms) > footnote_y + 0.01, "provenance landed on the x-axis label"


def test_a_stamped_fit_figure_keeps_its_labels_clear_as_drawn(app):
    """Seen on the rig 2026-12-17 (matplotlib 3.5.3, SpecEchem32): the footnote sat on
    the x-axis label AND the residual panel covered the main panel's offset text
    ("1e-5"). Checked on the drawn boxes, with charge-sized data so the offset
    text exists -- the test above uses data that never makes one."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    canvas = MplCanvas(xlabel="Time (s)", ylabel="Charge (C)")
    t = np.arange(0.0, 10.0, 0.1)
    fit = -2.65e-5 * (1.0 - np.exp(-t / 0.88))
    fig = Figure(figsize=(6.5, 4.5), dpi=100, tight_layout=True)
    with canvas._retarget(fig):
        canvas.plot_fit(t, fit + 1e-7 * np.sin(t), fit, "Time (s)", "Charge (C)",
                        title="A title")
        canvas._draw_footnote("20250710 · spec-echem 0.3.1")
    FigureCanvasAgg(fig)
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()

    main = min(fig.axes, key=lambda a: a.get_position().y0)
    resid = max(fig.axes, key=lambda a: a.get_position().y0)
    footnote = min(fig.texts, key=lambda tx: tx.get_position()[1])
    offset = main.yaxis.offsetText
    assert offset.get_text(), "no offset text drawn -- the data no longer exercise it"

    assert (main.xaxis.label.get_window_extent(renderer).y0
            > footnote.get_window_extent(renderer).y1), "footnote on the x-axis label"
    assert (offset.get_window_extent(renderer).y1
            < resid.get_window_extent(renderer).y0), "residual panel covers '1e-5'"


# 2026-10-01, reported from the rig: the fit legend sat on top of the transient. It
# used loc="best", which for a legend carrying the whole parameter block has no good
# option -- and then resolves DIFFERENTLY per machine and window size. It landed
# upper-right on the Mac and upper-left, over the data, on Win11, for the same fit.

def test_the_fit_legend_never_covers_the_transient(app):
    """The transient is always at t = 0, so the legend belongs on the right --
    whatever the window size, which is what makes it reproducible."""
    from gui.widgets.plot_canvas import _legend_corner

    t = np.linspace(0.0, 61.0, 400)
    decay = 0.13 + 0.22 * np.exp(-t / 0.47) + 0.085 * np.exp(-t / 2.67)
    growth = 0.50 - 0.35 * np.exp(-t / 2.0)
    note = "\n".join(["biexp  (+/- = 1 SD)"] + [f"parameter {i}" for i in range(9)])

    assert _legend_corner(decay) == "upper right"
    assert _legend_corner(growth) == "lower right"

    # The REAL parameter block, not a short stand-in: its width is set by the
    # longest line, and a tidy synthetic note hides the whole problem.
    full = ("biexp  (+/- = 1 SD)\nA = 0.1286 +/- 5.2e-05\nB1 = 0.2239 +/- 0.0017\n"
            "tau1 = 0.4705 +/- 0.0059 s\nB2 = 0.08511 +/- 0.0017\n"
            "tau2 = 2.672 +/- 0.042 s\n"
            "y(0) = 0.4376   (A + sum of prefactors)  vs data 0.443\n"
            "mean tau = 1.077 +/- 0.011 s (95% CI)\n599 pts\n"
            "resid: noise 0.00034, model-miss 0.0011 (0.3% of swing)")

    for trace in (decay, growth):
        for size in ((19.0, 3.0), (13.0, 4.0), (9.0, 3.0), (6.5, 4.5), (5.0, 3.0)):
            canvas = MplCanvas(xlabel="Time (s)", ylabel="Absorbance")
            canvas.fig.set_size_inches(*size)
            canvas.plot_fit(t, trace, trace, "Time (s)", "Absorbance", note=full)
            canvas.fig.canvas.draw()
            box = (canvas.ax.get_legend().get_window_extent()
                   .transformed(canvas.ax.transAxes.inverted()))
            # Either clear of the transient inside the axes, or moved outside them
            # entirely. Covering the rise is what must not happen.
            assert box.x0 > 0.35, (
                f"legend reaches x={box.x0:.2f} at {size} — over the transient")


def test_a_legend_too_wide_to_fit_moves_outside_the_axes(app):
    """Eleven lines will not fit beside the data on a laptop-sized panel. No corner
    helps and shrinking only reaches 5 pt, so it goes outside instead."""
    t = np.linspace(0.0, 61.0, 300)
    decay = 0.13 + 0.22 * np.exp(-t / 0.47)
    full = ("biexp  (+/- = 1 SD)\nA = 0.1286 +/- 5.2e-05\nB1 = 0.2239 +/- 0.0017\n"
            "tau1 = 0.4705 +/- 0.0059 s\nB2 = 0.08511 +/- 0.0017\n"
            "tau2 = 2.672 +/- 0.042 s\n"
            "y(0) = 0.4376   (A + sum of prefactors)  vs data 0.443\n"
            "mean tau = 1.077 +/- 0.011 s (95% CI)\n599 pts\n"
            "resid: noise 0.00034, model-miss 0.0011 (0.3% of swing)")

    narrow = MplCanvas(xlabel="Time (s)", ylabel="Absorbance")
    narrow.fig.set_size_inches(5.0, 3.0)
    narrow.plot_fit(t, decay, decay, "Time (s)", "Absorbance", note=full)
    narrow.fig.canvas.draw()
    box = (narrow.ax.get_legend().get_window_extent()
           .transformed(narrow.ax.transAxes.inverted()))
    assert box.x0 > 1.0, "a legend that cannot fit should move outside the axes"

    # ...and a panel with room keeps it inside, so nothing changes on a big window
    # or in the 6.5 x 4.5 export preset.
    wide = MplCanvas(xlabel="Time (s)", ylabel="Absorbance")
    wide.fig.set_size_inches(13.0, 4.0)
    wide.plot_fit(t, decay, decay, "Time (s)", "Absorbance", note=full)
    wide.fig.canvas.draw()
    box = (wide.ax.get_legend().get_window_extent()
           .transformed(wide.ax.transAxes.inverted()))
    assert 0.35 < box.x0 < 1.0, "it should still sit inside when there is room"


def test_a_long_review_reason_is_wrapped_and_does_not_squeeze_the_plot(app):
    """2026-12-09: a ~150-character NEEDS REVIEW line set the legend's width, so it
    went outside the axes and the plot got a quarter of a wide figure."""
    from gui.widgets.plot_canvas import LEGEND_COLS

    t = np.linspace(0.0, 30.0, 301)
    growth = 0.27 - 0.28 * np.exp(-t / 1.04)
    note = ("biexp  (+/- = 1 SD)  [NEEDS REVIEW — see below]\nA = 0.2721 +/- 0.0024\n"
            "y(0) = -0.01893   (A + sum of prefactors)  vs data 0.01777\n"
            "NEEDS REVIEW: one component carries 4.7% of the change (tau = 13.62 "
            "+/- 7.54): the data looks single-exponential - try exp\n"
            "resid: noise 0.0021, model-miss 0.0044 (1.7% of swing)")
    canvas = MplCanvas(xlabel="Time (s)", ylabel="Absorbance")
    canvas.fig.set_size_inches(16.0, 5.0)
    canvas.plot_fit(t, growth, growth, "Time (s)", "Absorbance", note=note,
                    fit_ok=False)
    canvas.fig.canvas.draw()
    texts = [tx.get_text() for tx in canvas.ax.get_legend().get_texts()]
    assert all(len(line) <= LEGEND_COLS for tx in texts for line in tx.split("\n"))
    assert "try exp" in texts[-1]                       # wrapped, not cut
    assert canvas.ax.get_position().width > 0.5, "the legend squeezed the plot"


def test_a_flat_or_tiny_trace_still_places_the_legend(app):
    """A degenerate trace must not raise or return something matplotlib rejects."""
    from gui.widgets.plot_canvas import _legend_corner

    assert _legend_corner(np.array([])) == "upper right"
    assert _legend_corner(np.array([1.0, 2.0])) == "upper right"
    assert _legend_corner(np.full(50, 0.4)) in ("upper right", "lower right")
    assert _legend_corner(np.array([np.nan] * 10)) == "upper right"


def test_an_overshooting_trace_puts_the_legend_below_the_data(app):
    """Reported 2026-10-02 from a saved tab 5 figure. The first rule compared the
    START and END levels: a trace that overshoots and settles ends below where it
    peaked, so "end < start" read as a decay and sent the legend to the TOP -- where
    that trace sits from end to end. Counting where the data actually is handles all
    three shapes with one rule.
    """
    from gui.widgets.plot_canvas import _legend_corner

    t = np.linspace(0.0, 61.0, 601)
    # The reported fit: rises to 0.267 in about a second, settles at 0.246.
    overshoot = 0.246 - 0.296 * np.exp(-t / 0.418) + 0.0388 * np.exp(-t / 4.35)
    assert overshoot[-1] < overshoot.max()          # it really does overshoot
    assert overshoot[-1] > overshoot[0]             # ...and ends ABOVE where it began

    assert _legend_corner(overshoot) == "lower right"

    # The two simple shapes are unchanged.
    assert _legend_corner(0.13 + 0.22 * np.exp(-t / 0.47)) == "upper right"
    assert _legend_corner(0.50 - 0.35 * np.exp(-t / 2.0)) == "lower right"

    # ...and the drawn legend clears the data it would otherwise sit on.
    note = "\n".join(["biexp  (+/- = 1 SD)"] + [f"parameter {i}" for i in range(9)])
    canvas = MplCanvas(xlabel="Time (s)", ylabel="Absorbance")
    canvas.fig.set_size_inches(13.0, 4.0)
    canvas.plot_fit(t, overshoot, overshoot, "Time (s)", "Absorbance", note=note)
    canvas.fig.canvas.draw()
    box = (canvas.ax.get_legend().get_window_extent()
           .transformed(canvas.ax.transAxes.inverted()))
    assert box.y1 < 0.6, f"legend top is at {box.y1:.2f} — still over the plateau"
