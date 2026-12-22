"""
Tab 3 — Run.

Sequence progress, status log, run-state banner, and Start/Stop/Abort.
Threaded acquisition (workers.py) is wired in the next increment — for now the
buttons drive the banner so the two-step coordination UX can be reviewed.
"""
from qtpy.QtCore import Qt, QThread, QTimer, QUrl
from qtpy.QtGui import QDesktopServices
from qtpy.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QLabel, QListWidget,
    QPlainTextEdit, QPushButton, QMessageBox, QSplitter, QCheckBox,
)

import copy
from datetime import datetime
from pathlib import Path

from spec_echem.experiment import (build_segments, ereis_live, ereis_live_nyquist,
                                   ereis_start_problems,
                                   gitt_live, gitt_start_concerns,
                                   gitt_start_problems, gitt_step_segments,
                                   live_status, pitt_live, pitt_start_problems,
                                   pitt_step_segments)
from spec_echem.ereis import (ereis_enabled, ereis_frequencies, ereis_point_s,
                              ereis_sweep_steps)
from spec_echem.acquisition import spectrum_cost_seconds, suggest_scan_averages
from spec_echem.data import (write_run_metadata, segment_potential_text,
                             DATA_TYPE_CV, DATA_TYPE_DOPING, DATA_TYPE_GITT,
                             DATA_TYPE_PITT)
from spec_echem.logging_config import (configure_run_logging, close_run_logging,
                                       get_run_logger, app_log_path)
from spec_echem.potentiostat import make_potentiostat
from gui.widgets.plot_canvas import MplCanvas
from gui.workers import AcquisitionWorker



