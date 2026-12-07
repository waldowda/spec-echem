"""
Tab 4 — Results.

Segment selector, wavelength range, absorbance plot (updates after each segment
completes — no live updating), and data-folder actions. The matplotlib canvas
is wired together with the Instrument-tab preview in the plotting increment.
"""
from pathlib import Path

import textwrap

import numpy as np

from qtpy.QtCore import Qt, QUrl
from qtpy.QtGui import QDesktopServices
from qtpy.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QFormLayout, QLabel,
    QComboBox, QDoubleSpinBox, QPushButton, QFileDialog, QSplitter, QMessageBox,
    QScrollArea,
    QProgressDialog, QApplication, QCheckBox,
)

from spec_echem.analysis import (cv_probe_wavelength, probe_wavelength, density_of_states,
                                 scan_rate_from_sweep, fit_gaussian_dos,
                                 fit_exponential_tail, dos_equilibrium_check)
from spec_echem.data import (
    echem_txt_path, read_spectra_absorbance, discover_run_segments,
    discover_run_h5, read_segment_h5, DATA_TYPE_CV,
    DATA_TYPE_DOPING, DATA_TYPE_GITT, DATA_TYPE_PITT,
    read_impedance_h5, segment_potential_text,
    segment_potential,
    segment_sort_key, h5_path, read_segment_echem_h5,
)
from spec_echem.experiment import Segment
from spec_echem.gamry_data import (read_cv, read_chrono, POTENTIAL_COL,
                                   CURRENT_COL)
from gui.widgets.plot_canvas import MplCanvas
from gui.widgets.figure_dialog import EXPORT_LABEL, EXPORT_TIP, open_figure_dialog
from gui.segment_labels import (prepare_segment_combo, segment_display,
                                DROPDOWN_DECIMALS)
from gui.forms import form_layout



