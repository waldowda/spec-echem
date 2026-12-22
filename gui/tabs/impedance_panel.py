"""Analysis > PITT > Impedance (a tab of its own until 2026-12-09): every
impedance sweep in the run, each fitted with every model, for review (2026-12-05).

The sweeps are a PITT's (the impedance box on the PITT), so this panel reads the
PITT tab's analysis rather than repeating it: one computation, one film size, one
typed R. The views:

  - a sweep's fit, Nyquist or Bode, with the RESIDUALS ABOVE the data (the
    convention in the spectroscopy this sits beside), one model or all of them;
  - the Kramers-Kronig check: can any linear, unchanging system give this sweep?
  - C' against frequency (moved here from the PITT tab);
  - every sweep on one Nyquist plot.

The table has one row per sweep and model: misfit, AICc and its difference from the
best, every parameter with its sd, the KK result and every concern. A model the data
cannot tell apart from a simpler one is shown, not hidden.
"""
import math
import pathlib

import numpy as np
from qtpy.QtCore import Qt
from qtpy.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel,
                            QMessageBox, QPushButton, QSplitter, QTableWidget,
                            QTableWidgetItem, QVBoxLayout, QWidget)

from spec_echem import impedance as imp
from gui.tabs import staircase_draw as sd
from gui.widgets.figure_dialog import EXPORT_LABEL, EXPORT_TIP, open_figure_dialog
from gui.widgets.plot_canvas import MplCanvas
from gui.styles import MODEL_COLORS as COLORS
from gui.styles import NOT_VALIDATED, NOT_VALIDATED_TIP

VIEW_GROUPS = (
    ("One sweep", (("Fit: Nyquist, residuals above", "nyquist"),
                   ("Fit: Bode |Z| and phase, residuals above", "bode"),
                   ("Self-consistency (Kramers-Kronig)", "kk"),
                   ("C′ vs frequency", "cprime"))),
    ("All sweeps", (("Nyquist", "all"),)),
)
ALL_MODELS = "all"
OVERLAY_DASHES = ("-", (0, (5, 10)), (10, (5, 10)), "-")
UNITS = {"rs": "Ω", "rct": "Ω", "rion": "Ω", "cdl": "F",
         "c_chem": "F", "q": "F s^(n-1)", "n": ""}
PARAMS = ("rs", "rct", "cdl", "q", "n", "rion", "c_chem")

TABLE_COLUMNS = (
    ["step", "E_V", "role", "model", "best", "rms_pct", "AICc", "dAICc"]
    + [p for name in PARAMS for p in (name, name + "_sd")]
    + ["D_TL_cm2_s", "KK_worst_pct", "KK_f_Hz", "KK_passed", "concerns"])


def format_params(fit):
    """'Rs 179 Ω, Rct 2.8e+03 Ω?, ...': '?' marks a parameter this sweep does not
    determine (relative sd beyond impedance.UNDETERMINED_REL_SD)."""
    parts = []
    for name, value in (fit.get("params") or {}).items():
        sd_ = (fit.get("sd") or {}).get(name)
        loose = (sd_ is None or not math.isfinite(sd_)
                 or sd_ > imp.UNDETERMINED_REL_SD * value)
        unit = UNITS.get(name, "")
        parts.append("%s %.3g%s%s" % (name, value, (" " + unit) if unit else "",
                                      "?" if loose else ""))
    return ", ".join(parts)


