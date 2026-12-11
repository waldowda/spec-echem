"""
Tab 5 — Analysis.

Fitting, after a run. Deliberately separate from tab 4: that one is the live glance
during acquisition and needs almost no controls, while fitting means choosing a model,
adjusting a window and re-running. Different lifecycle, different control density —
crowding them together would make the live view worse at the one thing it is for.

Design: docs/analysis-design.md. The maths lives in spec_echem.analysis, which has no
Qt, so it is tested against synthetic data with known answers; this file is the view.
"""
import pathlib

import numpy as np
from qtpy.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QFormLayout, QLabel, QComboBox, QTabWidget,
    QDoubleSpinBox, QPushButton, QCheckBox, QTableWidget, QTableWidgetItem,
    QSplitter, QMessageBox, QHeaderView, QDialog, QApplication,
    QScrollArea,
    QFileDialog, QAbstractItemView, QToolTip,
)
from qtpy.QtCore import Qt, QEvent
from qtpy.QtGui import QColor, QPalette

from spec_echem.analysis import (
    MODELS, MODEL_FORMULAS, fit_band, fit_transient, probe_wavelength, tau_ratio,
)
from spec_echem.data import (echem_txt_path, segment_potential, DATA_TYPE_CV,
                             DATA_TYPE_DOPING, DATA_TYPE_DEDOPING,
                             DATA_TYPE_PREDEDOPING, DATA_TYPE_PITT, DATA_TYPE_GITT,
                             h5_path, read_segment_echem_h5)
from spec_echem.build_info import build_id
from spec_echem.staircase_views import in_hold
from spec_echem.gamry_data import read_chrono
from gui.widgets.plot_canvas import MplCanvas
from gui.tabs.charge_panel import ChargePanel
from gui.tabs.titration_panel import TitrationPanel
from gui.tabs.gitt_panel import GittPanel
from gui.tabs.impedance_panel import ImpedancePanel
from gui.tabs.compare_panel import ComparePanel
from gui.tabs.cv_panel import CvPanel
from gui.widgets.figure_dialog import (EXPORT_LABEL, EXPORT_TIP, open_figure_dialog,
                                       save_figure)
from gui.segment_labels import (prepare_segment_combo, segment_display,
                                DROPDOWN_DECIMALS)
from gui.forms import form_layout
from gui.styles import LADDER_COLORS, LADDER_LW, LADDER_MS, LADDER_STYLE
from gui.tabs import staircase_draw as sd
from gui.tabs.film_bar import FilmBar
from gui.tabs.band_tab import BandTab
from gui.tabs.step_band import StepBandPanel
from gui.tabs.modulation_panel import ModulationPanel

# How far a measured rung potential may sit outside the potential-range boxes and
# still count as inside. Measured potentials differ from the nominal step by a
# fraction of a mV, and the boxes round to 1 mV; 10 mV absorbs both while staying
# well under any rung spacing in use (50-100 mV).
RANGE_TOLERANCE_V = 0.010


# The selected (plotted) trace row. Strong enough to read at a glance, and used
# for focused and unfocused alike -- Windows' default unfocused highlight is
# nearly white.
SELECTED_ROW_BG = "#2f6fb0"

# The parameters the fit table shows for each model: the time constants and shape,
# which are what distinguish the models. Amplitudes and the offset stay in the plot
# legend and in All fits..., where there is room for them. There used to be one
# fixed "beta" column, which read "-" for every model but stretched.
TABLE_PARAMS = {
    "exp": ("tau",),
    "biexp": ("tau1", "tau2"),
    "stretched": ("tau", "beta"),
}
MEAN_TAU_HEADER = "mean tau (s), 95% CI"
# The short fit legend shows y(0) vs the first data point only when they differ by
# more than this many times the residual noise (docs/fit-legend-plan.md).
Y0_NOISE_MULTIPLE = 3.0


# The amplitude that belongs to each time constant, shown on its hover. Requested:
# the table has no room for the prefactors, but the tooltip does.
PAIRED_AMPLITUDE = {"tau": "B", "tau1": "B1", "tau2": "B2"}


def _param_tooltip(name, values, sds):
    """'tau1 = 0.327 +/- 0.0041 s (1 SD)' plus its amplitude and, for a biexp, the
    component's share of the total -- the |B| weighting <tau> itself uses."""
    # Named in words as well as symbols: "B = ..." on its own was read as beta.
    if name == "beta":
        lines = [f"stretch exponent beta = {values[name]:.4g} +/- {sds[name]:.2g} "
                 f"(1 SD)"]
    else:
        lines = [f"time constant {name} = {values[name]:.4g} +/- {sds[name]:.2g} s "
                 f"(1 SD)"]
    amp = PAIRED_AMPLITUDE.get(name)
    if amp in values:
        lines.append(f"amplitude {amp} = {values[amp]:.4g} "
                     f"+/- {sds.get(amp, float('nan')):.2g}")
        if "B1" in values and "B2" in values:
            total = abs(values["B1"]) + abs(values["B2"])
            if total > 0:
                lines.append(f"share of amplitude |{amp}| / (|B1| + |B2|) = "
                             f"{abs(values[amp]) / total:.0%}")
    return "\n".join(lines)


def _param_header(name):
    return name if name == "beta" else f"{name} (s)"


def _ratio_ci95(ratio, numerator, denominator):
    """95% CI on a ratio of two INDEPENDENT fits: (s_r/r)^2 = (s_a/a)^2 + (s_c/c)^2.

    Independent because absorbance and current are separate measurements of the same
    step, fitted separately -- so their errors do not share a covariance the way two
    parameters of one fit do.
    """
    if ratio is None or numerator is None or denominator is None:
        return np.nan
    a, c = numerator.mean_tau, denominator.mean_tau
    ea, ec = numerator.mean_tau_ci95, denominator.mean_tau_ci95
    if not a or not c or ea is None or ec is None:
        return np.nan
    return float(abs(ratio) * np.hypot(ea / a, ec / c))


# The three traces fitted per segment, in table order.
TRACES = ("absorbance", "current", "charge")
# The series of the Kinetics plot, in legend order. A PITT's legs are series of
# their own, at each step's setpoint (2026-12-04). Rising legs draw solid, falling
# ones dashed; the PITT's legs have markers and dash patterns of their own, so a
# run with both a ladder and a PITT does not draw two series alike (2026-12-07).
PITT_LEGS = ("PITT forward", "PITT return")
LADDER_DIRECTIONS = ("doping", "dedoping") + PITT_LEGS
# The Experiment filter (2026-12-11): a run with a doping ladder AND a PITT listed
# every step of both together on Fits and Ladder. (key, label) in menu order.
EXPERIMENTS = (("all", "All"), ("ladder", "Doping ladder"), ("pitt", "PITT"),
               ("gitt", "GITT"))
EXPERIMENT_TIP = (
    "This run has more than one experiment. Show the steps of one: the Segment\n"
    "list, the Ladder and Fit all follow it. The same choice on Fits and Ladder.\n"
    "Nothing is discarded; fits already made are kept.")
RISING = ("doping", "PITT forward")
# Their styles: gui/styles.py (LADDER_STYLE, LADDER_COLORS).

# What the Kinetics plot draws against potential. beta was asked for 2026-11-06; it
# exists only for a stretched fit, and the plot says so rather than drawing nothing.
LADDER_QUANTITY_GROUPS = (
    ("Relaxation time", (("mean tau", "mean_tau"),
                         ("tau", "tau"))),
    ("Shape", (("beta", "beta"),)),
    ("Absorbance vs current", (("tau(abs) / tau(current)", "ratio"),)),
)

TRACE_UNITS = {
    "absorbance": "Absorbance",
    "current": "Current (A)",
    "charge": "Charge (C)",
}


# How wide a band the dialog opens with, centred on the wavelength already in use.
# Wide enough to cross a polaron band's shoulder, narrow enough that the first fit
# is quick -- it is a starting point the user immediately adjusts, not a claim.
BAND_DEFAULT_SPAN_NM = 100.0


