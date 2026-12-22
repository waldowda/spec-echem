"""The Analysis CV tab (Phase 3, 2026-12-10): the CV's density of states.

Moved here from the Data tab, where it was one of the Optical views. Added with the
move:
  - a log/linear DOS axis (log stays the default: a DOS spans orders of magnitude
    and a Gaussian is a parabola there; linear shows the shape near the peak and
    keeps the non-positive points the log axis drops);
  - the scan-rate series: Add run... puts other runs' CVs on the same plot. At
    quasi-equilibrium i/v collapses onto one curve whatever the rate, which is the
    only real test that a CV DOS is a DOS;
  - the PITT's g(E) as points beside the CV's when a run has a PITT (requested
    2026-12-10): the same quantity from a staircase, each step closer to
    equilibrium than a sweep.

The film size is the film bar's (top of Analysis), for every run: added runs are
taken to be the same film, as on the Film tab.
"""
import math
import pathlib
import textwrap

import numpy as np
from qtpy.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox,
                            QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget)

from spec_echem import cv_optics, cv_run
from spec_echem.analysis import (density_of_states, dos_equilibrium_check,
                                 fit_exponential_tail, fit_gaussian_dos)
from spec_echem.data import DATA_TYPE_CV, DATA_TYPE_PITT, h5_path
from spec_echem.pitt import ROLE_FORWARD, ROLE_RETURN
from gui.widgets import folder_dialog
from gui.widgets.figure_dialog import EXPORT_LABEL, EXPORT_TIP, open_figure_dialog
from gui.widgets.plot_canvas import MplCanvas
from gui.styles import (CV_LINESTYLE, FALLING, MODEL_COLORS, NOT_VALIDATED,
                        NOT_VALIDATED_TIP, RISING, cycle_color)

# A scan-rate series: one color per run, the direction by line style (solid
# oxidizing, dashed reducing). Not red or blue, which mean direction elsewhere.
SERIES_COLORS = tuple(MODEL_COLORS.values())

VIEWS = (("Density of states (i/v)", "dos"),
         ("Absorbance vs potential", "a_e"),
         ("dA/dE vs potential (optical DOS)", "dade"))


def _note_lines(text, first="  ! "):
    return "\n".join((first if i == 0 else "    ") + line
                     for i, line in enumerate(textwrap.wrap(text, 46)))