def paint_fit(canvas, sweep, models, kind, title, footnote="", warn=False, logz=True):
    """A sweep and its model curves, residuals (% of |Z|, real o, imaginary
    hollow square) in a strip ABOVE. kind: "nyquist" or "bode"."""
    fig = canvas.fig
    fig.clear()
    canvas._live_line = None
    canvas._set_layout("constrained")
    f = np.asarray(sweep["f"], dtype=float)
    z = np.asarray(sweep["z"], dtype=complex)
    fits = sweep.get("fits") or {}
    dense = np.geomspace(f.min(), f.max(), 300)
    if kind == "bode":
        gs = fig.add_gridspec(3, 1, height_ratios=[1, 2, 2], hspace=0.05)
        resid_ax = fig.add_subplot(gs[0])
        mod_ax = fig.add_subplot(gs[1], sharex=resid_ax)
        ph_ax = fig.add_subplot(gs[2], sharex=resid_ax)
        main = [mod_ax, ph_ax]
    else:
        gs = fig.add_gridspec(2, 1, height_ratios=[1, 4], hspace=0.02)
        resid_ax = fig.add_subplot(gs[0])
        main = [fig.add_subplot(gs[1])]
    best = sweep.get("best")
    drawn = [name for name in models if "params" in (fits.get(name) or {})]
    for k, name in enumerate(drawn):
        fit = fits[name]
        # Models that fit alike lie on one another, and only the last one drawn showed
        # (2026-12-22). The 2nd and 3rd are dashes that interleave over the solid 1st,
        # so all three colors show on one thin line.
        dash = OVERLAY_DASHES[k % len(OVERLAY_DASHES)]
        func, _names = imp.MODELS[name]
        p = list(fit["params"].values())
        color = COLORS.get(name, "0.3")
        r = (func(f, *p) - z) / np.abs(z) * 100.0
        resid_ax.plot(f, r.real, "o-", ms=3, lw=0.8, color=color)
        resid_ax.plot(f, r.imag, "s--", ms=3, lw=0.8, color=color, mfc="none")
        zd = func(dense, *p)
        label = "%s%s: %.1f%% rms, AICc %.0f" % (
            imp.MODEL_LABELS[name], " (lowest AICc)" if name == best else "",
            100 * fit["rel_rms"], fit["aicc"])
        # Every model's parameters made a legend that covered the data (2026-12-22):
        # with several models they are in the table, with one they are here.
        if len(models) == 1:
            label += "\n  " + format_params(fit)
        if kind == "bode":
            main[0].plot(dense, np.abs(zd), ls=dash, color=color, lw=1.4, label=label)
            main[1].plot(dense, np.degrees(np.angle(zd)), ls=dash, color=color, lw=1.4)
        else:
            main[0].plot(zd.real, -zd.imag, ls=dash, color=color, lw=1.4, label=label)
    if kind == "bode":
        main[0].plot(f, np.abs(z), "ko", ms=3.5, label="data", zorder=5)
        main[1].plot(f, np.degrees(np.angle(z)), "ko", ms=3.5, zorder=5)
        main[0].set_xscale("log")
        if logz:
            main[0].set_yscale("log")
        main[0].set_ylabel("|Z| (Ω)")
        main[1].set_ylabel("phase (deg)")
        main[1].set_xlabel("Frequency (Hz)")
        main[0].tick_params(labelbottom=False)
        resid_ax.tick_params(labelbottom=False)
    else:
        main[0].plot(z.real, -z.imag, "ko", ms=3.5, label="data", zorder=5)
        # Beside the point at its own height: above it, the low-frequency label ran
        # into the frame and the high-frequency one into the next points.
        for k in (int(np.argmax(f)), int(np.argmin(f))):
            main[0].annotate("%.4g Hz" % f[k], (z.real[k], -z.imag[k]), fontsize=7,
                             xytext=(8, 0), textcoords="offset points", va="center")
        main[0].set_xlabel("Z′ (Ω)")
        main[0].set_ylabel("−Z″ (Ω)")
        resid_ax.set_xlabel("Frequency (Hz)", fontsize=8)
    resid_ax.set_xscale("log")
    resid_ax.axhline(0.0, color="k", lw=0.6)
    resid_ax.set_ylabel("resid. %\n(o re, □ im)", fontsize=8)
    resid_ax.tick_params(labelsize=7)
    for ax in [resid_ax] + main:
        ax.grid(True, alpha=0.3)
    main[0].legend(fontsize=6.5, loc="best", framealpha=0.9)
    canvas.ax, canvas.resid_ax = main[0], resid_ax
    canvas._xlabel = main[-1].get_xlabel()
    canvas._ylabel = main[0].get_ylabel()
    if title:
        # On the top panel, not a suptitle: the footnote's band leaves a suptitle
        # sitting on the residual strip's labels (2026-12-05).
        resid_ax.set_title(title, fontsize="medium")
    if footnote:
        canvas._draw_footnote(footnote, warn)
    canvas.draw_idle()