def reference_notes(info, sample, now):
    """(line, concern) about the reference spectrum, for the Start dialog.

    A reminder, not a check: the software cannot tell a blank from a sample in the
    beam, so it says when the reference was taken and under which sample name, and
    raises a concern only when the name has changed since. Requested 2026-10-07.
    """
    if not info:
        return ("Reference:  in use (when it was taken is not known)\n"
                "    New sample or cell since then? Take a new reference first.", None)
    mins = max(int((now - info["when"]).total_seconds() // 60), 0)
    age = f"{mins // 60} h {mins % 60} min ago" if mins >= 60 else f"{mins} min ago"
    stamp = f"{info['when']:%H:%M}" if info["when"].date() == now.date() \
        else f"{info['when']:%Y-%m-%d %H:%M}"
    line = (f"Reference:  {info['how']}, {stamp} ({age})\n"
            "    New sample or cell since then? Take a new reference first.")
    then = str(info.get("sample") or "").strip()
    concern = None
    if then and sample and then != sample:
        concern = (f"The reference was taken when the sample name was '{then}'; this "
                   f"run is '{sample}'. A new sample or cell needs a new reference.")
    return line, concern

class RunTab(QWidget):
    def __init__(self, main_window):
        super().__init__()
        self.win = main_window
        self._thread = None
        self._worker = None
        self._row_for_label = {}
        self._item_text = {}        # label -> "Doping 0   +0.200 V", as listed
        self._live_timer = None
        self._current_segment = None
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)

        # --- controls + run-state banner (top row: Start is where the eye lands) ---
        top_row = QHBoxLayout()
        self.start_btn = QPushButton("Start")
        self.start_btn.clicked.connect(self.on_start)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self.on_stop)
        self.stop_btn.setEnabled(False)
        self.abort_btn = QPushButton("ABORT")
        self.abort_btn.setStyleSheet("color: #b00; font-weight: bold;")
        self.abort_btn.clicked.connect(self.on_abort)
        self.abort_btn.setEnabled(False)
        # Stopping a run must take a deliberate CLICK. Start is disabled the moment a
        # run begins, and Qt then hands focus to the next widget in the tab order --
        # which is Stop, sitting directly beside it. A Space or Return left over from
        # dismissing the Start confirmation then lands on a focused Stop and ends the
        # run with nothing but "Stop requested" in the log to show for it. Reported
        # 2026-09-25: a run stopped after its CV and the user had not touched Stop.
        # ClickFocus keeps the mouse working while taking these two off the keyboard
        # path; they are not the only way out, since Abort has a confirmation and the
        # window close is unaffected.
        for btn in (self.stop_btn, self.abort_btn):
            btn.setAutoDefault(False)
            btn.setDefault(False)
            btn.setFocusPolicy(Qt.ClickFocus)
        top_row.addWidget(self.start_btn)
        top_row.addWidget(self.stop_btn)
        top_row.addWidget(self.abort_btn)
        top_row.addSpacing(12)
        self.live_check = QCheckBox("Live echem")
        self.live_check.setChecked(True)
        self.live_check.setToolTip(
            "Draw the echem curve live during a Python-mode run. Uncheck to compare "
            "the spectra cadence (logged per segment) with the plot off.")
        top_row.addWidget(self.live_check)
        top_row.addSpacing(12)
        self.banner = QLabel("Idle")
        self.banner.setAlignment(Qt.AlignCenter)
        self.banner.setStyleSheet(
            "background: #eef; padding: 10px; font-weight: bold; border: 1px solid #ccd;"
        )
        top_row.addWidget(self.banner, stretch=1)
        layout.addLayout(top_row)

        # --- cockpit: sequence progress (left) + plots (right) ---
        cockpit = QSplitter(Qt.Horizontal)

        self.seq_group = QGroupBox("Sequence Progress")
        seq_layout = QVBoxLayout(self.seq_group)
        self.sequence_list = QListWidget()
        seq_layout.addWidget(self.sequence_list)
        cockpit.addWidget(self.seq_group)

        # Right side, stacked: the live echem trace (updates DURING a Python-mode
        # segment — so there's visible feedback mid-run) above the last completed
        # segment's absorbance.
        right = QSplitter(Qt.Vertical)

        live_group = QGroupBox("Live Echem (current segment)")
        live_layout = QVBoxLayout(live_group)
        self.live_canvas = MplCanvas(xlabel="Potential (V)", ylabel="Current (A)")
        live_layout.addWidget(self.live_canvas)
        right.addWidget(live_group)

        plot_group = QGroupBox("Last Completed Segment")
        plot_layout = QVBoxLayout(plot_group)
        self.canvas = MplCanvas(ylabel="Absorbance")
        plot_layout.addWidget(self.canvas)
        right.addWidget(plot_group)

        cockpit.addWidget(right)
        cockpit.setStretchFactor(0, 1)
        cockpit.setStretchFactor(1, 2)
        layout.addWidget(cockpit, stretch=3)

        # --- status log ---
        # This pane shows THIS run only (it is cleared at Start). The full history —
        # including everything before a run, like connecting the instruments — is in
        # the app log on disk, which is what the button is for: a log nobody can find
        # is a log nobody uses.
        log_group = QGroupBox("Status Log")
        log_layout = QVBoxLayout(log_group)
        self.status_log = QPlainTextEdit()
        self.status_log.setReadOnly(True)
        log_layout.addWidget(self.status_log)
        log_btn_row = QHBoxLayout()
        log_btn_row.addStretch()
        self.open_log_btn = QPushButton("Open Log Folder")
        self.open_log_btn.setToolTip(
            "Open the folder holding spec-echem.log — the full history of this and "
            "previous sessions, including instrument connections made before a run.")
        self.open_log_btn.clicked.connect(self.on_open_log_folder)
        log_btn_row.addWidget(self.open_log_btn)
        log_layout.addLayout(log_btn_row)
        layout.addWidget(log_group, stretch=1)

    def on_open_log_folder(self):
        folder = app_log_path(self.win.settings["data_root"]).parent
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def log(self, message):
        self.status_log.appendPlainText(message)

    def show_segment(self, absorb_df, label):
        """Render a just-completed segment's absorbance (called post-segment)."""
        self.canvas.show_absorbance(absorb_df, title=label)

    def set_banner(self, text, color="#eef"):
        self.banner.setText(text)
        self.banner.setStyleSheet(
            f"background: {color}; padding: 10px; font-weight: bold; border: 1px solid #ccd;"
        )

    # --- the planned sequence ---

    def is_running(self):
        return self._worker is not None

    def showEvent(self, event):
        """Show what Start WILL run, rebuilt from the current settings whenever this
        tab comes forward. The list used to be filled only at Start, so between runs
        it showed the LAST run's segments (or nothing) — and on 2026-09-25 a list
        read as "the plan" was in fact a run already in progress."""
        super().showEvent(event)
        if not self.is_running():
            self.refresh_plan()

    def refresh_plan(self):
        try:
            settings = self.win.collect_settings()
            segments = build_segments(settings)
            failed = False
        except Exception:  # noqa: BLE001 — an unfinished form must not break the tab
            settings, segments, failed = self.win.settings, [], True
        self.seq_group.setTitle("Sequence — planned (not started)")
        self._fill_sequence(segments, settings)
        # An EMPTY list under "planned" reads as "nothing will run", which is the same
        # kind of silence this whole panel exists to remove: a list believed to be the
        # plan when it is not. Say which empty it is.
        if not segments:
            self.sequence_list.addItem(
                "(the plan could not be built — check the Parameters tab)" if failed
                else "(nothing enabled — turn on CV, pre-dedoping or doping "
                     "on the Parameters tab)")

    def _fill_sequence(self, segments, settings):
        self.sequence_list.clear()
        self._row_for_label = {}
        self._item_text = {}
        for i, seg in enumerate(segments):
            potential = segment_potential_text(settings, seg.data_type, seg.run_number)
            text = f"{seg.label}   {potential}" if potential else seg.label
            if not seg.save:
                text += "   (discard)"
            self._item_text[seg.label] = text
            self._row_for_label[seg.label] = i
            self.sequence_list.addItem("○  " + text)

    def _confirm_start(self, settings, segments, run_folder):
        """Say what is about to run and let the user back out.

        Every value here comes from the frozen settings the run will use, so what is
        confirmed is exactly what runs. A blank sample name or a folder that is only
        the date prefix is called out, not refused — the user decides.
        """
        lines = [f"Folder:  {run_folder}"]
        sample = str(settings.get("sample_name", "")).strip()
        lines.append(f"Sample:  {sample or '(blank)'}")
        mode = settings.get("potentiostat_mode", "external")
        lines.append(f"Potentiostat:  {mode}")
        if mode == "python":
            lines.append("    Gamry:  "
                         + (settings.get("gamry_section") or "the default instrument"))
        lines.append(f"Segments:  {len(segments)}")
        if any(seg.data_type == DATA_TYPE_CV for seg in segments):
            lines.append(f"    CV:  {settings.get('cv_limit1_v', 0.0):+.3f} to "
                         f"{settings.get('cv_limit2_v', 0.0):+.3f} V, "
                         f"{settings.get('cv_cycles')} cycle(s)")
        doping = [seg for seg in segments if seg.data_type == DATA_TYPE_DOPING]
        if doping:
            first = segment_potential_text(settings, DATA_TYPE_DOPING,
                                           doping[0].run_number)
            last = segment_potential_text(settings, DATA_TYPE_DOPING,
                                          doping[-1].run_number)
            lines.append(f"    Doping:  {len(doping)} step(s), {first} to {last}; "
                         f"dedoping at {settings.get('dedoping_potential', 0.0):+.3f} V")
        if mode == "autolab":
            lines.append("    Current range (chrono):  "
                         f"{settings.get('autolab_current_range') or 'instrument default'}")
        if mode == "python":
            rng = settings.get("gamry_current_range", "auto")
            lines.append("    Current range:  "
                         + ("auto" if str(rng).lower() == "auto" else f"{float(rng):.3e} A"))

        gitt = [seg for seg in segments if seg.data_type == DATA_TYPE_GITT]
        if gitt:
            lines.append(f"    GITT:  {gitt[0].num_points} step(s), "
                         f"{float(settings['gitt_current_ua']):+g} \u00b5A for "
                         f"{float(settings['gitt_pulse_s']):g} s, then "
                         f"{float(settings['gitt_relax_s']):g} s at 0 A; stops outside "
                         f"{float(settings['gitt_e_min_v']):+.3f} to "
                         f"{float(settings['gitt_e_max_v']):+.3f} V")
        pitt = [seg for seg in segments if seg.data_type == DATA_TYPE_PITT]
        if pitt and ereis_enabled(settings):
            lines.append(f"    PITT impedance:  {len(ereis_sweep_steps(settings))} of "
                         f"{pitt[0].num_points} step(s) swept after their hold, "
                         f"{len(ereis_frequencies(settings))} frequencies, "
                         f"{float(settings['pitt_eis_f_high_hz']):g} to "
                         f"{float(settings['pitt_eis_f_low_hz']):g} Hz at "
                         f"{float(settings['pitt_eis_vac_mv']):g} mV")

        concerns = list(gitt_start_concerns(settings))
        ref_line, ref_concern = reference_notes(getattr(self.win, "ref_info", None),
                                                sample, datetime.now())
        lines.append(ref_line)
        if ref_concern:
            concerns.append(ref_concern)
        if not sample:
            concerns.append("The sample name is blank.")
        if settings["data_folder"].endswith("_"):
            concerns.append("The folder name is only the date prefix.")
        text = "\n".join(lines)
        if concerns:
            text += "\n\n" + "\n".join(concerns)
        reply = QMessageBox.question(
            self, "Start this run?", text,
            QMessageBox.Ok | QMessageBox.Cancel, QMessageBox.Cancel)
        return reply == QMessageBox.Ok

    # --- run control ---

    def on_start(self):
        # Snapshot the settings for THIS run. collect_settings() returns the live
        # canonical dict, and the potentiostat reads potentials/paths from it per
        # segment — so without a copy a mid-run "Save Settings" (Parameters tab isn't
        # locked) would change the potentials applied to the remaining segments and
        # desync the run from its own metadata. Freeze it at Start.
        settings = copy.deepcopy(self.win.collect_settings())
        # This run supersedes any run loaded from disk, so labels go back to
        # describing what is actually being applied.
        self.win.loaded_run_settings = None
        self.win._potential_cache.clear()

        # "python_mode" means Python drives the potentiostat AND fires the trigger —
        # true for the Gamry (toolkitpy) AND the Autolab. "external" is the only mode
        # where a human starts the sequence.
        mode = settings.get("potentiostat_mode", "external")
        python_mode = mode in ("python", "autolab")
        pstat_name = {"python": "the Gamry",
                      "autolab": "the Autolab"}.get(mode, "the potentiostat")

        # Normalize the folder name so stray whitespace can't pollute paths/filenames
        settings["data_folder"] = settings["data_folder"].strip()

        # Validation at the GUI boundary
        if self.win.spec is None:
            QMessageBox.warning(self, "Not connected",
                                "Connect the spectrometer on the Instrument tab first.")
            return
        if self.win.dark is None or self.win.ref is None:
            QMessageBox.warning(self, "Missing calibration",
                                "Collect a dark and a reference (100%T) on the Instrument tab first.")
            return
        if not settings["data_folder"].strip():
            QMessageBox.warning(self, "No data folder",
                                "Enter a data folder name on the Parameters tab.")
            return

        segments = build_segments(settings)
        if not segments:
            QMessageBox.warning(self, "Nothing to run",
                                "Enable at least one step (CV / pre-dedoping / doping / PITT / GITT) on the Parameters tab.")
            return
        pitt_blocked = pitt_start_problems(settings)
        eis_blocked = ereis_start_problems(settings)
        if pitt_blocked or eis_blocked:
            untick = ("Untick PITT" if pitt_blocked
                      else "Untick the PITT's impedance sweep")
            QMessageBox.warning(self, "PITT cannot run",
                                "\n\n".join(pitt_blocked + eis_blocked)
                                + f"\n\n{untick} on the Parameters tab to run the rest.")
            return
        gitt_blocked = gitt_start_problems(settings)
        if gitt_blocked:
            QMessageBox.warning(self, "GITT cannot run",
                                "\n\n".join(gitt_blocked)
                                + "\n\nUntick GITT on the Parameters tab to run the rest.")
            return

        # Guard against silently overwriting a previous run. The writers use
        # mkdir(exist_ok=True) and fixed filenames, so re-running into a folder that
        # already holds data clobbers it. Make the user confirm or go rename the folder.
        run_folder = Path(settings["data_root"]) / settings["data_folder"]
        if run_folder.exists() and any(run_folder.iterdir()):
            reply = QMessageBox.warning(
                self, "Folder already exists",
                f"\"{settings['data_folder']}\" already exists and contains files.\n\n"
                "Continuing may overwrite data from a previous run. Change the Data folder "
                "name on the Parameters tab to keep it, or continue to write here anyway.",
                QMessageBox.Cancel | QMessageBox.Ok, QMessageBox.Cancel)
            if reply != QMessageBox.Ok:
                self.log("Start cancelled — folder already exists (rename it to keep the old data).")
                return

        if not self._confirm_start(settings, segments, run_folder):
            self.log("Start cancelled at the confirmation.")
            return

        # Fresh status log per run (mirrors the sequence-progress reset below); the
        # full history is always preserved in each run's own .log file on disk.
        self.status_log.clear()

        # Cadence heads-up. Advisory ONLY — it never stops a run and never changes a
        # setting. A segment whose spectra cannot keep up still writes a file that
        # looks completely normal, so this has to arrive before the run, not after.
        # Fully guarded: this sits in the Start path of a working rig, and a note
        # that can raise would be worse than no note at all.
        try:
            cost = spectrum_cost_seconds(settings.get("integration_time_ms", 0.0),
                                         settings.get("scan_averages", 1),
                                         settings.get("potentiostat_mode"))
            slow = [seg for seg in segments if cost > seg.delta_time > 0]
            if slow:
                tightest = min(slow, key=lambda seg: seg.delta_time)
                fits = suggest_scan_averages(settings.get("integration_time_ms", 0.0),
                                             tightest.delta_time,
                                             settings.get("potentiostat_mode"))
                self.log(
                    f"WARNING: one spectrum takes ~{cost * 1000:.0f} ms, but "
                    f"{len(slow)} of {len(segments)} step(s) ask for one every "
                    f"{tightest.delta_time * 1000:.0f} ms or less "
                    f"(tightest: {tightest.label}). Those steps will run long and "
                    f"their later spectra may fall after the electrochemistry has "
                    f"finished.")
                self.log(
                    f"         Suggestion: about {fits} scan averages would fit."
                    if fits >= 1 else
                    "         Suggestion: even 1 scan average does not fit — use a "
                    "coarser CV step or a longer delta time.")
                self.log("         Running anyway — this is advice, not a limit.")
        except Exception:  # noqa: BLE001 — an advisory must never block Start
            pass

        # Which hardware produced this folder. Connect happens long before Start, when
        # no run log exists yet, so the identities are stashed at Connect and recorded
        # here instead — the first moment there is somewhere durable to put them.
        instruments = {
            "spectrometer": self.win.spec_identity or "unknown (not connected via Connect)",
            "potentiostat": self.win.pstat_identity if python_mode
                else "external — the potentiostat runs its own sequence (not queried)",
        }
        if instruments["potentiostat"] is None:
            instruments["potentiostat"] = "unknown (Connect Potentiostat not used)"
        # What the detector could actually DO, not just what was asked of it. Detectors
        # differ ~100x in the shortest exposure they honor, so an integration time is
        # only interpretable next to the floor it was chosen above. Both numbers: the
        # tidied one the software used, and the raw bisect behind it.
        if self.win.spec_min_integration_ms is not None:
            instruments["spectrometer_min_integration_ms"] =                 self.win.spec_min_integration_ms
        if getattr(self.win, "spec_min_integration_measured_ms", None) is not None:
            instruments["spectrometer_min_integration_measured_ms"] =                 self.win.spec_min_integration_measured_ms

        # Write the self-documenting run metadata and open the per-run log file
        write_run_metadata(settings, settings["data_root"], settings["data_folder"],
                           instruments=instruments)
        _, log_path = configure_run_logging(run_folder, settings["data_folder"])
        self.log(f"Logging to {log_path.name}")
        get_run_logger().info("Spectrometer: %s", instruments["spectrometer"])
        get_run_logger().info("Potentiostat: %s", instruments["potentiostat"])
        # Also in the metadata JSON; here so the log alone says what film it was
        # (requested 2026-11-06).
        get_run_logger().info("Film: thickness %s nm (+-%s), immersed area %s cm2 "
                              "(+-%s; 0 = two significant figures), %s",
                              settings.get("film_thickness_nm"),
                              settings.get("film_thickness_u_nm"),
                              settings.get("film_area_cm2"),
                              settings.get("film_area_u_cm2"),
                              settings.get("film_size_status", "estimate"))

        # Expose the run folder + segment map so the Results tab can find each
        # segment's echem file (written next to the spectra in Python mode).
        self.win.run_folder = run_folder
        self.win.set_dataset(run_folder, "Running")
        self.win.segments_by_label = {seg.label: seg for seg in segments}
        # A PITT runs as one segment but reports one result per STEP ("PITT 0", ...),
        # so each step is registered too: every lookup by label -- potentials in the
        # dropdowns, the Results and Analysis tabs -- then works with no special case.
        for seg in pitt_step_segments(settings) + gitt_step_segments(settings):
            self.win.segments_by_label[seg.label] = seg

        # Clear results from any previous run / loaded folder so the Results tab shows
        # ONLY this run. Segment labels repeat between runs, so a longer prior run
        # would otherwise leave stale extra segments (e.g. "Doping 6") mixed in.
        self.win.results = {}
        # ...and everything derived from them. Clearing win.results alone left both
        # analysis tabs holding the PREVIOUS run's fits, under segment labels this
        # run is about to reuse.
        self.win.analysis_tab.reset_for_new_run()
        self.win.band_tab.reset_for_new_run()
        self.win.results_tab.refresh_segments()
        self.win.analysis_tab.refresh_segments()
        self.win.band_tab.refresh_segments()

        # Build the progress list, from the same frozen settings the run uses
        self.seq_group.setTitle("Sequence Progress")
        self._fill_sequence(segments, settings)

        # Pick the potentiostat: Python-controlled drives the Gamry itself;
        # external means the human starts the .GSequence (the proven default).
        potentiostat = make_potentiostat(settings)

        # Spin up the worker on its own thread
        self._thread = QThread()
        self._worker = AcquisitionWorker(
            self.win.spec, segments, self.win.dark, self.win.ref, self.win.wavelengths,
            settings["data_root"], settings["data_folder"], potentiostat,
            settings=settings,
        )
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.segment_started.connect(self.on_segment_started)
        self._worker.segment_done.connect(self.on_segment_done)
        self._worker.status.connect(self.log)
        self._worker.finished.connect(self.on_finished)
        self._worker.finished.connect(self._thread.quit)
        # Safe teardown: let the thread's own event loop delete the worker and itself
        # once it has fully stopped, then drop our Python refs — never delete a QObject
        # from the wrong thread, and never reuse/replace a still-running QThread.
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self._thread.deleteLater)
        self._thread.finished.connect(self._on_thread_finished)
        self._thread.start()

        # Live echem feedback (Python mode): poll the potentiostat's growing
        # acq_data snapshot and redraw here on the GUI thread, throttled — this
        # never touches the acquisition thread, so it can't affect timing.
        self._current_segment = None
        self._run_cv_cycles = settings.get("cv_cycles", 1)   # the frozen run's, for the readout
        self._run_cv_start = (settings.get("cv_initial_v"), settings.get("cv_limit1_v"))
        self._run_cv_rate = settings.get("cv_scan_rate")
        if python_mode and self.live_check.isChecked():
            self.live_canvas.show_message("Waiting for the first segment…")
            self._live_timer = QTimer(self)
            self._live_timer.setInterval(400)
            self._live_timer.timeout.connect(self._update_live_echem)
            self._live_timer.start()
        elif python_mode:
            self.live_canvas.show_message("Live echem plot off (timing comparison).")
        else:
            self.live_canvas.show_message(
                "External mode — the potentiostat's own software shows the live echem data.")

        if python_mode:
            self.set_banner(f"▶ Running — Python is driving {pstat_name}", "#dfd")
        else:
            self.set_banner("⏳ Armed — now START the sequence on the potentiostat", "#ffd")
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.abort_btn.setEnabled(True)
        self._park_focus()
        self.win.instrument_tab._set_actions_enabled(False)  # avoid concurrent spec access
        self.win.instrument_tab.lock_for_run(True)           # lock Connect/Simulated too
        self.win.parameters_tab.lock_for_run(True)           # the run's settings are frozen

    def _park_focus(self):
        """Put focus somewhere harmless when a run starts.

        Disabling Start is what hands focus away, and Qt's next choice is Stop,
        sitting right beside it. Its own focus policy already blocks the keyboard
        path; this stops the hand-off happening at all.
        """
        self.sequence_list.setFocus()

    def on_stop(self):
        if self._worker is not None:
            self._worker.request_stop()
        self.set_banner("Stopping after current segment…", "#eef")
        self.log("Stop requested — will finish current segment.")
        self.stop_btn.setEnabled(False)
        # Leave ABORT enabled: Stop only takes effect BETWEEN segments, so if the
        # current segment is blocked waiting for a trigger, Abort is the only escape.

    def _abort_text(self):
        """What Abort does to the CELL, which depends on who drives it."""
        settings = getattr(self._worker, "settings", None) or self.win.settings
        if settings.get("potentiostat_mode", "external") == "external":
            cell = ("Abort stops the SPECTRA only. spec-echem cannot switch the cell\n"
                    "off in External mode: stop the sequence at the potentiostat too.")
        else:
            cell = "The cell goes off now."
            seg = self._current_segment
            if (seg is not None and seg.data_type == DATA_TYPE_PITT
                    and ereis_enabled(settings)):
                longest = ereis_point_s(min(ereis_frequencies(settings)))
                cell += (" During an impedance sweep it goes off\nonce the "
                         f"frequency in hand finishes (up to about {longest:.0f} s).")
        return ("Abort immediately? " + cell + "\n\nWhat this segment has recorded "
                "so far is saved, marked as aborted.")

    def on_abort(self):
        reply = QMessageBox.question(
            self, "Confirm Abort", self._abort_text(),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        if self._worker is not None:
            self._worker.request_abort()
        self.set_banner("Aborting…", "#fdd")
        self.log("Abort requested.")
        self.stop_btn.setEnabled(False)
        self.abort_btn.setEnabled(False)

    # --- worker signal slots (run on the GUI thread) ---

    def on_segment_started(self, label, index, total):
        row = self._row_for_label.get(label)
        if row is not None:
            self.sequence_list.item(row).setText(
                "●  " + self._item_text.get(label, label))
        self.set_banner(f"Collecting: {label}  ({index}/{total})", "#eef")
        # Tell the live-echem timer which segment (CV → I-vs-E, chrono → I-vs-t).
        self._current_segment = self.win.segments_by_label.get(label)
        if self._live_timer is not None:
            self.live_canvas.show_message(f"{label} — waiting for data…")

    def _update_live_echem(self):
        """Timer slot (GUI thread): draw the potentiostat's growing EchemData
        snapshot. Python mode only; no-op until a segment is producing data."""
        worker, seg = self._worker, self._current_segment
        if worker is None or seg is None:
            return
        if seg.data_type == DATA_TYPE_PITT:
            # The staircase's own samples, not live_data(): the PITT drivers do not
            # feed that, and on the Gamry it still held the PREVIOUS segment's curve.
            # With impedance sweeps, the readout also says how far a sweep has got.
            try:
                record = getattr(worker, "pitt_record", None)
                settings = getattr(worker, "settings", None) or {}
                nyquist = None
                if ereis_enabled(settings):
                    live = ereis_live(record, seg.num_points,
                                      len(ereis_frequencies(settings)))
                    nyquist = ereis_live_nyquist(record)
                else:
                    live = pitt_live(record, seg.num_points)
            except Exception:  # noqa: BLE001 -- the plot skips a frame, never the GUI
                return
            if live is not None and nyquist is not None:
                # During a step's sweep: its Nyquist plot so far, one dot per
                # frequency; the current again once the next step's hold begins.
                _t, _i, status = live
                self.live_canvas.update_live_line(
                    nyquist[0], nyquist[1], "Z\u2032", "\u2212Z\u2033",
                    title="PITT impedance \u2014 live", y_unit="\u03a9",
                    x_unit="\u03a9", status=status, equal_aspect=True)
            elif live is not None:
                t, i, status = live
                self.live_canvas.update_live_line(
                    t, i, "Time in step (s)", "Current", title="PITT — live",
                    y_unit="A", status=status)
            return
        if seg.data_type == DATA_TYPE_GITT:
            # The POTENTIAL: in a galvanostat the current is the setting.
            try:
                live = gitt_live(getattr(worker, "pitt_record", None), seg.num_points)
            except Exception:  # noqa: BLE001 -- the plot skips a frame, never the GUI
                return
            if live is not None:
                t, v, status = live
                self.live_canvas.update_live_line(
                    t, v, "Time in step (s)", "Potential", title="GITT — live",
                    y_unit="V", status=status)
            return
        pot = worker.potentiostat
        # Never let the live plot take the GUI down: an unhandled exception in a Qt
        # timer slot aborts the application under PyQt5, and that is what an
        # AttributeError in the Autolab's live_data() did on 2026-10-10. The run
        # itself reports its own errors; the plot just skips a frame.
        try:
            data = pot.live_data() if pot is not None else None
        except Exception:  # noqa: BLE001
            get_run_logger().debug("live echem: live_data() failed; frame skipped",
                                   exc_info=True)
            return
        if data is None or len(data.current) == 0:
            return
        current = data.current
        is_cv = seg.data_type == DATA_TYPE_CV
        start_v, limit1_v = getattr(self, "_run_cv_start", (None, None))
        status = live_status(is_cv, data.time, data.potential, current,
                             getattr(self, "_run_cv_cycles", 1), start_v, limit1_v)
        if is_cv:
            rate = getattr(self, "_run_cv_rate", None)
            title = (f"{seg.label}, {float(rate):g} mV/s — live" if rate
                     else f"{seg.label} — live")
            self.live_canvas.update_live_line(
                data.potential, current, "Potential (V)", "Current",
                title=title, y_unit="A", status=status)
        else:
            t = data.time
            t0 = t[0] if len(t) else 0.0
            self.live_canvas.update_live_line(
                t - t0, current, "Time (s)", "Current",
                title=f"{seg.label} — live", y_unit="A", status=status)

    def _stop_live_timer(self):
        if self._live_timer is not None:
            self._live_timer.stop()
            self._live_timer = None

    def on_segment_done(self, label, absorb_df):
        try:
            self._show_finished_segment(label, absorb_df)
        finally:
            # The plots above only SCHEDULE their redraw (draw_idle, a zero-length
            # timer). Release the worker from another zero-length timer queued after
            # them, so it is let go once the drawing has actually happened, and on
            # the way out of any failure too: the worker also gives up after
            # GUI_SETTLE_TIMEOUT_S.
            worker = self._worker
            if worker is not None:
                QTimer.singleShot(0, worker.gui_idle.set)

    def _show_finished_segment(self, label, absorb_df):
        seg = self.win.segments_by_label.get(label)
        discarded = seg is not None and not seg.save

        # A PITT's steps report as "PITT 0", "PITT 1", ... as each one ENDS, but the
        # list has one "PITT" row, which therefore never got its tick (2026-10-17).
        # It counts the steps and is ticked by the last planned one.
        row_label = label
        pitt_progress = None
        if seg is not None and seg.data_type in (DATA_TYPE_PITT, DATA_TYPE_GITT):
            row_label = "PITT" if seg.data_type == DATA_TYPE_PITT else "GITT"
            whole = self.win.segments_by_label.get(row_label)
            planned = whole.num_points if whole is not None else 0
            if seg.run_number + 1 < planned:
                pitt_progress = f"   step {seg.run_number + 1} of {planned} done"
        row = self._row_for_label.get(row_label)
        if row is not None:
            text = self._item_text.get(row_label, row_label)
            if pitt_progress is not None:
                self.sequence_list.item(row).setText("●  " + text + pitt_progress)
            else:
                self.sequence_list.item(row).setText(
                    ("✓  " + text + "  (data discarded)") if discarded
                    else ("✓  " + text))

        # A discarded segment is shown live here as it happens — you still want to watch
        # it run — but it never enters win.results, which is the "data you have" view
        # behind the Results tab. Nothing was written; nothing should be reviewable.
        self.show_segment(absorb_df, label)
        if discarded:
            self.log(f"{label} complete — data discarded, nothing saved.")
            return
        self.win.results[label] = absorb_df
        self.win.results_tab.request_refresh()
        self.win.analysis_tab.request_refresh()

    def on_finished(self, reason):
        self._update_live_echem()   # draw the last segment's final curve
        self._stop_live_timer()
        banners = {
            "done": ("Sequence complete", "#dfd"),
            "stopped": ("Stopped", "#eef"),
            "aborted": ("ABORTED", "#fdd"),
            "error": ("Error — see log", "#fdd"),
        }
        text, color = banners.get(reason, ("Idle", "#eef"))
        self.set_banner(text, color)
        close_run_logging()
        self.win.set_dataset(self.win.run_folder, "Last run")
        self._reset_controls()
        self.win.instrument_tab._set_actions_enabled(True)
        self.win.instrument_tab.lock_for_run(False)          # unlock Connect/Simulated
        self.win.parameters_tab.lock_for_run(False)
        # Note: worker/thread refs are cleared in _on_thread_finished (after the
        # thread's event loop has actually stopped), not here — on_finished runs on
        # worker.finished, which is BEFORE the thread has finished.

    def _on_thread_finished(self):
        # Runs on QThread.finished, once the worker thread's event loop has stopped
        # and deleteLater has been scheduled. Guard against a fast restart having
        # already installed a new thread: only clear if this is still the active one.
        if self.sender() is self._thread:
            self._worker = None
            self._thread = None

    def _reset_controls(self):
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.abort_btn.setEnabled(False)
