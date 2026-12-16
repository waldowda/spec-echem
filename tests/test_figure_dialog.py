"""
The figure preview dialog: output size is chosen, not inherited, and the CSV
carries its provenance.

Headless: forces the offscreen Qt platform, so it runs with no display.
"""
import os

import numpy as np
import pandas as pd
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("qtpy")

from qtpy.QtWidgets import QApplication                       # noqa: E402
from gui.widgets.plot_canvas import MplCanvas                 # noqa: E402
from gui.widgets.figure_dialog import (FigureDialog, PRESETS, # noqa: E402
                                       preset_rc, write_csv, PlotToolbar)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def dialog(app):
    canvas = MplCanvas(xlabel="Time (s)", ylabel="Absorbance")
    canvas.fig.set_size_inches(14.0, 3.0)        # a window of the wrong shape
    t = np.linspace(0.0, 10.0, 40)
    frame = pd.DataFrame({"time": t, "absorbance": 1.0 - np.exp(-t / 2.0)})
    return FigureDialog(
        None, canvas,
        draw=lambda: canvas.show_spectrum(t, frame["absorbance"].values),
        csv=lambda: frame, basename="doping5_kinetics", run_id="20250710")


def test_each_preset_renders_at_its_own_size_and_font(dialog):
    """A preset re-renders; it never scales another preset's output. That is why
    the single-column one is readable instead of being all axis labels."""
    seen = []
    for i, (_label, size, pt) in enumerate(PRESETS):
        dialog.preset_combo.setCurrentIndex(i)
        assert tuple(dialog._fig.get_size_inches()) == size
        seen.append(pt)
    assert len(set(seen)) > 1, "every preset uses the same font size"

    # Single column is SMALLER in inches but not in points-per-inch-of-figure --
    # it draws at its own size rather than being shrunk.
    single = next(p for p in PRESETS if "Single" in p[0])
    double = next(p for p in PRESETS if "Double" in p[0])
    assert single[2] < double[2] and single[1][0] < double[1][0]


def test_the_preview_does_not_inherit_the_window(dialog):
    assert tuple(dialog._canvas.fig.get_size_inches()) == (14.0, 3.0)
    assert dialog._fig is not dialog._canvas.fig


def test_the_toolbar_has_no_save_button_of_its_own(dialog):
    """One save affordance, in the dialog AND on the live tabs. The toolbar's save
    writes at whatever size the widget happens to be, with no provenance -- which is
    the entire failure this work exists to remove."""
    names = [t[0] for t in PlotToolbar.toolitems if t[0]]
    assert "Save" not in names
    assert "Zoom" in names and "Pan" in names


def test_the_live_band_tab_toolbar_also_has_no_save(app):
    """Tab 6 carries a toolbar of its own; it must not offer a second save."""
    from gui.main_window import MainWindow
    from gui.widgets.figure_dialog import PlotToolbar as _T
    win = MainWindow()
    assert isinstance(win.band_tab.toolbar, _T)
    assert "Save" not in [t[0] for t in win.band_tab.toolbar.toolitems if t[0]]


def test_the_saved_file_has_the_requested_pixel_size(dialog, tmp_path, monkeypatch):
    from qtpy.QtWidgets import QFileDialog
    out = tmp_path / "fig.png"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(out), "")))
    dialog.preset_combo.setCurrentIndex(0)       # 6.5 x 4.5
    dialog.dpi_spin.setValue(300)
    dialog.on_save_figure()

    from PIL import Image
    assert Image.open(out).size == (1950, 1350)


def test_provenance_is_optional_on_the_figure(dialog):
    assert dialog.provenance_text() is None      # off by default
    dialog.provenance_check.setChecked(True)
    text = dialog.provenance_text()
    assert "20250710" in text and "spec-echem" in text


