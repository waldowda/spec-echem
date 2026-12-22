"""The GITT tab under the Analysis fit plot: a GITT run, pulse by pulse.

Beside the PITT tab, this reads the run's `{folder}_gitt.h5` through
spec_echem.gitt_analysis and draws the relaxed potential against charge, C per
pulse, every step on one plot, one step's potential, the spectra at each step's
end, and what each pulse's charge did to the absorbance (spec_echem.gitt_absorbance).
The table under the plot has every number for every step, with the reasons
beside any it objects to; nothing is hidden.

The film thickness for D is the Analysis film bar's, as the PITT tab's is.
"""
import logging
import pathlib

import numpy as np
from qtpy.QtCore import Qt
from qtpy.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel,
                            QMessageBox, QPushButton, QSplitter, QTableWidget,
                            QTableWidgetItem, QVBoxLayout, QWidget)

from spec_echem import gitt_absorbance as gab
from spec_echem import gitt_analysis as ga
from spec_echem import staircase_views as sv
from spec_echem.data import DATA_TYPE_GITT, h5_path
from spec_echem.gitt import ROLE_TITRATION
from gui.tabs import staircase_draw as sd
from gui.widgets.figure_dialog import EXPORT_LABEL, EXPORT_TIP, open_figure_dialog
from gui.widgets.plot_canvas import MplCanvas
from gui.styles import BAND_STYLE, NOT_VALIDATED, NOT_VALIDATED_TIP, RING

logger = logging.getLogger(__name__)

# Grouped as the PITT tab's are (2026-12-05).
VIEW_GROUPS = (
    ("Charge", (("Relaxed E vs charge", "titration"),
                ("C per pulse vs potential", "c"))),
    ("Transport", (("D vs potential (Weppner-Huggins)", "d"),)),
    # What each pulse's charge did to the spectra (2026-12-07).
    ("Absorbance", (("Bands vs charge", "bands"),
                    ("ΔA per charge vs potential", "eta"),
                    ("ΔA after the pulse vs potential", "after"),
                    ("One step: ΔA vs time", "pulse_a"),
                    ("Spectra at each step's end", "spectra"))),
    ("One step", (("Step potential", "step"),)),
    ("All steps", (("Potential vs run time", "timeline"),
                   ("Overlaid from each start", "overlay"))),
)
VIEWS = tuple(v for _heading, views in VIEW_GROUPS for v in views)

FLAG_COLUMNS = ("C_F", "D_cm2_s", "E_relaxed_V")
COLUMNS = list(ga.TABLE_COLUMNS) + list(gab.TABLE_COLUMNS)