class AnalysisTab(QWidget):
    def __init__(self, main_window):
        super().__init__()
        self.win = main_window
        self._fits = {}          # label -> {trace: FitResult}
        self._fit_wl = {}        # label -> wavelength that fit was made at
        self._fit_wl_auto = {}   # label -> True if that wavelength was picked by auto
        self._wavelength = None  # None = auto
        self._fill_range_boxes = False   # set when the range is ticked; see _on_range_toggled
        self._stale = False      # results changed while hidden; see request_refresh
        self._build()

    # --- layout ---------------------------------------------------------

    def _build(self):
        # Scrollable body: the canvases have a minimum height, so without somewhere
        # to overflow to the WINDOW could not get shorter -- it would simply refuse.
        outer = QVBoxLayout(self)
        # The film size and series R every sub-tab uses, above the scroll so it
        # stays in view whichever is open (Phase 1, 2026-12-08).
        self.film_bar = FilmBar(self)
        outer.addWidget(self.film_bar)
        # One figure per sub-tab (Phase 2, 2026-12-09): Fits holds one step's fit and
        # its band; every plot ACROSS steps sits in its experiment's tab. The scroll
        # is round all of them: the canvases have a minimum height, so without it the
        # WINDOW could not get shorter -- it would simply refuse.
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.sub_tabs = QTabWidget()
        scroll.setWidget(self.sub_tabs)
        outer.addWidget(scroll)
        page = QWidget()
        layout = QVBoxLayout(page)

        controls = QGroupBox("Fit")
        form = form_layout(controls)

        self._experiment = "all"
        self.experiment_combos = []
        self.fits_experiment = self._experiment_combo()
        self.fits_experiment_label = QLabel("Experiment:")
        form.addRow(self.fits_experiment_label, self.fits_experiment)
        # Shown only when a run has more than one experiment (_fill_experiments).
        self.fits_experiment_label.setVisible(False)
        self.fits_experiment.setVisible(False)

        self.segment_combo = QComboBox()
        prepare_segment_combo(self.segment_combo)
        self.segment_combo.currentIndexChanged.connect(self.on_segment_changed)
        form.addRow("Segment:", self.segment_combo)

        # One model for BOTH absorbance and current — comparing them is the point, and
        # a ratio between two different models would not mean anything.
        self.model_combo = QComboBox()
        for name in ("exp", "biexp", "stretched"):
            self.model_combo.addItem(name, name)
        self.model_combo.setToolTip(
            "Applied to absorbance AND current, so the two stay comparable.\n"
            "biexp is also the capacitive-spike model: a fast component plus a\n"
            "slow one is capacitance plus ion motion.")
        model_row = QHBoxLayout()
        model_row.addWidget(self.model_combo)
        # The equation beside the choice, so A and B need no explaining and
        # y(0) = A + sum(B) is self-evident.
        self.model_formula = QLabel("")
        self.model_formula.setStyleSheet("color: #555;")
        self.model_formula.setToolTip(
            "A is what the curve approaches as t grows; each B is the amplitude of\n"
            "the part that decays, so y(0) = A + the prefactors.")
        model_row.addWidget(self.model_formula)
        model_row.addStretch()
        self.model_combo.currentIndexChanged.connect(self._sync_model_formula)
        form.addRow("Model:", model_row)

        # The fit window. Both ends are meant to be tuned by hand and refitted —
        # the capacitive spike's RC is not known in advance, so the useful workflow
        # is move the edge, look at the residuals, fit again. The grayed region on
        # the plot updates live as these move, before any refit.
        span = QHBoxLayout()
        self.start_spin = QDoubleSpinBox()
        self.start_spin.setRange(0.0, 100000.0)
        self.start_spin.setDecimals(3)
        self.start_spin.setSuffix(" s")
        # 0.1 s per click, not Qt's default 1.0: chrono_delta_time is 0.1 s, so one
        # step is one data point. A 1 s click jumped ten points at a time, which is
        # far too coarse for trimming a capacitive spike.
        self.start_spin.setSingleStep(0.1)
        self.start_spin.setToolTip(
            "First point the fit uses, in seconds from the start of the segment.\n"
            "Raise it to exclude the capacitive spike, then refit and watch the\n"
            "residual panel.")
        self.stop_spin = QDoubleSpinBox()
        self.stop_spin.setRange(0.0, 100000.0)
        self.stop_spin.setDecimals(3)
        self.stop_spin.setSuffix(" s")
        self.stop_spin.setSingleStep(0.1)   # same reasoning as the start box
        # Shows the segment's own end time, as a number (requested: numbers, not
        # "end of segment"). The trap to avoid is the one this box once fell into:
        # auto-filled with the FIRST segment's length and then kept, it silently
        # fitted only part of every longer segment. So an untouched box is refilled
        # per segment and means "to the end" when fitting -- see _window().
        self.stop_spin.setValue(0.0)
        self._stop_seeded = None
        self.stop_spin.setToolTip(
            "Last point the fit uses. Shows the segment's end until you change it;\n"
            "a value you type applies to every segment fitted.")
        # Live: the grayed excluded region follows these before any refit, so the
        # effect of moving an edge is visible while choosing it.
        self.start_spin.valueChanged.connect(self._draw_fit)
        self.stop_spin.valueChanged.connect(self._draw_fit)
        span.addWidget(self.start_spin)
        span.addWidget(QLabel("to"))
        span.addWidget(self.stop_spin)
        span.addStretch()
        form.addRow("Fit window:", span)

        self.wavelength_spin = QDoubleSpinBox()
        self.wavelength_spin.setRange(0.0, 5000.0)
        self.wavelength_spin.setDecimals(1)
        self.wavelength_spin.setSuffix(" nm")
        self.wavelength_spin.setValue(0.0)
        self.wavelength_spin.setToolTip(
            "The wavelength fitted. Type a value to probe elsewhere, e.g. the\n"
            "pi-pi* bleach -- that turns auto off.")
        self.wavelength_spin.valueChanged.connect(self._on_wavelength_typed)
        # A state, not a value: auto resolves per segment, so the number in the box
        # changes as you step through a run while auto stays on.
        self.wl_auto = QCheckBox("auto")
        self.wl_auto.setChecked(True)
        self.wl_auto.setToolTip(
            "Follow the polaron band for each segment: the band that GROWS on\n"
            "doping, the one that DECAYS on dedoping.")
        self.wl_auto.toggled.connect(self._on_wavelength_changed)
        wl_row = QHBoxLayout()
        wl_row.addWidget(self.wavelength_spin)
        wl_row.addWidget(self.wl_auto)
        wl_row.addStretch()
        form.addRow("Wavelength:", wl_row)

        buttons = QHBoxLayout()
        self.fit_btn = QPushButton("Fit segment")
        self.fit_btn.clicked.connect(self.on_fit_segment)
        self.fit_all_btn = QPushButton("Fit all segments")
        self.fit_all_btn.clicked.connect(self.on_fit_all)
        buttons.addWidget(self.fit_btn)
        buttons.addWidget(self.fit_all_btn)
        # Requested: "there needs to be a table somewhere that holds fit data for all
        # potentials. There is no way currently to review that data." The per-segment
        # table shows three traces of ONE segment; this is every fit at once.
        self.all_fits_btn = QPushButton("All fits…")
        self.all_fits_btn.setToolTip(
            "Every fitted segment and trace in one table, with the parameters,\n"
            "the interval and anything needing review.")
        self.all_fits_btn.clicked.connect(self.on_show_all_fits)
        buttons.addWidget(self.all_fits_btn)
        # The ONE save-all in the application, and it is bounded: the three traces of
        # the segment on screen plus the ladder. Tab 4 deliberately has none, because
        # 4 views x N segments has no obviously right definition of "all".
        self.save_all_btn = QPushButton("Export all figures…")
        self.save_all_btn.setToolTip(
            "Write this segment's three fits and the ladder to the run's\n"
            "figures folder, each with its data as a CSV.")
        self.save_all_btn.clicked.connect(self.on_save_all_figures)
        buttons.addWidget(self.save_all_btn)
        buttons.addStretch()

        # Controls beside the table rather than across the top: the form is narrow
        # and left most of the window empty, which squeezed the fit plot into a
        # third of the width. The plot is the thing being read, so it gets the lot.
        top = QSplitter(Qt.Horizontal)
        top.addWidget(controls)

        self.table = QTableWidget(len(TRACES), 1)
        # <tau> with its 95% interval is what the ladder PLOTS, so the number here
        # and the point there are the same thing. It read "SD (s)" once, which was a
        # 1-sigma SD on the RAW tau -- a different statistic on a different quantity
        # from the error bars, with nothing saying so.
        #
        # The raw tau column is gone: the legend now carries tau, beta and every
        # prefactor with their SDs, and four columns of this width truncated to
        # "au (s" and "17....". Raw tau is also ambiguous for a biexp, where it means
        # only the slower of two. It survives on this cell's tooltip.
        self.table.verticalHeader().setVisible(False)
        self._table_model = None
        self._set_table_columns(self.model_combo.currentData())
        for row, trace in enumerate(TRACES):
            self.table.setItem(row, 0, QTableWidgetItem(trace))
        # The table is also the trace SELECTOR, and nothing said so: on Windows the
        # selected row fades to near-white as soon as focus leaves the table, so a
        # user could not tell which row was plotted, or that the rows were
        # clickable at all. Whole rows, one at a time, highlighted the same with or
        # without focus, a hand cursor, and a line of text saying what clicking does.
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        palette = self.table.palette()
        for group in (QPalette.Active, QPalette.Inactive):
            palette.setColor(group, QPalette.Highlight, QColor(SELECTED_ROW_BG))
            palette.setColor(group, QPalette.HighlightedText, QColor("white"))
        self.table.setPalette(palette)
        self.table.setStyleSheet(
            f"QTableWidget::item:selected {{ background: {SELECTED_ROW_BG};"
            f" color: white; }}")
        self.table.viewport().setCursor(Qt.PointingHandCursor)
        # Tooltips are shown here rather than by Qt's default: that one does not
        # hide when the pointer moves to another cell, so one row's numbers stayed
        # on screen over the next -- seen on the Win11 rig as the current's tau on
        # the charge row. Passing the cell's rectangle makes Qt drop it on leaving.
        self.table.viewport().installEventFilter(self)
        table_box = QWidget()
        table_layout = QVBoxLayout(table_box)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.addWidget(self.table)
        self.table_hint = QLabel("Click a row to plot that trace below.")
        self.table_hint.setStyleSheet("color: #555;")
        table_layout.addWidget(self.table_hint)
        top.addWidget(table_box)
        top.setStretchFactor(0, 1)
        top.setStretchFactor(1, 1)
        layout.addWidget(top)
        # One row under the controls and the table, not a row inside the form:
        # beside the table it held the whole tab at ~1000 px (2026-12-09).
        layout.addLayout(buttons)

        split = QSplitter(Qt.Vertical)
        self.fit_canvas = MplCanvas(self, xlabel="Time (s)", ylabel="Absorbance")
        # Connected only once the canvas exists: selectRow() emits immediately, and
        # a handler that draws into a not-yet-built canvas crashes the tab.
        # Selecting a row plots that trace: the table is the trace selector, so there
        # is no second control that can disagree with it about what is shown.
        self.table.currentCellChanged.connect(lambda *_: self._draw_fit())
        self.table.selectRow(0)
        fit_box = QWidget()
        fit_layout = QVBoxLayout(fit_box)
        fit_layout.setContentsMargins(0, 0, 0, 0)
        fit_layout.addWidget(self.fit_canvas)
        fit_row = self._save_row(self.fit_canvas, "fit", "Export fit")
        # Requested 2026-11-06: read values off the trace. Off by default; it is
        # drawn on screen only and never reaches an export.
        self.cursor_check = QCheckBox("Cursor (read x, y)")
        self.cursor_check.setToolTip(
            "Mark the data point nearest the mouse and show its time and value.\n"
            "On screen only: it is never part of an exported figure or its data.")
        self.cursor_check.toggled.connect(self.fit_canvas.set_readout)
        fit_row.insertWidget(0, self.cursor_check)
        # docs/fit-legend-plan.md (2026-12-09): the full legend ran to 14 lines and
        # covered the plot; the table beside it has every number, so short is the
        # default.
        self.legend_combo = QComboBox()
        self.legend_combo.addItem("short", "short")
        self.legend_combo.addItem("full", "full")
        self.legend_combo.setToolTip(
            "short: the time constants (prefactor in brackets), mean tau, and a\n"
            "review in a few words with the whole reason under the plot. y(0) is\n"
            "shown only when it disagrees with the first data point.\n"
            "full: every number. The table and All fits always have them all.")
        self.legend_combo.currentIndexChanged.connect(self._draw_fit)
        fit_row.insertWidget(1, QLabel("Legend:"))
        fit_row.insertWidget(2, self.legend_combo)
        fit_layout.addLayout(fit_row)
        split.addWidget(fit_box)
        # The same step's band, under its fit (Phase 2, 2026-12-09).
        self.step_band = StepBandPanel(self)
        split.addWidget(self.step_band)
        layout.addWidget(split, stretch=1)
        self.sub_tabs.addTab(page, "Fits")

        plot_box = QWidget()
        plot_layout = QVBoxLayout(plot_box)
        self.ladder_quantity = QComboBox()
        sd.fill_grouped_combo(self.ladder_quantity, LADDER_QUANTITY_GROUPS)
        self.ladder_quantity.setToolTip(
            "What to plot against potential.\n"
            "mean tau: <tau>, the physical timescale for every model.\n"
            "tau: the fitted time constants (a biexp's fast and slow both).\n"
            "beta: the stretch, from a stretched fit only.\n"
            "Ratio uses MEAN relaxation times; a potential with a failed fit leaves\n"
            "a gap rather than being skipped.")
        self.ladder_quantity.currentIndexChanged.connect(self._draw_ladder)

        toggles = QHBoxLayout()
        toggles.addWidget(QLabel("Show:"))
        # Charge tau runs ~100x the others on a real ladder, which squashes absorbance
        # and current flat. Hiding a trace rescales the axis to what is left.
        # Charge therefore starts UNticked (requested) -- it is still fitted, and
        # still in the table and All fits...; only the ladder leaves it out until
        # asked for.
        self.trace_checks = {}
        for trace in TRACES:
            cb = QCheckBox(trace)
            cb.setChecked(trace != "charge")
            cb.toggled.connect(self._draw_ladder)
            self.trace_checks[trace] = cb
            toggles.addWidget(cb)
        # A single needs-review point can be 10^11 times the rest -- a dedoping charge
        # integral that never saturates inside the window returns an enormous tau. On a
        # linear axis that flattens every real value to zero. Log is the answer rather
        # than dropping the point, which would be the software deciding again.
        self.log_y_check = QCheckBox("log y")
        self.log_y_check.setToolTip(
            "Use when one fit is orders of magnitude from the rest -- the usual cause\n"
            "is a trace that has not settled inside the window, which is flagged for\n"
            "review rather than hidden.")
        self.log_y_check.toggled.connect(self._draw_ladder)
        toggles.addSpacing(16)
        toggles.addWidget(self.log_y_check)
        toggles.addSpacing(16)
        toggles.addWidget(QLabel("Plot:"))
        toggles.addWidget(self.ladder_quantity)
        toggles.addStretch()
        plot_layout.addLayout(toggles)

        # Both controls below EXCLUDE data, so both default to off and both say in a
        # footnote exactly what they removed. Hiding is the scientist's call, made
        # deliberately -- it is not the software deciding a result should not be seen.
        limits = QHBoxLayout()
        self.ladder_experiment_label = QLabel("Experiment:")
        self.ladder_experiment = self._experiment_combo()
        limits.addWidget(self.ladder_experiment_label)
        limits.addWidget(self.ladder_experiment)
        self.ladder_experiment_label.setVisible(False)
        self.ladder_experiment.setVisible(False)
        limits.addSpacing(16)
        self.hide_flagged_check = QCheckBox("hide flagged points")
        self.hide_flagged_check.setToolTip(
            "Leave the ringed needs-review points out, so the axis scales to the\n"
            "fits you trust. They are still in the table and in All fits...; the\n"
            "plot states how many were hidden.\n"
            "Only applies to the mean-tau view -- the ratio combines two fits and\n"
            "rings neither, so there is nothing there for this to hide.")
        self.hide_flagged_check.toggled.connect(self._draw_ladder)
        limits.addWidget(self.hide_flagged_check)

        limits.addSpacing(16)
        # Well below threshold there is little to switch, so the transients are small
        # and noisy and their tau means little. Restricting the ladder to the rungs
        # above onset keeps those from setting the scale for the ones that matter.
        self.range_check = QCheckBox("potential range:")
        self.range_check.setToolTip(
            "Restrict the ladder to a span of potentials -- the usual reason is to\n"
            "drop rungs far below threshold, where there is too little switching to\n"
            "fit. Opening this fills the boxes with the full span that is plotted.")
        self.range_check.toggled.connect(self._on_range_toggled)
        limits.addWidget(self.range_check)
        self.range_lo = QDoubleSpinBox()
        self.range_hi = QDoubleSpinBox()
        for box in (self.range_lo, self.range_hi):
            box.setRange(-10.0, 10.0)
            box.setDecimals(3)
            box.setSingleStep(0.05)
            box.setSuffix(" V")
            box.setEnabled(False)
            box.valueChanged.connect(self._draw_ladder)
            limits.addWidget(box)
            if box is self.range_lo:
                limits.addWidget(QLabel("to"))
        limits.addStretch()
        plot_layout.addLayout(limits)
        # Label it at construction: MplCanvas defaults to the Instrument tab's
        # raw-spectrum axes ("Wavelength (nm)" / "Intensity (counts)"), which are
        # wrong here and visible until the first fit is plotted.
        self.ladder_canvas = MplCanvas(self, xlabel="Potential (V)",
                                       ylabel="mean relaxation time (s)")
        plot_layout.addWidget(self.ladder_canvas)
        # Hover reads a rung off, and for a biexp tau its component's share of the
        # amplitude (2026-12-08). Always on: this plot has no curve to cover.
        self.ladder_canvas.set_readout(True)
        plot_layout.addLayout(
            self._save_row(self.ladder_canvas, "ladder", "Export ladder"))
        # Click a point to open its fit (2026-12-09): the fit and its place on the
        # ladder are on two tabs now, one click apart.
        self._ladder_hits = []
        self.ladder_canvas.mpl_connect("button_press_event", self._on_ladder_click)
        self.ladder_canvas.setToolTip("Click a point to open its fit on the Fits tab.")

        # Everything across a ladder's steps. The Kinetics plot also carries a
        # PITT's steps, at their setpoints, so it is open for a PITT run too.
        self.ladder_tabs = QTabWidget()
        self.ladder_tabs.addTab(plot_box, "Kinetics")
        self.charge_panel = ChargePanel(self)
        self.ladder_tabs.addTab(self.charge_panel, "Charge")
        self.modulation_panel = ModulationPanel(self)
        self.ladder_tabs.addTab(self.modulation_panel, "Modulation")
        # Band fits at every step; one step's band is on Fits (2026-12-09).
        self.band_panel = BandTab(self.win)
        self.ladder_tabs.addTab(self.band_panel, "Band")
        self.sub_tabs.addTab(self.ladder_tabs, "Ladder")
        # A PITT staircase's charge per step, dQ/dE and D (2026-11-17), and the
        # impedance sweeps it took (2026-12-05).
        self.pitt_tabs = QTabWidget()
        self.titration_panel = TitrationPanel(self)
        self.pitt_tabs.addTab(self.titration_panel, "Steps")
        self.impedance_panel = ImpedancePanel(self)
        self.pitt_tabs.addTab(self.impedance_panel, "Impedance")
        self.sub_tabs.addTab(self.pitt_tabs, "PITT")
        # A GITT run pulse by pulse (2026-11-20).
        self.gitt_panel = GittPanel(self)
        self.sub_tabs.addTab(self.gitt_panel, "GITT")
        # The CV's density of states, a scan-rate series and the PITT's g(E)
        # beside it (Phase 3, 2026-12-10; was on the Data tab).
        self.cv_panel = CvPanel(self)
        self.sub_tabs.addTab(self.cv_panel, "CV")
        # D, C and R from every technique on one film (2026-12-05; was Compare).
        self.compare_panel = ComparePanel(self)
        self.sub_tabs.addTab(self.compare_panel, "Film")

        self._sync_model_formula()
        self.fit_canvas.show_message("Fit a segment to see the data and its fit.")
        self.ladder_canvas.show_message(
            "Fit a segment to build this plot.")

    # --- data ------------------------------------------------------------

    def _sync_model_formula(self, *_):
        """Show the chosen model's equation next to the dropdown."""
        self.model_formula.setText(
            MODEL_FORMULAS.get(self.model_combo.currentData(), ""))
        # Before the table exists (first call from _build) there is nothing to sync.
        if hasattr(self, "table") and not self._fits.get(self._current_label()):
            self._set_table_columns(self.model_combo.currentData())

    def on_save_all_figures(self):
        """This segment's three fits plus the ladder, written without four trips
        through the preview.

        Provenance is stamped here and optional on a single save: a batch lands in a
        folder and gets looked at months later, where "which run was this?" is the
        first question; a deliberate single save is usually headed for a manuscript,
        where the stamp is unwanted.
        """
        label = self._current_label()
        if not label:
            QMessageBox.information(self, "Nothing to save", "No segment selected.")
            return
        if self.win.run_folder is None:
            QMessageBox.information(
                self, "No run folder",
                "Figures are written beside the data, so there has to be a run.\n"
                "Run a sequence or Load Run… first.")
            return

        out_dir = pathlib.Path(self.win.run_folder) / "figures"
        run_id = pathlib.Path(self.win.run_folder).name
        stamp = f"{run_id} · spec-echem {build_id()}"
        header = [f"run: {run_id}", f"produced by: spec-echem {build_id()}"]
        stem = label.replace(" ", "")

        written, skipped = [], []
        previous_row = self.table.currentRow()
        try:
            for i, trace in enumerate(TRACES):
                # Drive the real plotting path rather than a parallel one: what gets
                # saved must be what the tab would show for that trace.
                self.table.blockSignals(True)
                self.table.selectRow(i)
                self.table.blockSignals(False)
                self._draw_fit()
                draw = self.fit_canvas.last_draw()
                if draw is None:
                    # show_message cleared the record: there is no such trace here.
                    skipped.append(trace)
                    continue
                written += save_figure(
                    self.fit_canvas, draw,
                    out_dir / f"{self._figure_basename(trace)}.png",
                    provenance=stamp, csv_frame=self.fit_canvas.last_data(),
                    csv_header=header + self._fit_context(label, trace))
        finally:
            self.table.blockSignals(True)
            if 0 <= previous_row < self.table.rowCount():
                self.table.selectRow(previous_row)
            self.table.blockSignals(False)
            self._draw_fit()

        self._draw_ladder()
        ladder_draw = self.ladder_canvas.last_draw()
        if ladder_draw is None:
            skipped.append("ladder")
        else:
            written += save_figure(
                self.ladder_canvas, ladder_draw,
                out_dir / f"{self._figure_basename('ladder')}.png",
                provenance=stamp, csv_frame=self.ladder_canvas.last_data(),
                csv_header=header + ["plot: ladder across all fitted segments"]
                + self._ladder_context())

        if not written:
            QMessageBox.warning(self, "Nothing saved",
                                "No trace on this segment had a plot to save.")
            return
        # Names the FOLDER, not just basenames: the OECT export shipped without one
        # and it cost a hunt on 2026-09-29.
        message = f"Wrote {len(written)} file(s) to:\n{out_dir}\n\n" + "\n".join(
            p.name for p in written)
        if skipped:
            message += "\n\nNo data for: " + ", ".join(skipped)
        QMessageBox.information(self, "Saved", message)

    def _save_row(self, canvas, basename, title):
        """A save button under a figure -- the same control on every tab."""
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch()
        button = QPushButton(EXPORT_LABEL)
        button.setToolTip(EXPORT_TIP)
        button.clicked.connect(
            lambda: open_figure_dialog(self, canvas, self.win,
                                       self._figure_basename(basename), title,
                                       context=lambda: self._save_context(basename)))
        row.addWidget(button)
        return row

    # --- what a saved file says about how it was made ---------------------

    def _save_context(self, which):
        """Context lines for the Export under the fit plot ("fit") or the ladder."""
        if which == "ladder":
            return ["plot: ladder across all fitted segments"] + self._ladder_context()
        label = self._current_label()
        return self._fit_context(label, self._shown_trace()) if label else []

    def _wl_text(self, label):
        """'807.9 nm (auto: polaron band of this segment)' for the fit made, or None."""
        wl = self._fit_wl.get(label)
        if wl is None:
            return None
        how = ("auto: polaron band of this segment" if self._fit_wl_auto.get(label)
               else "typed")
        return f"{wl:.1f} nm ({how})"

    @staticmethod
    def _window_text(fit):
        if fit.t_first is None or fit.t_last is None:
            return "none (no points fitted)"
        return f"{fit.t_first:g}-{fit.t_last:g} s ({fit.n} points)"

    def _fit_context(self, label, trace):
        """How the numbers in one fit plot were made, read from the FIT, not the
        controls: they can change after fitting, and a header built from them would
        describe a fit nobody made (the reason _fit_wl exists)."""
        lines = [f"segment: {label}", f"trace: {trace}"]
        fit = (self._fits.get(label) or {}).get(trace)
        if fit is None:
            if trace == "absorbance" and self._wavelength is not None:
                how = "auto" if self.wl_auto.isChecked() else "typed"
                lines.append(f"wavelength: {self._wavelength:.1f} nm ({how})")
            lines.append("fit: none (data only)")
            return lines
        if trace == "absorbance" and self._wl_text(label):
            lines.append(f"wavelength: {self._wl_text(label)}")
        lines.append(f"model: {fit.model}")
        lines.append(f"fit window: {self._window_text(fit)}")
        lines.append(f"fit status: {AllFitsDialog._status(fit)}")
        lines += [f"fit: {line}" for line in fit.describe()]
        return lines

    def _ladder_context(self):
        """One line per fitted segment: its wavelength, model and window. The ladder
        compares segments, so each rung's conditions belong in its file."""
        lines = [f"quantity: {self.ladder_quantity.currentText().strip()}"]
        for i in range(self.segment_combo.count()):
            label = self.segment_combo.itemData(i)
            fits = self._fits.get(label)
            if not fits:
                continue
            fit = fits.get("absorbance") or next(iter(fits.values()))
            parts = [f"model {fit.model}", f"window {self._window_text(fit)}"]
            if self._wl_text(label):
                parts.insert(0, f"absorbance at {self._wl_text(label)}")
            lines.append(f"{label}: " + ", ".join(parts))
        return lines

    def _shown_trace(self):
        """The trace the fit plot shows: the selected row of the fit table."""
        row = self.table.currentRow()
        return TRACES[row] if 0 <= row < len(TRACES) else TRACES[0]

    def _figure_basename(self, suffix):
        """The name a saved figure gets. ONE definition, used by the per-figure
        save and by Save all figures.

        The ladder is NOT named after a segment. It plots every fitted segment
        against potential, so naming it after whichever one happens to be selected
        in the dropdown is simply false -- reported 2026-10-02 as a
        "Pre-dedoping0_ladder.png" that was a ladder of the whole run.

        Both carry the MODEL, because a tau from exp and a tau from biexp are not
        the same number and the two files would otherwise overwrite each other.
        """
        model = self.model_combo.currentData()
        if suffix == "fit":
            # The Export button under the fit plot: name the trace ON it. It passed
            # "fit" itself, so absorbance, current and charge all saved under one
            # name and overwrote each other (2026-11-06).
            suffix = self._shown_trace()
        if suffix == "ladder":
            return f"ladder_{self.ladder_quantity.currentData()}_{model}"
        raw = self._current_label()
        label = (raw or "plot").replace(" ", "")
        # The wavelength the absorbance was fitted AT: two fits of one segment at
        # 520 and 800 nm are different results and must not share a name (2026-11-06).
        wl = self._fit_wl.get(raw) if suffix == "absorbance" else None
        if suffix == "absorbance" and wl is None:
            wl = self._wavelength
        at = f"_{wl:.0f}nm" if wl is not None else ""
        return f"{label}_{suffix}{at}_{model}"

    def _segment_display(self, label, decimals=3):
        """'Doping 5  (+0.700 V)'. The ladder plots against potential, so the segment
        that produced a point has to name one too -- otherwise the only place a
        potential appears is an axis you cannot map back to a selection."""
        return segment_display(self.win, label, decimals=decimals)

    def _current_label(self):
        """The segment's REAL label. The combo displays the potential alongside it,
        so the visible text is not the key into win.results -- itemData is."""
        return self.segment_combo.currentData()

    def request_refresh(self):
        """Refresh now if this tab is on screen, otherwise the next time it is.

        The Run tab calls this after every segment. MEASURED 2026-09-25
        (`20260925_test4`): refreshing unconditionally cost 0.3-1.1 s on the GUI
        thread at each segment hand-off, which overlapped the NEXT segment's first
        ~2 s and left 260-463 ms gaps in its spectra — the doping transient.
        """
        if self.isVisible():
            self.refresh_segments()
        else:
            self._stale = True

    def showEvent(self, event):
        super().showEvent(event)
        if self._stale:
            self.refresh_segments()

    def refresh_segments(self):
        """Repopulate from the main window's results store, keeping the selection."""
        self._stale = False
        previous = self._current_label()
        self.segment_combo.blockSignals(True)
        self.segment_combo.clear()
        aside = []
        self._fill_experiments()
        for label in self.win.results:
            seg = self.win.segments_by_label.get(label)
            # CV is a sweep, not a step — there is no transient to fit.
            if seg is not None and seg.data_type == DATA_TYPE_CV:
                continue
            kind = self._experiment_of(seg)
            if kind is not None and self._experiment not in ("all", kind):
                continue
            text = self._segment_display(label, decimals=DROPDOWN_DECIMALS)
            note = self._aside_note(seg)
            if note:
                aside.append((f"{text}  — {note}", label))
                continue
            self.segment_combo.addItem(text, label)
        # Last and labelled, not hidden (requested 2026-12-04): the pre-dedope is the
        # film's starting state, which the Charge tab reads, and a PITT's end dedope
        # shows whether the film went back. Neither is a step of the experiment, so
        # neither sits among the steps or is fitted by Fit all.
        for text, label in aside:
            self.segment_combo.addItem(text, label)
        self._sync_lower_tabs()
        if previous:
            i = self.segment_combo.findData(previous)
            if i >= 0:
                self.segment_combo.setCurrentIndex(i)
        self.segment_combo.blockSignals(False)
        # First: the panels read the film size and the R saved with this run.
        self.film_bar.refresh()
        self.charge_panel.request_refresh()
        self.titration_panel.request_refresh()
        self.gitt_panel.request_refresh()
        self.impedance_panel.request_refresh()
        self.compare_panel.request_refresh()
        self.cv_panel.request_refresh()
        self.modulation_panel.request_refresh()
        self.on_segment_changed()

    # --- the Experiment filter ----------------------------------------------

    def _experiment_combo(self):
        combo = QComboBox()
        combo.setToolTip(EXPERIMENT_TIP)
        combo.currentIndexChanged.connect(
            lambda _i, c=combo: self._on_experiment(c.currentData()))
        self.experiment_combos.append(combo)
        return combo

    @staticmethod
    def _experiment_of(seg):
        """'ladder', 'pitt' or 'gitt'; None for the pre-dedope, which is the whole
        run's starting state and so is listed under every choice."""
        if seg is not None and seg.data_type == DATA_TYPE_PREDEDOPING:
            return None
        if seg is not None and seg.data_type == DATA_TYPE_PITT:
            return "pitt"
        if seg is not None and seg.data_type == DATA_TYPE_GITT:
            return "gitt"
        return "ladder"

    def _fill_experiments(self):
        """Offer the experiments this run has, and the filter only when it has more
        than one. A filter left on an experiment the new run lacks goes back to All."""
        present = {self._experiment_of(seg)
                   for label, seg in self.win.segments_by_label.items()
                   if label in self.win.results
                   and (seg is None or seg.data_type != DATA_TYPE_CV)} - {None}
        keys = [k for k, _t in EXPERIMENTS if k == "all" or k in present]
        many = len(keys) > 2
        if self._experiment not in keys or not many:
            self._experiment = "all"
        for combo in self.experiment_combos:
            combo.blockSignals(True)
            combo.clear()
            for key, text in EXPERIMENTS:
                if key in keys:
                    combo.addItem(text, key)
            combo.setCurrentIndex(combo.findData(self._experiment))
            combo.blockSignals(False)
        for widget in (self.fits_experiment, self.fits_experiment_label,
                       self.ladder_experiment, self.ladder_experiment_label):
            widget.setVisible(many)

    def _on_experiment(self, key):
        if key is None or key == self._experiment:
            return
        self._experiment = key
        self.refresh_segments()           # refills both combos
        # refresh_segments redraws the ladder only when the step now selected has
        # a fit; the ladder must follow the filter either way.
        self._draw_ladder()

    def _aside_note(self, seg):
        """'baseline' / 'end dedope' for a segment listed after the steps, else None."""
        if seg is None:
            return None
        if seg.data_type == DATA_TYPE_PREDEDOPING:
            return "baseline"
        if self._direction_for(seg) == "PITT dedope":
            return "end dedope"
        return None

    def _sync_wavelength_range(self):
        """Hold the wavelength box to what this run actually measured.

        It was 0-5000 nm regardless of the data, and _absorbance_trace takes the
        NEAREST pixel -- so 2000 nm silently gave the trace at the last pixel the
        detector has, which on this rig is ~1100 nm. The number typed and the
        measurement made were different things and nothing said so.

        Qt clamps the current value into the new range, which is the wanted
        behaviour: an out-of-range entry becomes the nearest real wavelength, and
        the box then shows the wavelength that will be used.
        """
        df = self.win.results.get(self._current_label())
        if df is None or df.empty:
            return
        wl = np.asarray(df.index.values, dtype=float)
        if not wl.size:
            return
        # blockSignals: setRange CLAMPS the current value, which emits valueChanged,
        # which is wired to "the user chose a wavelength" -- so simply narrowing the
        # range looked like a deliberate pick and cascaded into clearing fits. A
        # programmatic range change is not the user typing.
        self.wavelength_spin.blockSignals(True)
        self.wavelength_spin.setRange(float(wl.min()), float(wl.max()))
        self.wavelength_spin.blockSignals(False)

    def _absorbance_trace(self, label):
        """(time, absorbance) at the chosen wavelength, or (None, None)."""
        df = self.win.results.get(label)
        if df is None or df.empty:
            return None, None
        wl = np.asarray(df.index.values, dtype=float)
        if not self.wl_auto.isChecked():
            row = int(np.abs(wl - self.wavelength_spin.value()).argmin())
        else:
            probe = self._probe_wavelength(label, df.values, wl)
            if probe is None:
                return None, None
            row = int(np.abs(wl - probe).argmin())
        # Recorded whichever branch ran, and as the PIXEL actually used rather than
        # the value asked for: the ladder has to be able to say what it compared.
        self._wavelength = float(wl[row])
        if self.wl_auto.isChecked():
            # The program writing the resolved value, not the user choosing one.
            self.wavelength_spin.blockSignals(True)
            self.wavelength_spin.setValue(self._wavelength)
            self.wavelength_spin.blockSignals(False)
        return np.asarray(df.columns.values, dtype=float), df.values[row, :]

    def _probe_wavelength(self, label, absorbance, wl):
        """The polaron wavelength for this segment. The doping/dedoping distinction
        lives in analysis.probe_wavelength so both tabs cannot disagree."""
        seg = self.win.segments_by_label.get(label)
        doping = seg is None or seg.data_type == DATA_TYPE_DOPING
        return probe_wavelength(absorbance, wl, doping=doping)

    def _echem_traces(self, label):
        """(time, current, charge) for a segment, or (None, None, None)."""
        seg = self.win.segments_by_label.get(label)
        if seg is None or self.win.run_folder is None:
            return None, None, None
        path = echem_txt_path(self.win.run_folder, seg.data_type, seg.run_number)
        if path is not None and path.exists():
            df = read_chrono(path)
        else:
            # No text file: an "HDF5 only" run, or a PITT, which is never text -- so
            # a PITT step showed absorbance here with no current or charge
            # (2026-10-17). The Results tab already read the .h5; now this does too.
            h5 = h5_path(self.win.run_folder, seg.data_type)
            df = (read_segment_echem_h5(h5, seg.run_number, seg.data_type)
                  if h5.exists() else None)
            if df is None:
                return None, None, None
        t = df["Corrected time (s)"].to_numpy(dtype=float)
        i = df["WE(1).Current (A)"].to_numpy(dtype=float)
        # Cut before integrating: there is no current across a sweep, and a
        # trapezoid over that gap would make up a charge.
        keep = in_hold(t, self._pitt_step_attrs(label))
        t, i = t[keep], i[keep]
        # Charge is the running integral — smoother than current, and the more
        # physical comparison against absorbance, which tracks population not rate.
        q = np.concatenate([[0.0], np.cumsum(np.diff(t) * (i[1:] + i[:-1]) / 2.0)])
        return t, i, q

    def _all_traces(self, label):
        """{trace: (time, values)} for one segment.

        Recomputed rather than cached: the absorbance trace depends on the wavelength
        box, and a cache would quietly serve the previous wavelength's curve.
        """
        traces = {}
        step = self._pitt_step_attrs(label)
        t_a, a = self._absorbance_trace(label)
        if t_a is not None:
            keep = in_hold(t_a, step)
            traces["absorbance"] = (t_a[keep], a[keep])
        t_e, i, q = self._echem_traces(label)
        if t_e is not None:
            traces["current"] = (t_e, i)
            traces["charge"] = (t_e, q)
        return traces

    def _pitt_step_attrs(self, label):
        """A PITT step's hold_s and sweep_end, for in_hold; {} for anything else.
        A step swept for impedance is fitted and drawn over its hold only: the
        spectra through the sweep and the current after it are not its response to
        the potential step (2026-12-04)."""
        seg = self.win.segments_by_label.get(label)
        if seg is None or seg.data_type != DATA_TYPE_PITT or self.win.run_folder is None:
            return {}
        path = h5_path(self.win.run_folder, seg.data_type)
        try:
            import h5py
            with h5py.File(path, "r") as f:
                return dict(f[str(int(seg.run_number))].attrs)
        except (ImportError, OSError, KeyError):
            return {}

    # --- actions ---------------------------------------------------------

    # Why a sub-tab is greyed for this run: what would fill it.
    LOWER_TAB_NEEDS = {
        "Fits": "This run has no doping/dedoping ladder or PITT to fit.",
        "Ladder": "This run has no doping/dedoping ladder or PITT.",
        "Kinetics": "This run has no doping/dedoping ladder or PITT to fit.",
        "Charge": "This run has no doping/dedoping ladder.",
        "Modulation": "This run has no doping steps.",
        "PITT": "This run has no PITT staircase.",
        "Steps": "This run has no PITT staircase.",
        "GITT": "This run has no GITT.",
        "CV": "This run has no CV.",
        "Impedance": "This run has no impedance sweeps: they come from a PITT "
                     "with its impedance box ticked.",
    }

    def _sync_lower_tabs(self):
        """Grey out the sub-tabs this run has nothing for (Phase 0, 2026-12-07).

        Disabled, not removed, so the layout never jumps; the tooltip says what
        would fill each. Follows the run's segments, which a run registers at
        Start, so a PITT tab is live while its first step is still running. With
        no data set every tab stays open. Film works across runs and Band fits
        any step with spectra: always open.
        """
        types = {seg.data_type for seg in self.win.segments_by_label.values()}
        ladder = bool(types & {DATA_TYPE_DOPING, DATA_TYPE_DEDOPING})
        pitt = DATA_TYPE_PITT in types
        # A run recorded before the impedance box existed may still have sweeps;
        # the tab itself says when it finds none.
        eis = pitt and bool(self.win.label_settings().get("pitt_eis_enabled", True))
        has = {"Fits": ladder or pitt, "Ladder": ladder or pitt,
               "Kinetics": ladder or pitt, "Charge": ladder,
               "Modulation": DATA_TYPE_DOPING in types,
               "PITT": pitt, "Steps": pitt, "Impedance": eis,
               "GITT": DATA_TYPE_GITT in types, "CV": DATA_TYPE_CV in types}
        for tabs in (self.sub_tabs, self.ladder_tabs, self.pitt_tabs):
            for i in range(tabs.count()):
                name = tabs.tabText(i)
                on = not types or has.get(name, True)
                tabs.setTabEnabled(i, on)
                tabs.setTabToolTip(i, "" if on else self.LOWER_TAB_NEEDS[name])
            if not tabs.isTabEnabled(tabs.currentIndex()):
                for i in range(tabs.count()):
                    if tabs.isTabEnabled(i):
                        tabs.setCurrentIndex(i)
                        break

    def show_tab(self, *names):
        """Bring a sub-tab forward by name: show_tab("PITT", "Impedance")."""
        tabs = self.sub_tabs
        for name in names:
            texts = [tabs.tabText(i) for i in range(tabs.count())]
            page = tabs.widget(texts.index(name))
            tabs.setCurrentWidget(page)
            tabs = page if isinstance(page, QTabWidget) else None

    def reset_for_new_run(self):
        """Forget everything the PREVIOUS run put here.

        Segment labels repeat between runs -- every run has a "Doping 7" -- so a fit
        left behind is not merely stale, it is a fit from other data drawn on top of
        this run's trace under the right name. Called both when a loaded run is
        released and when a new run STARTS, which used to clear win.results and
        nothing else.
        """
        self._fits.clear()
        self._fit_wl.clear()
        self._fit_wl_auto.clear()
        self._wavelength = None
        self.fit_canvas.show_message("Fit a segment to see the data and its fit.")
        self.ladder_canvas.show_message("Fit a segment to build this plot.")
        self._ladder_hits = []
        self.step_band.reset()
        self.charge_panel.request_refresh()

    def on_segment_changed(self, *_):
        label = self._current_label()
        if not label:
            return
        self._sync_wavelength_range()
        self._seed_stop(label)
        self._show_fits(self._fits.get(label))
        self._draw_fit()
        self._show_band(label)

    def _show_band(self, label):
        """The step's band under its fit, with the range on the fit's wavelength."""
        df = self.win.results.get(label)
        if df is not None and not df.empty:
            self.step_band.seed_range(df.index.values, self._wavelength)
        self.step_band.show_step(label)

    def on_fit_segment(self):
        label = self._current_label()
        if not label:
            return
        result = self._fit_one(label)
        if result is None:
            QMessageBox.warning(self, "Nothing to fit",
                                f"No usable data for {label}.")
            return
        self._fits[label] = result
        self._show_fits(result)
        self._draw_fit()
        self._draw_ladder()

    def on_fit_all(self):
        """Every segment that has a place on the ladder.

        The pre-dedope is deliberately NOT included (requested 2026-09-30, matching
        the Band Fits tab): it has no rung, so fitting it here only put a row in the
        table that no plot could show. It remains available on its own -- select it
        and fit it -- which is the case where its tau is actually being asked for.

        A PITT's forward and return steps have rungs (at their setpoints); its end
        dedope, like the pre-dedope, has none. Before PITT steps had rungs this
        skipped every segment of a PITT run and said none had usable data
        (2026-12-04).
        """
        fitted = 0
        for i in range(self.segment_combo.count()):
            label = self.segment_combo.itemData(i)
            seg = self.win.segments_by_label.get(label)
            if seg is not None and self._ladder_potential(seg) is None:
                continue
            result = self._fit_one(label)
            if result is not None:
                self._fits[label] = result
                fitted += 1
        self._show_fits(self._fits.get(self._current_label()))
        self._draw_fit()
        self._draw_ladder()
        if not fitted:
            QMessageBox.warning(self, "Nothing to fit", "No segment had usable data.")

    def _fit_one(self, label):
        model = self.model_combo.currentData()
        traces = self._all_traces(label)
        if not traces:
            return None
        # _all_traces has just set _wavelength via _absorbance_trace.
        if "absorbance" in traces:
            self._fit_wl[label] = self._wavelength
            self._fit_wl_auto[label] = self.wl_auto.isChecked()
        start, stop = self._window(traces)
        return {name: fit_transient(t, y, model, start, stop)
                for name, (t, y) in traces.items()}

    def _window(self, traces):
        """(start, stop) for the fit, shared by fitting and by the shading on the
        plot — one definition, so the gray region cannot disagree with the fit."""
        # 0 means "the whole segment" at both ends, so neither box needs re-typing
        # for a different run. There was a checkbox here that computed a start from
        # the peak |I|; on a potential step that peaks at the FIRST sample, so it
        # resolved to 0 and excluded nothing -- a control whose only setting was the
        # default. Requested: "I don't see a point of the auto start check box."
        stop = self.stop_spin.value()
        # Untouched = still the end time we filled in = "to the end", so Fit all
        # segments runs each one to ITS end rather than to the displayed one's.
        if self._stop_seeded is not None and round(stop, 3) == self._stop_seeded:
            stop = None
        return (self.start_spin.value() or None), (stop or None)

    def _seed_stop(self, label):
        """Put this segment's end time in the stop box, unless the user set one."""
        df = self.win.results.get(label)
        if df is None or df.empty:
            return
        current = round(self.stop_spin.value(), 3)
        if self._stop_seeded is not None and current != self._stop_seeded \
                and current != 0.0:
            return                           # typed by the user: keep it
        end = float(np.nanmax(np.asarray(df.columns.values, dtype=float)))
        self.stop_spin.blockSignals(True)
        self.stop_spin.setValue(end)
        self.stop_spin.blockSignals(False)
        self._stop_seeded = round(self.stop_spin.value(), 3)

    def open_fit(self, label, trace=None):
        """Show one step's fit on the Fits tab: from a click on a Kinetics point,
        whose fit is no longer on the same screen (2026-12-09)."""
        i = self.segment_combo.findData(label)
        if i < 0:
            return
        self.segment_combo.setCurrentIndex(i)
        if trace in TRACES:
            self.table.selectRow(TRACES.index(trace))
        self.show_tab("Fits")

    def _on_ladder_click(self, event):
        """A click on a Kinetics point opens that step's fit."""
        if event.inaxes is not self.ladder_canvas.ax or not self._ladder_hits:
            return
        hit = self.ladder_canvas.nearest_point(event.inaxes, event.x, event.y)
        if hit is None:
            return
        x, y = hit
        for hx, hy, label, trace in self._ladder_hits:
            if np.isclose(hx, x) and np.isclose(hy, y):
                self.open_fit(label, trace)
                return

    def on_show_all_fits(self):
        """Every fit made so far, in one reviewable table."""
        rows = []
        for i in range(self.segment_combo.count()):
            label = self.segment_combo.itemData(i)
            fits = self._fits.get(label)
            if not fits:
                continue
            seg = self.win.segments_by_label.get(label)
            potential = self._ladder_potential(seg) if seg is not None else None
            direction = self._direction_for(seg)
            # The residual split needs the DATA, which only this tab has -- compute it
            # here rather than making the dialog reach back for traces.
            traces = self._all_traces(label)
            for trace in TRACES:
                fit = fits.get(trace)
                if fit is None:
                    continue
                split = None
                if trace in traces:
                    split = fit.residual_split(*traces[trace])
                rows.append({
                    "segment": label, "potential": potential,
                    "direction": direction, "trace": trace,
                    "wavelength": self._fit_wl.get(label),
                    "wavelength_auto": self._fit_wl_auto.get(label),
                    "fit": fit, "split": split,
                })
        if not rows:
            QMessageBox.information(self, "No fits yet",
                                    "Fit a segment first, or use Fit all segments.")
            return
        run_folder = getattr(self.win, "run_folder", None)
        header = ([f"run: {pathlib.Path(run_folder).name}"] if run_folder else []) \
            + [f"produced by: spec-echem {build_id()}"]
        AllFitsDialog(rows, self, header=header).exec_()

    # --- display ---    # --- display ---------------------------------------------------------

    def eventFilter(self, obj, event):
        """Per-cell tooltips on the fit table -- see where this is installed."""
        if (event.type() == QEvent.ToolTip and hasattr(self, "table")
                and obj is self.table.viewport()):
            index = self.table.indexAt(event.pos())
            item = self.table.item(index.row(), index.column()) if index.isValid() \
                else None
            text = item.toolTip() if item is not None else ""
            if text:
                QToolTip.showText(event.globalPos(), text, obj,
                                  self.table.visualRect(index))
            else:
                QToolTip.hideText()
            return True
        return super().eventFilter(obj, event)

    def _set_table_columns(self, model):
        """Columns for this model: trace, its parameters, then <tau> with its CI."""
        if model == self._table_model:
            return
        self._table_model = model
        params = TABLE_PARAMS.get(model, ())
        self.table.setColumnCount(len(params) + 2)
        self.table.setHorizontalHeaderLabels(
            ["trace"] + [_param_header(p) for p in params] + [MEAN_TAU_HEADER])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)
        # The trace names are fixed strings; stretching them equally with the number
        # columns truncated "absorbance" to "absorba..." once the table shared the
        # row with the controls.
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        # Sized to contents rather than stretched: the value carries its interval
        # too ("2.603 +/- 0.074") and an even split truncated it to "2.603 +/-...".
        header.setSectionResizeMode(len(params) + 1, QHeaderView.ResizeToContents)

    def _show_fits(self, fits):
        # Columns follow the model the fits were MADE with, which can differ from the
        # dropdown until you refit -- otherwise the headers would name parameters the
        # numbers underneath do not have. With no fits, the dropdown decides.
        made = [f.model for f in (fits or {}).values() if f is not None]
        self._set_table_columns(made[0] if made else self.model_combo.currentData())
        params = TABLE_PARAMS.get(self._table_model, ())
        for row, trace in enumerate(TRACES):
            fit = (fits or {}).get(trace)
            tips = [""] * (len(params) + 1)
            if fit is None:
                cells = [""] * (len(params) + 1)
            elif fit.did_not_converge:
                # nothing to show, not a judgement
                cells = [""] * len(params) + ["no fit"]
            else:
                names = MODELS[fit.model][1]
                values = dict(zip(names, fit.params))
                sds = dict(zip(names, fit.sd)) if fit.sd is not None else {}
                cells = []
                for i, name in enumerate(params):
                    v = values.get(name)
                    cells.append("" if v is None else f"{v:.4g}")
                    if name in sds:
                        tips[i] = _param_tooltip(name, values, sds)
                ci = fit.mean_tau_ci95
                mean = f"{fit.mean_tau:.4g}"
                if not fit.ok:
                    # FLAGGED, not hidden. The fit converged, so it has numbers worth
                    # seeing -- Requested: "since you didn't share the results the
                    # scientist doesn't have information to make informed decisions."
                    # The "?" and the tooltip carry the concern.
                    cells.append(f"? {mean}" + (f" +/- {ci:.2g}" if ci is not None
                                                 else ""))
                else:
                    cells.append(f"{mean} +/- {ci:.2g}" if ci is not None
                                 else f"{mean} (CI unavailable)")
                    tips[-1] = (f"mean relaxation time, 95% CI. Raw tau = "
                                f"{fit.tau:.4g} +/- {fit.tau_sd:.2g} s (1 SD)")
            for col, text in enumerate(cells, start=1):
                item = QTableWidgetItem(text)
                if fit is not None and not fit.ok:
                    # The concern first, then the numbers: a flagged fit is exactly
                    # the one whose prefactors you want to look at.
                    item.setToolTip(f"NEEDS REVIEW: {fit.reason}"
                                    + (f"\n\n{tips[col - 1]}" if tips[col - 1] else ""))
                elif tips[col - 1]:
                    item.setToolTip(tips[col - 1])
                self.table.setItem(row, col, item)

    def _on_wavelength_typed(self, *_):
        """A typed (or Tab-4-clicked) wavelength is a choice, so auto goes off."""
        self.wl_auto.blockSignals(True)
        self.wl_auto.setChecked(False)
        self.wl_auto.blockSignals(False)
        self._on_wavelength_changed()

    def _on_wavelength_changed(self, *_):
        """A fit belongs to the wavelength it was made at, so moving the probe
        discards the absorbance fits rather than leaving a stale tau on screen
        beside a curve from somewhere else. Current and charge are unaffected."""
        for fits in self._fits.values():
            fits.pop("absorbance", None)
        self._show_fits(self._fits.get(self._current_label()))
        self._draw_fit()
        self._draw_ladder()

    def _draw_fit(self, *_):
        """The selected trace with its fit over it — the plot that makes a tau
        assessable instead of merely reported."""
        label = self._current_label()
        if not label:
            self.fit_canvas.show_message("No segment selected.")
            return
        trace = self._shown_trace()

        traces = self._all_traces(label)
        if trace not in traces:
            seg = self.win.segments_by_label.get(label)
            if (trace != "absorbance" and seg is not None
                    and seg.data_type in (DATA_TYPE_PITT, DATA_TYPE_GITT)
                    and getattr(self.win, "dataset_state", None) == "Running"):
                # A staircase's echem is only in its .h5, a step at a time.
                self.fit_canvas.show_message(
                    f"No {trace} for {label} yet: a step's current is saved when "
                    "the next step ends.")
            else:
                self.fit_canvas.show_message(f"No {trace} data for {label}.")
            return
        t, y = traces[trace]

        fit = (self._fits.get(label) or {}).get(trace)
        caution = note_short = review = None
        if fit is None:
            note, fit_y = "not fitted yet", None
        elif fit.did_not_converge:
            # Nothing to show: no parameters exist. A statement of fact.
            note, fit_y = None, None
            caution = f"FIT DID NOT CONVERGE\n{fit.reason}"
        else:
            # Every parameter, whether or not a check objected. A fit under review
            # needs its numbers MORE than a clean one, not less -- they are how the
            # concern gets judged.
            lines = fit.describe()
            short = fit.describe(short=True)
            split = fit.residual_split(t, y)
            if fit.t_first is not None and len(t):
                k = int(np.argmin(np.abs(t - fit.t_first)))
                for j, line in enumerate(lines):
                    if line.startswith("y(0)"):
                        lines[j] += f"  vs data {y[k]:.4g}"
                        break
                # The short legend shows y(0) only when it disagrees with the first
                # data point by more than Y0_NOISE_MULTIPLE x the residual noise (or
                # there is no noise estimate) AND at the 3 figures it prints --
                # "0.02 vs data 0.02" would say nothing.
                y0 = fit.y_at_start
                shown = (f"{y0:.3g}", f"{y[k]:.3g}")
                if shown[0] != shown[1] and (
                        split is None or not np.isfinite(split[0])
                        or abs(y0 - y[k]) > Y0_NOISE_MULTIPLE * split[0]):
                    short.append(f"! y(0) {shown[0]} vs data {shown[1]}")
            if split is not None:
                noise, systematic, fraction = split
                lines.append(f"resid: noise {noise:.2g}, model-miss {systematic:.2g}"
                             + (f" ({fraction * 100:.1f}% of swing)"
                                if np.isfinite(fraction) else ""))
            note = "\n".join(lines)
            note_short = "\n".join(short)
            review = None if fit.ok else fit.reason
            fit_y = fit.curve(t)
            # No separate caution here: describe() already ends with the
            # "NEEDS REVIEW: <reason>" line, and the legend turns amber around it.
            # `caution` is only for the case with no legend to carry it.

        title = f"{self._segment_display(label)} - {trace}"
        if trace == "absorbance" and not self.wl_auto.isChecked():
            # self._wavelength, not the spin's value: the trace is taken at the
            # nearest PIXEL, and a title naming the number that was typed would
            # describe a measurement that was not made.
            shown = (self._wavelength if self._wavelength is not None
                     else self.wavelength_spin.value())
            title += f" @ {shown:.1f} nm"
        elif trace == "absorbance" and self._wavelength is not None:
            title += f" @ {self._wavelength:.1f} nm (auto)"
        # The MODEL and the window, as the Band Fits tab states them. The two tabs
        # own these controls separately on purpose -- changing one there would
        # silently invalidate a band fit sitting here -- so the same wavelength can
        # legitimately be fitted differently on each, and the plots have to say which
        # or the difference looks like the two tabs disagreeing (reported 2026-10-01;
        # the fitting itself is bit-identical, it is the inputs that differ).
        #
        # No nested f-strings: the 32-bit SpecEchem32 environment is Python 3.7,
        # where an f-string inside an f-string using the same quotes is a SyntaxError.
        start, stop = self._window(traces)
        if start is None and stop is None:
            window = "whole segment"
        else:
            first = "start" if start is None else format(start, "g")
            last = "end" if stop is None else format(stop, "g")
            window = f"{first}-{last} s"
        title += f"  ({self.model_combo.currentData()}, {window})"

        self.fit_canvas.plot_fit(t, y, fit_y, "Time (s)", TRACE_UNITS[trace],
                                 title=title, window=self._window(traces), note=note,
                                 fit_ok=bool(fit is not None and fit.ok),
                                 caution=caution, note_short=note_short,
                                 legend=self.legend_combo.currentData(),
                                 review=review)

    def _ladder_probe_text(self, labels):
        """'abs @ 807.9 nm', or a warning when the points do not share a wavelength.

        In auto mode the band is chosen PER SEGMENT, and on the 2026-07-09 run that gives
        867 / 778 / 808 nm across three potentials. Comparing tau between them is then
        comparing different parts of the polaron band, which the plot must not do
        silently. Fixing it by locking one wavelength across the ladder is a science
        decision, so this states the problem rather than hiding it.
        """
        wls = [self._fit_wl[l] for l in labels if l in self._fit_wl]
        if not wls:
            return "no absorbance"
        lo, hi = min(wls), max(wls)
        if hi - lo <= 1.0:
            return f"abs @ {lo:.1f} nm"
        return f"abs @ {lo:.0f}-{hi:.0f} nm (AUTO, VARIES)"

    def _direction_for(self, seg):
        """'doping' / 'dedoping' / 'pre-dedoping'.

        Pre-dedoping is named, not folded into dedoping. It IS a hold at the dedoping
        potential, but it happens before any doping has been done, so its relaxation
        is the film's starting state rather than a point on the ladder -- and a table
        that called it "dedoping" invited it to be averaged in with the real ones.
        """
        if seg is None or seg.data_type == DATA_TYPE_DOPING:
            return "doping"
        if seg.data_type == DATA_TYPE_PREDEDOPING:
            return "pre-dedoping"
        if seg.data_type == DATA_TYPE_PITT:
            # The step's leg, from its group in the .h5: "PITT forward", "PITT
            # return" or "PITT dedope" -- each leg is its own series on Kinetics.
            role = self._pitt_step_attrs(seg.label).get("role")
            return f"PITT {role}" if role else "PITT"
        return "dedoping"

    def _ladder_potential(self, seg):
        """x for this segment: the potential the film was DOPED TO.

        For a doping step that is its own potential. For the dedoping step that
        follows it, it is that doping step's -- every dedoping segment is held at the
        same -0.5 V, so against its own potential all six stack on one x and the line
        joining them means nothing. What distinguishes them is how far the film was
        doped first, which is also the comparison the bench notes actually make.

        Pre-dedoping returns None: it is a single baseline, not a rung on the ladder.

        A PITT forward or return step sits at its own setpoint (requested
        2026-12-04), each leg a series of its own. The end dedope has no rung.
        """
        if seg is not None and seg.data_type == DATA_TYPE_PITT:
            if self._direction_for(seg) not in PITT_LEGS:
                return None
            return self.win.segment_potential(seg)
        return self.win.doped_to(seg)

    def _needs_review_spread(self, series, flags):
        """A hint when needs-review points are orders of magnitude off the rest.

        Returns None unless they actually distort the axis -- the point is to explain
        a plot that has gone flat, not to nag about every flagged fit.
        """
        reviewed, flagged_vals = [], []
        for name, values in series.items():
            mask = flags.get(name) or [False] * len(values)
            for value, is_flagged in zip(values, mask):
                if value is None or not np.isfinite(value):
                    continue
                (flagged_vals if is_flagged else reviewed).append(abs(value))
        if not reviewed or not flagged_vals:
            return None
        if max(flagged_vals) < 100 * max(reviewed):
            return None
        return f"{len(flagged_vals)} point(s) need review, off scale — try log y"

    def _on_range_toggled(self, on):
        """Enable the range boxes, filled with the plotted span so ticking removes
        nothing. _draw_ladder keeps them on the span while the range is off, but
        that needs a draw to have happened -- so the fill is also requested here,
        or ticking before the first draw would apply "0.000 to 0.000"."""
        self.range_lo.setEnabled(on)
        self.range_hi.setEnabled(on)
        self._fill_range_boxes = on
        self._draw_ladder()

    def _draw_ladder(self, *_):
        """tau (or the ratio) against the potential doped to, across whatever has been
        fitted so far -- so it builds as segments are fitted, not only at the end."""
        # Every change of fits passes through here, and the Charge tab's
        # equilibrium check reads those fits.
        self.charge_panel.request_refresh()
        quantity = self.ladder_quantity.currentData()
        rows = []
        no_rung = []
        for i in range(self.segment_combo.count()):
            label = self.segment_combo.itemData(i)
            seg = self.win.segments_by_label.get(label)
            fits = self._fits.get(label)
            if seg is None:
                continue
            x = self._ladder_potential(seg)
            if x is None:
                # No potential to sit at: a pre-dedope is a baseline, not a rung.
                # Named below WHETHER OR NOT it was fitted -- "why is my pre-dedope
                # not on here?" deserves an answer either way, and an exclusion the
                # reader cannot see is the one that turns a plot into a claim it
                # cannot support.
                no_rung.append(label)
                continue
            if not fits:
                continue        # simply not fitted yet; nothing to say about it
            rows.append((x, self._direction_for(seg), label, fits))

        if not rows:
            self.ladder_canvas.show_message("Fit a segment to build this plot.")
            return

        # While the range is OFF its boxes show the span actually plotted -- numbers,
        # not a "0.000 to 0.000" that meant nothing. Ticking it then starts from
        # exactly what is on screen, so it never removes anything until an end is
        # moved; once on, the boxes are the user's and are not touched again.
        if not self.range_check.isChecked() or self._fill_range_boxes:
            self._fill_range_boxes = False
            span = [r[0] for r in rows]
            for box, value in ((self.range_lo, min(span)), (self.range_hi, max(span))):
                box.blockSignals(True)
                box.setValue(value)
                box.blockSignals(False)

        # Applied BEFORE the x axis is built, so a restricted ladder rescales instead
        # of leaving empty rungs at the ends.
        excluded = ([f"{', '.join(no_rung)} (no ladder potential)"]
                    if no_rung else [])
        if self._experiment != "all":
            shown = dict(EXPERIMENTS)[self._experiment]
            excluded.append(f"every step outside the {shown} (Experiment filter)")
        if self.range_check.isChecked():
            lo, hi = self.range_lo.value(), self.range_hi.value()
            # Rung potentials are MEASURED (+0.399627 V for a "+0.400" step) and the
            # boxes hold 3 decimals, so exact comparison dropped the rung the user had
            # just typed -- and seeding rounded +0.699498 to 0.699, silently dropping
            # the top rung before anything was touched.
            tol = RANGE_TOLERANCE_V
            kept = [r for r in rows if lo - tol <= r[0] <= hi + tol]
            if len(kept) != len(rows):
                excluded.append(f"{len(rows) - len(kept)} segment(s) outside "
                                f"{lo:+.3f} to {hi:+.3f} V")
            rows = kept
        if not rows:
            self.ladder_canvas.show_message(
                "No fitted segment inside "
                f"{self.range_lo.value():+.3f} to {self.range_hi.value():+.3f} V.\n"
                "Widen the potential range.")
            return

        # Doping and dedoping share an x axis (same run number, same rung), so the
        # series are padded onto the union with NaN rather than plotted separately.
        xs = sorted({r[0] for r in rows})
        at = {x: k for k, x in enumerate(xs)}
        probe = self._ladder_probe_text([r[2] for r in rows])
        series, styles, errors, flags, series_x = {}, {}, {}, {}, {}

        notes = {}
        self._ladder_hits = []      # (x, y, label, trace) of every point drawn

        def add(name, values, trace, direction, errs=None, has=None, slow=False):
            # Each series keeps only the potentials it has a segment at. Padded onto
            # the union, a doping rung measured at +0.3996 V and a PITT step at
            # +0.4001 V left each series NaN at the other's x, and the line broke
            # at every one (2026-12-07). A fit that did not converge stays NaN at
            # its own potential, so that gap still shows.
            keep = [k for k in range(len(xs)) if has is None or has[k]]
            series_x[name] = [xs[k] for k in keep]
            series[name] = [values[k] for k in keep]
            if errs is not None:
                errors[name] = [errs[k] for k in keep]
            if name in flags:
                flags[name] = [flags[name][k] for k in keep]
            if name in notes:
                notes[name] = [notes[name][k] for k in keep]
            linestyle, marker = LADDER_STYLE[direction]
            # Markers alone were too small to tell series apart (2026-12-08), so
            # weight carries some of it: a PITT's line is heavier than a ladder's,
            # and a biexp's slow component is hollow and thinner than its fast one.
            lw = LADDER_LW["PITT" if direction in PITT_LEGS else "ladder"]
            styles[name] = {"color": LADDER_COLORS.get(trace),
                            "linestyle": linestyle, "marker": marker,
                            "ms": LADDER_MS, "lw": lw * (0.6 if slow else 1.0)}
            if slow:
                styles[name]["mfc"] = "none"

        if quantity == "ratio":
            hide_flagged = self.hide_flagged_check.isChecked()
            hidden = 0
            for direction in LADDER_DIRECTIONS:
                vals, errs, present = [np.nan] * len(xs), [np.nan] * len(xs), False
                flagged, has = [False] * len(xs), [False] * len(xs)
                for x, d, _label, fits in rows:
                    if d != direction:
                        continue
                    present = True
                    has[at[x]] = True
                    # As the ladder: a fit that needs review gives a ringed point,
                    # never a gap. Only a fit that did not converge (no numbers)
                    # leaves one -- there is nothing to divide.
                    a, c = fits.get("absorbance"), fits.get("current")
                    r = tau_ratio(a, c)
                    vals[at[x]] = np.nan if r is None else r
                    errs[at[x]] = _ratio_ci95(r, a, c)
                    if r is not None and not (a.ok and c.ok):
                        flagged[at[x]] = True
                        if hide_flagged:
                            vals[at[x]] = errs[at[x]] = np.nan
                            hidden += 1
                    if np.isfinite(vals[at[x]]):
                        self._ladder_hits.append((x, vals[at[x]], _label,
                                                  "absorbance"))
                if present:
                    name = f"ratio ({direction})"
                    if hide_flagged and not np.any(np.isfinite(vals)):
                        continue
                    if any(flagged) and not hide_flagged:
                        flags[name] = flagged
                    add(name, vals, "absorbance", direction, errs, has)
            if hidden:
                excluded.append(f"{hidden} flagged point(s) hidden")
            # Units on BOTH sides, so it is visible that they cancel. Requested: "so
            # we know the numerator and denominator have same units and Y is
            # dimensionless."
            ylabel = "(abs mean tau [s]) / (current mean tau [s])"
            title = f"Kinetic coupling (dimensionless) - {probe} (95% CI)"
        else:
            hide_flagged = self.hide_flagged_check.isChecked()
            hidden = 0
            # The tau view draws both of a biexp's time constants, fast and slow
            # (requested 2026-12-08); every other view one number per fit.
            parts = ((("fast", "tau1 fast"), ("slow", "tau2 slow"))
                     if quantity == "tau" else ((None, None),))
            for trace, direction, (part, part_name) in (
                    (t, d, p) for t in TRACES for d in LADDER_DIRECTIONS
                    for p in parts):
                if not self.trace_checks[trace].isChecked():
                    continue
                vals, errs = [np.nan] * len(xs), [np.nan] * len(xs)
                flagged, has = [False] * len(xs), [False] * len(xs)
                shares = [""] * len(xs)
                present = False
                for x, d, _label, fits in rows:
                    if d != direction or trace not in fits:
                        continue
                    present = True
                    has[at[x]] = True
                    fit = fits[trace]
                    # Plotted and ringed, never dropped. A gap would be the
                    # software deciding the scientist should not see a result.
                    if part is None:
                        value, ci = _ladder_value(fit, quantity)
                    else:
                        value, ci, share = fit.tau_component(part)
                        if share is not None:
                            shares[at[x]] = (f"{part} component: "
                                             f"{100 * share:.1f}% of the amplitude"
                                             f" ({fit.model})")
                    vals[at[x]] = np.nan if value is None else value
                    errs[at[x]] = np.nan if ci is None else ci
                    if not fit.ok:
                        flagged[at[x]] = True
                        if hide_flagged:
                            # NaN rather than removed from the x array, so the
                            # remaining points keep their potentials. Both axes
                            # then rescale to the fits that are left, which is the
                            # point of the control -- one runaway tau below
                            # threshold otherwise flattens every rung above it.
                            vals[at[x]] = np.nan
                            errs[at[x]] = np.nan
                            if part != "slow":      # one fit, counted once
                                hidden += 1
                    if np.isfinite(vals[at[x]]):
                        self._ladder_hits.append((x, vals[at[x]], _label, trace))
                if present:
                    name = (f"{trace} ({direction})" if part is None else
                            f"{trace} {part_name} ({direction})")
                    # Everything in this series was flagged and is now hidden --
                    # keeping it would put an entry in the legend that draws
                    # nothing. The footnote still counts the points.
                    if ((hide_flagged or quantity == "beta"
                         or part == "slow")
                            and not np.any(np.isfinite(vals))):
                        # Hidden, or no such number: beta from an exp fit.
                        continue
                    if any(flagged) and not hide_flagged:
                        flags[name] = flagged
                    if any(shares):
                        notes[name] = shares
                    add(name, vals, trace, direction, errs, has,
                        slow=part == "slow")
            ylabel = {"mean_tau": "mean relaxation time (s)",
                      "tau": "tau (s)",
                      "beta": "beta (stretch)"}[quantity]
            title = f"Kinetics vs potential - {probe} (95% CI)"
            if quantity == "beta" and not series:
                self.ladder_canvas.show_message(
                    "beta comes only from a stretched fit.\n"
                    "Choose Model: stretched and fit again.")
                return
            if hidden:
                excluded.append(f"{hidden} flagged point(s) hidden")

        if not series:
            # Two different reasons for an empty plot, and they need different
            # actions: untick a trace vs widen the filters. Saying the wrong one
            # sends the user to the wrong control.
            self.ladder_canvas.show_message(
                "Nothing left to plot after excluding " + ", ".join(excluded) + "."
                if excluded else "Nothing selected under Show.")
            return
        # Say so when the spread is what is making the plot unreadable, rather than
        # leaving the user to work out why everything is flat at zero.
        spread = self._needs_review_spread(series, flags)
        if spread is not None and not self.log_y_check.isChecked():
            title += f"  —  {spread}"
        # Say what was left out, every time. An exclusion the reader cannot see is
        # the one that turns a plot into a claim it cannot support.
        footnote = ("excluding " + ", ".join(excluded) +
                    " - these are choices made here, not fit failures"
                    ) if excluded else ""
        pitt = [r[1] in PITT_LEGS for r in rows]
        xlabel = ("PITT step potential (V)" if all(pitt) else
                  "Potential doped to, or PITT step potential (V)" if any(pitt) else
                  "Potential doped to (V)")
        self.ladder_canvas.plot_series(series_x, series, xlabel, ylabel,
                                       title=title, styles=styles, yerr=errors,
                                       flags=flags, footnote=footnote,
                                       logy=self.log_y_check.isChecked(),
                                       notes=notes)


