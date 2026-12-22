"""The Analysis Film tab (Compare until 2026-12-09): D, C and R against potential from
GITT, PITT and impedance on one plot (2026-12-05).

A GITT and a PITT on one film are usually two runs, so this tab takes the loaded
run and any others added with "Add run…". Each run is analysed with the film size
and the series R of the Analysis film bar -- the same film, so the same
numbers -- through spec_echem.cross_check. Where the techniques agree a number is
believable; where they part, the difference is the finding. A point some check
objects to is ringed and its reason is in the table.
"""
import pathlib

from qtpy.QtCore import Qt
from qtpy.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel,
                            QMessageBox, QPushButton, QSplitter, QTableWidget,
                            QTableWidgetItem, QVBoxLayout, QWidget)

from spec_echem import cross_check as cc
from gui.widgets import folder_dialog
from gui.widgets.figure_dialog import EXPORT_LABEL, EXPORT_TIP, open_figure_dialog
from gui.widgets.plot_canvas import MplCanvas
from gui.styles import METHOD_MARKERS as MARKERS, NOT_VALIDATED, RING
from gui.tabs import staircase_draw as sd

QUANTITY_GROUPS = (
    ("Across runs and methods", (("D, diffusion coefficient", "D"),
                                 ("C, capacitance (dQ/dE)", "C"),
                                 ("R in front of the film", "R"))),
)
TABLE_COLUMNS = ("quantity", "method", "run", "role", "e", "value", "u", "flagged",
                 "reasons")


def _marker(method):
    for key, marker in MARKERS.items():
        if method.startswith(key):
            return marker
    return "D"


