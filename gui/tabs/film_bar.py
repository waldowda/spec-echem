"""The film bar across the top of the Analysis tab (Phase 1 of
docs/analysis-organization.md, 2026-12-08).

What every analysis of a run shares: the film's size and the series R in front of it.
Both were edited where they were first needed -- the size on the Charge tab, the R on
the PITT tab -- and read from there by every other tab. Here they are in one place,
visible whichever sub-tab is open. Both are saved beside the run in
`{folder}_film.json` (spec_echem.film), as append-only histories.

Film size: the film file's latest entry, else what the run recorded at Start, else the
Parameters tab (an older run that recorded nothing), and the label says which.
"""
import json
import pathlib

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                            QFormLayout, QHBoxLayout, QLabel,
                            QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
                            QWidget)

from spec_echem import film as film_store
from gui.widgets import folder_dialog

# One film size per run, shared by every view; said wherever it is edited.
FILM_USES = ("Sets every per-volume number for this run: carrier and charge "
             "density, the DOS, and GITT's D.")

R_TIP = ("The resistance in front of the film -- solution plus the interfacial\n"
         "arc -- for D's correction on PITT steps with no impedance sweep that\n"
         "gives one. A GITT's Rs (switch-off) (the jump in E when the current stops,\n"
         "over the current) or an impedance Rs + Rct on the same film will do.\n"
         "none: D is the uncorrected one, a LOWER bound (up to 2.3x low on the\n"
         "first real film). A swept step always uses its own sweep.\n"
         "Saved with the run, beside the film size.")

# The film description is cut to this width (full text in its tooltip), so the bar
# never widens the tab past a laptop screen (~900 px; Phase 0).
LABEL_WIDTH_PX = 300

# The panels that read the film size or R, redrawn when either changes.
READERS = ("charge_panel", "titration_panel", "gitt_panel", "impedance_panel",
           "compare_panel", "cv_panel")


def _metadata(folder):
    """(settings, run_started) from a run folder's metadata JSON, or ({}, None)."""
    if folder is None:
        return {}, None
    folder = pathlib.Path(folder)
    try:
        meta = json.loads((folder / f"{folder.name}_metadata.json").read_text(
            encoding="utf-8"))
        return meta.get("settings") or {}, meta.get("run_started")
    except (OSError, ValueError):
        return {}, None