class ResultsTab(QWidget):
    def __init__(self, main_window):
        super().__init__()
        self.win = main_window
        self._stale = False      # results changed while hidden; see request_refresh
        # The wavelength the plot on screen was taken AT, or None for a view that
        # has no single one. It names the figure and is stated in its title: a
        # kinetics trace at 800 nm and the same trace at 520 nm are different
        # measurements, and a saved figure that does not say which is not evidence.
        self._plotted_wl = None
        self._build()

    def _build(self):
        # Scrollable body, as on the Instrument and Parameters tabs. The canvases
        # have a minimum height now, so without somewhere to overflow to the WINDOW
        # would simply refuse to get shorter -- the plots stop shrinking, so
        # something has to give, and it should be the viewport rather than the data.
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        scroll.setWidget(body)
        # stretch=1: the scrolling body takes every spare pixel, so the pinned
        # header stays at its natural height instead of the View group growing to
        # fill it -- it stretched to 669 px for three short rows.
        outer.addWidget(scroll, 1)

        # --- selector / range controls ---
        ctrl_group = QGroupBox("View")
        ctrl_form = form_layout(ctrl_group)
        self.segment_combo = QComboBox()
        prepare_segment_combo(self.segment_combo)
        # Index, not text: the visible text carries the potential, so it is not the
        # key into win.results -- itemData is.
        self.segment_combo.currentIndexChanged.connect(self.on_segment_changed)
        ctrl_form.addRow("Segment:", self.segment_combo)

        range_row = QHBoxLayout()
        self.wl_min = QDoubleSpinBox()
        self.wl_min.setRange(0.0, 5000.0)
        self.wl_min.setValue(380.0)
        self.wl_min.setSuffix(" nm")
        self.wl_max = QDoubleSpinBox()
        self.wl_max.setRange(0.0, 5000.0)
        self.wl_max.setValue(1100.0)
        self.wl_max.setSuffix(" nm")
        range_row.addWidget(QLabel("min"))
        range_row.addWidget(self.wl_min)
        range_row.addWidget(QLabel("max"))
        range_row.addWidget(self.wl_max)
        range_row.addStretch()
        self.replot_btn = QPushButton("Apply Range")
        self.replot_btn.clicked.connect(self.on_segment_changed)
        range_row.addWidget(self.replot_btn)
        ctrl_form.addRow("Wavelength range:", range_row)

        # Three views of the same optical data. Spectra is the original and stays the
        # default; the other two are what make this tab useful DURING a run rather
        # than only after it.
        view_row = QHBoxLayout()
        self.view_combo = QComboBox()
        self.view_combo.addItem("Spectra (all times)", "spectra")
        self.view_combo.addItem("Kinetics (one wavelength)", "kinetics")
        self.view_combo.addItem("Modulation (across the ladder)", "modulation")
        # Requested: another option here rather than a new tab -- a DOS is another view of
        # the CV that is already selected, so it needs no new navigation.
        # Under development: the method is sound but not yet validated on a
        # quasi-equilibrium CV (scan-rate series pending), and has no capacitive
        # baseline subtraction. The label says so wherever the plot can be seen.
        # Kept short: a QComboBox sizes to its longest item, and the long form set a
        # minimum window width on the Win11 rig.
        self.view_combo.addItem("Density of states (CV) — in dev.", "dos")
        self.view_combo.setToolTip(
            "Modulation is the one to watch while a run is going: absorbance at the\n"
            "end of each step, against potential. A film that stops modulating has\n"
            "stopped being worth the rest of the ladder.")
        self.view_combo.currentIndexChanged.connect(self.on_segment_changed)
        # The box always shows the wavelength in use, as a number. "auto" is a
        # separate checkbox because it is a STATE, not a value: it resolves per
        # segment (the polaron grows on doping and decays on dedoping), so the
        # number changes as you step through a run while auto stays on.
        self.analysis_wl = QDoubleSpinBox()
        self.analysis_wl.setRange(0.0, 5000.0)
        self.analysis_wl.setDecimals(1)
        self.analysis_wl.setSuffix(" nm")
        self.analysis_wl.setValue(0.0)
        self.analysis_wl.setToolTip(
            "The wavelength followed. Type a value, or click the spectrum, to follow\n"
            "a band of your choosing -- that turns auto off.")
        self.analysis_wl.valueChanged.connect(self._on_wl_edited)
        self.wl_auto = QCheckBox("auto")
        self.wl_auto.setChecked(True)
        self.wl_auto.setToolTip(
            "Follow the polaron band for each segment: the band that GROWS on\n"
            "doping, the one that DECAYS on dedoping, and on a CV the one that grows\n"
            "most by the most-doped point of the sweep.")
        self.wl_auto.toggled.connect(self.on_segment_changed)
        view_row.addWidget(self.view_combo)
        self.at_label = QLabel("at")
        view_row.addWidget(self.at_label)
        view_row.addWidget(self.analysis_wl)
        view_row.addWidget(self.wl_auto)
        # Requested 2026-11-06: the red line is drawn INTO the plot, so a saved figure
        # carried it. Off hides it on screen and in the export; the wavelength itself
        # is unchanged and still drives the other views.
        self.show_wl_line = QCheckBox("show cursor")
        self.show_wl_line.setChecked(True)
        self.show_wl_line.setToolTip(
            "Draw the red cursor at the followed wavelength. Untick it to leave the\n"
            "cursor out of an exported figure; the wavelength is still followed.")
        self.show_wl_line.toggled.connect(self.on_segment_changed)
        view_row.addWidget(self.show_wl_line)

        # DOS-only controls. Outside the doping range the current is double-layer
        # charging, not the distribution being measured -- on one CV, 42% of every
        # curve sat below 0 V. Both directions get the SAME window so they stay
        # comparable.
        self.dos_widgets = []
        self.dos_vmin = QDoubleSpinBox()
        self.dos_vmin.setRange(-10.0, 10.0)
        self.dos_vmin.setDecimals(3)
        self.dos_vmin.setSingleStep(0.05)
        self.dos_vmin.setSuffix(" V")
        self.dos_vmin.setValue(-0.5)
        self.dos_vmin.setToolTip(
            "Lowest potential included — applied to BOTH directions, so the two stay\n"
            "comparable. Below the doping onset the current is capacitive, but cutting\n"
            "at 0 V truncates the reducing distribution while leaving the oxidizing one\n"
            "untouched, so the default reaches into the dedoping region equally.")
        self.dos_vmax = QDoubleSpinBox()
        self.dos_vmax.setRange(-10.0, 10.0)
        self.dos_vmax.setDecimals(3)
        self.dos_vmax.setSingleStep(0.05)
        self.dos_vmax.setSuffix(" V")
        # Filled with the CV's own maximum when it is plotted -- the number, not a
        # placeholder: "sweep max" said nothing a reader could check. Refilled for
        # each new CV unless the user has changed it (see _seed_dos_vmax).
        self.dos_vmax.setValue(0.7)
        self._dos_vmax_seeded = None
        self.dos_energy_y = QCheckBox("energy on Y")
        self.dos_energy_y.setToolTip(
            "Energy vertical, DOS horizontal — the solid-state convention, for\n"
            "reading the DOS against a band or energy-level diagram.\n"
            "Unchecked gives energy horizontal, as the electrochemical DOS papers\n"
            "plot it. Same data either way; it is a transpose.")
        # The same per-run film record the Charge tab edits -- one value, one history.
        from gui.tabs.charge_panel import FILM_USES
        self.dos_film_btn = QPushButton("Edit film…")
        self.dos_film_btn.setToolTip(
            "Thickness and area of the loaded run's film (the Charge tab's Edit…).\n"
            + FILM_USES)
        self.dos_film_btn.clicked.connect(self.on_edit_film)
        for widget, label in ((QLabel("  DOS range:"), None), (self.dos_vmin, None),
                              (QLabel("to"), None), (self.dos_vmax, None),
                              (self.dos_energy_y, None), (self.dos_film_btn, None)):
            view_row.addWidget(widget)
            self.dos_widgets.append(widget)
        for w in (self.dos_vmin, self.dos_vmax):
            w.valueChanged.connect(self.on_segment_changed)
        self.dos_energy_y.toggled.connect(self.on_segment_changed)
        view_row.addStretch()
        ctrl_form.addRow("Optical view:", view_row)
        self._sync_view_controls()

        self._ctrl_group = ctrl_group        # paired with the actions, below

        # --- plots: absorbance (optical) above electrochemistry, stacked ---
        # Vertical here (not side by side): with only two plots and the absorbance
        # colorbar taking width, stacking gives wider, better-proportioned graphs.
        plots = QSplitter(Qt.Vertical)

        abs_box = QGroupBox("Absorbance (optical)")
        abs_layout = QVBoxLayout(abs_box)
        self.canvas = MplCanvas(ylabel="Absorbance")
        self.canvas.mpl_connect("button_press_event", self._on_spectra_click)
        self.canvas.setToolTip(
            "Click the spectrum to set the analysis wavelength.\n"
            "The red line marks the wavelength the Kinetics and\n"
            "Modulation views are sampling.")
        abs_layout.addWidget(self.canvas)
        abs_layout.addLayout(self._save_row(
            self.canvas, "absorbance", "Export absorbance"))
        plots.addWidget(abs_box)

        echem_box = QGroupBox("Electrochemistry")
        echem_layout = QVBoxLayout(echem_box)
        self.echem_canvas = MplCanvas(xlabel="Potential (V)", ylabel="Current (A)")
        echem_layout.addWidget(self.echem_canvas)
        echem_layout.addLayout(self._save_row(
            self.echem_canvas, "echem", "Export echem"))
        plots.addWidget(echem_box)

        plots.setStretchFactor(0, 1)
        plots.setStretchFactor(1, 1)
        layout.addWidget(plots, stretch=1)

        # --- actions ---
        btn_row = QHBoxLayout()
        self.load_run_btn = QPushButton("Load Run…")
        self.load_run_btn.setToolTip(
            "Open a previously saved run folder and view its spectra + echem here.")
        self.load_run_btn.clicked.connect(self.on_load_run)
        self.open_folder_btn = QPushButton("Open Data Folder")
        self.open_folder_btn.clicked.connect(self.on_open_folder)
        self.to_h5_btn = QPushButton("Convert to HDF5")
        self.to_h5_btn.setToolTip(
            "Rebuild this run's own .h5 files from its ascii.\n\n"
            "Runs from 2026-09-29 onward write them during acquisition; this is for\n"
            "older runs, so they are not stranded when the HDF5 becomes primary.\n\n"
            "Read-only with respect to the text files — it never changes or deletes\n"
            "one. The spectrometer's own clock cannot be recovered (the ascii wrote\n"
            "both time columns identically), and the files say so.")
        self.to_h5_btn.clicked.connect(self.on_convert_to_h5)
        self.export_oect_btn = QPushButton("Export for OECT analysis")
        self.export_oect_btn.setToolTip(
            "Write this run's doping and dedoping into the layout the downstream\n"
            "OECT_processing pipeline reads, in an oect/ subfolder.\n\n"
            "A DERIVED VIEW, not the archival record: that layout has nowhere to\n"
            "put the raw counts, the dark, the reference, the CV, pre-dedoping or\n"
            "any provenance. The complete data stays in the run's own .h5 files.")
        self.export_oect_btn.clicked.connect(self.on_export_oect)
        btn_row.addWidget(self.load_run_btn)
        btn_row.addWidget(self.open_folder_btn)
        btn_row.addWidget(self.to_h5_btn)
        btn_row.addWidget(self.export_oect_btn)
        btn_row.addStretch()

        # The View controls and the tab's actions sit SIDE BY SIDE, pinned above
        # the scrolling body.
        #
        # Two things fixed at once (both reported 2026-10-01). A row of actions at
        # the bottom of a scrolling body spends most of its life below the fold now
        # that the plots have a minimum height; and the View group is three short
        # rows in a full-width box, so its right half was empty while the actions
        # queued up underneath it. The actions go in that empty half, as a column,
        # which also costs no extra height: four buttons stack shorter than the
        # three form rows beside them.
        header = QHBoxLayout()
        header.addWidget(ctrl_group, 1)
        actions = QVBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        for button in (self.load_run_btn, self.open_folder_btn,
                       self.to_h5_btn, self.export_oect_btn):
            actions.addWidget(button)
        actions.addStretch()
        header.addLayout(actions)
        outer.insertLayout(0, header)

    def _save_row(self, canvas, basename, title):
        """A save button under a figure. Right-aligned and flat so it reads as
        belonging to the plot above it rather than as a tab-level action."""
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch()
        button = QPushButton(EXPORT_LABEL)
        button.setToolTip(EXPORT_TIP)
        button.clicked.connect(
            lambda: open_figure_dialog(self, canvas, self.win,
                                       self._figure_basename(basename), title))
        row.addWidget(button)
        return row

    def _figure_basename(self, suffix):
        """segment_view_wavelength_suffix, so a folder of saved figures is readable
        AND a kinetics trace at 800 nm cannot be mistaken for one at 520 nm."""
        label = (self._current_label() or "plot").replace(" ", "")
        view = self.view_combo.currentData() if hasattr(self, "view_combo") else ""
        wl = (f"{self._plotted_wl:.0f}nm"
              if suffix == "absorbance" and self._plotted_wl is not None else "")
        parts = [p for p in (label, view, wl, suffix) if p]
        return "_".join(parts)

    # --- segment selection / plotting ---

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
        """Repopulate the dropdown from the main window's results store, keeping the
        current selection if it still exists — so a mid-run completion doesn't yank
        the user back to the first segment while they're inspecting another."""
        self._stale = False
        current = self._current_label()
        self.segment_combo.blockSignals(True)
        self.segment_combo.clear()
        # Shown with its potential, as on the Analysis tab -- requested: the bare
        # "Dedoping 4" said nothing about which step it was.
        for label in self.win.results:
            self.segment_combo.addItem(
                self._segment_title(label, decimals=DROPDOWN_DECIMALS), label)
        i = self.segment_combo.findData(current) if current else -1
        if i >= 0:
            self.segment_combo.setCurrentIndex(i)
        self.segment_combo.blockSignals(False)
        self.on_segment_changed()

    def _current_label(self):
        """The segment's real label -- the key into win.results, not the text shown."""
        return self.segment_combo.currentData()

    def _segment_title(self, label, decimals=3):
        """'Doping 4' -> 'Doping 4  (+0.600 V)'. Shared with the Analysis and Band
        Fits tabs so the same segment reads the same way on all three.

        This one serves the plot titles as well as the dropdown, so it keeps 3
        decimals by default and the dropdown asks for fewer.
        """
        return segment_display(self.win, label, decimals=decimals)

    def _sync_view_controls(self):
        """Show only the controls the selected view uses.

        Separate from on_segment_changed, and run BEFORE its no-data early return:
        inside it, nothing was hidden until a run was loaded, so the DOS controls sat
        beside the spectra view on an empty tab.
        """
        view = self.view_combo.currentData() if hasattr(self, "view_combo") else "spectra"
        for widget in getattr(self, "dos_widgets", []):
            widget.setVisible(view == "dos")
        # The wavelength does nothing to a DOS, which comes from the current alone.
        # Showing it there implied otherwise, and cost width the DOS controls need.
        for widget in (getattr(self, "at_label", None), getattr(self, "analysis_wl", None),
                       getattr(self, "wl_auto", None)):
            if widget is not None:
                widget.setVisible(view != "dos")
        # The line is only drawn on the spectra view.
        if getattr(self, "show_wl_line", None) is not None:
            self.show_wl_line.setVisible(view == "spectra")
        return view

    def on_segment_changed(self, *_):
        view = self._sync_view_controls()
        label = self._current_label()
        if not label or label not in self.win.results:
            return
        absorb_df = self.win.results[label]
        self._sync_wavelength_range(absorb_df)
        # Cleared here, set again by whichever view actually has one: a stale
        # wavelength would name a figure after a condition it was not taken at.
        self._plotted_wl = None
        if view == "kinetics":
            self._plot_kinetics(label, absorb_df)
        elif view == "modulation":
            self._plot_modulation()
        elif view == "dos":
            self._plot_dos(label, absorb_df)
        else:
            # "Doping 4" says which segment, not which experiment. The potential is what
            # the reader actually wants, and it comes from data.segment_potential_text()
            # so the title cannot drift from what the driver applied.
            self.canvas.show_absorbance(
                absorb_df, title=self._segment_title(label),
                wl_min=self.wl_min.value(), wl_max=self.wl_max.value(),
                mark_wl=(self._chosen_wavelength(absorb_df, label)
                         if self.show_wl_line.isChecked() else None),
            )
        self._plot_echem(label)

    def _on_spectra_click(self, event):
        """Click the spectrum to set the analysis wavelength.

        Only in the spectra view: on the kinetics and modulation views the x-axis is
        time and potential, so a click there means nothing about wavelength.
        """
        if self.view_combo.currentData() != "spectra":
            return
        if event.inaxes is not self.canvas.ax or event.xdata is None:
            return
        wavelength = round(float(event.xdata), 1)
        # setValue re-runs on_segment_changed, which redraws with the marker moved.
        self.analysis_wl.setValue(wavelength)

        # Carry it to the Analysis tab. Requested: "if the vertical line has been clicked
        # / selected in tab 4, then that WL should be used instead of Auto(polaron)
        # as there was likely some intention of the user on that WL." A click is a
        # deliberate choice of band; leaving tab 5 on automatic would quietly fit
        # somewhere else. Typing in the box is NOT propagated -- that is often just
        # reading a value off the spectrum.
        self.win.analysis_tab.wavelength_spin.setValue(wavelength)

    def _probe_text(self, chosen):
        """' @ 800.3 nm' / ' @ 800.3 nm (auto)' for a title.

        Stated as the PIXEL actually used, not the value asked for -- the detector
        grid is ~0.57 nm and the nearest pixel is what was plotted. '(auto)' matters
        because an automatically chosen probe moves between segments, so two figures
        from one run can be at different wavelengths.
        """
        if chosen is None:
            return ""
        return f" @ {chosen:.1f} nm" + (" (auto)" if self.wl_auto.isChecked() else "")

    def _sync_wavelength_range(self, absorb_df):
        """Hold the analysis-wavelength box to what this run actually measured.

        Same trap as the Analysis tab's: the box was 0-5000 nm whatever the data,
        and the nearest PIXEL is what gets used, so a number outside the detector's
        span quietly resolved to its last pixel.
        """
        wl = np.asarray(absorb_df.index.values, dtype=float)
        if not wl.size:
            return
        # blockSignals: setRange CLAMPS the current value, which emits valueChanged,
        # which is wired to "the user chose a wavelength" -- so simply narrowing the
        # range looked like a deliberate pick and cascaded into clearing fits. A
        # programmatic range change is not the user typing.
        self.analysis_wl.blockSignals(True)
        self.analysis_wl.setRange(float(wl.min()), float(wl.max()))
        self.analysis_wl.blockSignals(False)

    def _chosen_wavelength(self, absorb_df, label):
        """The wavelength to follow: the user's, or the polaron band.

        Automatic goes through analysis.probe_wavelength, which knows that the polaron
        GROWS on doping but DECAYS on dedoping. This used to take the growing band
        unconditionally, so every dedoping segment followed pi-pi* while the control
        said "auto (polaron)".
        """
        wl = np.asarray(absorb_df.index.values, dtype=float)
        if not self.wl_auto.isChecked():
            requested = self.analysis_wl.value()
            return float(wl[int(np.abs(wl - requested).argmin())])

        seg = self.win.segments_by_label.get(label)
        if seg is not None and seg.data_type == DATA_TYPE_CV:
            # A CV returns to where it started, so end-minus-start sees only drift.
            # Compared against the most-doped spectrum instead: 799 nm on the
            # 20250710 reference run. This used to return nothing, leaving the
            # kinetics view blank until a wavelength was typed.
            resolved = cv_probe_wavelength(absorb_df.values, wl)
        else:
            doping = seg is None or seg.data_type == DATA_TYPE_DOPING
            resolved = probe_wavelength(absorb_df.values, wl, doping=doping)
        # Shown in the box itself, set in the one place that resolves it so the
        # number cannot disagree with what was plotted. Signals blocked: this is
        # the program writing, not the user choosing, so auto must stay on.
        if resolved is not None:
            self.analysis_wl.blockSignals(True)
            self.analysis_wl.setValue(float(resolved))
            self.analysis_wl.blockSignals(False)
        return resolved

    def _on_wl_edited(self, *_):
        """The user typed a wavelength: that is a choice, so auto goes off."""
        self.wl_auto.blockSignals(True)
        self.wl_auto.setChecked(False)
        self.wl_auto.blockSignals(False)
        self.on_segment_changed()

    def _plot_kinetics(self, label, absorb_df):
        """Absorbance vs time at one wavelength, for this segment — did the step reach
        steady state, and how fast?"""
        chosen = self._chosen_wavelength(absorb_df, label)
        if chosen is None:
            seg = self.win.segments_by_label.get(label)
            self.canvas.show_message(
                "A CV sweeps back to where it started, so there is no band that\n"
                "grows across it. Type a wavelength to follow one."
                if seg is not None and seg.data_type == DATA_TYPE_CV
                else "Not enough time points for a kinetics trace.")
            return
        wl = np.asarray(absorb_df.index.values, dtype=float)
        row = int(np.abs(wl - chosen).argmin())
        t = np.asarray(absorb_df.columns.values, dtype=float)
        self._plotted_wl = chosen
        self.canvas.plot_series(
            t, {f"{chosen:.0f} nm": absorb_df.values[row, :]},
            "Time (s)", "Absorbance",
            title=f"{self._segment_title(label)} — kinetics"
                  f"{self._probe_text(chosen)}")

    def _plot_modulation(self):
        """Absorbance at the END of each DOPING step, against potential — one point
        per rung, so it BUILDS during a run.

        This is the plot that earns the tab: on 2026-09-11 a film collapsed after a
        +0.8 V excursion and nothing said so until the files were analyzed later, by
        which time the next run had been spent on a dead sample.

        Doping only. Requested: "they are not part of the main ladder... I am not sure even
        including them is useful." Every dedoping segment is held at the same potential,
        so they piled onto one x inside the doping curve and dragged the line back
        across it. The full both-directions comparison lives on tab 5, which plots
        dedoping against the potential it was doped TO; this one stays the glance.
        """
        xs, ys, chosen = [], [], None
        for lbl, df in self.win.results.items():
            seg = self.win.segments_by_label.get(lbl)
            if seg is None or seg.data_type != DATA_TYPE_DOPING or df is None or df.empty:
                continue
            potential = self.win.segment_potential(seg)
            if potential is None:
                continue
            if chosen is None:
                # One wavelength for the WHOLE ladder, from the first usable segment:
                # comparing modulation across potentials means a fixed probe.
                chosen = self._chosen_wavelength(df, lbl)
            if chosen is None:
                continue
            wl = np.asarray(df.index.values, dtype=float)
            row = int(np.abs(wl - chosen).argmin())
            xs.append(potential)
            ys.append(float(df.values[row, -1]))          # end of the step
        if not xs:
            self.canvas.show_message(
                "No completed doping segments yet.\n"
                "The modulation curve builds one point per doping step.")
            return
        order = np.argsort(xs)
        self._plotted_wl = chosen
        self.canvas.plot_series(
            np.asarray(xs)[order], {f"{chosen:.0f} nm": np.asarray(ys)[order]},
            "Potential (V)", "Absorbance at end of step",
            title="Modulation across the doping ladder"
                  f"{self._probe_text(chosen)}")

    def _film_geometry(self):
        """(thickness_nm, area_cm2, where), the same per-run film size the Analysis
        tabs use: the Charge tab's Edit... (the run folder's film file) first, then
        what the run recorded, then the Parameters tab. Until 2026-11-20 this read
        only the last two, so a measured size entered on the Charge tab never
        reached the DOS here."""
        panel = getattr(getattr(self.win, "analysis_tab", None), "charge_panel", None)
        if panel is not None:
            try:
                thickness, area, _ut, _ua, where = panel._film()
                return float(thickness or 0.0), float(area or 0.0), where
            except Exception:  # noqa: BLE001 -- fall back to the settings below
                pass
        settings = self.win.label_settings()
        live = self.win.settings
        thickness = settings.get("film_thickness_nm") or live.get("film_thickness_nm") or 0.0
        area = settings.get("film_area_cm2") or live.get("film_area_cm2") or 0.0
        where = ("the run's metadata" if settings.get("film_area_cm2")
                 else "the Parameters tab (this run did not record them)")
        return float(thickness), float(area), where

    def on_edit_film(self):
        """The Charge tab's film dialog, so an edit here and there is one record;
        saving redraws this DOS (ChargePanel._add_film)."""
        panel = getattr(getattr(self.win, "analysis_tab", None), "charge_panel", None)
        if panel is None or getattr(self.win, "run_folder", None) is None:
            QMessageBox.information(
                self, "No run loaded",
                "Load a run first: the film size is saved beside the run's data.\n"
                "For the next run, set it on the Parameters tab.")
            return
        panel.on_edit_film()

    def _plot_dos(self, label, absorb_df=None):
        """Density of states from the CV — g(E) = i / (v·e·V_film).

        Last cycle only, forward and reverse as SEPARATE curves: the film is not the
        same on cycle 1 as on cycle 3, and hysteresis between the directions is a real
        effect that averaging would hide.

        NOT subtracted: the capacitive baseline. Double-layer charging is not density
        of states, but whatever is removed changes the answer, so it stays visible
        until there is a decision about how to remove it (docs/analysis-design.md).
        """
        seg = self.win.segments_by_label.get(label)
        if seg is None or seg.data_type != DATA_TYPE_CV:
            self.canvas.show_message(
                "Density of states is computed from a CV sweep.\n"
                "Select the CV segment.")
            return
        path = echem_txt_path(self.win.run_folder, seg.data_type, seg.run_number) \
            if self.win.run_folder else None
        if path is None or not path.exists():
            self.canvas.show_message("No echem file for the CV — nothing to compute.")
            return

        try:
            df = read_cv(path)
        except Exception as exc:  # noqa: BLE001 — a bad file must not kill the tab
            self.canvas.show_message(f"Could not read the CV:\n{exc}")
            return

        # MEASURED first, nominal second -- the same rule as segment potentials. The
        # CV file has no time column, but its spectra file does, and total path swept
        # over elapsed time is the rate. On the reference run that gives 98.4 mV/s
        # against a nominal 100, and it works for runs with no metadata at all.
        times = np.asarray(absorb_df.columns.values, dtype=float) \
            if absorb_df is not None and not absorb_df.empty else None
        duration = float(times.max() - times.min()) if times is not None and times.size \
            else None
        rate = scan_rate_from_sweep(df[POTENTIAL_COL].to_numpy(float), duration)
        source = "measured"
        if rate is None:
            rate_mv = self.win.label_settings().get("cv_scan_rate")
            if not rate_mv:
                self.canvas.show_message(
                    "No scan rate: the CV spectra carry no times and the run has no "
                    "metadata.\nEnter a CV scan rate on the Parameters tab.")
                return
            # cv_scan_rate is in mV/s; the formula needs V/s. Getting this wrong
            # scales the whole answer by 1000.
            rate, source = float(rate_mv) / 1000.0, "nominal"

        # Film geometry is the one thing the form MAY supply for a loaded run. Segment
        # potentials must never come from it -- they are recorded per-run and taking
        # them from the form mislabeled +0.700 V as +0.400 V. Geometry is different:
        # it is recorded nowhere in older data, so the form is the only place it can
        # come from, and the title says when it did.
        thickness_nm, area_cm2, film_where = self._film_geometry()
        from_form = film_where.startswith("the Parameters tab") and bool(area_cm2)
        volume = (area_cm2 * thickness_nm * 1e-7) if (area_cm2 and thickness_nm) else None

        try:
            curves = density_of_states(df[POTENTIAL_COL].to_numpy(float),
                                       df[CURRENT_COL].to_numpy(float),
                                       rate, volume_cm3=volume,
                                       v_min=self.dos_vmin.value(),
                                       v_max=self._seed_dos_vmax(
                                           df[POTENTIAL_COL].to_numpy(float)))
        except Exception as exc:  # noqa: BLE001 — a bad file must not kill the tab
            self.canvas.show_message(f"Could not compute a DOS:\n{exc}")
            return
        if not curves:
            self.canvas.show_message("The CV has no complete sweep to use.")
            return

        units = curves[0]["units"]
        # A Gaussian width is what the literature reports for a DOS -- around
        # 55-95 meV for a HOMO -- so fit each direction and put sigma on the legend.
        # See docs/manual.md for the references.
        plotted, dropped = [], 0
        for curve in curves:
            label = curve["direction"]
            # A Gaussian needs a PEAK. Where the sweep stops before the distribution
            # turns over there is only a rising edge, and the Gaussian rails against
            # the window reporting a width that describes nothing. An exponential
            # tail is what an edge supports, so both are tried and each is shown with
            # how well it actually describes the data.
            gauss = fit_gaussian_dos(curve["energy_ev"], curve["dos"])
            tail = fit_exponential_tail(curve["energy_ev"], curve["dos"])
            resolved = gauss["ok"] and not gauss.get("needs_review")

            if resolved:
                label += (f"   sigma = {gauss['sigma_mev']:.0f} +/- "
                          f"{gauss['sigma_sd_mev']:.0f} meV")
                # Both widths: as measured, and with the thermal smearing (~47 meV at
                # 298 K) fitted out. Which one a paper quotes is the scientist's call.
                if gauss.get("sigma_intrinsic_mev") is not None:
                    label += (f"\n    {gauss['sigma_intrinsic_mev']:.0f} +/- "
                              f"{gauss['sigma_intrinsic_sd_mev']:.0f} meV without kT "
                              f"broadening ({gauss['temperature_k']:.0f} K)")
            elif tail["ok"]:
                label += (f"   no peak in range; tail E0 = "
                          f"{abs(tail['e0_mev']):.0f} +/- {tail['e0_sd_mev']:.0f} meV"
                          f"  (R2 {tail['r_squared']:.2f})")
                if tail["r_squared"] < 0.9:
                    label += ("\n" + "\n".join(
                        "  ! " + line if i == 0 else "    " + line
                        for i, line in enumerate(textwrap.wrap(
                            "the tail is not straight in log g either (R2 below 0.9), "
                            "so neither a Gaussian nor a single exponential describes "
                            "this window", 46))))
            elif gauss.get("concern"):
                label += "\n" + "\n".join(
                    "  ! " + line if i == 0 else "    " + line
                    for i, line in enumerate(textwrap.wrap(gauss["concern"], 46)))

            plotted.append((curve["energy_ev"], curve["dos"], label))
            # Only draw a model the data actually supports.
            if resolved:
                plotted.append((gauss["energy"], gauss["curve"],
                                f"{curve['direction']} — Gaussian"))
            elif tail["ok"] and tail["r_squared"] >= 0.9:
                plotted.append((tail["energy"], tail["curve"],
                                f"{curve['direction']} — exp tail"))
            dropped += int(np.sum(np.asarray(curve["dos"], float) <= 0))

        # The two directions are each other's control: if the film keeps up with the
        # sweep they measure the same distribution. When they do not, say so loudly --
        # every sigma and E0 below is then describing a transient, not a DOS.
        equilibrium_ok, equilibrium_msg = dos_equilibrium_check(curves)
        if not equilibrium_ok:
            provenance_warning = "NOT AT EQUILIBRIUM: " + equilibrium_msg
        else:
            provenance_warning = ""

        # Log y is the convention: a DOS spans orders of magnitude and the Gaussian is
        # reported over about two of them, which a linear axis flattens away. Points at
        # or below zero cannot be drawn on it -- they are the sweep turnarounds, where
        # the current has not reversed yet -- so the count is stated rather than
        # silently lost.
        note = f"   ({dropped} non-positive point(s) not shown on the log axis)" \
            if dropped else ""
        # Provenance goes UNDER the axis, not into the title: three clauses of it ran
        # off both sides of the canvas.
        provenance = [f"last cycle, {rate * 1000:.1f} mV/s ({source})"]
        if not volume:
            provenance.append("no film volume — dQ/dV")
        if from_form:
            provenance.append("geometry from the Parameters tab")
        elif volume:
            provenance.append(f"film {thickness_nm:g} nm x {area_cm2:g} cm2 "
                              f"({film_where})")
        if dropped:
            provenance.append(f"{dropped} non-positive point(s) omitted (log axis)")

        # Unwrapped on purpose -- the canvas wraps it to its own width.
        footnote = " · ".join(provenance)
        if provenance_warning:
            footnote += "\n" + provenance_warning
        self.canvas.plot_multi_xy(
            plotted,
            # Two lines: with energy on Y this becomes the VERTICAL label, and on
            # one line it was taller than the axes and clipped at both ends.
            "E = −eV  (eV)\nmore negative = more oxidizing",
            units, logy=True, swap_axes=self.dos_energy_y.isChecked(),
            footnote=footnote, footnote_warn=bool(provenance_warning),
            title="Density of states  [under development]")

    def _plot_echem(self, label):
        """Show the segment's electrochemistry (I-vs-E for CV, I-vs-t for chrono).
        Echem files are written in Python mode; in External mode they come from the
        Gamry Framework + conversion, so a missing file is normal, not an error.
        Sets self._has_echem so Save Plots knows whether the echem panel holds a plot."""
        self._has_echem = False
        seg = self.win.segments_by_label.get(label)
        if seg is None or self.win.run_folder is None:
            self.echem_canvas.show_message("No echem data yet — run a sequence.")
            return
        path = echem_txt_path(self.win.run_folder, seg.data_type, seg.run_number)
        df = None
        if path is None or not path.exists():
            # No text file: an "HDF5 only" run, or a PITT, which is never text. The
            # same data is in the segment's .h5 group.
            h5 = h5_path(self.win.run_folder, seg.data_type)
            if h5.exists():
                df = read_segment_echem_h5(h5, seg.run_number, seg.data_type)
            if df is None:
                self.echem_canvas.show_message(
                    "No echem file for this segment.\n\n"
                    "Python mode saves echem data here;\n"
                    "External mode records it via Gamry Framework.")
                return
        # A PITT step swept for impedance shows its Nyquist plot.
        z = (read_impedance_h5(h5_path(self.win.run_folder, seg.data_type),
                               seg.run_number)
             if seg.data_type == DATA_TYPE_PITT else None)
        try:
            if z is not None:
                self.echem_canvas.show_nyquist(z, title=label)
            elif seg.data_type == DATA_TYPE_CV:
                self.echem_canvas.show_cv(read_cv(path) if df is None else df,
                                          title=self._segment_title(label))
            elif seg.data_type == DATA_TYPE_GITT and df is not None:
                self.echem_canvas.show_potential_vs_time(df, title=label)
            else:
                self.echem_canvas.show_chrono(read_chrono(path) if df is None else df,
                                              title=label)
            self._has_echem = True
        except Exception as exc:  # noqa: BLE001 — surface a bad/short file as a note, not a crash
            self.echem_canvas.show_message(f"Could not read echem file:\n{exc}")

    def on_open_folder(self):
        """Open the run folder in the OS file browser (Explorer / Finder)."""
        folder = self.win.run_folder
        if folder is None or not Path(folder).exists():
            QMessageBox.information(self, "No data folder",
                                   "No run folder yet — run a sequence or Load Run… first.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def on_convert_to_h5(self):
        """Rebuild this run's OWN .h5 files from its ascii.

        Distinct from the OECT export beside it, and the distinction matters: these
        are the archival files, complete; that one is a derived view shaped for a
        downstream pipeline.
        """
        folder = self.win.run_folder
        if folder is None or not Path(folder).exists():
            QMessageBox.information(
                self, "No run loaded",
                "Load a run first (Load Run…), or finish a run.")
            return
        try:
            from spec_echem.data import H5PY_AVAILABLE, H5PY_IMPORT_ERROR
            if not H5PY_AVAILABLE:
                QMessageBox.warning(
                    self, "h5py not available",
                    f"HDF5 output needs h5py, which is not importable here:\n\n"
                    f"{H5PY_IMPORT_ERROR}\n\n`pip install h5py` "
                    f"(32-bit SpecEchem32 must pin h5py==2.10.0).")
                return
            from spec_echem.h5_backfill import backfill_run
            result = backfill_run(folder)
        except Exception as exc:  # noqa: BLE001 — must not take the tab down
            QMessageBox.warning(self, "Conversion failed", str(exc))
            return
        if not result["segments"]:
            QMessageBox.information(self, "Nothing to convert",
                                    "No spec-echem spectra files found in this run.")
            return

        ratio = result["ascii_bytes"] / max(result["h5_bytes"], 1)
        box = QMessageBox(self)
        box.setWindowTitle("Converted")
        box.setText(f"{result['segments']} segment(s) written to:\n\n  {folder}\n\n  "
                    + "\n  ".join(p.name for p in result["files"]))
        box.setInformativeText(
            f"{result['ascii_bytes']/1e6:.1f} MB of ascii -> "
            f"{result['h5_bytes']/1e6:.1f} MB ({ratio:.1f}x). The text files are "
            f"unchanged.\n\nOne axis could not be recovered: the ascii wrote both "
            f"time columns identically, so the spectrometer's own clock was never "
            f"in it. The files record that rather than storing a wrong one.")
        open_btn = box.addButton("Open Folder", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Ok)
        box.exec_()
        if box.clickedButton() is open_btn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def on_export_oect(self):
        """Export the loaded run into the downstream layout.

        Says what it DROPS, not just that it succeeded: a file that looks like the
        data but is missing the counts, the dark and the reference is exactly the
        kind of thing that gets analysed a year later as though it were the record.
        """
        folder = self.win.run_folder
        if folder is None or not Path(folder).exists():
            QMessageBox.information(
                self, "No run loaded",
                "Load a run first (Load Run…), or finish a run.")
            return
        try:
            from spec_echem.oect_export import export_run
            written = export_run(folder)
        except Exception as exc:  # noqa: BLE001 — an export must not crash the tab
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        if not written:
            QMessageBox.information(
                self, "Nothing to export",
                "This run has no doping or dedoping .h5 files.\n\n"
                "Runs recorded before HDF5 output existed can be converted with "
                "examples/ascii_to_h5.py.")
            return
        # The FULL path, not "the oect/ subfolder": that phrasing sent the user
        # hunting for the files on 2026-09-29. A message about where something was
        # written has to be enough to find it.
        box = QMessageBox(self)
        box.setWindowTitle("Exported")
        box.setText("Written to:\n\n  " + str(written[0].parent) + "\n\n  "
                    + "\n  ".join(p.name for p in written))
        box.setInformativeText(
            "A DERIVED VIEW for the downstream pipeline — it drops the raw counts, "
            "the dark, the reference, the CV and pre-dedoping. The complete data "
            "stays in this run's own .h5 files.")
        open_btn = box.addButton("Open Folder", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Ok)
        box.exec_()
        if box.clickedButton() is open_btn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(written[0].parent)))

    def on_load_run(self):
        """Open a previously saved run folder and load its spectra + echem into the
        Results view — so past data can be reviewed without re-running a sequence.
        Reconstructs the absorbance matrices and segment map from the files on disk.
        """
        # Don't clobber a live run's in-memory results.
        if getattr(self.win.run_tab, "_worker", None) is not None:
            QMessageBox.information(self, "Run in progress",
                "A sequence is running — wait for it to finish before loading a past run.")
            return

        start = str(self.win.run_folder) if self.win.run_folder else self._default_start_dir()
        folder = QFileDialog.getExistingDirectory(self, "Open a previous run folder", start)
        if not folder:
            return

        segs, source = self._discover(folder)
        if not segs:
            QMessageBox.warning(self, "No run data",
                "No spectra files found there.\n\n"
                "Choose a run folder containing CVspectra.txt / spectra(N).txt / etc.")
            return

        # A big folder takes seconds per segment and the window simply froze, with no
        # way to tell a slow load from a hung one. The requirement was a progress window
        # that becomes the "X segments loaded" box.
        # Release the PREVIOUS run before reading the next. Building the new one
        # alongside the old doubled peak memory, and on the 32-bit SpecEchem32 env
        # that is fatal: the user hit "Unable to allocate 40.6 MiB" on every segment of a
        # second load. The cost is that a cancelled or failed load now leaves nothing
        # loaded instead of the previous run -- which is the right trade when the
        # alternative is not being able to load at all.
        self._release_loaded_run()

        progress = QProgressDialog("Reading run…", "Cancel", 0, len(segs), self)
        progress.setWindowTitle("Loading run")
        # Windows puts a "?" context-help button in the title bar by default, which
        # reads as an unanswered question rather than a control.
        progress.setWindowFlags(progress.windowFlags()
                                & ~Qt.WindowContextHelpButtonHint)
        progress.setWindowModality(Qt.WindowModal)
        # 250 ms, not 0: a one-segment folder loads in 0.2 s and a dialog that
        # flashes up and vanishes is worse than none. Qt only shows it if the load
        # outlasts this. MEASURED: 0.20 s per segment, 2.6 s for a 13-segment run.
        progress.setMinimumDuration(250)
        progress.setValue(0)

        def tick(done, total, name):
            progress.setLabelText(f"Reading {name}\n({done} of {total})")
            progress.setValue(done)
            QApplication.processEvents()   # modal, so this cannot re-enter the load
            return not progress.wasCanceled()

        results, segments_by_label, errors, cancelled = self._read_segments(segs, tick)
        progress.close()

        if cancelled:
            self._release_loaded_run()
            QMessageBox.information(
                self, "Load canceled",
                f"Stopped after {len(results)} of {len(segs)} segment(s).\n\n"
                "Nothing is loaded now — the previous run was released first to "
                "make room. Load again when ready.")
            return

        if not results:
            QMessageBox.warning(self, "Could not read run",
                                "\n".join(errors) or "No readable spectra files.")
            return

        self.win.results = results
        self.win.segments_by_label = segments_by_label
        self.win.run_folder = Path(folder)
        self.win.set_dataset(folder, "Loaded")
        self.win.loaded_run_settings = _read_run_settings(Path(folder))
        self.win._potential_cache.clear()
        # A NOTE, not a skip: nothing failed to load. Filing it under "Skipped:"
        # made a complete 13-of-13 load look like something had gone wrong.
        notes = []
        if source == "HDF5":
            notes.append("read from the .h5 files (smaller and faster; the text "
                         "files are unchanged)")
        if not self.win.loaded_run_settings:
            notes.append("no run metadata — potentials come from the echem files "
                         "where present, and are otherwise unlabeled")
        self.refresh_segments()
        self.win.analysis_tab.refresh_segments()

        msg = f"Loaded {len(results)} segment(s) from:\n{folder}"
        if errors:
            msg += "\n\nSkipped:\n" + "\n".join(errors)
        if notes:
            msg += "\n\nNote:\n" + "\n".join(notes)
        QMessageBox.information(self, "Run loaded", msg)

    def _seed_dos_vmax(self, potential):
        """The DOS upper bound, filled from the sweep unless the user set it.

        Rounded UP to the box's 1 mV: +0.699498 V shown as 0.699 would cut the
        vertex off the curve. A value still equal to the last one filled in is taken
        as untouched and refilled for the new CV; anything else was typed, and kept.
        """
        import math
        current = round(self.dos_vmax.value(), 3)
        if self._dos_vmax_seeded is None or current == self._dos_vmax_seeded:
            top = math.ceil(float(np.nanmax(potential)) * 1000.0) / 1000.0
            self.dos_vmax.blockSignals(True)
            self.dos_vmax.setValue(top)
            self.dos_vmax.blockSignals(False)
            self._dos_vmax_seeded = round(self.dos_vmax.value(), 3)
        return self.dos_vmax.value()

    def _release_loaded_run(self):
        """Drop every reference to the loaded run, so its memory can be reclaimed.

        The plots hold the arrays too -- clearing the dicts alone leaves the figures
        pinning the previous run's data, which on a 32-bit build is most of what runs
        the process out of address space.
        """
        import gc
        self.win.results = {}
        self.win.segments_by_label = {}
        self.win.loaded_run_settings = None
        self.win._potential_cache.clear()
        self.canvas.show_message("No run loaded.")
        self.echem_canvas.show_message("No run loaded.")
        self.win.analysis_tab.reset_for_new_run()
        self.win.band_tab.reset_for_new_run()
        self.refresh_segments()
        self.win.analysis_tab.refresh_segments()
        gc.collect()

    def _discover(self, folder):
        """([(label, type, run, path)], "HDF5" | "text") for a run folder.

        Prefers whichever the data_format setting asks for, but ALWAYS falls back to
        what is actually there: a 2025 run has no .h5 whatever the setting says, and
        a folder written under "HDF5 only" has no text. A preference that could stop
        a folder opening would be a worse bug than the one it prevents.
        """
        prefer_h5 = self.win.settings.get("data_format", "h5+ascii") != "ascii"
        by_h5 = discover_run_h5(folder)
        by_text = discover_run_segments(folder)
        if prefer_h5 and by_h5:
            return by_h5, "HDF5"
        if by_text:
            # A PITT or GITT is written to HDF5 ONLY, so a text-first load would
            # drop it without a word. Its steps come from the .h5 whichever won.
            pitt = [seg for seg in by_h5 if seg[1] in (DATA_TYPE_PITT, DATA_TYPE_GITT)]
            merged = sorted(by_text + pitt, key=lambda seg: segment_sort_key(seg[1],
                                                                              seg[2]))
            return merged, "text"
        # Asked for text, and there is none -- take the .h5 rather than refuse.
        return (by_h5, "HDF5") if by_h5 else ([], "text")

    def _read_segments(self, segs, on_progress=None):
        """Read every segment's absorbance, reporting progress.

        Split out of on_load_run so it can be tested without driving a modal dialog.
        `on_progress(done, total, name)` returns False to stop; a stopped load leaves
        the window untouched rather than half-populated.
        """
        results, segments_by_label, errors = {}, {}, []
        total = len(segs)
        for i, (label, data_type, run_number, path) in enumerate(segs):
            if on_progress is not None and not on_progress(i, total, path.name):
                return results, segments_by_label, errors, True
            try:
                # One .h5 holds every cycle of its type, so the run number picks the
                # group; an ascii file IS one segment and ignores it.
                results[label] = (read_segment_h5(path, run_number)
                                  if path.suffix == ".h5"
                                  else read_spectra_absorbance(path))
            except Exception as exc:  # noqa: BLE001 — skip a bad file, report it, keep the rest
                errors.append(f"{path.name}: {exc}")
                continue
            segments_by_label[label] = Segment(
                label=label, data_type=data_type, run_number=run_number,
                num_points=0, delta_time=0.0, trigger=False)
        if on_progress is not None:
            on_progress(total, total, "done")
        return results, segments_by_label, errors, False

    def _default_start_dir(self):
        """Where the Load Run… dialog opens — the configured data root if we can
        read it, else the dialog's default."""
        try:
            return self.win.parameters_tab._widgets["data_root"].text() or ""
        except Exception:  # noqa: BLE001 — best-effort convenience only
            return ""


def _read_run_settings(folder):
    """The settings a run was performed with, from its metadata JSON.

    Returns {} when there is none (older runs, or a folder assembled by hand). The
    caller must NOT fall back to the live Parameters tab: the 2026-07-09 run was taken at
    0.3/0.5/0.7 V and the current defaults give 0.2/0.3/0.4, so every graph title read
    "+0.400 V" for a segment held at +0.700 V.
    """
    import json
    try:
        path = folder / f"{folder.name}_metadata.json"
        if not path.exists():
            return {}
        return json.loads(path.read_text()).get("settings") or {}
    except Exception:  # noqa: BLE001 — a damaged metadata file must not block review
        return {}