def test_the_csv_always_carries_provenance_and_reads_back(dialog, tmp_path,
                                                          monkeypatch):
    """Unlike the figure stamp, this is not optional: a data file outlives the
    context that produced it."""
    from qtpy.QtWidgets import QFileDialog
    out = tmp_path / "fig.csv"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(out), "")))
    assert not dialog.provenance_check.isChecked()      # still writes it
    dialog.on_save_csv()

    head = out.read_text().splitlines()[0]
    assert head.startswith("# run: 20250710")
    back = pd.read_csv(out, comment="#")
    assert list(back.columns) == ["time", "absorbance"]
    assert len(back) == 40


def test_write_csv_round_trips_without_a_dialog(tmp_path):
    frame = pd.DataFrame({"potential": [0.2, 0.3], "tau": [1.5, 2.5]})
    path = tmp_path / "x.csv"
    write_csv(frame, path, ["run: 20250710", "produced by: spec-echem 0.3.1"])
    back = pd.read_csv(path, comment="#")
    pd.testing.assert_frame_equal(back, frame)


def test_the_title_does_not_outweigh_the_axis_labels():
    """matplotlib defaults axes.titlesize to 'large' = 1.2x the base, which on a
    3.25 in figure makes the title the heaviest thing on the plot. Here the title
    only names the segment, so it sits at label size."""
    for _label, _size, pt in PRESETS:
        rc = preset_rc(pt)
        assert rc["axes.titlesize"] == rc["axes.labelsize"] == pt
        assert rc["xtick.labelsize"] < pt       # ticks step back from the labels


def test_the_footnote_scales_with_the_preset_and_never_leads(app):
    """A footnote fixed at 7 pt becomes the LARGEST text on a 7 pt figure."""
    import matplotlib
    canvas = MplCanvas()
    sizes = {}
    for pt in (10, 7):
        with matplotlib.rc_context(preset_rc(pt)):
            fig = canvas.render_to_figure(
                lambda: canvas.show_spectrum(np.arange(5.0), np.arange(5.0)),
                figsize=(3.25, 2.25), dpi=100, footnote="20250710 · spec-echem")
        sizes[pt] = fig.texts[-1].get_fontsize()

    assert sizes[10] == 7, "the on-screen footnote size must be unchanged"
    assert sizes[7] < sizes[10]
    assert sizes[7] < preset_rc(7)["xtick.labelsize"], "footnote outweighs the ticks"


# --- the canvas remembers what it drew, so the tabs need no bookkeeping -------

def test_the_canvas_records_its_last_draw_and_can_repeat_it(app):
    canvas = MplCanvas()
    assert canvas.last_draw() is None                  # nothing drawn yet

    wl = np.linspace(400.0, 1100.0, 20)
    canvas.show_spectrum(wl, np.sin(wl / 100.0), title="first")
    fig = canvas.render_to_figure(canvas.last_draw(), figsize=(6.5, 4.5), dpi=100)
    assert fig.axes[0].get_title() == "first"



def test_a_draw_issued_while_rendering_is_not_recorded(app):
    """The export must not become the thing the canvas remembers.

    Exercised through the PUBLIC method, which is the only path that reaches the
    guard: last_draw() re-invokes the undecorated function, so a test that went
    through it would pass whether the guard existed or not.
    """
    canvas = MplCanvas()
    canvas.show_spectrum(np.arange(5.0), np.arange(5.0), title="on screen")
    recorded = canvas._last_draw

    canvas.render_to_figure(
        lambda: canvas.show_spectrum(np.arange(3.0), np.arange(3.0),
                                     title="offscreen"),
        figsize=(3.25, 2.25), dpi=100)

    assert canvas._last_draw is recorded
    assert canvas._last_draw[2].get("title") == "on screen"