def _ladder_value(fit, quantity):
    """(value, 95% half-width) of one fit for the Kinetics plot; None where the fit
    has no such number (beta from an exp fit, or a fit that did not converge)."""
    if quantity == "tau":
        return fit.tau, fit.tau_ci95
    if quantity == "beta":
        return fit.beta, fit.beta_ci95
    return fit.mean_tau, fit.mean_tau_ci95


class AllFitsDialog(QDialog):
    """Every fit in one table, so a run can be reviewed across potentials.

    The parameter columns are built from the MODELS registry for whichever models are
    present, rather than being a fixed set. An earlier version showed only tau, beta
    and <tau> because exp has three parameters, biexp five and stretched four and a
    fixed set cannot hold them all -- but that dropped the prefactors, the second time
    constant, y(0) and the residual split, which is most of what a fit says.

    Read-only but selectable, and exportable as CSV.
    """

    # A canonical order, so a table mixing models still reads left to right sensibly.
    PARAM_ORDER = ("A", "B", "tau", "beta", "B1", "tau1", "B2", "tau2")

    FIXED_LEFT = ("segment", "V", "direction", "trace", "lambda (nm)", "lambda pick",
                  "model", "window (s)")
    FIXED_RIGHT = ("y(0)", "mean tau (s)", "95% CI", "n pts",
                   "resid noise", "resid model-miss", "model-miss %", "status")

    def __init__(self, rows, parent=None, header=()):
        super().__init__(parent)
        self.setWindowTitle("All fits")
        self._header = list(header)     # '# ' lines for the saved file only
        self.resize(1180, 520)
        self._rows = rows

        # Only the parameters actually present, in canonical order -- a table of exp
        # fits should not carry four empty biexp columns.
        present = set()
        for row in rows:
            present.update(MODELS[row["fit"].model][1])
        self._params = [n for n in self.PARAM_ORDER if n in present]
        self._headers = (list(self.FIXED_LEFT)
                         + [f"{n} +/- SD" for n in self._params]
                         + list(self.FIXED_RIGHT))

        layout = QVBoxLayout(self)
        self.table = QTableWidget(len(rows), len(self._headers), self)
        self.table.setHorizontalHeaderLabels(self._headers)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        for r, row in enumerate(rows):
            for c, text in enumerate(self._cells(row)):
                item = QTableWidgetItem(text)
                status = self._status(row["fit"])
                if status != "ok":
                    item.setToolTip(status)
                self.table.setItem(r, c, item)
        self.table.resizeColumnsToContents()
        layout.addWidget(self.table)

        buttons = QHBoxLayout()
        copy_btn = QPushButton("Copy as CSV", self)
        copy_btn.setToolTip("Every column of every row, to the clipboard.")
        copy_btn.clicked.connect(self._copy_csv)
        save_btn = QPushButton("Save CSV…", self)
        save_btn.clicked.connect(self._save_csv)
        close = QPushButton("Close", self)
        close.clicked.connect(self.accept)
        buttons.addWidget(copy_btn)
        buttons.addWidget(save_btn)
        buttons.addStretch()
        buttons.addWidget(close)
        layout.addLayout(buttons)

    @staticmethod
    def _status(fit):
        if fit.did_not_converge:
            return "did not converge"
        if fit.needs_review:
            return f"NEEDS REVIEW — {fit.reason}"
        return "ok"

    @staticmethod
    def _pick(row):
        if row["trace"] != "absorbance" or row.get("wavelength_auto") is None:
            return ""
        return "auto" if row["wavelength_auto"] else "typed"

    @staticmethod
    def _window(fit):
        if fit.t_first is None or fit.t_last is None:
            return ""
        return f"{fit.t_first:g}-{fit.t_last:g}"

    def _cells(self, row):
        fit = row["fit"]
        names = MODELS[fit.model][1]
        values = dict(zip(names, fit.params)) if fit.params is not None else {}
        sds = dict(zip(names, fit.sd)) if fit.sd is not None else {}

        def num(value, fmt="{:.4g}"):
            return "" if value is None else fmt.format(value)

        cells = [row["segment"], num(row["potential"], "{:+.3f}"), row["direction"],
                 row["trace"],
                 num(row["wavelength"], "{:.1f}") if row["trace"] == "absorbance" else "",
                 self._pick(row), fit.model, self._window(fit)]
        for name in self._params:
            if name not in values:
                cells.append("")            # a parameter this model does not have
            else:
                sd = sds.get(name)
                cells.append(f"{values[name]:.4g}"
                             + (f" +/- {sd:.2g}" if sd is not None else ""))
        noise, missfit, fraction = row["split"] or (None, None, None)
        cells += [num(fit.y_at_start), num(fit.mean_tau), num(fit.mean_tau_ci95),
                  str(fit.n), num(noise, "{:.3g}"), num(missfit, "{:.3g}"),
                  num(fraction * 100 if fraction is not None else None, "{:.2f}"),
                  self._status(fit)]
        return cells

    def _csv(self):
        import csv
        import io

        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(self._headers)
        for row in self._rows:
            writer.writerow(self._cells(row))
        return buffer.getvalue()

    def _copy_csv(self):
        QApplication.clipboard().setText(self._csv())

    def _save_csv(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save fit results", "fits.csv",
                                              "CSV files (*.csv)")
        if not path:
            return
        try:
            notes = "".join(f"# {line}\n" for line in self._header)
            pathlib.Path(path).write_text(notes + self._csv(), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Could not save", str(exc))
