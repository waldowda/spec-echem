"""The PITT tab (named Titration until 2026-11-21) under the Analysis fit plot: a PITT staircase's charge per step.

Beside Kinetics (how fast each step switched) and Charge (the doping ladder's
charge), this reads the run's `{folder}_pitt.h5` through spec_echem.pitt_analysis
and draws, grouped by what they tell you: dQ/dE and the running charge Q(E); D from
each step's long-time decay; one step's current with that fit; every step at once.
The impedance sweeps have their own tab (2026-12-05), which reads this tab's
analysis. The table under the plot has every number for every step, with the
reasons beside any it objects to; nothing is hidden.

D's series R: the step's own sweep when it determines one, else the value typed
here, else none -- and then D is the uncorrected one, said to be a lower bound.

The film size and series R are the Analysis film bar's, so every tab uses one value.
"""
import logging
import pathlib

import numpy as np
from qtpy.QtCore import Qt
from qtpy.QtWidgets import (QCheckBox, QComboBox, QFileDialog,
                            QHBoxLayout, QLabel, QMessageBox, QPushButton, QSplitter,
                            QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from spec_echem import pitt_analysis as pa
from spec_echem.data import DATA_TYPE_PITT, h5_path
from spec_echem.pitt import ROLE_FORWARD, ROLE_RETURN
from gui.widgets.figure_dialog import EXPORT_LABEL, EXPORT_TIP, open_figure_dialog
from gui.widgets.plot_canvas import MplCanvas
from gui.tabs import staircase_draw as sd
from spec_echem import staircase_views as sv
from gui.styles import FALLING, NOT_VALIDATED, NOT_VALIDATED_TIP, RING, RISING

logger = logging.getLogger(__name__)

VIEW_GROUPS = (
    ("Charge", (("dQ/dE vs potential", "dqde"),
                ("Charge Q(E)", "q"))),
    ("Transport", (("D vs potential (long-time decay)", "d"),)),
    ("One step", (("Step current, with the long-time fit", "step"),)),
    ("All steps", (("Current vs run time", "timeline"),
                   ("Overlaid from each start", "overlay"),
                   ("Spectra at each step's end", "spectra"),
                   ("Bands vs potential", "bands"))),
)
VIEWS = tuple(v for _heading, views in VIEW_GROUPS for v in views)

LEG_STYLE = {ROLE_FORWARD: RISING, ROLE_RETURN: FALLING}


class TitrationPanel(QWidget):
    """dQ/dE, Q(E), a step's current and a swept step's impedance for a PITT."""

    def __init__(self, analysis_tab):
        super().__init__(analysis_tab)
        self.tab = analysis_tab
        self.win = analysis_tab.win
        self.results = []
        self._key = None                  # (path, mtime, film) the results are for
        self._stale = True
        self._notes = []
        self._unreadable = None      # the file name, when it could not be read
        self._build()

    # --- layout ------------------------------------------------------------

    def _build(self):
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Plot:"))
        self.view_combo = QComboBox(self)
        sd.fill_grouped_combo(self.view_combo, VIEW_GROUPS)
        self.view_combo.setToolTip(NOT_VALIDATED_TIP["pitt_d"])
        self.view_combo.currentIndexChanged.connect(self.redraw)
        row.addWidget(self.view_combo)
        row.addSpacing(16)
        row.addWidget(QLabel("Step:"))
        self.step_combo = QComboBox(self)
        self.step_combo.setToolTip("The step drawn by the Step current view. "
                                   "[Z]: swept for impedance (PITT > Impedance).")
        self.step_combo.currentIndexChanged.connect(self.redraw)
        row.addWidget(self.step_combo)
        row.addStretch()
        layout.addLayout(row)
        # The options for one view go on a row of their own: on one row with the
        # selectors they made this tab ~1500 px wide, and a tab widget is as wide as
        # its widest page, so the whole Analysis tab scrolled sideways on a laptop.
        row = QHBoxLayout()
        self.head_check = QCheckBox("include the charge before the first sample", self)
        self.head_check.setChecked(True)
        self.head_check.setToolTip(
            "No current sample covers the time between the setpoint change and the\n"
            "first sample, while the current is largest. Ticked, that charge is\n"
            "estimated by running an exponential through the first samples back to\n"
            "the step's start, and added. The sampled-only values are drawn faint\n"
            "either way, and both are in the table.")
        self.head_check.toggled.connect(self.redraw)
        row.addWidget(self.head_check)
        # Requested 2026-12-04: a dQ/dE point sits at the midpoint of its step, half
        # a step from either setpoint, which read as an offset. The bar shows the
        # interval it averages over.
        self.span_check = QCheckBox("show each step's interval", self)
        self.span_check.setChecked(True)
        self.span_check.setToolTip(
            "dQ/dE: a horizontal bar from the step's starting to its ending measured E.\n"
            "A step's dQ/dE is the capacitance averaged over that interval, so it is\n"
            "drawn at the midpoint; forward and return steps over the same interval\n"
            "then sit at the same potential.")
        self.span_check.toggled.connect(self.redraw)
        row.addWidget(self.span_check)
        # Requested 2026-12-09: on a log axis the current is |I|, so a step whose
        # current crosses zero shows a sharp dip there and its tail then looks like
        # the charging current, though it flows the other way.
        self.scale_label = QLabel("Current axis:", self)
        row.addWidget(self.scale_label)
        self.scale_combo = QComboBox(self)
        for text, key in (("log |I|", "log"), ("signed, log", "symlog"),
                          ("signed, linear", "linear")):
            self.scale_combo.addItem(text, key)
        self.scale_combo.setToolTip(
            "log |I|: the size of the current on a log axis, so the tails show\n"
            "beside the peaks. It cannot show a sign: a current that crosses zero\n"
            "dips sharply there, and an opposite-sign tail looks like the rest.\n"
            "signed, log: log size either side of zero (linear in a thin band at\n"
            "zero, stated under the plot), anodic up, cathodic down.\n"
            "signed, linear: the current as it is; the tails flatten beside the peaks.")
        self.scale_combo.currentIndexChanged.connect(self.redraw)
        row.addWidget(self.scale_combo)
        self.d_scale_label = QLabel("D axis:", self)
        row.addWidget(self.d_scale_label)
        self.d_scale_combo = sd.log_linear_combo(
            self, "log: D spans decades, so steps far apart still show.\n"
                  "linear: D as it is; the largest values dominate.")
        self.d_scale_combo.currentIndexChanged.connect(self.redraw)
        row.addWidget(self.d_scale_combo)
        row.addStretch()
        layout.addLayout(row)
        self._sync_options()

        split = QSplitter(Qt.Vertical, self)
        plot_box = QWidget(self)
        plot_layout = QVBoxLayout(plot_box)
        plot_layout.setContentsMargins(0, 0, 0, 0)
        self.canvas = MplCanvas(self, xlabel="Potential (V)", ylabel="dQ/dE (F)")
        plot_layout.addWidget(self.canvas)
        buttons = QHBoxLayout()
        # As on the fit plot above (requested 2026-12-04): read values off any view.
        self.cursor_check = QCheckBox("Cursor (read x, y)", self)
        self.cursor_check.setToolTip(
            "Mark the data point nearest the mouse and show its x and y.\n"
            "On screen only: it is never part of an exported figure or its data.")
        self.cursor_check.toggled.connect(self.canvas.set_readout)
        buttons.addWidget(self.cursor_check)
        buttons.addStretch()
        self.table_btn = QPushButton("Save table (CSV)…", self)
        self.table_btn.setToolTip("Every column for every step, as CSV.")
        self.table_btn.clicked.connect(self.on_save_table)
        buttons.addWidget(self.table_btn)
        export = QPushButton(EXPORT_LABEL, self)
        export.setToolTip(EXPORT_TIP)
        export.clicked.connect(
            lambda: open_figure_dialog(self, self.canvas, self.win,
                                       self.figure_basename(), "Export titration",
                                       context=lambda: list(self._notes)))
        buttons.addWidget(export)
        plot_layout.addLayout(buttons)
        split.addWidget(plot_box)

        names = [name for name, _unit in pa.TABLE_COLUMNS]
        self.table = QTableWidget(0, len(names), self)
        self.table.setHorizontalHeaderLabels(names)
        for c, (name, unit) in enumerate(pa.TABLE_COLUMNS):
            if unit:
                self.table.horizontalHeaderItem(c).setToolTip(unit)
        self.table.verticalHeader().setVisible(False)
        split.addWidget(self.table)
        layout.addWidget(split)
        # Only the default view's options from the start: with every axis choice
        # showing, the row widened the Analysis tab past a laptop screen.
        self._sync_options()
        self.canvas.show_message("Load a run with a PITT to see its titration.")

    # --- when to recompute ---------------------------------------------------

    def request_refresh(self):
        if self.isVisible():
            self.refresh()
        else:
            self._stale = True

    def showEvent(self, event):
        # Always: the film size may have been edited on the film bar, and an
        # unchanged file and film only refills the table (compute() caches).
        super().showEvent(event)
        self.refresh()

    # --- data ----------------------------------------------------------------

    def _path(self):
        folder = getattr(self.win, "run_folder", None)
        if folder is None:
            return None
        path = pathlib.Path(h5_path(folder, DATA_TYPE_PITT))
        return path if path.exists() else None

    def _film(self):
        """(thickness_nm, area_cm2, where), from the Analysis tab's film bar."""
        try:
            thickness, area, _ut, _ua, where = self.tab.film_bar.film()
        except Exception:  # noqa: BLE001 -- no film size is a state, not a crash
            return 0.0, 0.0, "not set"
        return thickness, area, where

    def r_typed(self):
        """The series R typed on the film bar, in ohms, or None (Phase 1,
        2026-12-08: the field moved there from this tab and is saved with the run)."""
        return self.tab.film_bar.r_typed()

    def compute(self):
        """Analyse the run's PITT, unless the file, film and R are as last time."""
        self._stale = False
        path = self._path()
        if path is None:
            self.results, self._key = [], None
            return self.results
        thickness, area, where = self._film()
        try:
            key = (str(path), path.stat().st_mtime, thickness, area, self.r_typed())
            if key != self._key:
                self.results = pa.analyse_staircase(path, area_cm2=area or None,
                                                    thickness_nm=thickness or None,
                                                    r_typed=self.r_typed())
                self._key = key
                self._fill_steps()
        except (OSError, KeyError):
            # Mid-run the file is written as each step ends; caught at that
            # instant it is busy. Keep what is shown and try again at the next
            # refresh (the key is left as it was) -- but only THIS run's numbers:
            # another run's must not stand under this one's name.
            if self._key is None or self._key[0] != str(path):
                self.results, self._key, self._notes = [], None, []
                self._unreadable = path.name
                self._fill_steps()
            return self.results
        self._unreadable = None
        self._film_where = (thickness, area, where)
        self._notes = self._make_notes(path)
        return self.results

    def _make_notes(self, path):
        thickness, area, where = self._film_where
        notes = [f"run: {path.parent.name}", "PITT staircase analysis "
                 "(spec_echem.pitt_analysis); derived, not stored in the h5"]
        if thickness and area:
            notes.append(f"film {thickness:g} nm x {area:g} cm2 ({where})")
        else:
            notes.append("no film size: C in farads, no g(E)")
        notes.append("dQ: the step's own tail current as background; dQ_ramp (a "
                     "background rising from the previous step's) is the far bound")
        notes.append("Q_head: before the first current sample, extrapolated; NOT in "
                     "dQ_u")
        r_typed = self.r_typed()
        notes.append("D: long-time decay from %.0f%% of the hold, R-corrected "
                     "(Montella); R from each step's sweep, else typed (%s), else "
                     "none (D a lower bound)"
                     % (100 * pa.LONG_TIME_START_FRACTION,
                        f"{r_typed:g} ohm" if r_typed else "none typed"))
        notes.append(NOT_VALIDATED["d"])
        hyst = pa.staircase_hysteresis(self.results)
        if hyst:
            parts = []
            if hyst["closure"] is not None:
                parts.append(f"closure {100 * hyst['closure']:.1f}% of the forward "
                             f"charge left in")
            if hyst["q_gap_fraction"] is not None:
                parts.append(f"largest forward/return gap "
                             f"{100 * hyst['q_gap_fraction']:.1f}%")
            if hyst["centre_shift_v"] is not None:
                parts.append(f"return centre {1e3 * hyst['centre_shift_v']:+.1f} mV "
                             f"from forward")
            if parts:
                notes.append("hysteresis: " + ", ".join(parts))
        return notes

    def _fill_steps(self):
        previous = self.step_combo.currentData()
        self.step_combo.blockSignals(True)
        self.step_combo.clear()
        for r in self.results:
            swept = " [Z]" if r.sweep is not None else ""
            e = r.potential_set if r.potential_set is not None else float("nan")
            self.step_combo.addItem(f"{r.index}: {e:+.3f} V, {r.role}{swept}", r.index)
        if previous is not None:
            i = self.step_combo.findData(previous)
            if i >= 0:
                self.step_combo.setCurrentIndex(i)
        self.step_combo.blockSignals(False)

    def _selected(self):
        k = self.step_combo.currentData()
        for r in self.results:
            if r.index == k:
                return r
        return None

    # --- drawing ---------------------------------------------------------------

    def refresh(self, *_):
        self.compute()
        self._fill_table()
        self.redraw()

    def _sync_options(self):
        # Both act on dQ/dE only; elsewhere they read as if they did something
        # (2026-12-04).
        dqde = self.view_combo.currentData() == "dqde"
        self.head_check.setVisible(dqde)
        self.span_check.setVisible(dqde)
        current = self.view_combo.currentData() in ("timeline", "overlay", "step")
        self.scale_label.setVisible(current)
        self.scale_combo.setVisible(current)
        d = self.view_combo.currentData() == "d"
        self.d_scale_label.setVisible(d)
        self.d_scale_combo.setVisible(d)

    def redraw(self, *_):
        self._sync_options()
        if not self.results:
            if getattr(self.win, "dataset_state", None) == "Running":
                self.canvas.show_message("Each PITT step is saved when the next "
                                         "one ends; this tab fills in then.")
            elif self._unreadable:
                self.canvas.show_message(f"{self._unreadable} could not be read "
                                         "(damaged, or in use).")
            else:
                self.canvas.show_message("This run has no PITT staircase.")
            return
        try:
            self._draw_view(self.view_combo.currentData())
        except (OSError, KeyError):
            # Several views read the file again, and it may be busy (a step being
            # saved) or damaged. Uncaught in a Qt slot, that ends the whole app.
            logger.warning("PITT tab: could not draw the view", exc_info=True)
            self.canvas.show_message("The PITT file could not be read just now "
                                     "(in use, or damaged). Choose the view again.")

    def _draw_view(self, view):
        if view == "dqde":
            self._draw_dqde()
        elif view == "q":
            self._draw_q()
        elif view == "d":
            self._draw_d()
        elif view == "step":
            self._draw_step()
        elif view in ("timeline", "overlay", "spectra", "bands"):
            self._draw_all_steps(view)

    def _dqde_values(self, r, head):
        """(y, y_err, label unit) for one step: g with a film size, else C."""
        if r.g is not None:
            y = r.g_head if head and r.g_head is not None else r.g
            scale = r.g / r.c if r.c else None
            err = r.c_u * scale if (r.c_u is not None and scale) else None
            return y, err
        y = r.c_head if head and r.c_head is not None else r.c
        return y, r.c_u

    def _draw_dqde(self):
        head = self.head_check.isChecked()
        with_film = any(r.g is not None for r in self.results)
        curves, flagged = [], 0
        for role in (ROLE_FORWARD, ROLE_RETURN):
            rows = [r for r in self.results if r.role == role and r.c is not None]
            if not rows:
                continue
            rows.sort(key=lambda r: r.e_mid)
            xs = [r.e_mid for r in rows]
            vals = [self._dqde_values(r, head) for r in rows]
            ys = [v[0] for v in vals]
            errs = [v[1] for v in vals]
            if head:
                sampled = [self._dqde_values(r, False)[0] for r in rows]
                curves.append((xs, sampled, f"{role}: sampled only",
                               {**LEG_STYLE[role], "alpha": 0.35}))
            label = f"{role}" + (": with the head" if head else ": sampled")
            style = dict(LEG_STYLE[role])
            if any(e is not None for e in errs):
                style["yerr"] = errs
            if self.span_check.isChecked():
                style["xspan"] = [None if r.de is None else abs(r.de) / 2.0
                                  for r in rows]
            curves.append((xs, ys, label, style))
            ring = [(r.e_mid, y) for r, y in zip(rows, ys) if r.reasons]
            flagged += len(ring)
            if ring:
                curves.append(([p[0] for p in ring], [p[1] for p in ring],
                               f"{role}: needs review", RING))
        if not curves:
            self.canvas.show_message("No step has a dQ/dE: the first step has none, "
                                     "and this staircase has no other.")
            return
        ylabel = ("g(E) (states eV$^{-1}$ cm$^{-3}$)" if with_film
                  else "dQ/dE (F)")
        parts = ["x: the midpoint of each step, measured E",
                 "vertical bars: background model, integration, noise"]
        if self.span_check.isChecked():
            parts.append("faint lines: the interval each step averages over")
        if not with_film:
            parts.append("no film size: set it on the film bar, top of Analysis, for g(E)")
        if flagged:
            parts.append(f"{flagged} step(s) ringed (reason in the table)")
        self.canvas.plot_multi_xy(curves, "Potential (V)", ylabel,
                                  title="PITT dQ/dE", footnote="; ".join(parts),
                                  footnote_warn=bool(flagged))

    def _draw_q(self):
        legs = pa.running_charge(self.results)
        curves = [(e, 1e3 * q, role, LEG_STYLE[role]) for role, (e, q) in legs.items()]
        if not curves:
            self.canvas.show_message("No forward steps to sum.")
            return
        self.canvas.plot_multi_xy(
            curves, "Potential (V)", "Q (mC)", title="PITT running charge",
            footnote="from 0 at the first step; the return leg carries on from the "
                     "forward total; the charge before each first sample is not in it")

    def _draw_d(self):
        curves, ring, sources = [], [], set()
        for role in (ROLE_FORWARD, ROLE_RETURN):
            rows = sorted((r for r in self.results if r.role == role
                           and r.d is not None and r.e_mid is not None),
                          key=lambda r: r.e_mid)
            if not rows:
                continue
            xs = [r.e_mid for r in rows]
            corrected = any(r.r_used for r in rows)
            if corrected:
                curves.append((xs, [r.d_uncorr for r in rows],
                               f"{role}: uncorrected (no R)",
                               {**LEG_STYLE[role], "alpha": 0.35}))
            style = dict(LEG_STYLE[role])
            if any(r.d_u is not None for r in rows):
                style["yerr"] = [r.d_u for r in rows]
            curves.append((xs, [r.d for r in rows],
                           f"{role}: R-corrected" if corrected else
                           f"{role}: no R (a lower bound)", style))
            ring += [(r.e_mid, r.d) for r in rows if r.d_reasons]
            sources |= {r.r_source or "none" for r in rows}
        tl = [(r.e, r.d_tl) for r in self.results if r.d_tl is not None]
        if tl:
            curves.append(([p[0] for p in tl], [p[1] for p in tl],
                           "impedance transmission line",
                           {"color": "#2ca02c", "marker": "^", "linestyle": "none"}))
        if not curves:
            thickness = self._film_where[0] if getattr(self, "_film_where", None) else 0
            self.canvas.show_message(
                "No step has a D." + ("" if thickness else
                                      " D needs the film thickness (film bar, top of Analysis)."))
            return
        if ring:
            curves.append(([p[0] for p in ring], [p[1] for p in ring],
                           "needs review (D_concerns)", RING))
        foot = (NOT_VALIDATED["d"]
                + "\nx: the midpoint of each step; D from the step's late current, "
                "I = A exp(-kt) + I_bg; bars: the fit's k only, not the film "
                "thickness (D goes as L^2); R used: " + ", ".join(sorted(sources)))
        self.canvas.plot_multi_xy(curves, "Potential (V)", "D (cm$^2$ s$^{-1}$)",
                                  title="PITT: D from the long-time decay",
                                  logy=self.d_scale_combo.currentData() == "log",
                                  footnote=foot, footnote_warn=bool(ring))

    def _draw_step(self):
        r = self._selected()
        if r is None:
            self.canvas.show_message("Choose a step.")
            return
        from spec_echem.data import read_segment_echem_h5
        from spec_echem.gamry_data import CURRENT_COL
        frame = read_segment_echem_h5(self._path(), r.index)
        if frame is None:
            self.canvas.show_message(f"Step {r.index} has no echem.")
            return
        t = frame["Time (s)"].to_numpy()
        i = frame[CURRENT_COL].to_numpy()
        scale = self.scale_combo.currentData()
        log = scale == "log"
        diff = i - (r.i_ss or 0.0)
        excess = np.abs(diff) if log else diff
        # a log axis cannot draw a zero; the signed axes keep every sample
        drawable = excess > 0 if log else np.isfinite(excess)
        keep = pa.hold_window(t)
        t, excess, keep = t[drawable], excess[drawable], keep[drawable]
        if not t.size:
            self.canvas.show_message(f"Step {r.index}: no current beyond I_ss.")
            return
        name = "|I - I_ss|" if log else "I - I_ss"
        curves = [(t[keep], excess[keep], f"{name}, the hold",
                   {"color": "#1f77b4", "marker": ".", "linestyle": "-"})]
        if (~keep).any():
            curves.append((t[~keep], excess[~keep], "after the impedance sweep",
                           {"color": "0.5", "marker": ".", "linestyle": "none"}))
        parts = [f"I_ss = {r.i_ss:.3g} A (tail mean)" if r.i_ss is not None
                 else "I_ss not available", f"end: {r.end_reason}"]
        if r.long_curve is not None and r.k_long:
            ft, fi = r.long_curve
            fit_excess = np.asarray(fi) - (r.i_ss or 0.0)
            if log:
                fit_excess = np.abs(fit_excess)
            curves.append((ft, fit_excess,
                           f"long-time fit from {r.long_t0:.0f} s: "
                           f"τ = {1 / r.k_long:.1f} s, I_bg = {r.i_bg_long:.3g} A",
                           {"color": "#d62728", "linestyle": "-", "lw": 1.6}))
            if r.d is not None:
                parts.append(f"D = {r.d:.3g} cm2/s"
                             + (f" (R {r.r_used:.0f} ohm, {r.r_source})" if r.r_used
                                else " (no R: a lower bound)"))
        concerns = list(r.reasons) + list(r.d_reasons)
        symlog = (sd.symlog_threshold([excess], lambda y: y) if scale == "symlog"
                  else None)
        self.canvas.plot_multi_xy(
            curves, "Time in step (s)", f"{name} (A)", logy=log, symlog=symlog,
            title=f"Step {r.index}: {r.potential_set:+.3f} V ({r.role})",
            footnote=(NOT_VALIDATED["d"] + "\n" if r.d is not None else "")
            + "; ".join(parts + (concerns or ["no concerns"])),
            footnote_warn=bool(concerns))

    def _step_label(self, index):
        for r in self.results:
            if r.index == index:
                e = r.potential_set if r.potential_set is not None else float("nan")
                return f"{index}: {e:+.3f} V" + (f" ({r.role})" if r.role != ROLE_FORWARD
                                                   else "")
        return str(index)

    def _draw_all_steps(self, view):
        """Every step on one plot (requested 2026-11-20)."""
        path = self._path()
        label = lambda tr: self._step_label(tr["index"])
        scale = self.scale_combo.currentData()
        traces = sv.step_traces(path)
        log = scale == "log"
        i_of = lambda tr: tr["i"]
        ylabel = "|I| (A)" if log else "I (A)"
        symlog = sd.symlog_threshold(traces, i_of) if scale == "symlog" else None
        if log:
            note = ("|I| on a log axis so the tails show beside the peaks; a sharp "
                    "dip is a zero crossing")
        elif symlog:
            note = (f"signed I, anodic up; log beyond +-{symlog:.0e} A, linear "
                    "within it")
        else:
            note = "signed I on a linear axis, anodic up"
        if view == "timeline":
            sd.draw_timeline(self.canvas, traces, i_of, ylabel, label,
                             "PITT: every step's current", logy=log, symlog=symlog,
                             footnote="the run's own clock; " + note)
        elif view == "overlay":
            # |I|, not |I - I_ss|: the difference crosses zero in the tail and a log
            # axis then plunges to 1e-19 there (seen on the first film, 2026-11-20).
            sd.draw_overlay(self.canvas, traces, i_of, ylabel, label,
                            "PITT: every step from its own start", logy=log,
                            symlog=symlog, footnote=note + "; a tail that flattens "
                            "is the step's steady (leak) current")
        elif view == "spectra":
            sd.draw_end_spectra(self.canvas, path, self._step_label,
                                "PITT: absorbance change at each step's end")
        else:
            e_of = {r.index: r.e for r in self.results
                    if r.role in (ROLE_FORWARD, ROLE_RETURN)}
            sd.draw_bands(self.canvas, path, lambda k: e_of.get(k),
                          "Potential (V), measured at the step's end",
                          "PITT: the bands at each step's end")

    # --- table and export ------------------------------------------------------

    def rows(self):
        return pa.pitt_table_rows(self.results)

    def _fill_table(self):
        rows = self.rows()
        names = [name for name, _unit in pa.TABLE_COLUMNS]
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            flagged = row["status"] != "ok"
            for c, key in enumerate(names):
                value = row[key]
                text = ("" if value is None
                        else f"{value:.4g}" if isinstance(value, float)
                        else str(value))
                if flagged and key in ("dQ_C", "C_F", "C_head_F", "g_per_eV_cm3",
                                       "g_head_per_eV_cm3") and text:
                    text = "? " + text
                if row["D_concerns"] and key == "D_cm2_s" and text:
                    text = "? " + text
                self.table.setItem(r, c, QTableWidgetItem(text))
        self.table.resizeColumnsToContents()

    def figure_basename(self):
        return f"pitt_{self.view_combo.currentData()}"

    def on_save_table(self):
        if not self.results:
            return
        import pandas as pd
        folder = getattr(self.win, "run_folder", None)
        start = "pitt_analysis.csv"
        if folder is not None:
            folder = pathlib.Path(folder)
            start = str(folder / "figures" / f"{folder.name}_pitt_analysis.csv")
        path, _ = QFileDialog.getSaveFileName(self, "Save PITT table", start,
                                              "CSV (*.csv)")
        if not path:
            return
        try:
            pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                for note in self._notes:
                    f.write(f"# {note}\n")
                names = [name for name, _unit in pa.TABLE_COLUMNS]
                units = dict(pa.TABLE_COLUMNS)
                f.write("# units: " + ", ".join(f"{n} [{units[n]}]" for n in names
                                                 if units[n]) + "\n")
                pd.DataFrame(self.rows(), columns=names).to_csv(f, index=False)
        except OSError as exc:
            QMessageBox.warning(self, "Could not save", str(exc))