def test_a_two_dimensional_view_has_no_per_trace_csv_but_still_offers_one(app):
    """It has no `csv` callable -- it is a wavelength x time block, not a set of
    named series -- so the dialog widens the block instead. It was masked on the
    grounds that the block is already on disk, but that is not these numbers: this
    is what the FIGURE shows, after any wavelength window (2026-10-02)."""
    canvas = MplCanvas()
    frame = pd.DataFrame(np.arange(12.0).reshape(4, 3),
                         index=[400.0, 500.0, 600.0, 700.0],
                         columns=[0.0, 1.0, 2.5])
    canvas.show_absorbance(frame)
    assert canvas.last_data() is None                 # no per-trace csv
    assert canvas.last_matrix() is not None           # but a block

    dlg = FigureDialog(None, canvas, draw=lambda: canvas.show_absorbance(frame),
                       csv=None, matrix=frame, basename="cv_spectra")
    assert dlg.csv_btn.isVisible() or not dlg.isVisible()   # shown, not masked
    assert dlg.csv_btn.isVisibleTo(dlg)

    out = dlg._table()
    assert list(out.columns) == ["Wavelength (nm)", "0 s", "1 s", "2.5 s"]
    assert np.allclose(out["Wavelength (nm)"], frame.index.values)
    assert np.allclose(out.to_numpy()[:, 1:], frame.to_numpy())

    # ...while a series plot keeps its own csv and is untouched by this.
    canvas.plot_series(np.arange(3.0), {"tau": np.arange(3.0)}, "Potential (V)",
                       "tau (s)")
    series = canvas.last_data()
    assert list(series.columns) == ["x", "tau"] and len(series) == 3


def test_the_spectra_csv_says_what_its_columns_are(app, tmp_path, monkeypatch):
    """A wide table is not self-describing the way a tall one is: without this the
    headers are bare numbers and nothing says they are times."""
    from qtpy.QtWidgets import QFileDialog
    canvas = MplCanvas()
    frame = pd.DataFrame(np.arange(6.0).reshape(3, 2), index=[400.0, 500.0, 600.0],
                         columns=[0.0, 0.5])
    canvas.show_absorbance(frame)
    dlg = FigureDialog(None, canvas, draw=lambda: canvas.show_absorbance(frame),
                       csv=None, matrix=frame, basename="cv_spectra",
                       run_id="20260925_test10")
    out = tmp_path / "cv.csv"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(out), "")))
    dlg.on_save_csv()

    text = out.read_text()
    assert "# run: 20260925_test10" in text
    assert "column 1: wavelength (nm)" in text
    back = pd.read_csv(out, comment="#")
    assert list(back.columns) == ["Wavelength (nm)", "0 s", "0.5 s"]
    assert np.allclose(back.to_numpy()[:, 1:], frame.to_numpy())


def test_a_plot_with_neither_series_nor_block_still_offers_nothing(app):
    """The guard that kept a dead control off the dialog has to survive the unmask."""
    canvas = MplCanvas()
    dlg = FigureDialog(None, canvas, draw=lambda: canvas.show_message("no data"),
                       csv=None, matrix=None, basename="empty")
    assert not dlg.csv_btn.isVisibleTo(dlg)
    assert not dlg.itx_btn.isVisibleTo(dlg)
    assert dlg._table() is None


def test_every_wired_canvas_opens_the_same_dialog(app, monkeypatch):
    """Five save buttons, one launcher -- so they cannot drift apart."""
    from gui.main_window import MainWindow
    import gui.widgets.figure_dialog as fd

    win = MainWindow()
    canvases = [win.results_tab.canvas, win.results_tab.echem_canvas,
                win.analysis_tab.fit_canvas, win.analysis_tab.ladder_canvas,
                win.band_tab.canvas]

    opened = []
    monkeypatch.setattr(fd.FigureDialog, "exec_", lambda self: opened.append(self),
                        raising=False)
    monkeypatch.setattr(fd.FigureDialog, "exec", lambda self: opened.append(self),
                        raising=False)

    for canvas in canvases:
        canvas.show_spectrum(np.arange(5.0), np.arange(5.0), title="x")
        dialog = fd.open_figure_dialog(None, canvas, win, "basename")
        assert dialog is not None
        assert tuple(dialog._fig.get_size_inches()) == PRESETS[0][1]
    assert len(opened) == len(canvases)