class GittPanel(QWidget):
    """The relaxed E, C, every step and the spectra for a GITT run."""

    def __init__(self, analysis_tab):
        super().__init__(analysis_tab)
        self.tab = analysis_tab
        self.win = analysis_tab.win
        self.results = []
        self.bands, self.absorbance = {}, {}      # gitt_absorbance, per pulse
        self._key = None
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
        self.view_combo.setToolTip(NOT_VALIDATED_TIP["gitt_d"])
        self.view_combo.currentIndexChanged.connect(self.redraw)
        row.addWidget(self.view_combo)
        row.addSpacing(16)
        row.addWidget(QLabel("Step:"))
        self.step_combo = QComboBox(self)
        self.step_combo.setToolTip("The step drawn by the One step views.")
        self.step_combo.currentIndexChanged.connect(self.redraw)
        row.addWidget(self.step_combo)
        self.d_scale_label = QLabel("D axis:", self)
        row.addWidget(self.d_scale_label)
        self.d_scale_combo = sd.log_linear_combo(
            self, "log: D spans decades, so pulses far apart still show.\n"
                  "linear: D as it is; the largest values dominate.")
        self.d_scale_combo.currentIndexChanged.connect(self.redraw)
        row.addWidget(self.d_scale_combo)
        row.addStretch()
        layout.addLayout(row)

        split = QSplitter(Qt.Vertical, self)
        plot_box = QWidget(self)
        plot_layout = QVBoxLayout(plot_box)
        plot_layout.setContentsMargins(0, 0, 0, 0)
        self.canvas = MplCanvas(self, xlabel="Q (mC)", ylabel="E (V)")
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
                                       self.figure_basename(), "Export GITT",
                                       context=lambda: list(self._notes)))
        buttons.addWidget(export)
        plot_layout.addLayout(buttons)
        split.addWidget(plot_box)

        names = [name for name, _unit in COLUMNS]
        self.table = QTableWidget(0, len(names), self)
        self.table.setHorizontalHeaderLabels(names)
        for c, (_name, unit) in enumerate(COLUMNS):
            if unit:
                self.table.horizontalHeaderItem(c).setToolTip(unit)
        self.table.verticalHeader().setVisible(False)
        split.addWidget(self.table)
        layout.addWidget(split)
        self.canvas.show_message("Load a run with a GITT to see it here.")

    # --- when to recompute ---------------------------------------------------

    def request_refresh(self):
        if self.isVisible():
            self.refresh()
        else:
            self._stale = True

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    # --- data ----------------------------------------------------------------

    def _path(self):
        folder = getattr(self.win, "run_folder", None)
        if folder is None:
            return None
        path = pathlib.Path(h5_path(folder, DATA_TYPE_GITT))
        return path if path.exists() else None

    def _thickness(self):
        """(thickness_nm, where), from the Analysis film bar."""
        thickness, _area, where = self._film()
        return thickness, where

    def _film(self):
        """(thickness_nm, area_cm2, where), from the Analysis film bar."""
        try:
            thickness, area, _ut, _ua, where = self.tab.film_bar.film()
        except Exception:  # noqa: BLE001 -- no film size is a state, not a crash
            return 0.0, 0.0, "not set"
        return thickness, area, where

    def compute(self):
        """Analyse the run's GITT, unless the file and thickness are as last time."""
        self._stale = False
        path = self._path()
        if path is None:
            self.results, self._key = [], None
            return self.results
        thickness, area, where = self._film()
        try:
            key = (str(path), path.stat().st_mtime, thickness, area)
            if key != self._key:
                self.results = ga.analyse_gitt(path, thickness_nm=thickness or None)
                self.bands, self.absorbance = gab.analyse_absorbance(
                    path, self.results, area or None)
                self._key = key
                self._fill_steps()
        except (OSError, KeyError):
            # As on the PITT tab: keep THIS run's numbers through a busy moment,
            # never another run's.
            if self._key is None or self._key[0] != str(path):
                self.results, self._key, self._notes = [], None, []
                self.bands, self.absorbance = {}, {}
                self._unreadable = path.name
                self._fill_steps()
            return self.results
        self._unreadable = None
        self._notes = [f"run: {path.parent.name}",
                       "GITT analysis (spec_echem.gitt_analysis); derived, not stored "
                       "in the h5",
                       (f"film {thickness:g} nm ({where}) for D" if thickness
                        else "no film thickness: no D"),
                       "q: measured current over the whole step; C = q / dE_s; "
                       "E_relaxed: the end of each relaxation, its drift flagged, "
                       "not corrected for",
                       (f"film area {area:g} cm2 ({where}) for the coloration "
                        "efficiency" if area else "no film area: dA per charge, "
                        "not per charge density"),
                       "absorbance: band mean +/- %g nm; dA from the pulse's first "
                       "spectrum to the mean of the relaxation's last %g s"
                       % (gab.BAND_HALF_WIDTH_NM, gab.END_WINDOW_S),
                       NOT_VALIDATED["d"]]
        return self.results

    def _fill_steps(self):
        previous = self.step_combo.currentData()
        self.step_combo.blockSignals(True)
        self.step_combo.clear()
        for r in self.results:
            self.step_combo.addItem(self._step_label(r.index), r.index)
        if previous is not None:
            i = self.step_combo.findData(previous)
            if i >= 0:
                self.step_combo.setCurrentIndex(i)
        self.step_combo.blockSignals(False)

    def _step_label(self, index):
        for r in self.results:
            if r.index == index:
                if r.role != ROLE_TITRATION:
                    return f"{index}: {r.role}"
                start = (f" from {r.e_start:+.3f} V" if r.e_start is not None else "")
                return f"{index}: {1e6 * (r.current_set or 0.0):+.3g} µA{start}"
        return str(index)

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

    def redraw(self, *_):
        d = self.view_combo.currentData() == "d"
        self.d_scale_label.setVisible(d)
        self.d_scale_combo.setVisible(d)
        if not self.results:
            if getattr(self.win, "dataset_state", None) == "Running":
                self.canvas.show_message("Each GITT step is saved when the next "
                                         "one ends; this tab fills in then.")
            elif self._unreadable:
                self.canvas.show_message(f"{self._unreadable} could not be read "
                                         "(damaged, or in use).")
            else:
                self.canvas.show_message("This run has no GITT.")
            return
        try:
            self._draw_view(self.view_combo.currentData())
        except (OSError, KeyError):       # as on the PITT tab
            logger.warning("GITT tab: could not draw the view", exc_info=True)
            self.canvas.show_message("The GITT file could not be read just now "
                                     "(in use, or damaged). Choose the view again.")

    def _draw_view(self, view):
        if view == "titration":
            self._draw_titration()
        elif view == "c":
            self._draw_c()
        elif view == "d":
            self._draw_d()
        elif view == "step":
            self._draw_step()
        elif view in ("eta", "after"):
            self._draw_absorbance(view)
        elif view == "pulse_a":
            self._draw_pulse_absorbance()
        elif view is not None:
            self._draw_all_steps(view)

    def _pulses(self):
        return [r for r in self.results if r.role == ROLE_TITRATION]

    def _draw_titration(self):
        rest = [r for r in self.results if r.role != ROLE_TITRATION
                and r.e_relaxed is not None]
        rows = [r for r in self._pulses() if r.e_relaxed is not None]
        if not rows:
            self.canvas.show_message("No pulse has a relaxed potential.")
            return
        q0 = [0.0] if rest else []
        e0 = [rest[0].e_relaxed] if rest else []
        q = q0 + [1e3 * r.q_total for r in rows]
        e = e0 + [r.e_relaxed for r in rows]
        curves = [(q, e, "relaxed E (end of each relaxation)",
                   {"color": "#1f77b4", "marker": "o", "linestyle": "-"})]
        ends = [(1e3 * (r.q_total - r.q + (r.q_set or r.q)), r.e_pulse_end)
                for r in rows if r.e_pulse_end is not None]
        if ends:
            curves.append(([p[0] for p in ends], [p[1] for p in ends],
                           "E at each pulse's end",
                           {"color": "0.55", "marker": ".", "linestyle": ":"}))
        ring = [(1e3 * r.q_total, r.e_relaxed) for r in rows if r.reasons]
        if ring:
            curves.append(([p[0] for p in ring], [p[1] for p in ring],
                           "needs review", RING))
        self.canvas.plot_multi_xy(
            curves, "Q (mC), measured", "E (V)", title="GITT titration",
            footnote="Q from 0 at the rest; a relaxation still drifting makes its E "
                     "a bound" + (f"; {len(ring)} step(s) ringed (reason in the "
                                  f"table)" if ring else ""),
            footnote_warn=bool(ring))

    def _draw_c(self):
        rows = [r for r in self._pulses() if r.c is not None and r.e_start is not None]
        if not rows:
            self.canvas.show_message("No pulse has a C.")
            return
        mid = [0.5 * (r.e_start + r.e_relaxed) for r in rows]
        curves = [(mid, [1e3 * r.c for r in rows], "C = q / dE_s",
                   {"color": "#1f77b4", "marker": "o", "linestyle": "-"})]
        ring = [(m, 1e3 * r.c) for m, r in zip(mid, rows) if r.reasons]
        if ring:
            curves.append(([p[0] for p in ring], [p[1] for p in ring],
                           "needs review", RING))
        self.canvas.plot_multi_xy(
            curves, "Potential (V), midpoint of the relaxed E", "C (mF)",
            title="GITT capacitance per pulse",
            footnote="relaxed E is the end of each relaxation; a ringed pulse had "
                     "not stopped drifting, or another check objects",
            footnote_warn=bool(ring))

    def _draw_d(self):
        rows = [r for r in self._pulses() if r.d is not None and r.e_start is not None
                and r.e_relaxed is not None]
        if not rows:
            self.canvas.show_message("No pulse has a D. D needs the film thickness "
                                     "(film bar, top of Analysis).")
            return
        mid = [0.5 * (r.e_start + r.e_relaxed) for r in rows]
        curves = [(mid, [r.d for r in rows], "D, Weppner-Huggins",
                   {"color": "#1f77b4", "marker": "o", "linestyle": "-"})]
        ring = [(m, r.d) for m, r in zip(mid, rows) if r.reasons]
        if ring:
            curves.append(([p[0] for p in ring], [p[1] for p in ring],
                           "needs review", RING))
        self.canvas.plot_multi_xy(
            curves, "Potential (V), midpoint of the relaxed E", "D (cm$^2$ s$^{-1}$)",
            title="GITT: D per pulse",
            logy=self.d_scale_combo.currentData() == "log",
            footnote=NOT_VALIDATED["d"] + "\nD = 4L^2/(pi tau) (dE_s/dE_t)^2, dE_t from the sqrt(t) line back "
                     "to switch-on; valid for tau well under L^2/D, and D goes as L^2"
                     + (f"; {len(ring)} pulse(s) ringed (reason in the table)"
                        if ring else ""),
            footnote_warn=bool(ring))

    def _band_label(self, name):
        kind = "largest rise" if name == "rise" else "largest fall"
        return "%.0f nm (%s)" % (self.bands[name], kind)

    def _draw_absorbance(self, view):
        if not self.absorbance:
            self.canvas.show_message("This GITT has no spectra, or no band changed.")
            return
        area = self._film()[1]
        curves, ring = [], []
        for name in gab.BANDS:
            if name not in self.bands:
                continue
            xs, ys = [], []
            for r in self._pulses():
                ch = (self.absorbance.get(r.index) or {}).get(name)
                if not ch or r.e_start is None or r.e_relaxed is None:
                    continue
                if view == "eta":
                    y = ch["eta"] if area else (
                        1e-3 * ch["da_per_q"] if ch["da_per_q"] is not None else None)
                else:
                    y = 100 * ch["frac_after"] if ch["frac_after"] is not None else None
                if y is None:
                    continue
                xs.append(0.5 * (r.e_start + r.e_relaxed))
                ys.append(y)
                if ch["reasons"]:
                    ring.append((xs[-1], y))
            if xs:
                curves.append((xs, ys, self._band_label(name), BAND_STYLE[name]))
        if not curves:
            self.canvas.show_message("No pulse has an absorbance change above its "
                                     "noise.")
            return
        if ring:
            curves.append(([p[0] for p in ring], [p[1] for p in ring],
                           "needs review", RING))
        if view == "eta":
            ylabel = ("η = ΔA / (q/area) (cm$^2$ C$^{-1}$)" if area
                      else "ΔA / q (mC$^{-1}$)")
            title = "GITT: absorbance change per charge"
            foot = ("constant if every charge makes the same species; ΔA over the "
                    "whole step (pulse + relaxation)"
                    + ("" if area else "; set the film area (film bar, top of Analysis) for η"))
        else:
            ylabel = "ΔA after the pulse (% of the step's ΔA)"
            title = "GITT: how much of the change comes after the current stops"
            foot = ("no charge enters after the pulse: a change then is charge "
                    "spreading through the film, or the film itself changing; "
                    "below 0 the band moves back")
        if ring:
            foot += f"; {len(ring)} point(s) ringed (reason in the table)"
        self.canvas.plot_multi_xy(
            curves, "Potential (V), midpoint of the relaxed E", ylabel, title=title,
            footnote=foot, footnote_warn=bool(ring), zero_line=view == "after")

    def _draw_pulse_absorbance(self):
        r = self._selected()
        if r is None:
            self.canvas.show_message("Choose a step.")
            return
        traces = gab.step_band_traces(self._path(), self.bands) if self.bands else {}
        if r.index not in traces:
            self.canvas.show_message(f"Step {r.index} has no spectra, or the run "
                                     "has no band that changed.")
            return
        t, by_band = traces[r.index]
        curves, parts, warn = [], [], False
        for name in gab.BANDS:
            if name not in by_band:
                continue
            a = np.asarray(by_band[name], dtype=float)
            style = dict(BAND_STYLE[name], marker=".", ms=3)
            curves.append((t, a - a[0], self._band_label(name), style))
            ch = (self.absorbance.get(r.index) or {}).get(name)
            if ch and ch.get("frac_after") is not None:
                parts.append(f"{name}: {100 * ch['frac_after']:.0f}% after the pulse")
            if ch and ch["reasons"]:
                parts += [f"{name}: {x}" for x in ch["reasons"]]
                warn = True
        self.canvas.plot_multi_xy(
            curves, "Time in step (s)", "ΔA from the step's first spectrum",
            title=f"Step {self._step_label(r.index)}: the bands",
            footnote="; ".join(parts) or "no concerns", footnote_warn=warn,
            mark_x=(r.pulse_s, " current off") if r.pulse_s else None)

    def _draw_step(self):
        r = self._selected()
        if r is None:
            self.canvas.show_message("Choose a step.")
            return
        tr = next((x for x in sv.step_traces(self._path()) if x["index"] == r.index),
                  None)
        if tr is None:
            self.canvas.show_message(f"Step {r.index} has no echem.")
            return
        curves = [(tr["t"], tr["e"], "E", {"color": "#1f77b4", "marker": ".",
                                           "linestyle": "-"})]
        if r.e_relaxed is not None:
            curves.append(([tr["t"][0], tr["t"][-1]], [r.e_relaxed] * 2,
                           "relaxed E (tail mean)",
                           {"color": "0.5", "linestyle": ":"}))
        parts = [f"end: {r.end_reason}"]
        if r.r_off is not None:
            parts.append(f"Rs (switch-off) {r.r_off:.1f} ohm")
        if r.drift is not None:
            parts.append(f"drift {1e6 * r.drift:+.0f} µV/s")
        self.canvas.plot_multi_xy(
            curves, "Time in step (s)", "E (V)",
            title=f"Step {self._step_label(r.index)}",
            footnote="; ".join(parts + (r.reasons or ["no concerns"])),
            footnote_warn=bool(r.reasons))

    def _draw_all_steps(self, view):
        path = self._path()
        label = lambda tr: self._step_label(tr["index"])
        if view == "timeline":
            sd.draw_timeline(self.canvas, sv.step_traces(path), lambda tr: tr["e"],
                             "E (V)", label, "GITT: every step's potential",
                             footnote="the run's own clock")
        elif view == "overlay":
            start = {r.index: (r.e_start if r.e_start is not None else np.nan)
                     for r in self.results}
            traces = [tr for tr in sv.step_traces(path)
                      if np.isfinite(start.get(tr["index"], np.nan))]
            sd.draw_overlay(self.canvas, traces,
                            lambda tr: 1e3 * (tr["e"] - start[tr["index"]]),
                            "E - E_start (mV)", label,
                            "GITT: every pulse from its own start",
                            footnote="E_start: the previous step's relaxed E")
        elif view == "spectra":
            sd.draw_end_spectra(self.canvas, path, self._step_label,
                                "GITT: absorbance change at each step's end")
        else:
            q_of = {r.index: (1e3 * r.q_total if r.q_total is not None else None)
                    for r in self.results}
            sd.draw_bands(self.canvas, path, lambda k: q_of.get(k),
                          "Q (mC), measured", "GITT: the bands at each step's end")

    # --- table and export ------------------------------------------------------

    def rows(self):
        extra = gab.table_rows(self.bands, self.absorbance)
        blank = {name: None for name, _unit in gab.TABLE_COLUMNS}
        rows = ga.gitt_table_rows(self.results)
        for row in rows:
            row.update(extra.get(row["step"], blank))
        return rows

    def _fill_table(self):
        rows = self.rows()
        names = [name for name, _unit in COLUMNS]
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            flagged = row["status"] != "ok"
            for c, key in enumerate(names):
                value = row[key]
                text = ("" if value is None
                        else f"{value:.4g}" if isinstance(value, float)
                        else str(value))
                if flagged and key in FLAG_COLUMNS and text:
                    text = "? " + text
                self.table.setItem(r, c, QTableWidgetItem(text))
        self.table.resizeColumnsToContents()

    def figure_basename(self):
        return f"gitt_{self.view_combo.currentData()}"

    def on_save_table(self):
        if not self.results:
            return
        import pandas as pd
        folder = getattr(self.win, "run_folder", None)
        start = "gitt_analysis.csv"
        if folder is not None:
            folder = pathlib.Path(folder)
            start = str(folder / "figures" / f"{folder.name}_gitt_analysis.csv")
        path, _ = QFileDialog.getSaveFileName(self, "Save GITT table", start,
                                              "CSV (*.csv)")
        if not path:
            return
        try:
            pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                for note in self._notes:
                    f.write(f"# {note}\n")
                names = [name for name, _unit in COLUMNS]
                units = dict(COLUMNS)
                f.write("# units: " + ", ".join(f"{n} [{units[n]}]" for n in names
                                                 if units[n]) + "\n")
                pd.DataFrame(self.rows(), columns=names).to_csv(f, index=False)
        except OSError as exc:
            QMessageBox.warning(self, "Could not save", str(exc))