class FilmBar(QWidget):
    """Film size (Edit…, Copy from run…) and the series R, for the loaded run."""

    def __init__(self, analysis_tab):
        super().__init__(analysis_tab)
        self.tab = analysis_tab
        self.win = analysis_tab.win
        self.entry, self.history, self.error = None, [], None
        self._build()

    def _build(self):
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("Film:", self))
        self.label = QLabel(self)
        self.label.setFixedWidth(LABEL_WIDTH_PX)
        row.addWidget(self.label)
        self.edit_btn = QPushButton("Edit…", self)
        self.edit_btn.setToolTip(
            "Enter the measured thickness and area. Saved beside the run as a\n"
            "history of edits; the run's own metadata is not changed.\n" + FILM_USES)
        self.edit_btn.clicked.connect(self.on_edit_film)
        row.addWidget(self.edit_btn)
        self.copy_btn = QPushButton("Copy from run…", self)
        self.copy_btn.setToolTip(
            "Use the film size in use in another run of the same film.\n"
            "This run's series R is kept: it belongs to the cell, not the film.")
        self.copy_btn.clicked.connect(self.on_copy_film)
        row.addWidget(self.copy_btn)
        row.addSpacing(12)
        self.r_label = QLabel("Series R:", self)
        self.r_label.setToolTip(R_TIP)
        row.addWidget(self.r_label)
        self.r_spin = QDoubleSpinBox(self)
        self.r_spin.setRange(0.0, 1e7)
        # Tenths of an ohm (requested 2026-12-08): a low-resistance cell sits near
        # 10 ohm, where a whole ohm is a 10% step.
        self.r_spin.setDecimals(1)
        self.r_spin.setSingleStep(10.0)
        self.r_spin.setSuffix(" Ω")
        self.r_spin.setSpecialValueText("none")
        self.r_spin.setToolTip(R_TIP)
        self.r_spin.editingFinished.connect(self.on_r_edited)
        row.addWidget(self.r_spin)
        row.addStretch()

    # --- reading -------------------------------------------------------------

    def _folder(self):
        return getattr(self.win, "run_folder", None)

    def film(self):
        """(thickness_nm, area_cm2, u_thickness_nm, u_area_cm2, where they came
        from). An uncertainty of 0 -- or one an older run never recorded -- means
        two significant figures. Also sets entry/history/error for the label."""
        recorded = self.win.label_settings() or {}
        folder = self._folder()
        self.error = None
        try:
            entry, history = film_store.current(folder, recorded,
                                                _metadata(folder)[1])
        except film_store.FilmFileError as exc:
            # Said on the bar and the plots, not swallowed: the measured size may be
            # in there.
            self.error = str(exc)
            entry = film_store.entry_from_settings(recorded)
            history = [entry]
        if entry["thickness_nm"] > 0 and entry["area_cm2"] > 0:
            self.entry, self.history = entry, history
            where = (f"measured {entry.get('time', '')[:10]}".strip()
                     if entry["status"] == "measured" else "ESTIMATE, provisional")
            return (entry["thickness_nm"], entry["area_cm2"], entry["thickness_u_nm"],
                    entry["area_u_cm2"], where)
        self.entry, self.history = None, []
        source = self.win.settings
        return (float(source.get("film_thickness_nm") or 0.0),
                float(source.get("film_area_cm2") or 0.0),
                float(source.get("film_thickness_u_nm") or 0.0),
                float(source.get("film_area_u_cm2") or 0.0),
                "the Parameters tab (this run did not record them)")

    def r_typed(self):
        """The series R in ohms, or None."""
        value = float(self.r_spin.value())
        return value if value > 0 else None

    def refresh(self):
        """Re-read the loaded run's film file: the label, and the R saved with it."""
        self.film()
        folder = self._folder()
        self.edit_btn.setEnabled(folder is not None)
        self.copy_btn.setEnabled(folder is not None)
        if self.error:
            text, colour = f"FILM FILE UNREADABLE — {self.error}", "#b71c1c"
        elif self.entry is None:
            text, colour = "not recorded by this run (Parameters tab values)", "#555555"
        else:
            text = film_store.describe(self.entry)
            colour = "#1b5e20" if self.entry["status"] == "measured" else "#b26a00"
        self.full_text = text
        shown = self.label.fontMetrics().elidedText(text, Qt.ElideRight,
                                                    LABEL_WIDTH_PX)
        self.label.setText(shown)
        self.label.setStyleSheet(f"color: {colour}; font-weight: bold;")
        lines = [f"{i}. {h.get('time') or 'at Start'}  {h['status']}  "
                 f"{h['thickness_nm']:g} ±{h['thickness_u_nm']:g} nm x "
                 f"{h['area_cm2']:g} ±{h['area_u_cm2']:g} cm2 — {h.get('source', '')}"
                 + (f" — {h['note']}" if h.get("note") else "")
                 for i, h in enumerate(self.history, 1)]
        self.label.setToolTip(text + "\n\n" + FILM_USES + (
            "\n\nHistory (latest is used):\n" + "\n".join(lines) if lines else ""))
        if folder is not None:
            # An unreadable film file has no R to give: none, not the last run's.
            ohm = None if self.error else film_store.series_r(folder)
            self.r_spin.blockSignals(True)
            self.r_spin.setValue(float(ohm or 0.0))
            self.r_spin.blockSignals(False)

    # --- writing -------------------------------------------------------------

    def _redraw_readers(self):
        """Every view that uses the film size or R follows an edit (2026-11-20: the
        DOS, then on the Data tab, once kept the old size)."""
        for name in READERS:
            panel = getattr(self.tab, name, None)
            if panel is not None:
                panel.request_refresh()

    def _add_film(self, entry):
        folder = self._folder()
        recorded = self.win.label_settings() or {}
        try:
            film_store.add_entry(folder, entry, recorded, _metadata(folder)[1])
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Film size not saved", str(exc))
            return False
        self.refresh()
        self._redraw_readers()
        return True

    def on_edit_film(self):
        if self._folder() is None:
            return
        self.film()
        dialog = FilmDialog(self, self.entry, self.history)
        accepted = dialog.exec_() if hasattr(dialog, "exec_") else dialog.exec()
        if not accepted:
            return
        try:
            entry = dialog.entry()
        except ValueError as exc:
            QMessageBox.warning(self, "Film size not saved", str(exc))
            return
        self._add_film(entry)

    def on_copy_film(self):
        folder = self._folder()
        if folder is None:
            return
        source = folder_dialog.pick_folder(
            self, "Run whose film size to copy", str(pathlib.Path(folder).parent))
        if not source:
            return
        settings, started = _metadata(source)
        try:
            entry = film_store.copied_entry(source, settings, started)
            film_store.new_entry(entry["thickness_nm"], entry["area_cm2"],
                                 entry["status"])          # validates
        except ValueError as exc:
            QMessageBox.warning(self, "Nothing to copy",
                                f"{pathlib.Path(source).name}: {exc}")
            return
        if self._add_film(entry):
            QMessageBox.information(self, "Film size copied", film_store.describe(entry))

    def on_r_edited(self):
        """Save a changed R with the run, then redraw what uses it. With no run
        loaded it is used as typed and saved nowhere."""
        folder = self._folder()
        if folder is not None:
            try:
                saved = film_store.series_r(folder)
            except film_store.FilmFileError:
                saved = None        # the label already says the file is unreadable
            if (saved or None) != self.r_typed():
                try:
                    film_store.add_series_r(folder, self.r_typed(),
                                            self.win.label_settings() or {},
                                            _metadata(folder)[1])
                except (ValueError, OSError) as exc:
                    QMessageBox.warning(self, "Series R not saved", str(exc))
        self._redraw_readers()