def test_an_empty_state_message_discards_the_previous_plot(app):
    """A message is not a figure, and it must not leave the PREVIOUS figure
    saveable: a save made then would write that plot under this one's name."""
    canvas = MplCanvas()
    canvas.show_spectrum(np.arange(5.0), np.arange(5.0), title="real plot")
    assert canvas.last_draw() is not None

    canvas.show_message("No current data for Doping 3.")
    assert canvas.last_draw() is None
    assert canvas.last_data() is None


# --- step 6: tab 5's bounded save-all ----------------------------------------

def test_save_all_writes_the_traces_and_the_ladder_with_their_data(app, tmp_path,
                                                                   monkeypatch):
    """Three fits of the segment on screen plus the ladder, each with its CSV."""
    import gui.tabs.analysis_tab as at
    from gui.main_window import MainWindow
    from spec_echem.data import (DATA_TYPE_DOPING, write_echem_file, EchemData)
    from spec_echem.experiment import Segment

    win = MainWindow()
    run = tmp_path / "20250710_run"
    t = np.linspace(0.0, 20.0, 60)
    wl = np.linspace(400.0, 1100.0, 40)
    frac = 1.0 - np.exp(-t / 4.0)
    a = 0.02 + np.outer(np.exp(-0.5 * ((wl - 900.0) / 60.0) ** 2), 0.5 * frac)
    win.results = {"Doping 0": pd.DataFrame(a, index=wl, columns=t)}
    win.segments_by_label = {
        "Doping 0": Segment("Doping 0", DATA_TYPE_DOPING, 0, 60, 0.1, True)}
    write_echem_file(EchemData(time=t, potential=np.full(60, 0.3),
                               current=3.0e-5 * np.exp(-t / 4.0)),
                     DATA_TYPE_DOPING, 0, tmp_path, "20250710_run")
    win.run_folder = run
    tab = win.analysis_tab
    tab.refresh_segments()
    tab.on_fit_all()

    shown = []
    monkeypatch.setattr(at.QMessageBox, "information",
                        staticmethod(lambda *a, **k: shown.append(a[-1])))
    monkeypatch.setattr(at.QMessageBox, "warning",
                        staticmethod(lambda *a, **k: shown.append(a[-1])))
    tab.on_save_all_figures()

    figures = sorted(p.name for p in (run / "figures").glob("*.png"))
    # The ladder is across EVERY segment, so its name carries no segment -- naming
    # it after whichever one was selected produced "Pre-dedoping0_ladder.png" for a
    # ladder of the whole run (reported 2026-10-02).
    assert any(f.startswith("ladder_") for f in figures), figures
    assert not any("Doping" in f and "ladder" in f for f in figures), figures
    assert any("absorbance" in f for f in figures)
    # The absorbance fit names the wavelength it was fitted at (2026-11-06): two fits
    # of one segment at different wavelengths must not share a name.
    wl_fit = tab._fit_wl["Doping 0"]
    assert f"Doping0_absorbance_{wl_fit:.0f}nm_" in " ".join(figures), figures
    assert not any("current" in f and "nm" in f for f in figures), figures
    # Every figure has its numbers beside it, under the same stem.
    for png in (run / "figures").glob("*.png"):
        assert png.with_suffix(".csv").exists(), f"{png.name} has no CSV"

    # The message names the FOLDER, not just basenames.
    assert str(run / "figures") in shown[0]

    # The CSV carries provenance and reads back.
    csv = next((run / "figures").glob("*absorbance*.csv"))
    assert csv.read_text().startswith("# run: 20250710_run")
    assert not pd.read_csv(csv, comment="#").empty