class CvPanel(QWidget):
    """One run's CV DOS, or several runs' as a scan-rate series, with the PITT's."""

    def __init__(self, analysis_tab):
        super().__init__(analysis_tab)
        self.tab = analysis_tab
        self.win = analysis_tab.win
        self.extra_runs = []              # folders added with Add run...
        self._stale = True
        self._pitt_cache = {}             # folder -> (key, results)
        self._notes = []
        self._vmax_seeded = None
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Plot:"))
        self.view_combo = QComboBox(self)
        for text, key in VIEWS:
            self.view_combo.addItem(text, key)
        self.view_combo.setToolTip(
            "Density of states: i/v, the electrical DOS, from the last cycle.\n"
            "Absorbance vs potential: one band's A against E, every cycle.\n"
            "dA/dE: the optical DOS. Only what the film absorbs counts, so the\n"
            "double-layer and side currents in i/v are not in it.\n\n"
            + NOT_VALIDATED_TIP["dos"])
        top.addWidget(self.view_combo)
        # The optics views' controls, shown only on those views.
        self.optics_row = QWidget(self)
        orow = QHBoxLayout(self.optics_row)
        orow.setContentsMargins(0, 0, 0, 0)
        orow.addWidget(QLabel("Band:"))
        self.band_combo = QComboBox(self)
        self.band_combo.addItem("polaron (rises)", "polaron")
        self.band_combo.addItem("π–π* (bleaches)", "bleach")
        orow.addWidget(self.band_combo)
        self.wl_spin = QDoubleSpinBox(self)
        self.wl_spin.setRange(200.0, 1700.0)
        self.wl_spin.setDecimals(0)
        self.wl_spin.setSuffix(" nm")
        self.wl_spin.setValue(800.0)
        orow.addWidget(self.wl_spin)
        self.wl_auto = QCheckBox("auto", self)
        self.wl_auto.setChecked(True)
        self.wl_auto.setToolTip(
            "The wavelength that rises most (polaron) or falls most (π–π*) between\n"
            "the spectrum at the lowest potential and the one at the highest.\n"
            "Typing a wavelength turns auto off.")
        orow.addWidget(self.wl_auto)
        self.smooth_label = QLabel("dA/dE over:", self)
        orow.addWidget(self.smooth_label)
        self.smooth_spin = QDoubleSpinBox(self)
        self.smooth_spin.setRange(5.0, 200.0)
        self.smooth_spin.setDecimals(0)
        self.smooth_spin.setSingleStep(5.0)
        self.smooth_spin.setSuffix(" mV")
        self.smooth_spin.setValue(cv_optics.DEFAULT_SMOOTH_MV)
        self.smooth_spin.setToolTip(
            "dA/dE at each point is the slope of a straight line through A over this\n"
            "window of potential: wider is smoother, and blurs features narrower\n"
            "than the window.")
        orow.addWidget(self.smooth_spin)
        top.addWidget(self.optics_row)
        top.addStretch()
        layout.addLayout(top)

        self.dos_row = QWidget(self)
        row = QHBoxLayout(self.dos_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("DOS range:"))
        # Outside the doping range the current is double-layer charging, not the
        # distribution being measured -- on one CV, 42% of every curve sat below
        # 0 V. Both directions get the SAME window so they stay comparable.
        self.vmin = QDoubleSpinBox(self)
        self.vmin.setRange(-10.0, 10.0)
        self.vmin.setDecimals(3)
        self.vmin.setSingleStep(0.05)
        self.vmin.setSuffix(" V")
        self.vmin.setValue(-0.5)
        self.vmin.setToolTip(
            "Lowest potential included — applied to BOTH directions, so the two stay\n"
            "comparable. Below the doping onset the current is capacitive, but cutting\n"
            "at 0 V truncates the reducing distribution while leaving the oxidizing one\n"
            "untouched, so the default reaches into the dedoping region equally.")
        self.vmax = QDoubleSpinBox(self)
        self.vmax.setRange(-10.0, 10.0)
        self.vmax.setDecimals(3)
        self.vmax.setSingleStep(0.05)
        self.vmax.setSuffix(" V")
        # Filled with the CV's own maximum (a number, not "sweep max"), refilled for
        # each new CV unless the user has changed it (see seed_vmax).
        self.vmax.setValue(0.7)
        self.vmax.setToolTip("Highest potential included, both directions. Filled with\n"
                             "the sweep's own maximum unless you type a value.")
        row.addWidget(self.vmin)
        row.addWidget(QLabel("to"))
        row.addWidget(self.vmax)
        row.addSpacing(12)
        row.addWidget(QLabel("DOS axis:"))
        self.scale_combo = QComboBox(self)
        self.scale_combo.addItem("log", "log")
        self.scale_combo.addItem("linear", "linear")
        self.scale_combo.setToolTip(
            "Log is the convention: a DOS spans orders of magnitude and a Gaussian\n"
            "is a parabola on it. Linear shows the shape near the peak and keeps the\n"
            "non-positive points (the sweep turnarounds) that a log axis cannot draw.")
        row.addWidget(self.scale_combo)
        self.energy_y = QCheckBox("energy on Y", self)
        self.energy_y.setToolTip(
            "Energy vertical, DOS horizontal — the solid-state convention, for\n"
            "reading the DOS against a band or energy-level diagram.\n"
            "Unchecked gives energy horizontal, as the electrochemical DOS papers\n"
            "plot it. Same data either way; it is a transpose.")
        row.addWidget(self.energy_y)
        self.pitt_check = QCheckBox("PITT", self)
        self.pitt_check.setChecked(True)
        self.pitt_check.setToolTip(
            "Each PITT step's g(E) = dQ/dE / (e V) as a point (with the extrapolated\n"
            "head when there is one), for any run here that has a PITT: the same\n"
            "quantity from a staircase. Hollow: the return leg.")
        row.addWidget(self.pitt_check)
        row.addStretch()
        layout.addWidget(self.dos_row)

        runs = QHBoxLayout()
        self.add_btn = QPushButton("Add run…", self)
        self.add_btn.setToolTip(
            "Add another run's CV on the same film: a scan-rate series. At\n"
            "quasi-equilibrium i/v collapses onto one curve whatever the rate.\n"
            "Its PITT, if it has one, is added too. The film bar's film size is used.")
        self.add_btn.clicked.connect(self.on_add_run)
        runs.addWidget(self.add_btn)
        self.clear_btn = QPushButton("Clear added", self)
        self.clear_btn.clicked.connect(self.on_clear)
        runs.addWidget(self.clear_btn)
        self.runs_label = QLabel("", self)
        self.runs_label.setWordWrap(True)
        runs.addWidget(self.runs_label, stretch=1)
        layout.addLayout(runs)

        self.canvas = MplCanvas(self, xlabel="E = −eV  (eV)", ylabel="DOS")
        layout.addWidget(self.canvas, stretch=1)
        buttons = QHBoxLayout()
        self.cursor_check = QCheckBox("Cursor (read x, y)", self)
        self.cursor_check.toggled.connect(self.canvas.set_readout)
        buttons.addWidget(self.cursor_check)
        # Both on by default; off is for a clean figure. What they show stays in
        # the exported CSV's header either way.
        self.fits_check = QCheckBox("Fit curves", self)
        self.fits_check.setChecked(True)
        self.fits_check.setToolTip(
            "Draw the Gaussian (or exponential-tail) model through each direction.\n"
            "The fitted widths stay in the legend. A scan-rate series never draws\n"
            "the models.")
        buttons.addWidget(self.fits_check)
        self.footnote_check = QCheckBox("Footnote", self)
        self.footnote_check.setChecked(True)
        self.footnote_check.setToolTip(
            "The text under the plot: scan rate, film size, what the markers mean,\n"
            "and any NOT AT EQUILIBRIUM warning. Off, a warning moves to the line\n"
            "above the plot, so it is still on screen.")
        buttons.addWidget(self.footnote_check)
        buttons.addStretch()
        export = QPushButton(EXPORT_LABEL, self)
        export.setToolTip(EXPORT_TIP)
        export.clicked.connect(
            lambda: open_figure_dialog(self, self.canvas, self.win,
                                       self._export_name(),
                                       "Export " + self.view_combo.currentText(),
                                       context=lambda: list(self._notes)))
        buttons.addWidget(export)
        layout.addLayout(buttons)

        for w in (self.vmin, self.vmax):
            w.valueChanged.connect(self.refresh)
        self.scale_combo.currentIndexChanged.connect(self.refresh)
        self.energy_y.toggled.connect(self.refresh)
        self.pitt_check.toggled.connect(self.refresh)
        self.fits_check.toggled.connect(self.refresh)
        self.footnote_check.toggled.connect(self.refresh)
        self.view_combo.currentIndexChanged.connect(self.refresh)
        self.band_combo.currentIndexChanged.connect(self.refresh)
        self.wl_auto.toggled.connect(self.refresh)
        self.wl_spin.valueChanged.connect(self._on_wl_edited)
        self.smooth_spin.valueChanged.connect(self.refresh)
        self._sync_controls()
        self.canvas.show_message("Load a run with a CV, or add runs.")

    def _sync_controls(self):
        view = self.view_combo.currentData()
        self.dos_row.setVisible(view == "dos")
        self.fits_check.setVisible(view == "dos")
        self.optics_row.setVisible(view != "dos")
        self.smooth_label.setVisible(view == "dade")
        self.smooth_spin.setVisible(view == "dade")

    def _on_wl_edited(self, *_):
        """A typed wavelength is a choice, so auto goes off."""
        self.wl_auto.blockSignals(True)
        self.wl_auto.setChecked(False)
        self.wl_auto.blockSignals(False)
        self.refresh()

    # --- when to redraw ------------------------------------------------------

    def request_refresh(self):
        if self.isVisible():
            self.refresh()
        else:
            self._stale = True

    def showEvent(self, event):
        super().showEvent(event)
        if self._stale:
            self.refresh()

    # --- data ----------------------------------------------------------------

    def folders(self):
        out = []
        folder = getattr(self.win, "run_folder", None)
        if folder is not None:
            out.append(pathlib.Path(folder))
        for extra in self.extra_runs:
            if extra not in out:
                out.append(extra)
        return out

    def _loaded_cv(self):
        """The loaded run's CV, using its spectra (already in memory) for the
        duration and the run's recorded settings for the fallback rate."""
        folder = getattr(self.win, "run_folder", None)
        if folder is None:
            return None
        seg_label = next((label for label, seg in self.win.segments_by_label.items()
                          if seg.data_type == DATA_TYPE_CV), None)
        duration = None
        absorb = self.win.results.get(seg_label) if seg_label else None
        if absorb is not None and not absorb.empty:
            times = np.asarray(absorb.columns.values, dtype=float)
            duration = float(times.max() - times.min()) if times.size else None
        return cv_run.load_cv(folder, duration_s=duration,
                              settings=self.win.label_settings() or {})

    def _film(self):
        """(thickness_nm, area_cm2, where), the film bar's."""
        try:
            thickness, area, _ut, _ua, where = self.tab.film_bar.film()
        except Exception:  # noqa: BLE001 -- no film size is a state, not a crash
            return 0.0, 0.0, "not set"
        return float(thickness or 0.0), float(area or 0.0), where

    def _pitt(self, folder, thickness, area):
        """The folder's PITT results, cached on the file's mtime and the film."""
        from spec_echem import pitt_analysis as pa
        path = pathlib.Path(h5_path(folder, DATA_TYPE_PITT))
        if not path.exists():
            return []
        key = (path.stat().st_mtime, thickness, area)
        cached = self._pitt_cache.get(folder)
        if cached is None or cached[0] != key:
            try:
                res = pa.analyse_staircase(path, area_cm2=area or None,
                                           thickness_nm=thickness or None,
                                           impedance=False)
            except (OSError, KeyError, ValueError):
                res = []
            cached = (key, res)
            self._pitt_cache[folder] = cached
        return cached[1]

    def seed_vmax(self, potential):
        """The upper bound, filled from the sweep unless the user set it.

        Rounded UP to the box's 1 mV: +0.699498 V shown as 0.699 would cut the
        vertex off the curve. A value still equal to the last one filled in is taken
        as untouched and refilled for the new CV; anything else was typed, and kept.
        """
        current = round(self.vmax.value(), 3)
        if self._vmax_seeded is None or current == self._vmax_seeded:
            top = math.ceil(float(np.nanmax(potential)) * 1000.0) / 1000.0
            self.vmax.blockSignals(True)
            self.vmax.setValue(top)
            self.vmax.blockSignals(False)
            self._vmax_seeded = round(self.vmax.value(), 3)
        return self.vmax.value()

    # --- drawing -------------------------------------------------------------

    def refresh(self, *_):
        self._stale = False
        self._sync_controls()
        if self.view_combo.currentData() != "dos":
            self._draw_optics()
            return
        loaded = getattr(self.win, "run_folder", None)
        cvs, missing = [], []
        for folder in self.folders():
            try:
                cv = (self._loaded_cv() if loaded is not None
                      and folder == pathlib.Path(loaded) else cv_run.load_cv(folder))
            except Exception as exc:  # noqa: BLE001 -- a bad file must not kill the tab
                missing.append(f"{folder.name}: could not read the CV ({exc})")
                continue
            if cv is None:
                missing.append(f"{folder.name}: no CV")
            elif cv["rate"] is None:
                missing.append(f"{folder.name}: no scan rate (no spectra times, no "
                               "recorded cv_scan_rate)")
            else:
                cvs.append(cv)
        self.runs_label.setText("; ".join(missing))
        if not cvs:
            self._notes = list(missing)
            self.canvas.show_message(
                "Density of states is computed from a CV sweep.\n"
                + ("\n".join(missing) if missing else "Load a run with a CV."))
            return

        thickness, area, film_where = self._film()
        from_form = film_where.startswith("the Parameters tab") and bool(area)
        volume = (area * thickness * 1e-7) if (area and thickness) else None
        v_max = self.seed_vmax(np.concatenate([cv["potential"] for cv in cvs]))
        v_min = self.vmin.value()
        logy = self.scale_combo.currentData() == "log"
        series = len(cvs) > 1

        plotted, dropped, warnings, rates, partials = [], 0, [], [], []
        units = None
        for n, cv in enumerate(cvs):
            try:
                curves = density_of_states(cv["potential"], cv["current"], cv["rate"],
                                           volume_cm3=volume, v_min=v_min, v_max=v_max)
            except Exception as exc:  # noqa: BLE001
                missing.append(f"{cv['run']}: could not compute a DOS ({exc})")
                continue
            if not curves:
                missing.append(f"{cv['run']}: no complete sweep")
                continue
            units = curves[0]["units"]
            rate_text = f"{cv['rate'] * 1000:.1f} mV/s ({cv['rate_source']})"
            rates.append(f"{cv['run']}: {rate_text}" if series else rate_text)
            for curve in curves:
                if curve.get("partial"):
                    a, b = curve["v_span"]
                    partials.append(
                        (f"{cv['run']}: " if series else "")
                        + f"{curve['direction'].split(' ')[0]} sweep is partial, "
                        f"{a:+.2f} to {b:+.2f} V only (no full sweep that way)")
                style = None
                if series:
                    style = {"color": SERIES_COLORS[n % len(SERIES_COLORS)],
                             "linestyle": ("--" if curve["direction"].startswith(
                                 "reducing") else "-")}
                plotted += self._curve_items(curve, cv, series, style)
                if logy:
                    dropped += int(np.sum(np.asarray(curve["dos"], float) <= 0))
            # The two directions are each other's control: if the film keeps up
            # with the sweep they measure the same distribution.
            ok, msg = dos_equilibrium_check(curves)
            if not ok:
                warnings.append(("NOT AT EQUILIBRIUM" + (f" ({cv['run']})" if series
                                                         else "") + ": " + msg))
        if not plotted:
            self._notes = list(missing)
            self.canvas.show_message("\n".join(missing) or "Nothing to draw.")
            return

        pitt_runs = []
        if self.pitt_check.isChecked():
            for folder in self.folders():
                items = self._pitt_items(folder, thickness, area, v_min, v_max,
                                         series or len(self.folders()) > 1)
                if items:
                    plotted += items
                    pitt_runs.append(folder.name)

        # Provenance under the axis, not in the title.
        provenance = ["last cycle, " + "; ".join(rates)]
        if not volume:
            provenance.append("no film volume — dQ/dV")
        elif from_form:
            provenance.append("geometry from the Parameters tab")
        else:
            provenance.append(f"film {thickness:g} nm x {area:g} cm2 ({film_where})")
        if series:
            provenance.append("same film assumed for every run; solid oxidizing, "
                              "dashed reducing; at quasi-equilibrium the rates "
                              "collapse onto one curve")
        if pitt_runs:
            provenance.append("squares: PITT dQ/dE per step (with the head), at the "
                              "step's midpoint; hollow = return")
        kinds = [kind for kind in ("Gaussian", "exp tail")
                 if any(p[2].endswith("— " + kind) for p in plotted)]
        if kinds:
            provenance.append("dotted: the fit (" + ", ".join(kinds) + ")")
        if any("without kT" in p[2] for p in plotted):
            provenance.append("without kT: the width with thermal broadening "
                              "(298 K) fitted out")
        provenance += partials
        if dropped:
            provenance.append(f"{dropped} non-positive point(s) omitted (log axis)")
        footnote = NOT_VALIDATED["dos"] + "\n" + " · ".join(provenance)
        if warnings:
            footnote += "\n" + "\n".join(warnings)
        self._notes = [NOT_VALIDATED["dos"]] + provenance + warnings + missing
        if not self.footnote_check.isChecked():
            footnote = ""
            missing = warnings + missing      # never off the screen altogether
        self.runs_label.setText("; ".join(missing))
        # One run: its swept range and the rate the DOS was computed with, on a
        # second line as on the CV titles (requested 2026-12-21). A series names
        # each run's rate in the legend instead.
        sweep = ""
        if not series:
            cv = cvs[0]
            v = np.asarray(cv["potential"], float)
            v = v[np.isfinite(v)]
            if v.size:
                sweep = (f"\n{v.min():+.3f} to {v.max():+.3f} V, "
                         f"{round(cv['rate'] * 1000, 1):g} mV/s")
        self.canvas.plot_multi_xy(
            plotted,
            # Two lines: with energy on Y this becomes the VERTICAL label, and on
            # one line it was taller than the axes and clipped at both ends.
            "E = −eV  (eV)\nmore negative = more oxidizing",
            units, logy=logy, swap_axes=self.energy_y.isChecked(),
            footnote=footnote, footnote_warn=bool(warnings),
            title="Density of states" + sweep)

    def _curve_items(self, curve, cv, series, style=None):
        """One sweep direction: its data, labelled with the fit the data supports,
        and (one run only) the model curve. In a series the model curves are left
        out, or the plot is mostly models; each label still carries its width."""
        direction = curve["direction"]
        label = (f"{cv['rate'] * 1000:.0f} mV/s, {direction}" if series else direction)
        if curve.get("partial"):
            a, b = curve["v_span"]
            label += f"  [partial: {a:+.2f} to {b:+.2f} V]"
        # A Gaussian needs a PEAK. Where the sweep stops before the distribution
        # turns over there is only a rising edge, and the Gaussian rails against the
        # window; an exponential tail is what an edge supports, so both are tried.
        gauss = fit_gaussian_dos(curve["energy_ev"], curve["dos"])
        tail = fit_exponential_tail(curve["energy_ev"], curve["dos"])
        resolved = gauss["ok"] and not gauss.get("needs_review")
        if resolved:
            label += (f": sigma = {gauss['sigma_mev']:.0f} +/- "
                      f"{gauss['sigma_sd_mev']:.0f} meV")
            # Both widths: as measured, and with the thermal smearing (~47 meV at
            # 298 K) fitted out. Which one a paper quotes is the scientist's call.
            if gauss.get("sigma_intrinsic_mev") is not None:
                label += (f" ({gauss['sigma_intrinsic_mev']:.0f} +/- "
                          f"{gauss['sigma_intrinsic_sd_mev']:.0f} without kT)")
        elif tail["ok"]:
            label += (f"   no peak in range; tail E0 = "
                      f"{abs(tail['e0_mev']):.0f} +/- {tail['e0_sd_mev']:.0f} meV"
                      f"  (R2 {tail['r_squared']:.2f})")
            if tail["r_squared"] < 0.9:
                label += "\n" + _note_lines(
                    "the tail is not straight in log g either (R2 below 0.9), so "
                    "neither a Gaussian nor a single exponential describes this window")
        elif gauss.get("concern"):
            label += "\n" + _note_lines(gauss["concern"])
        # One run: colored by direction as everywhere else, and its model curve is
        # the same color, dotted, so the pair needs one legend entry (2026-12-22: four
        # entries covered the data).
        style = style or {"color": (FALLING if direction.startswith("reducing")
                                    else RISING)["color"]}
        items = [(curve["energy_ev"], curve["dos"], label, style)]
        model_style = dict(style, linestyle=":", lw=1.4)
        if not series and self.fits_check.isChecked():
            # Only draw a model the data actually supports.
            if resolved:
                items.append((gauss["energy"], gauss["curve"],
                              f"_{direction} — Gaussian", model_style))
            elif tail["ok"] and tail["r_squared"] >= 0.9:
                items.append((tail["energy"], tail["curve"],
                              f"_{direction} — exp tail", model_style))
        return items

    def _pitt_items(self, folder, thickness, area, v_min, v_max, name_run):
        """The folder's PITT steps as points: g(E) with a film volume, else dQ/dE
        (C/V, the CV's own fallback unit). The head is included when there is one,
        as on the Film tab."""
        out = []
        results = self._pitt(folder, thickness, area)
        for role, legend in ((ROLE_FORWARD, "PITT"), (ROLE_RETURN, "PITT return")):
            xs, ys = [], []
            for r in results:
                if r.role != role or r.e_mid is None:
                    continue
                if not (v_min <= r.e_mid <= v_max):
                    continue
                if r.g is not None:
                    y = r.g_head if r.g_head is not None else r.g
                else:
                    y = r.c_head if r.c_head is not None else r.c
                if y is None:
                    continue
                xs.append(-r.e_mid)
                ys.append(y)
            if not xs:
                continue
            style = {"marker": "s", "linestyle": "none", "ms": 6, "color": "0.2"}
            if role == ROLE_RETURN:
                style["mfc"] = "none"
            label = f"{legend}, {folder.name}" if name_run else legend
            out.append((xs, ys, label, style))
        return out

    def _export_name(self):
        """The export's file name. The optics views carry their wavelength, so two
        bands saved from one run do not overwrite each other (requested 2026-12-14)."""
        view = self.view_combo.currentData()
        name = "cv_" + view
        if view in ("a_e", "dade"):
            name += f"_{self.wl_spin.value():.0f}nm"
        return name

    def _draw_optics(self):
        """A(E) or dA/dE for the loaded run's CV at one band, a colour per cycle,
        solid oxidizing and dashed reducing (as on the DOS)."""
        view = self.view_combo.currentData()
        band = self.band_combo.currentData()
        seg_label = next((label for label, seg in self.win.segments_by_label.items()
                          if seg.data_type == DATA_TYPE_CV), None)
        absorb = self.win.results.get(seg_label) if seg_label else None
        try:
            cv = self._loaded_cv()
        except Exception as exc:  # noqa: BLE001 -- a bad file must not kill the tab
            cv, why = None, f"could not read the CV ({exc})"
        else:
            why = "no CV in the loaded run"
        if cv is not None and cv["rate"] is None:
            cv, why = None, "no scan rate"
        if cv is None or absorb is None or absorb.empty or absorb.shape[1] < 3:
            if cv is not None:
                why = "no CV spectra"
            self._notes = [why]
            self.canvas.show_message(
                "Absorbance against potential needs the loaded run's CV and its "
                f"spectra.\n{why}.")
            return
        chosen = None if self.wl_auto.isChecked() else {band: self.wl_spin.value()}
        res = cv_optics.cv_optics(
            absorb.values, absorb.index.values, absorb.columns.values.astype(float),
            cv["potential"], cv["rate"], chosen_wl=chosen,
            smooth_mv=self.smooth_spin.value())
        if band not in res["bands"]:
            self._notes = ["no wavelength found for this band"]
            self.canvas.show_message("No wavelength changes enough to follow this "
                                     "band. Untick auto and type one.")
            return
        wl = res["bands"][band]
        if self.wl_auto.isChecked():
            self.wl_spin.blockSignals(True)
            self.wl_spin.setValue(wl)
            self.wl_spin.blockSignals(False)
        key = "a" if view == "a_e" else "dadE"
        items = []
        mine = [c for c in res["curves"] if c["band"] == band]
        # One legend entry per cycle, on a SOLID (oxidizing) sweep where the cycle
        # has one, so the legend shows colour only and the line style keeps meaning
        # direction. A CV that starts by reducing would otherwise label it dashed.
        keyed = {}
        for k, c in enumerate(mine):
            if c["cycle"] not in keyed or (c["direction"] == "oxidizing" and
                                           mine[keyed[c["cycle"]]]["direction"]
                                           != "oxidizing"):
                keyed[c["cycle"]] = k
        for k, c in enumerate(mine):
            label = f"cycle {c['cycle']}"
            if keyed[c["cycle"]] != k:
                label = "_" + label
            items.append((c["e"], c[key], label,
                          {"color": cycle_color(c["cycle"]),
                           "linestyle": CV_LINESTYLE[c["direction"]]}))
        name = "polaron" if band == "polaron" else "π–π*"
        # A typed wavelength is reported as typed, with no band: the Band box only
        # steers the auto pick, and 495 nm read "polaron (chosen)" (2026-12-14).
        notes = [f"{wl:.0f} nm, {name} (auto: largest "
                 + ("rise" if band == "polaron" else "fall")
                 + " between the lowest- and highest-potential spectra)"
                 if self.wl_auto.isChecked() else f"{wl:.0f} nm (typed)",
                 "solid oxidizing, dashed reducing",
                 "colour: cycle (fixed per cycle number)",
                 f"each spectrum's E from the path swept at {cv['rate'] * 1000:.1f} "
                 f"mV/s ({cv['rate_source']})"]
        if view == "dade":
            notes.append(f"dA/dE: straight-line slope over {self.smooth_spin.value():.0f}"
                         " mV")
        if self.extra_runs:
            notes.append("added runs are on the DOS view only")
        self._notes = notes
        self.runs_label.setText("")
        title = ("Absorbance vs potential" if view == "a_e"
                 else "dA/dE vs potential (optical DOS)")
        # The CV's range and scan rate, worded as on the current CV's own title
        # (requested 2026-12-21: the optical plots did not say the rate).
        sweep = self.win.segment_potential_text(self.win.segments_by_label[seg_label])
        self.canvas.plot_multi_xy(
            items, "Potential (V)",
            "Absorbance" if view == "a_e" else "dA/dE (V⁻¹)",
            # Second line: on one line the dA/dE title ran off a Win11-size canvas.
            title=f"{title}, {wl:.0f} nm" + (f"\n{sweep}" if sweep else ""),
            direction_key=True,
            legend_loc="emptiest",
            footnote=" · ".join(notes) if self.footnote_check.isChecked() else "")

    # --- runs ----------------------------------------------------------------

    def on_add_run(self):
        start = str(getattr(self.win, "run_folder", "") or "")
        if start:
            start = str(pathlib.Path(start).parent)
        folder = folder_dialog.pick_folder(self, "Add a run folder",
                                           start or folder_dialog.last_run_parent())
        if folder:
            folder_dialog.remember_run(folder)
            self.add_run(folder)

    def add_run(self, folder):
        folder = pathlib.Path(folder)
        if folder not in self.extra_runs:
            self.extra_runs.append(folder)
        self.refresh()

    def on_clear(self):
        self.extra_runs = []
        self.refresh()