class ComparePanel(QWidget):
    """GITT, PITT and impedance on one film, one quantity at a time."""

    def __init__(self, analysis_tab):
        super().__init__(analysis_tab)
        self.tab = analysis_tab
        self.win = analysis_tab.win
        self.extra_runs = []              # folders added with Add run…
        self.points, self._notes = [], []
        self._cache = {}                  # folder -> (key, points, notes)
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel("Plot:"))
        self.quantity_combo = QComboBox(self)
        sd.fill_grouped_combo(self.quantity_combo, QUANTITY_GROUPS)
        self.quantity_combo.currentIndexChanged.connect(self.redraw)
        row.addWidget(self.quantity_combo)
        self.scale_label = QLabel("Axis:", self)
        row.addWidget(self.scale_label)
        self.scale_combo = sd.log_linear_combo(
            self, "log: D and R span decades, so every technique shows.\n"
                  "linear: the values as they are; the largest dominate.")
        self.scale_combo.currentIndexChanged.connect(self.redraw)
        row.addWidget(self.scale_combo)
        row.addSpacing(16)
        self.add_btn = QPushButton("Add run…", self)
        self.add_btn.setToolTip(
            "Add another run on the same film (a GITT beside this PITT, say).\n"
            "It is analysed with this run's film size and typed R.")
        self.add_btn.clicked.connect(self.on_add_run)
        row.addWidget(self.add_btn)
        self.clear_btn = QPushButton("Clear added", self)
        self.clear_btn.clicked.connect(self.on_clear)
        row.addWidget(self.clear_btn)
        self.runs_label = QLabel("", self)
        self.runs_label.setWordWrap(True)
        row.addWidget(self.runs_label, stretch=1)
        layout.addLayout(row)

        split = QSplitter(Qt.Vertical, self)
        plot_box = QWidget(self)
        plot_layout = QVBoxLayout(plot_box)
        plot_layout.setContentsMargins(0, 0, 0, 0)
        self.canvas = MplCanvas(self, xlabel="Potential (V)", ylabel="D")
        plot_layout.addWidget(self.canvas)
        buttons = QHBoxLayout()
        self.cursor_check = QCheckBox("Cursor (read x, y)", self)
        self.cursor_check.toggled.connect(self.canvas.set_readout)
        buttons.addWidget(self.cursor_check)
        buttons.addStretch()
        self.table_btn = QPushButton("Save table (CSV)…", self)
        self.table_btn.setToolTip("Every point of every quantity, as CSV.")
        self.table_btn.clicked.connect(self.on_save_table)
        buttons.addWidget(self.table_btn)
        export = QPushButton(EXPORT_LABEL, self)
        export.setToolTip(EXPORT_TIP)
        export.clicked.connect(
            lambda: open_figure_dialog(self, self.canvas, self.win,
                                       self.figure_basename(), "Export comparison",
                                       context=lambda: list(self._notes)))
        buttons.addWidget(export)
        plot_layout.addLayout(buttons)
        split.addWidget(plot_box)
        self.table = QTableWidget(0, len(TABLE_COLUMNS), self)
        self.table.setHorizontalHeaderLabels(list(TABLE_COLUMNS))
        self.table.verticalHeader().setVisible(False)
        split.addWidget(self.table)
        layout.addWidget(split)
        self.canvas.show_message("Load a run with a PITT, GITT or CV, or add runs.")

    # --- when to recompute ---------------------------------------------------

    def request_refresh(self):
        if self.isVisible():
            self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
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

    def _film(self):
        try:
            thickness, area, _ut, _ua, where = self.tab.film_bar.film()
        except Exception:  # noqa: BLE001 -- no film size is a state, not a crash
            return 0.0, 0.0, "not set"
        return thickness, area, where

    def _r_typed(self):
        return self.tab.film_bar.r_typed()

    def _mtimes(self, folder):
        stamps = []
        for path in sorted(pathlib.Path(folder).glob("*.h5")):
            try:
                stamps.append((path.name, path.stat().st_mtime))
            except OSError:
                pass
        return tuple(stamps)

    def compute(self):
        thickness, area, where = self._film()
        r_typed = self._r_typed()
        self.points, notes = [], []
        for folder in self.folders():
            key = (self._mtimes(folder), thickness, area, r_typed)
            cached = self._cache.get(folder)
            if cached is None or cached[0] != key:
                try:
                    pts, run_notes = cc.run_points(folder, thickness or None,
                                                   area or None, r_typed)
                except (OSError, KeyError) as exc:
                    pts, run_notes = [], [f"{folder.name}: could not read ({exc})"]
                cached = (key, pts, run_notes)
                self._cache[folder] = cached
            self.points += cached[1]
            notes += cached[2]
        film = (f"film {thickness:g} nm x {area:g} cm2 ({where})" if thickness
                else "no film thickness: no D")
        self._notes = notes + [NOT_VALIDATED["compare"], film,
                               "typed R: %s" % (f"{r_typed:g} ohm" if r_typed
                                                else "none"),
                               "spec_echem.cross_check; derived, not stored"]
        self.runs_label.setText("; ".join(notes))
        return self.points

    # --- drawing ---------------------------------------------------------------

    def refresh(self, *_):
        self.compute()
        self._fill_table()
        self.redraw()

    def redraw(self, *_):
        quantity = self.quantity_combo.currentData()
        logged = quantity in cc.LOG_QUANTITIES
        self.scale_label.setVisible(logged)
        self.scale_combo.setVisible(logged)
        groups = cc.series(self.points, quantity)
        if not groups:
            self.canvas.show_message(
                "No %s from any run here. D needs a film thickness (film bar, top of Analysis); "
                "add a PITT or GITT run with Add run…" % quantity)
            return
        many_runs = len({run for run, _m in groups}) > 1
        curves, ring = [], []
        for (run, method), rows in sorted(groups.items()):
            label = f"{method}, {run}" if many_runs else method
            style = {"marker": _marker(method), "linestyle": "-", "ms": 5}
            if "return" in method:
                style["mfc"] = "none"
                style["linestyle"] = "--"
            if "lower bound" in method:
                style["linestyle"] = ":"
            curves.append(([p["e"] for p in rows], [p["value"] for p in rows], label,
                           style))
            ring += [p for p in rows if p["flagged"]]
        if ring:
            curves.append(([p["e"] for p in ring], [p["value"] for p in ring],
                           "needs review (table)", RING))
        foot = (NOT_VALIDATED["compare"] + "\nx: GITT, the midpoint of each pulse's relaxed potentials; PITT, the "
                "midpoint of each step; impedance, the step's potential; CV, i/v "
                "averaged per 50 mV of the last cycle (double layer included). o GITT, "
                "□ PITT, △ impedance, ◇ CV; hollow and dashed: the return leg "
                "(the CV's reducing sweep)")
        self.canvas.plot_multi_xy(curves, "Potential (V)", cc.QUANTITIES[quantity],
                                  title=f"{quantity}: every technique",
                                  logy=logged and self.scale_combo.currentData() == "log",
                                  footnote=foot,
                                  footnote_warn=False)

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

    # --- table and export ------------------------------------------------------

    def _fill_table(self):
        self.table.setRowCount(len(self.points))
        for i, p in enumerate(self.points):
            for c, key in enumerate(TABLE_COLUMNS):
                value = p.get(key)
                text = ("" if value is None
                        else f"{value:.4g}" if isinstance(value, float)
                        else str(value))
                self.table.setItem(i, c, QTableWidgetItem(text))
        self.table.resizeColumnsToContents()

    def figure_basename(self):
        return f"compare_{self.quantity_combo.currentData()}"

    def on_save_table(self):
        if not self.points:
            return
        import pandas as pd
        folder = getattr(self.win, "run_folder", None)
        start = "compare.csv"
        if folder is not None:
            folder = pathlib.Path(folder)
            start = str(folder / "figures" / f"{folder.name}_compare.csv")
        path, _ = QFileDialog.getSaveFileName(self, "Save comparison table", start,
                                              "CSV (*.csv)")
        if not path:
            return
        try:
            pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                for note in self._notes:
                    f.write(f"# {note}\n")
                f.write("# units: D [cm2 s-1], C [F], R [ohm], e [V]\n")
                pd.DataFrame(self.points, columns=list(TABLE_COLUMNS)).to_csv(
                    f, index=False)
        except OSError as exc:
            QMessageBox.warning(self, "Could not save", str(exc))