def test_the_single_export_is_named_after_the_trace_on_screen(app, tmp_path,
                                                             monkeypatch):
    """Reported 2026-11-06: Export under the fit plot passed "fit" as the name, so
    absorbance, current and charge all saved as one file."""
    import gui.tabs.analysis_tab as at
    from gui.main_window import MainWindow
    from spec_echem.data import (DATA_TYPE_DOPING, write_echem_file, EchemData)
    from spec_echem.experiment import Segment

    win = MainWindow()
    t = np.linspace(0.0, 20.0, 60)
    wl = np.linspace(400.0, 1100.0, 40)
    a = 0.02 + np.outer(np.exp(-0.5 * ((wl - 900.0) / 60.0) ** 2),
                        0.5 * (1.0 - np.exp(-t / 4.0)))
    win.results = {"Doping 0": pd.DataFrame(a, index=wl, columns=t)}
    win.segments_by_label = {
        "Doping 0": Segment("Doping 0", DATA_TYPE_DOPING, 0, 60, 0.1, True)}
    write_echem_file(EchemData(time=t, potential=np.full(60, 0.3),
                               current=3.0e-5 * np.exp(-t / 4.0)),
                     DATA_TYPE_DOPING, 0, tmp_path, "20250710_run")
    win.run_folder = tmp_path / "20250710_run"
    tab = win.analysis_tab
    tab.refresh_segments()
    tab.on_fit_all()

    names = []
    monkeypatch.setattr(at, "open_figure_dialog",
                        lambda parent, canvas, w, basename, title, **k: names.append(basename))
    from qtpy.QtWidgets import QPushButton
    from gui.widgets.figure_dialog import EXPORT_LABEL
    buttons = [b for b in tab.findChildren(QPushButton) if b.text() == EXPORT_LABEL
               and not tab.charge_panel.isAncestorOf(b)
               and not tab.titration_panel.isAncestorOf(b)
               and not tab.gitt_panel.isAncestorOf(b)
               and not tab.impedance_panel.isAncestorOf(b)
               and not tab.compare_panel.isAncestorOf(b)
               and not tab.step_band.isAncestorOf(b)
               and not tab.modulation_panel.isAncestorOf(b)
               and not tab.band_panel.isAncestorOf(b)]
    for i in range(len(at.TRACES)):
        tab.table.selectRow(i)
        for button in buttons:
            button.click()
    names = [n for n in names if not n.startswith("ladder")]    # the other plot
    assert len(set(names)) == len(at.TRACES), names
    for trace, name in zip(at.TRACES, names):
        assert trace in name, (trace, name)