class FilmDialog(QDialog):
    """Enter a film size: thickness and area with their uncertainties, its status
    and a note. The history is shown above, read-only."""

    def __init__(self, parent, current, history):
        super().__init__(parent)
        self.setWindowTitle("Film size")
        layout = QVBoxLayout(self)
        if history:
            text = "\n".join(
                f"{i}. {h.get('time') or 'at Start'}  {h['status']}  "
                f"{h['thickness_nm']:g} nm x {h['area_cm2']:g} cm2 — "
                f"{h.get('source', '')}" + (f" — {h['note']}" if h.get("note") else "")
                for i, h in enumerate(history, 1))
            label = QLabel("History (kept; the latest is used):\n" + text, self)
            label.setStyleSheet("color: #555;")
            layout.addWidget(label)
        form = QFormLayout()
        cur = current or {}

        def spin(value, decimals, step, suffix, special=None):
            w = QDoubleSpinBox(self)
            w.setRange(0.0, 100000.0)
            w.setDecimals(decimals)
            w.setSingleStep(step)
            w.setSuffix(suffix)
            if special:
                w.setSpecialValueText(special)
            w.setValue(float(value or 0.0))
            return w

        self.thickness = spin(cur.get("thickness_nm"), 1, 1.0, " nm")
        self.thickness_u = spin(cur.get("thickness_u_nm"), 1, 1.0, " nm", "2 sig. figs")
        self.area = spin(cur.get("area_cm2"), 4, 0.01, " cm²")
        self.area_u = spin(cur.get("area_u_cm2"), 4, 0.01, " cm²", "2 sig. figs")
        self.status = QComboBox(self)
        self.status.addItem("measured", "measured")
        self.status.addItem("an estimate", "estimate")
        self.note = QLineEdit(self)
        self.note.setPlaceholderText("how it was measured, e.g. profilometer")
        form.addRow("Thickness:", self.thickness)
        form.addRow("Thickness ±:", self.thickness_u)
        form.addRow("Immersed area:", self.area)
        form.addRow("Area ±:", self.area_u)
        form.addRow("Status:", self.status)
        form.addRow("Note:", self.note)
        layout.addLayout(form)
        uses = QLabel(FILM_USES, self)
        uses.setWordWrap(True)
        uses.setStyleSheet("color: #555;")
        layout.addWidget(uses)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def entry(self):
        return film_store.new_entry(
            self.thickness.value(), self.area.value(), self.status.currentData(),
            self.thickness_u.value(), self.area_u.value(), note=self.note.text())