class ImpedancePanel(QWidget):
    """Every sweep of the run's PITT, each fitted with every model."""

    def __init__(self, analysis_tab):
        super().__init__(analysis_tab)
        self.tab = analysis_tab
        self.win = analysis_tab.win
        self.results = []
        self._notes = []
        self._build()

    # --- layout ------------------------------------------------------------

    def _build(self):
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Plot:"))
        self.view_combo = QComboBox(self)
        sd.fill_grouped_combo(self.view_combo, VIEW_GROUPS)
        self.view_combo.setToolTip(NOT_VALIDATED_TIP["impedance"])
        self.view_combo.currentIndexChanged.connect(self.redraw)
        row.addWidget(self.view_combo)
        row.addSpacing(16)
        row.addWidget(QLabel("Sweep:"))
        self.step_combo = QComboBox(self)
        self.step_combo.setToolTip("The PITT step whose sweep is drawn.")
        self.step_combo.currentIndexChanged.connect(self.redraw)
        row.addWidget(self.step_combo)
        row.addSpacing(16)
        row.addWidget(QLabel("Model:"))
        self.model_combo = QComboBox(self)
        self.model_combo.addItem("All models", ALL_MODELS)
        for name in imp.MODEL_ORDER:
            self.model_combo.addItem(imp.MODEL_LABELS[name], name)
        self.model_combo.setToolTip(
            "CPE alone: Rs + CPE, a film that passes no DC current on the sweep's\n"
            "  time scale.\n"
            "CPE Randles: Rs + CPE || Rct, an interfacial arc.\n"
            "CPE + transmission line: the film's ion resistance and capacitance\n"
            "  spread through its thickness; D = L^2/(Rion C). Needs a sweep low\n"
            "  enough to reach the film's capacitance.\n"
            "Randles (ideal Cdl): for reference; it missed every sweep of the\n"
            "  first real film by 10-20%.\n"
            "The lowest AICc is the best trade of misfit against parameters; a\n"
            "difference under about 2 does not tell two models apart.")
        self.model_combo.currentIndexChanged.connect(self.redraw)
        row.addWidget(self.model_combo)
        # The frequency axis stays log; this is the |Z| or C axis.
        self.scale_label = QLabel("Axis:", self)
        row.addWidget(self.scale_label)
        self.scale_combo = sd.log_linear_combo(
            self, "The |Z| (Bode) or C (C') axis; frequency stays on a log axis.\n"
                  "log: values over decades all show.\n"
                  "linear: the values as they are; the largest dominate.")
        self.scale_combo.currentIndexChanged.connect(self.redraw)
        row.addWidget(self.scale_combo)
        # Shown only on the views it applies to, from the start: always showing, it
        # widened the Analysis tab past a laptop screen.
        scaled = self.view_combo.currentData() in ("bode", "cprime")
        self.scale_label.setVisible(scaled)
        self.scale_combo.setVisible(scaled)
        row.addStretch()
        layout.addLayout(row)

        split = QSplitter(Qt.Vertical, self)
        plot_box = QWidget(self)
        plot_layout = QVBoxLayout(plot_box)
        plot_layout.setContentsMargins(0, 0, 0, 0)
        self.canvas = MplCanvas(self, xlabel="Z′ (Ω)",
                                ylabel="−Z″ (Ω)")
        plot_layout.addWidget(self.canvas)
        buttons = QHBoxLayout()
        self.cursor_check = QCheckBox("Cursor (read x, y)", self)
        self.cursor_check.setToolTip(
            "Mark the data point nearest the mouse and show its x and y.\n"
            "On screen only: it is never part of an exported figure or its data.")
        self.cursor_check.toggled.connect(self.canvas.set_readout)
        buttons.addWidget(self.cursor_check)
        buttons.addStretch()
        self.table_btn = QPushButton("Save table (CSV)…", self)
        self.table_btn.setToolTip("Every model on every sweep, as CSV.")
        self.table_btn.clicked.connect(self.on_save_table)
        buttons.addWidget(self.table_btn)
        export = QPushButton(EXPORT_LABEL, self)
        export.setToolTip(EXPORT_TIP)
        export.clicked.connect(
            lambda: open_figure_dialog(self, self.canvas, self.win,
                                       self.figure_basename(), "Export impedance",
                                       context=lambda: list(self._notes)))
        buttons.addWidget(export)
        plot_layout.addLayout(buttons)
        split.addWidget(plot_box)

        self.table = QTableWidget(0, len(TABLE_COLUMNS), self)
        self.table.setHorizontalHeaderLabels(TABLE_COLUMNS)
        self.table.verticalHeader().setVisible(False)
        split.addWidget(self.table)
        layout.addWidget(split)
        self.canvas.show_message("Load a run whose PITT has impedance sweeps.")

    # --- when to recompute ---------------------------------------------------

    def request_refresh(self):
        if self.isVisible():
            self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    # --- data ----------------------------------------------------------------

    def compute(self):
        """The PITT tab's results (it caches them), the swept steps only."""
        pitt = self.tab.titration_panel
        results = pitt.compute()
        self.results = [r for r in results if r.sweep is not None]
        path = pitt._path()
        self._notes = ([f"run: {path.parent.name}"] if path is not None else []) + [
            "impedance sweeps of the PITT (spec_echem.impedance); derived, not stored",
            "residuals: (model - data) / |data|; KK: linear Kramers-Kronig test, "
            f"fails beyond {imp.KK_WORST_LIMIT_PCT:g}% of |Z|",
            NOT_VALIDATED["impedance"]]
        self._fill_steps()
        return self.results

    def _fill_steps(self):
        previous = self.step_combo.currentData()
        self.step_combo.blockSignals(True)
        self.step_combo.clear()
        for r in self.results:
            kk = r.sweep.get("kk") or {}
            mark = "" if kk.get("passed") is not False else "  [fails KK]"
            if r.sweep.get("e_concern"):
                mark += "  [not at this E]"
            self.step_combo.addItem(f"{r.index}: {r.potential_set:+.3f} V, "
                                    f"{r.role}{mark}", r.index)
        if previous is not None:
            i = self.step_combo.findData(previous)
            if i >= 0:
                self.step_combo.setCurrentIndex(i)
        self.step_combo.blockSignals(False)

    def _selected(self):
        k = self.step_combo.currentData()
        return next((r for r in self.results if r.index == k), None)

    def _models(self):
        m = self.model_combo.currentData()
        return list(imp.MODEL_ORDER) if m == ALL_MODELS else [m]

    # --- drawing ---------------------------------------------------------------

    def refresh(self, *_):
        self.compute()
        self._fill_table()
        self.redraw()

    def redraw(self, *_):
        view = self.view_combo.currentData()
        self.model_combo.setEnabled(view in ("nyquist", "bode"))
        scaled = view in ("bode", "cprime")
        self.scale_label.setVisible(scaled)
        self.scale_combo.setVisible(scaled)
        if not self.results:
            self.canvas.show_message(
                "This run has no impedance sweeps. They come from a PITT with its "
                "impedance box ticked.")
            return
        if view == "all":
            self._draw_all()
            return
        r = self._selected()
        if r is None:
            self.canvas.show_message("Choose a sweep.")
            return
        if view in ("nyquist", "bode"):
            self._draw_fit(r, view)
        elif view == "kk":
            self._draw_kk(r)
        else:
            self._draw_cprime(r)

    def _title(self, r):
        return f"Step {r.index}: {r.potential_set:+.3f} V ({r.role})"

    def _draw_fit(self, r, kind):
        sweep = r.sweep
        models = self._models()
        fits = sweep.get("fits") or {}
        # Short: each model's own concerns are in the table, and a long list here
        # squeezed the residual strip off a laptop-sized canvas (2026-12-05).
        kk = sweep.get("kk") or {}
        warn = kk.get("passed") is False
        best = sweep.get("best")
        parts = [f"lowest AICc: {imp.MODEL_LABELS.get(best, best)}",
                 "'?' after a parameter: not determined by this sweep"
                 if len(models) == 1 else
                 "parameters: the table, or choose one model",
                 "each model's concerns: the table"]
        if warn:
            parts.insert(0, "FAILS the Kramers-Kronig check (worst %.1f%% at %.3g Hz): "
                         "trust no fit below there"
                         % (kk.get("worst_pct", float("nan")),
                            kk.get("f_worst", float("nan"))))
        footnote = NOT_VALIDATED["impedance"] + "\n" + "; ".join(parts)
        title = self._title(r)

        def draw():
            paint_fit(self.canvas, sweep, models, kind, title, footnote, warn,
                      logz=self.scale_combo.currentData() == "log")

        def data():
            import pandas as pd
            f = np.asarray(sweep["f"], dtype=float)
            z = np.asarray(sweep["z"], dtype=complex)
            frame = pd.DataFrame({"f_Hz": f, "Zre_ohm": z.real, "Zim_ohm": z.imag})
            for name in models:
                fit = fits.get(name) or {}
                if "params" in fit:
                    zm = imp.MODELS[name][0](f, *fit["params"].values())
                    frame[name + "_Zre_ohm"] = zm.real
                    frame[name + "_Zim_ohm"] = zm.imag
            return frame
        draw()
        self.canvas.record_draw(draw, data)

    def _draw_kk(self, r):
        kk = r.sweep.get("kk") or {}
        f = np.asarray(r.sweep["f"], dtype=float)
        resid = np.asarray(kk.get("residual"), dtype=complex) * 100.0
        lim = imp.KK_WORST_LIMIT_PCT
        curves = [(f, resid.real, "real part", {"color": "#1f77b4", "marker": "o",
                                                "linestyle": "-"}),
                  (f, resid.imag, "imaginary part",
                   {"color": "#d62728", "marker": "s", "mfc": "none",
                    "linestyle": "--"}),
                  ([f.min(), f.max()], [lim, lim], f"±{lim:g}% limit",
                   {"color": "0.5", "linestyle": ":"}),
                  ([f.min(), f.max()], [-lim, -lim], "_limit",
                   {"color": "0.5", "linestyle": ":"})]
        verdict = ("passes" if kk.get("passed") else "FAILS"
                   if kk.get("passed") is False else "could not be checked")
        foot = (f"{verdict}: worst {kk.get('worst_pct', float('nan')):.1f}% at "
                f"{kk.get('f_worst', float('nan')):.3g} Hz. A sweep that fails "
                "came from something that changed during it (the film, the "
                "instrument's range) or was not linear; trust no fit below where "
                "it fails.")
        self.canvas.plot_multi_xy(curves, "Frequency (Hz)",
                                  "departure from a KK-consistent fit (% of |Z|)",
                                  title=self._title(r) + ": Kramers-Kronig check",
                                  footnote=foot, footnote_warn=kk.get("passed") is False,
                                  logx=True)

    def _draw_cprime(self, r):
        sw = r.sweep
        f = np.asarray(sw["f"], dtype=float)
        curves = [(f, sw["c_parallel"], "C′ = Im[1/(Z - Rs)]/ω",
                   {"color": "#1f77b4", "marker": "o", "linestyle": "-",
                    "yerr": np.asarray(sw["c_u"]) * np.abs(sw["c_parallel"])}),
                  (f, sw["c_series"], "-1/(ω Z″), for reference",
                   {"color": "0.55", "marker": ".", "linestyle": ":"})]
        concerns = list(sw.get("concerns") or []) + list(
            (sw.get("low") or {}).get("concerns") or [])
        self.canvas.plot_multi_xy(
            curves, "Frequency (Hz)", "C (F)",
            logy=self.scale_combo.currentData() == "log",
            title=f"{self._title(r)}, Rs = {sw['rs']:.4g} ohm",
            footnote="; ".join(concerns) or "no concerns", footnote_warn=bool(concerns),
            logx=True)

    def _draw_all(self):
        colors = sd.step_colors(len(self.results))
        curves = []
        failed = 0
        for r, color in zip(self.results, colors):
            z = np.asarray(r.sweep["z"], dtype=complex)
            bad = (r.sweep.get("kk") or {}).get("passed") is False
            failed += bad
            curves.append((z.real, -z.imag,
                           f"{r.index}: {r.potential_set:+.3f} V"
                           + (" (fails KK)" if bad else "")
                           + (" (not at this E)" if r.sweep.get("e_concern") else ""),
                           {"color": color, "marker": "o", "ms": 3,
                            "linestyle": ":" if bad else "-"}))
        foot = sd.ORDER_NOTE
        if failed:
            foot += f"; dotted: {failed} sweep(s) failing the Kramers-Kronig check"
        self.canvas.plot_multi_xy(curves, "Z′ (Ω)", "−Z″ (Ω)",
                                  title="Every impedance sweep", footnote=foot,
                                  footnote_warn=bool(failed))

    # --- table and export ------------------------------------------------------

    def rows(self):
        out = []
        for r in self.results:
            sweep = r.sweep
            fits = sweep.get("fits") or {}
            kk = sweep.get("kk") or {}
            aiccs = [f["aicc"] for f in fits.values() if "aicc" in f]
            low = min(aiccs) if aiccs else None
            for name in imp.MODEL_ORDER:
                fit = fits.get(name) or {}
                row = {key: None for key in TABLE_COLUMNS}
                row.update(step=r.index, E_V=r.e, role=r.role,
                           model=imp.MODEL_LABELS[name],
                           best="yes" if name == sweep.get("best") else "",
                           KK_worst_pct=kk.get("worst_pct"), KK_f_Hz=kk.get("f_worst"),
                           KK_passed=kk.get("passed"),
                           concerns="; ".join(
                    ([sweep["e_concern"]] if sweep.get("e_concern") else [])
                    + (fit.get("concerns") or
                       ([fit["reason"]] if fit.get("reason") else []))))
                if "aicc" in fit:
                    row.update(rms_pct=100 * fit["rel_rms"], AICc=fit["aicc"],
                               dAICc=fit["aicc"] - low)
                for p, value in (fit.get("params") or {}).items():
                    row[p] = value
                    row[p + "_sd"] = (fit.get("sd") or {}).get(p)
                if name == "cpe_tl":
                    row["D_TL_cm2_s"] = r.d_tl
                out.append(row)
        return out

    def _fill_table(self):
        rows = self.rows()
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for c, key in enumerate(TABLE_COLUMNS):
                value = row[key]
                text = ("" if value is None
                        else f"{value:.4g}" if isinstance(value, float)
                        else str(value))
                self.table.setItem(i, c, QTableWidgetItem(text))
        self.table.resizeColumnsToContents()

    def figure_basename(self):
        return f"impedance_{self.view_combo.currentData()}"

    def on_save_table(self):
        if not self.results:
            return
        import pandas as pd
        folder = getattr(self.win, "run_folder", None)
        start = "impedance_fits.csv"
        if folder is not None:
            folder = pathlib.Path(folder)
            start = str(folder / "figures" / f"{folder.name}_impedance_fits.csv")
        path, _ = QFileDialog.getSaveFileName(self, "Save impedance table", start,
                                              "CSV (*.csv)")
        if not path:
            return
        try:
            pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                for note in self._notes:
                    f.write(f"# {note}\n")
                f.write("# units: " + ", ".join(
                    f"{p} [{UNITS[p]}]" for p in PARAMS if UNITS[p]) + "\n")
                pd.DataFrame(self.rows(), columns=TABLE_COLUMNS).to_csv(f, index=False)
        except OSError as exc:
            QMessageBox.warning(self, "Could not save", str(exc))