def test_save_all_restores_the_trace_that_was_on_screen(app, tmp_path, monkeypatch):
    """It drives the real plotting path, so it must put the view back."""
    import gui.tabs.analysis_tab as at
    from gui.main_window import MainWindow

    # Every QMessageBox here is MODAL: left unpatched it blocks the suite forever.
    monkeypatch.setattr(at.QMessageBox, "information",
                        staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(at.QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    from spec_echem.data import DATA_TYPE_DOPING
    from spec_echem.experiment import Segment

    win = MainWindow()
    t = np.linspace(0.0, 20.0, 40)
    wl = np.linspace(400.0, 1100.0, 30)
    win.results = {"Doping 0": pd.DataFrame(
        np.outer(np.ones_like(wl), 1.0 - np.exp(-t / 4.0)), index=wl, columns=t)}
    win.segments_by_label = {
        "Doping 0": Segment("Doping 0", DATA_TYPE_DOPING, 0, 40, 0.1, True)}
    win.run_folder = tmp_path / "run"
    tab = win.analysis_tab
    tab.refresh_segments()
    tab.on_fit_segment()
    tab.table.selectRow(1)

    tab.on_save_all_figures()
    assert tab.table.currentRow() == 1


# --- a figure must record the conditions it was taken at ----------------------

def test_a_wavelength_specific_view_names_its_wavelength(app, tmp_path):
    """Reported 2026-10-01: the kinetics and modulation views are taken at ONE
    wavelength, and neither the title nor the filename said which. The same trace at
    800 nm and at 520 nm are different measurements, and a figure that cannot say
    which is not evidence.
    """
    from gui.main_window import MainWindow
    from spec_echem.data import DATA_TYPE_DOPING
    from spec_echem.experiment import Segment

    win = MainWindow()
    wl = np.linspace(400.0, 1100.0, 60)
    t = np.linspace(0.0, 20.0, 40)
    frame = pd.DataFrame(np.outer(np.exp(-0.5 * ((wl - 800.0) / 60.0) ** 2),
                                  1.0 - np.exp(-t / 4.0)), index=wl, columns=t)
    win.results = {"Doping 0": frame}
    win.segments_by_label = {
        "Doping 0": Segment("Doping 0", DATA_TYPE_DOPING, 0, 40, 0.1, True)}
    win.run_folder = tmp_path / "run"
    tab = win.results_tab
    tab.refresh_segments()

    tab.wl_auto.setChecked(False)
    tab.analysis_wl.setValue(800.0)
    tab.view_combo.setCurrentIndex(tab.view_combo.findData("kinetics"))

    title = tab.canvas._last_draw[2]["title"]
    assert "nm" in title, f"kinetics title names no wavelength: {title!r}"
    assert "80" in title
    assert "nm" in tab._figure_basename("absorbance")

    # ...and a view with no single wavelength must not inherit the last one.
    tab.view_combo.setCurrentIndex(tab.view_combo.findData("spectra"))
    assert tab._plotted_wl is None
    assert "nm" not in tab._figure_basename("absorbance")


def test_an_automatic_probe_says_so_in_the_title(app, tmp_path):
    """An auto-chosen probe MOVES between segments, so two figures from one run can
    be at different wavelengths. The title has to admit that."""
    from gui.main_window import MainWindow
    from spec_echem.data import DATA_TYPE_DOPING
    from spec_echem.experiment import Segment

    win = MainWindow()
    wl = np.linspace(400.0, 1100.0, 60)
    t = np.linspace(0.0, 20.0, 40)
    win.results = {"Doping 0": pd.DataFrame(
        np.outer(np.exp(-0.5 * ((wl - 800.0) / 60.0) ** 2), 1.0 - np.exp(-t / 4.0)),
        index=wl, columns=t)}
    win.segments_by_label = {
        "Doping 0": Segment("Doping 0", DATA_TYPE_DOPING, 0, 40, 0.1, True)}
    win.run_folder = tmp_path / "run"
    tab = win.results_tab
    tab.refresh_segments()
    tab.wl_auto.setChecked(True)
    tab.view_combo.setCurrentIndex(tab.view_combo.findData("kinetics"))

    assert "(auto)" in tab.canvas._last_draw[2]["title"]


def test_the_spectra_export_is_cut_to_the_plotted_wavelength_window(app):
    """2026-10-03 review. A spectra plot windowed to 600-1000 nm exported every
    pixel, edges included -- data the figure saved beside it did not show. The window
    can arrive by keyword or by position, and both must be honoured."""
    canvas = MplCanvas()
    wl = np.arange(400.0, 1101.0, 50.0)                  # 400 .. 1100
    frame = pd.DataFrame(np.arange(wl.size * 3, dtype=float).reshape(wl.size, 3),
                         index=wl, columns=[0.0, 1.0, 2.0])

    canvas.show_absorbance(frame, wl_min=600.0, wl_max=1000.0)
    shown = canvas.last_matrix()
    assert shown.index.min() == 600.0 and shown.index.max() == 1000.0
    assert np.allclose(shown.to_numpy(), frame.loc[600.0:1000.0].to_numpy())

    canvas.show_absorbance(frame, "title", 700.0, 800.0)  # positional
    assert list(canvas.last_matrix().index) == [700.0, 750.0, 800.0]

    canvas.show_absorbance(frame)                          # no window: everything
    assert canvas.last_matrix().shape == frame.shape

    # And through the dialog, which is what a user actually saves from.
    canvas.show_absorbance(frame, wl_min=600.0, wl_max=1000.0)
    dlg = FigureDialog(None, canvas, canvas.last_draw(), csv=None,
                       matrix=canvas.last_matrix(), basename="cv_spectra")
    assert dlg._table()["Wavelength (nm)"].tolist() == list(np.arange(600.0, 1001.0, 50.0))


# --- 2026-11-11: a saved file says how its numbers were made ------------------

def test_context_lines_go_under_the_provenance(app, tmp_path, monkeypatch):
    from qtpy.QtWidgets import QFileDialog
    canvas = MplCanvas(xlabel="Time (s)", ylabel="Absorbance")
    t = np.linspace(0.0, 10.0, 20)
    frame = pd.DataFrame({"time": t, "y": t})
    lines = ["model: exp"]
    dlg = FigureDialog(None, canvas, draw=lambda: canvas.show_spectrum(t, t),
                       csv=lambda: frame, basename="b", run_id="20250710",
                       context=lambda: lines)
    lines.append("wavelength: 807.9 nm (typed)")     # read at SAVE time
    out = tmp_path / "b.csv"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(out), "")))
    dlg.on_save_csv()
    head = [l for l in out.read_text().splitlines() if l.startswith("#")]
    assert head[:2] == ["# run: 20250710", head[1]] and "produced by" in head[1]
    assert "# model: exp" in head and "# wavelength: 807.9 nm (typed)" in head
    assert len(pd.read_csv(out, comment="#")) == 20


