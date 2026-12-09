"""The Ladder tab's Modulation view: absorbance at the END of each doping step,
against potential -- one point per rung, so it builds during a run (moved here from
the Results tab, now Data, in Phase 2, 2026-12-09: it is derived across steps, and
Data is a viewer).

This plot earns its place: on 2026-09-11 a film collapsed after a +0.8 V excursion
and nothing said so until the files were analysed later, by which time the next run
had been spent on a dead sample.

Doping only. Every dedoping segment is held at the same potential, so they piled
onto one x inside the doping curve and dragged the line back across it. The
both-directions comparison is the Kinetics and Charge views, which plot dedoping
against the potential it was doped TO.
"""
import numpy as np
from qtpy.QtWidgets import (QCheckBox, QDoubleSpinBox, QHBoxLayout, QLabel,
                            QPushButton, QVBoxLayout, QWidget)

from spec_echem.analysis import probe_wavelength
from spec_echem.data import DATA_TYPE_DOPING
from gui.widgets.figure_dialog import EXPORT_LABEL, EXPORT_TIP, open_figure_dialog
from gui.widgets.plot_canvas import MplCanvas


class ModulationPanel(QWidget):
    """Absorbance at the end of each doping step, at one wavelength."""

    def __init__(self, analysis_tab):
        super().__init__(analysis_tab)
        self.tab = analysis_tab
        self.win = analysis_tab.win
        self._plotted_wl = None
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Wavelength:"))
        self.wl_spin = QDoubleSpinBox(self)
        self.wl_spin.setRange(0.0, 5000.0)
        self.wl_spin.setDecimals(1)
        self.wl_spin.setSuffix(" nm")
        self.wl_spin.setToolTip("The wavelength followed, one for the whole ladder.\n"
                                "Type a value to follow another band; that turns\n"
                                "auto off.")
        self.wl_spin.valueChanged.connect(self._on_wl_typed)
        row.addWidget(self.wl_spin)
        self.wl_auto = QCheckBox("auto")
        self.wl_auto.setChecked(True)
        self.wl_auto.setToolTip("The band that grows on the first doping step "
                                "(the polaron), kept for every step:\ncomparing "
                                "modulation across potentials means a fixed probe.")
        self.wl_auto.toggled.connect(self.refresh)
        row.addWidget(self.wl_auto)
        row.addStretch()
        layout.addLayout(row)
        self.canvas = MplCanvas(self, xlabel="Potential (V)",
                                ylabel="Absorbance at end of step")
        self.canvas.set_readout(True)
        layout.addWidget(self.canvas)
        buttons = QHBoxLayout()
        buttons.addStretch()
        export = QPushButton(EXPORT_LABEL, self)
        export.setToolTip(EXPORT_TIP)
        export.clicked.connect(
            lambda: open_figure_dialog(self, self.canvas, self.win, "modulation",
                                       "Export modulation", context=self._context))
        buttons.addWidget(export)
        layout.addLayout(buttons)
        self.canvas.show_message("The modulation curve builds one point per doping "
                                 "step.")

    def _on_wl_typed(self, *_):
        self.wl_auto.blockSignals(True)
        self.wl_auto.setChecked(False)
        self.wl_auto.blockSignals(False)
        self.refresh()

    # --- when to recompute -----------------------------------------------------

    def request_refresh(self):
        if self.isVisible():
            self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    # --- drawing ---------------------------------------------------------------

    def _chosen(self, df):
        wl = np.asarray(df.index.values, dtype=float)
        if not self.wl_auto.isChecked():
            return float(wl[int(np.abs(wl - self.wl_spin.value()).argmin())])
        resolved = probe_wavelength(df.values, wl, doping=True)
        if resolved is not None:
            self.wl_spin.blockSignals(True)
            self.wl_spin.setRange(float(wl.min()), float(wl.max()))
            self.wl_spin.setValue(float(resolved))
            self.wl_spin.blockSignals(False)
        return resolved

    def refresh(self, *_):
        xs, ys, chosen = [], [], None
        for label, df in self.win.results.items():
            seg = self.win.segments_by_label.get(label)
            if (seg is None or seg.data_type != DATA_TYPE_DOPING or df is None
                    or df.empty):
                continue
            potential = self.win.segment_potential(seg)
            if potential is None:
                continue
            if chosen is None:
                # One wavelength for the WHOLE ladder, from the first usable step.
                chosen = self._chosen(df)
            if chosen is None:
                continue
            wl = np.asarray(df.index.values, dtype=float)
            row = int(np.abs(wl - chosen).argmin())
            xs.append(potential)
            ys.append(float(df.values[row, -1]))          # end of the step
        self._plotted_wl = chosen
        if not xs:
            self.canvas.show_message("No completed doping steps yet.\n"
                                     "The modulation curve builds one point per "
                                     "doping step.")
            return
        order = np.argsort(xs)
        auto = " (auto)" if self.wl_auto.isChecked() else ""
        self.canvas.plot_series(
            np.asarray(xs)[order], {f"{chosen:.0f} nm": np.asarray(ys)[order]},
            "Potential (V)", "Absorbance at end of step",
            title=f"Modulation across the doping ladder @ {chosen:.1f} nm{auto}")

    def _context(self):
        if self._plotted_wl is None:
            return []
        return [f"wavelength: {self._plotted_wl:.1f} nm"
                + (" (auto)" if self.wl_auto.isChecked() else ""),
                "absorbance: the last spectrum of each doping step"]
