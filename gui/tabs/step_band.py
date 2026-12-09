"""The lower plot of the Analysis Fits tab: tau against wavelength for the step whose
trace is fitted above it (Phase 2, 2026-12-09).

The band fit used to be a top-level tab, opened from a button here, so that its plot
could be seen while reading a single fit. Under the fit it is seen with it, for the
same step, with the same model and time window -- one set of controls, so the two
plots cannot be about different fits. The ladder of band fits across every step is
the Ladder tab's Band view (gui/tabs/band_tab.py); a step it has fitted is shown
here too until this plot fits that step itself.
"""
import numpy as np
from qtpy.QtCore import Qt
from qtpy.QtWidgets import (QApplication, QDoubleSpinBox, QHBoxLayout, QLabel,
                            QPushButton, QVBoxLayout, QWidget)

from spec_echem.analysis import fit_band
from spec_echem.staircase_views import in_hold
from gui.tabs.band_tab import draw_band, window_text
from gui.widgets.figure_dialog import EXPORT_LABEL, EXPORT_TIP, open_figure_dialog
from gui.widgets.plot_canvas import MplCanvas

# How wide a band opens, centred on the wavelength the fit above uses. Wide enough to
# cross a polaron band's shoulder, narrow enough that the first fit is quick -- a
# starting point the user adjusts, not a claim.
DEFAULT_SPAN_NM = 100.0