def _fitted_analysis(tmp_path):
    from gui.main_window import MainWindow
    from spec_echem.data import DATA_TYPE_DOPING, write_echem_file, EchemData
    from spec_echem.experiment import Segment
    win = MainWindow()
    t = np.linspace(0.0, 20.0, 60)
    wl = np.linspace(400.0, 1100.0, 40)
    a = 0.02 + np.outer(np.exp(-0.5 * ((wl - 900.0) / 60.0) ** 2),
                        0.5 * (1.0 - np.exp(-t / 4.0)))
    win.results = {"Doping 0": pd.DataFrame(a, index=wl, columns=t)}
    win.segments_by_label = {
        "Doping 0": Segment("Doping 0", DATA_TYPE_DOPING, 0, 60, 0.1, True)}
    write_echem_file(EchemData(time=t, potential=np.full(60, 0.3),
                               current=3.0e-5 * np.exp(-t / 4.0)),
                     DATA_TYPE_DOPING, 0, tmp_path, "20250710_run")
    win.run_folder = tmp_path / "20250710_run"
    tab = win.analysis_tab
    tab.refresh_segments()
    tab.start_spin.setValue(1.0)
    tab.on_fit_all()
    return win, tab


def test_the_fit_export_names_wavelength_model_and_window_of_the_FIT(app, tmp_path,
                                                                    monkeypatch):
    """Controls moved after the fit must not change what the file says."""
    import gui.tabs.analysis_tab as at
    win, tab = _fitted_analysis(tmp_path)
    wl = tab._fit_wl["Doping 0"]
    fit = tab._fits["Doping 0"]["absorbance"]

    seen = {}
    monkeypatch.setattr(at, "open_figure_dialog",
                        lambda p, c, w, basename, title, context=None, **k:
                        seen.setdefault(basename, context))
    tab.table.selectRow(at.TRACES.index("absorbance"))
    # Moving the WAVELENGTH discards the absorbance fit by design; model and window
    # do not, so those are the controls that could make a header lie.
    tab.model_combo.setCurrentIndex(tab.model_combo.findData("biexp"))
    tab.start_spin.setValue(5.0)
    from qtpy.QtWidgets import QPushButton
    from gui.widgets.figure_dialog import EXPORT_LABEL
    for b in tab.findChildren(QPushButton):
        if b.text() == EXPORT_LABEL and not tab.charge_panel.isAncestorOf(b) \
                and not tab.titration_panel.isAncestorOf(b) \
                and not tab.gitt_panel.isAncestorOf(b) \
                and not tab.impedance_panel.isAncestorOf(b) \
                and not tab.compare_panel.isAncestorOf(b) \
                and not tab.step_band.isAncestorOf(b) \
                and not tab.modulation_panel.isAncestorOf(b) \
                and not tab.band_panel.isAncestorOf(b):
            b.click()
    fit_ctx = next(v for k, v in seen.items() if "absorbance" in k)()
    assert f"wavelength: {wl:.1f} nm (auto: polaron band of this segment)" in fit_ctx
    assert "model: exp" in fit_ctx
    assert f"fit window: {fit.t_first:g}-{fit.t_last:g} s ({fit.n} points)" in fit_ctx
    assert fit.t_first >= 1.0
    assert any(l.startswith("fit: tau = ") for l in fit_ctx), fit_ctx
    assert any(l.startswith("fit status: ") for l in fit_ctx)
    ladder_ctx = next(v for k, v in seen.items() if k.startswith("ladder"))()
    assert any(l.startswith("Doping 0: absorbance at ") and "model exp" in l
               for l in ladder_ctx), ladder_ctx


def test_save_all_writes_the_fit_context_into_each_csv(app, tmp_path, monkeypatch):
    import gui.tabs.analysis_tab as at
    win, tab = _fitted_analysis(tmp_path)
    monkeypatch.setattr(at.QMessageBox, "information", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(at.QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    tab.on_save_all_figures()
    figs = win.run_folder / "figures"
    absorb = next(figs.glob("*absorbance*.csv")).read_text()
    assert "# model: exp" in absorb and "# wavelength: " in absorb
    assert "# fit window: " in absorb
    current = next(figs.glob("*current*.csv")).read_text()
    assert "# wavelength" not in current and "# model: exp" in current
    ladder = next(figs.glob("ladder_*.csv")).read_text()
    assert "# Doping 0: absorbance at " in ladder


def test_the_all_fits_csv_carries_window_pick_and_provenance(app, tmp_path,
                                                             monkeypatch):
    import gui.tabs.analysis_tab as at
    win, tab = _fitted_analysis(tmp_path)
    captured = {}
    monkeypatch.setattr(at.AllFitsDialog, "exec_",
                        lambda self: captured.setdefault("d", self))
    tab.on_show_all_fits()
    dialog = captured["d"]
    out = tmp_path / "fits.csv"
    monkeypatch.setattr(at.QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(out), "")))
    dialog._save_csv()
    text = out.read_text()
    assert text.startswith("# run: 20250710_run\n# produced by: spec-echem")
    frame = pd.read_csv(out, comment="#")
    row = frame[frame["trace"] == "absorbance"].iloc[0]
    assert row["lambda pick"] == "auto"
    fit = tab._fits["Doping 0"]["absorbance"]
    assert row["window (s)"] == f"{fit.t_first:g}-{fit.t_last:g}"
    assert pd.isna(frame[frame["trace"] == "current"].iloc[0]["lambda pick"])


def test_a_typed_wavelength_is_recorded_as_typed(app, tmp_path):
    win, tab = _fitted_analysis(tmp_path)
    tab.wl_auto.setChecked(False)
    tab.wavelength_spin.setValue(600.0)
    tab.on_fit_segment()
    ctx = tab._fit_context("Doping 0", "absorbance")
    wl = tab._fit_wl["Doping 0"]
    assert abs(wl - 600.0) < 20 and f"wavelength: {wl:.1f} nm (typed)" in ctx, ctx
    assert "model: exp" in ctx


def test_spectra_read_wavelength_after_a_time_plot_on_the_same_canvas(app):
    """2026-12-15: show_absorbance set only the y label, so on a canvas that had
    just drawn a time trace the exported spectra read "Time (s)" under a
    wavelength axis."""
    canvas = MplCanvas()
    canvas.show_chrono(pd.DataFrame({"Corrected time (s)": [0.0, 1.0, 2.0],
                                     "WE(1).Current (A)": [1e-6, 2e-6, 3e-6]}))
    assert canvas.ax.get_xlabel() == "Time (s)"
    frame = pd.DataFrame(np.arange(12.0).reshape(4, 3),
                         index=[400.0, 500.0, 600.0, 700.0],
                         columns=[0.0, 1.0, 2.5])
    canvas.show_absorbance(frame)
    assert canvas.ax.get_xlabel() == "Wavelength (nm)"
    assert canvas.ax.get_ylabel() == "Absorbance"