class StepBandPanel(QWidget):
    """tau vs wavelength for the Fits tab's step."""

    def __init__(self, analysis_tab):
        super().__init__(analysis_tab)
        self.tab = analysis_tab
        self.win = analysis_tab.win
        self._bands = {}          # label -> (BandFit, (t_start, t_stop))
        self._range_typed = False  # the user set the range; stop following the fit
        self._shown = None        # (label, BandFit, window, where) on screen
        self._sign_note = ""
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel("Band:"))
        self.lo_spin = self._spin()
        self.hi_spin = self._spin()
        row.addWidget(self.lo_spin)
        row.addWidget(QLabel("to"))
        row.addWidget(self.hi_spin)
        for spin in (self.lo_spin, self.hi_spin):
            spin.valueChanged.connect(self._on_range_typed)
        self.fit_btn = QPushButton("Fit band")
        self.fit_btn.setToolTip(
            "Fit this step at every wavelength in the range, with the model and\n"
            "time window above. A tau that varies across an absorption band says\n"
            "the band is not one species relaxing -- which a single probe\n"
            "wavelength cannot show. Every step at once: Ladder > Band.")
        self.fit_btn.clicked.connect(self.on_fit)
        row.addWidget(self.fit_btn)
        row.addStretch()
        layout.addLayout(row)
        self.canvas = MplCanvas(self, xlabel="Wavelength (nm)", ylabel="tau (s)")
        layout.addWidget(self.canvas)
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #555;")
        foot.addWidget(self.status, stretch=1)
        self.export_btn = QPushButton(EXPORT_LABEL)
        self.export_btn.setToolTip(EXPORT_TIP)
        self.export_btn.clicked.connect(self.on_export)
        foot.addWidget(self.export_btn)
        layout.addLayout(foot)
        self.canvas.show_message("Fit band to see tau across a range of wavelengths "
                                 "for this step.")

    def _spin(self):
        spin = QDoubleSpinBox(self)
        spin.setRange(0.0, 5000.0)
        spin.setDecimals(1)
        spin.setSuffix(" nm")
        return spin

    # --- the range ---------------------------------------------------------

    def _on_range_typed(self, *_):
        self._range_typed = True

    def seed_range(self, wl, centre):
        """Hold the range to the data and, until the user types one, centre it on
        the wavelength the fit above uses."""
        wl = np.asarray(wl, dtype=float)
        if not wl.size:
            return
        for spin in (self.lo_spin, self.hi_spin):
            spin.blockSignals(True)
            spin.setRange(float(wl.min()), float(wl.max()))
            spin.blockSignals(False)
        if self._range_typed and self.hi_spin.value() > self.lo_spin.value():
            return
        centre = float(np.median(wl)) if centre is None else float(centre)
        for spin, value in ((self.lo_spin, centre - DEFAULT_SPAN_NM / 2),
                            (self.hi_spin, centre + DEFAULT_SPAN_NM / 2)):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)

    # --- fitting and showing -------------------------------------------------

    def _data(self, label):
        """(absorbance, wavelengths, times) for a step, cut to its hold like the
        fit above (a swept PITT step's spectra through the sweep are not its
        response to the step), or None."""
        df = self.win.results.get(label) if label else None
        if df is None or df.empty:
            return None
        t = np.asarray(df.columns.values, dtype=float)
        keep = in_hold(t, self.tab._pitt_step_attrs(label))
        return (df.values[:, keep], np.asarray(df.index.values, dtype=float), t[keep])

    def on_fit(self):
        label = self.tab._current_label()
        data = self._data(label)
        if data is None:
            self.status.setText("No spectra for this step.")
            return
        window = self.tab._window(None)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            band = fit_band(*data, self.lo_spin.value(), self.hi_spin.value(),
                            model=self.tab.model_combo.currentData(),
                            t_start=window[0], t_stop=window[1])
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        finally:
            QApplication.restoreOverrideCursor()
        self._bands[label] = (band, window)
        self.show_step(label)

    def _stored(self, label):
        """(BandFit, window, where) for a step: this plot's own fit first, then the
        Ladder's Band view's Fit all segments; None if neither has it."""
        if label in self._bands:
            band, window = self._bands[label]
            return band, window, ""
        band_tab = getattr(self.win, "band_tab", None)
        for entry in (getattr(band_tab, "_ladder", None) or []):
            if entry[0] == label:
                return (entry[3], band_tab._ladder_window,
                        "from Ladder > Band, Fit all segments")
        return None

    def show_step(self, label):
        """Draw the step's band if one has been fitted, else say how to get one."""
        stored = self._stored(label) if label else None
        if stored is None:
            self._shown = None
            self._sign_note = ""
            self.status.setText("")
            self.canvas.show_message(
                "Fit band to see tau across "
                f"{self.lo_spin.value():.0f}-{self.hi_spin.value():.0f} nm "
                "for this step.")
            return
        band, window, where = stored
        note = draw_band(self.canvas, band, label, window_text(window))
        if note is None:
            self._shown = None
            return
        self._shown = (label, band, window, where)
        self._sign_note = note
        self.canvas.record_draw(lambda: draw_band(self.canvas, band, label,
                                                  window_text(window)),
                                band.table)
        summary = self._summary(band.summary())
        self.status.setText("; ".join(p for p in (summary, where, note) if p))

    @staticmethod
    def _summary(s):
        parts = [f"{s['ok']} of {s['n']} wavelengths fitted"]
        if s["no_convergence"]:
            parts.append(f"{s['no_convergence']} did not converge")
        if s["converged"] - s["ok"]:
            parts.append(f"{s['converged'] - s['ok']} need review")
        if s["low_snr"]:
            parts.append(f"{s['low_snr']} below the noise threshold")
        return ", ".join(parts)

    def reset(self):
        """Forget the previous run's bands: labels repeat between runs."""
        self._bands.clear()
        self._shown = None
        self._sign_note = ""
        self._range_typed = False
        self.status.setText("")
        self.canvas.show_message("Fit band to see tau across a range of wavelengths "
                                 "for this step.")

    # --- export --------------------------------------------------------------

    def figure_basename(self):
        if self._shown is None:
            return "band"
        label, band, _w, _where = self._shown
        span = (f"_{band.wavelengths.min():.0f}-{band.wavelengths.max():.0f}nm"
                if len(band.wavelengths) else "")
        return f"{label.replace(' ', '')}_band{span}_{band.model}"

    def _context(self):
        if self._shown is None:
            return []
        label, band, window, where = self._shown
        lines = [f"segment: {label}", f"model: {band.model}",
                 f"band: {band.wl_start:.0f}-{band.wl_stop:.0f} nm "
                 f"({len(band.wavelengths)} wavelengths)",
                 f"time window: {window_text(window)}",
                 f"fits: {self._summary(band.summary())}"]
        return lines + ([where] if where else [])

    def on_export(self):
        open_figure_dialog(self, self.canvas, self.win, self.figure_basename(),
                           "Export band", note=self._sign_note or None,
                           context=self._context)
