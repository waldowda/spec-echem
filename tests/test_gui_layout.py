"""
Layout regression tests for the GUI.

The first automated coverage of gui/. It exists because of a real bug: lengthening
the spectrometer connect-failure message widened the whole application window past
its half-column layout. A QLabel in a layout asks for its full text width and the
layout grants it — it does not clip — so any label holding text of uncontrolled
length (hardware error strings) has to wrap, and has to be unable to drive width.

Headless: forces the offscreen Qt platform, so it runs with no display.
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("qtpy")

from qtpy.QtWidgets import QApplication            # noqa: E402
from gui.main_window import MainWindow             # noqa: E402

# The message a student sees with the spectrometer unplugged — the actual case.
LONG_ERROR = ("No Avantes spectrometer found. Check the USB cable, and close "
              "AvaSoft or any other program using the spectrometer.")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app):
    # Isolate from this machine's config/bench.ini — a layout/default test must not
    # depend on whether the rig it runs on has (say) potentiostat_mode = autolab set.
    import gui.main_window as _mw
    from unittest.mock import patch
    with patch.object(_mw, "load_bench_defaults", lambda *a, **k: ({}, [])):
        win = MainWindow()
    win.show()          # size hints aren't computed for a window that never laid out
    yield win
    win.close()
    # Delete it, not just close it: closed windows piled up across the module, and
    # the app-wide style switch below re-polished every one -- a segfault once a
    # second film-edit test was added (2026-11-21).
    win.deleteLater()
    QApplication.processEvents()


def _connection_group_width(tab):
    """Minimum width the Spectrometer Connection group demands of the layout.

    activate() first: a size hint is cached until the layout is told its contents
    changed, so reading it straight after setText returns the stale value.
    """
    group = tab.spec_status.parentWidget()
    group.layout().activate()
    return group.minimumSizeHint().width()


def test_long_connect_error_does_not_widen_the_layout(window):
    tab = window.instrument_tab
    before = _connection_group_width(tab)

    tab.spec_status.setText("● Connect failed")
    tab.spec_detail.setText(LONG_ERROR)

    # Some slack for font differences between machines; the bug was +900 px.
    assert _connection_group_width(tab) <= before + 20


def test_error_text_inline_would_widen_the_layout(window):
    """Guards the test above: prove the failure mode is real, so a future refactor
    that puts the message back inline can't pass by accident."""
    tab = window.instrument_tab
    before = _connection_group_width(tab)
    tab.spec_status.setText(f"● Connect failed: {LONG_ERROR}")
    assert _connection_group_width(tab) > before + 100


def test_detail_labels_wrap_and_cannot_drive_width(window):
    from qtpy.QtWidgets import QSizePolicy
    tab = window.instrument_tab
    for label in (tab.spec_detail, tab.pstat_detail):
        assert label.wordWrap()
        assert label.sizePolicy().horizontalPolicy() == QSizePolicy.Ignored


def test_connect_failure_message_is_still_shown_somewhere(window):
    """Not widening the window is worthless if the fix hid the message — that was
    the original complaint (a failed connect showed nothing the student could see)."""
    tab = window.instrument_tab
    tab.simulated_check.setChecked(False)
    tab.on_connect()   # no hardware in CI -> takes the failure path

    if tab.win.spec is not None:
        pytest.skip("a real spectrometer is attached — the no-hardware "
                    "failure path can't be exercised on this machine")
    assert "failed" in tab.spec_status.text().lower()
    assert tab.spec_detail.text()          # the reason is on screen, not just logged


# --- wavelength spin boxes track the connected spectrometer (options A + C) ----

def test_window_fits_only_rejects_a_crop_for_another_detector():
    from gui.tabs.instrument_tab import InstrumentTab
    f = InstrumentTab._window_fits
    assert f(400.0, 1050.0, 380.0, 1100.0)      # normal crop, well inside
    assert f(300.0, 1100.0, 410.0, 1124.0)      # edges over the floor, still >50% overlap
    assert f(395.0, 1105.0, 410.0, 1124.0)      # small edge mismatch still fits
    assert not f(1200.0, 1300.0, 380.0, 1100.0)  # disjoint -> a different spectrometer
    assert not f(200.0, 405.0, 410.0, 1124.0)    # only a sliver overlaps


def test_connect_clamps_wavelength_spinboxes_to_the_spectrometer_span(window):
    """On connect the wl spin boxes must be bounded by what the spectrometer
    actually reports, not the old 0–5000 nm free-for-all."""
    tab = window.instrument_tab
    tab.simulated_check.setChecked(True)
    tab.on_connect()                       # FakeSpectrometer: 380–1100 nm

    full = tab._full_wl
    assert tab.wl_min_spin.minimum() == pytest.approx(float(full[0]), abs=0.5)
    assert tab.wl_max_spin.maximum() == pytest.approx(float(full[-1]), abs=0.5)
    assert "1100" in tab.wl_status.text()   # the real span is surfaced, not hidden


# --- Potentiostat mode selection (External / Python / Autolab) ---------------
# The External + Python paths are the working Gamry rig. Every test here exists to
# make sure adding a third mode left those two exactly as they were.

def _tab(window):
    return window.instrument_tab


def test_external_is_the_default_mode(window):
    """External is the only mode that works with no vendor stack installed, and it is
    the proven one. It must be what a fresh launch selects."""
    tab = _tab(window)
    assert tab.pstat_external_radio.isChecked()
    assert not tab.pstat_python_radio.isChecked()
    assert not tab.pstat_autolab_radio.isChecked()


def test_all_three_modes_round_trip_through_settings(window):
    tab = _tab(window)
    for radio, expected in ((tab.pstat_external_radio, "external"),
                            (tab.pstat_python_radio, "python"),
                            (tab.pstat_autolab_radio, "autolab")):
        radio.setChecked(True)
        settings = {}
        tab.collect_into(settings)
        assert settings["potentiostat_mode"] == expected


def test_a_saved_mode_the_machine_cannot_honour_falls_back_to_external(window):
    """The safety property: loading a settings file that says "autolab" on the Gamry
    rig (no pythonnet) must leave External selected, not select a radio whose driver
    would raise at Start."""
    tab = _tab(window)
    from spec_echem.settings import DEFAULT_SETTINGS

    tab.pstat_autolab_radio.setEnabled(False)          # as on a box without pythonnet
    tab.populate_from(dict(DEFAULT_SETTINGS, potentiostat_mode="autolab"))
    assert tab.pstat_external_radio.isChecked()

    tab.pstat_python_radio.setEnabled(False)           # and the Gamry equivalent
    tab.populate_from(dict(DEFAULT_SETTINGS, potentiostat_mode="python"))
    assert tab.pstat_external_radio.isChecked()


def test_dta_checkbox_belongs_to_gamry_python_mode_only(window):
    """.DTA is a Gamry format written by toolkitpy. External writes its own through
    Framework and the Autolab has none, so the box must be live in exactly one mode."""
    tab = _tab(window)
    if not tab.pstat_python_radio.isEnabled():
        pytest.skip("toolkitpy not available in this environment")
    tab.pstat_python_radio.setChecked(True)
    assert tab.save_dta_check.isEnabled()
    tab.pstat_autolab_radio.setChecked(True)
    assert not tab.save_dta_check.isEnabled()
    tab.pstat_external_radio.setChecked(True)
    assert not tab.save_dta_check.isEnabled()


def test_an_unavailable_mode_is_disabled_and_says_why(window):
    """A grayed radio with no reason reads as a bug. Whichever vendor stack is
    missing here, its radio must be off AND the reason must be visible.

    The reason lives in a WRAPPING note under the radio, not in the radio's own
    text: QRadioButton cannot wrap, so appending it meant the explanation was the
    part clipped at the edge of the group (2026-10-01).
    """
    tab = _tab(window)
    for radio, note, needle in (
            (tab.pstat_python_radio, tab.pstat_python_note, "toolkitpy"),
            (tab.pstat_autolab_radio, tab.pstat_autolab_note, "pythonnet")):
        if not radio.isEnabled():
            assert needle in note.text()
            assert note.isVisibleTo(tab), "the reason is hidden"
            assert note.wordWrap(), "the reason cannot wrap and will be clipped"
        else:
            assert not note.isVisibleTo(tab), "a note with nothing to say is showing"


def test_connect_button_follows_the_selected_mode(window):
    """External has nothing to connect to from here — the Gamry runs standalone."""
    tab = _tab(window)
    tab.pstat_external_radio.setChecked(True)
    assert not tab.pstat_connect_btn.isEnabled()


def test_spectrometer_detail_names_the_detector(window):
    """A serial alone doesn't distinguish one 2048-pixel Avantes from another; the
    pixel count and calibrated span are what you can check against the bench."""
    tab = _tab(window)
    tab.simulated_check.setChecked(True)                # no SDK on a dev box
    tab.on_connect()
    detail = tab.spec_detail.text()
    assert "serial" in detail
    assert "px" in detail and "nm" in detail


# --- Start actually runs -----------------------------------------------------
# A smoke test: build the real window, hand it fakes, click Start, and assert it
# does not blow up. It checks nothing about the science — only that on_start()
# EXECUTES. That is worth a test on its own because on_start had no coverage and a
# refactor once deleted a variable it still referenced, so Start raised NameError
# in every potentiostat mode and nothing noticed until someone clicked it at a rig.

@pytest.fixture
def ready_window(window, tmp_path, monkeypatch):
    """A window that would really start a run — fake spectrometer, calibration in
    hand, a writable data folder — with the worker thread stubbed so nothing
    acquires. Everything up to and including building the potentiostat runs for real."""
    import numpy as np
    from qtpy.QtCore import QThread
    from spec_echem.fakes import FakeSpectrometer

    spec = FakeSpectrometer()
    spec.init()
    _, wl = spec.wavelengths()
    window.spec = spec
    window.wavelengths = wl
    window.dark = np.full(len(wl), 100.0)
    window.ref = np.full(len(wl), 5000.0)
    window.settings["data_root"] = str(tmp_path)
    window.settings["data_folder"] = "20260903_smoke"

    started = []
    monkeypatch.setattr(QThread, "start", lambda self, *a, **k: started.append(self))
    # Start now asks for confirmation; say OK unless a test says otherwise.
    from qtpy.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Ok)
    return window, started


@pytest.mark.parametrize("mode", ["external", "python", "autolab"])
def test_start_executes_in_every_mode(ready_window, monkeypatch, mode):
    """The regression guard. Every mode must get through on_start() and hand a
    worker to a thread — including the modes whose vendor stack is absent here,
    since the driver is only constructed, never opened."""
    window, started = ready_window
    tab = window.run_tab
    window.settings["potentiostat_mode"] = mode
    monkeypatch.setattr(window, "collect_settings", lambda: dict(window.settings))
    if mode != "external":
        # Stand in for the vendor driver: on a dev box neither stack imports, and
        # this test is about on_start's own code, not about the drivers.
        monkeypatch.setattr("gui.tabs.run_tab.make_potentiostat",
                            lambda s: object())

    tab.on_start()

    assert started, f"Start did not reach thread.start() in {mode!r} mode"
    assert tab._worker is not None


def test_start_refuses_without_a_spectrometer(window, monkeypatch):
    """The guard that must still fire — Start with nothing connected should warn,
    not crash, and must not spin up a worker."""
    from qtpy.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    window.spec = None

    window.run_tab.on_start()

    assert getattr(window.run_tab, "_worker", None) is None


def test_the_cadence_note_says_when_a_spectrum_does_not_fit_the_step(window):
    """Advisory label: the spectrum's cost is set on this tab, the step it must fit
    inside on the Parameters tab, so neither tab shows the collision on its own."""
    tab = window.instrument_tab
    tab.integration_spin.setValue(2.6439)
    tab.averages_spin.setValue(200)          # ~559 ms against a 100 ms CV step
    tab._update_cadence_note()
    text = tab.cadence_note.text()
    assert "Does NOT fit" in text
    assert "averages would fit" in text      # it suggests, rather than only scolding


def test_the_cadence_note_is_quiet_when_there_is_room(window):
    """The working Gamry rig's settings: 0.088 ms x 200 + overhead = ~48 ms in a
    100 ms step. A warning that fires here would be crying wolf on a good rig."""
    tab = window.instrument_tab
    tab.integration_spin.setValue(0.088)
    tab.averages_spin.setValue(200)
    tab._update_cadence_note()
    assert "Fits" in tab.cadence_note.text()
    assert "NOT" not in tab.cadence_note.text()


def test_the_cadence_note_cannot_take_the_tab_down(window, monkeypatch):
    """It is a convenience. If anything behind it raises, it must go quiet — never
    propagate into the Instrument tab's construction or its signal handlers."""
    import gui.tabs.instrument_tab as mod
    monkeypatch.setattr(mod, "spectrum_cost_seconds",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    tab = window.instrument_tab
    tab._update_cadence_note()               # must not raise
    assert tab.cadence_note.text() == "—"


def test_the_cadence_note_wraps(window):
    """Same rule as every other uncontrolled-length label here: it must not be able
    to drive the window's width."""
    assert window.instrument_tab.cadence_note.wordWrap() is True


# --- "did my click land?" ----------------------------------------------------
# Both connect probes block the GUI THREAD for seconds. Qt cannot repaint until the
# event loop runs again, so a status label alone shows the user nothing and they
# click again — which put two full connect cycles into the 2026-09-11 crash log, on
# a USB stack that has twice failed under repeated open/close.

def test_the_gamry_ladder_probe_runs_inside_the_click_guard(window, monkeypatch):
    """2026-10-03 review. A Gamry connect is TWO blocking hardware sessions: the
    identity probe, then the ladder probe. The ladder ran after the guard had exited,
    so the button was live again for a multi-second call -- a click then was QUEUED,
    not discarded, and started another pair of open/close cycles on a USB stack that
    has failed under exactly that (2026-09-03, 2026-09-09)."""
    from gui.tabs import instrument_tab

    tab = window.instrument_tab
    seen = {}

    def ladder_probe():
        seen["enabled"] = tab.pstat_connect_btn.isEnabled()
        seen["text"] = tab.pstat_status.text()
        return None                             # best effort: keep the documented list

    monkeypatch.setattr(instrument_tab, "probe_identity", lambda: ("Gamry", "123"))
    monkeypatch.setattr(instrument_tab, "probe_gamry_ladder", ladder_probe)
    # One Gamry, faked: on a rig PC the real list found two and handed the probes a
    # section this test's fakes did not take (2026-12-17, SpecEchem32).
    monkeypatch.setattr(instrument_tab, "list_gamry_instruments", lambda: [])
    tab.pstat_python_radio.setChecked(True)
    tab.pstat_connect_btn.setEnabled(True)
    tab.on_connect_pstat()

    assert seen["enabled"] is False, "the ladder probe ran with the button live"
    assert "Connecting" in seen["text"]
    assert tab.pstat_connect_btn.isEnabled() is True
    assert "Connected" in tab.pstat_status.text()


def test_a_slow_connect_disables_its_own_button(window, monkeypatch):
    """The button must be dead BEFORE the blocking call, not after it returns — a
    click on a disabled button is discarded rather than queued."""
    from gui.tabs import instrument_tab

    tab = window.instrument_tab
    seen = {}

    def slow_probe(_settings):
        # Runs while the GUI is "blocked": record what the user would actually see.
        seen["enabled"] = tab.pstat_connect_btn.isEnabled()
        seen["text"] = tab.pstat_status.text()
        raise RuntimeError("no instrument here")

    monkeypatch.setattr(instrument_tab, "autolab_identity", slow_probe)
    tab.pstat_autolab_radio.setChecked(True)
    tab.pstat_connect_btn.setEnabled(True)     # the state a user clicks from
    tab.on_connect_pstat()

    assert seen["enabled"] is False            # cannot be clicked again mid-probe
    assert "Connecting" in seen["text"]        # and it says so
    # Restored to what it WAS, not force-enabled: the tab disables this button by
    # policy in some modes, and a connect attempt must not override that.
    assert tab.pstat_connect_btn.isEnabled() is True


def test_the_spectrometer_button_behaves_the_same(window, monkeypatch):
    from gui.tabs import instrument_tab

    tab = window.instrument_tab
    seen = {}

    class SlowSpec:
        def init(self):
            seen["enabled"] = tab.connect_btn.isEnabled()
            seen["text"] = tab.spec_status.text()
            raise RuntimeError("no spectrometer here")

    monkeypatch.setattr(instrument_tab, "AvantesSpectrometer", SlowSpec)
    tab.simulated_check.setChecked(False)
    tab.connect_btn.setEnabled(True)
    tab.on_connect()

    assert seen["enabled"] is False
    assert "Connecting" in seen["text"]
    assert tab.connect_btn.isEnabled() is True


def test_a_button_disabled_by_policy_stays_disabled(window, monkeypatch):
    """_click_landed restores the PRIOR state. A connect attempt must not hand back
    a button the tab had deliberately disabled."""
    from gui.tabs import instrument_tab

    tab = window.instrument_tab
    monkeypatch.setattr(instrument_tab, "autolab_identity",
                        lambda s: (_ for _ in ()).throw(RuntimeError("nope")))
    tab.pstat_autolab_radio.setChecked(True)
    tab.pstat_connect_btn.setEnabled(False)
    tab.on_connect_pstat()
    assert tab.pstat_connect_btn.isEnabled() is False


def test_every_potential_field_names_what_it_drives(window):
    """A bare "Potential:" cost two film runs on 2026-09-11: -0.5 V meant for dedoping
    went into the pre-dedoping field, so the films got one hard reduction up front and
    then dedoped at 0.0 V for the whole ladder. The settings and the data were both
    faithful — the label was the defect. Every potential field must say which one it is.
    """
    from qtpy.QtWidgets import QFormLayout

    tab = window.parameters_tab
    keys = [k for k in tab._widgets if k.endswith("_potential")
            or k.startswith("doping_potential")]
    assert keys, "no potential fields found — has the tab been restructured?"

    for key in keys:
        w = tab._widgets[key]
        form = w.parentWidget().layout()
        if not isinstance(form, QFormLayout):
            continue
        label = form.labelForField(w)
        assert label is not None, f"{key} has no label"
        text = label.text().lower()
        # The label has to distinguish this field from its siblings: a bare
        # "Potential" does not.
        assert text.strip().rstrip(":") not in ("potential", "potential (vs vref)"), (
            f"{key} is labeled {label.text()!r} — too generic to tell apart from the "
            f"other potential fields")


# --- the current range is a per-SAMPLE setting, so it belongs in the GUI ------
# It was bench.ini-only until 2026-09-11, the same gap autolab_pulse_delay_s has:
# a value that changes with the sample but could only be changed by editing a file.

def test_the_current_range_is_selectable_in_the_gui(window):
    from spec_echem.potentiostat import AUTOLAB_CURRENT_RANGES

    tab = window.parameters_tab
    w = tab._widgets["autolab_current_range"]
    values = [w.itemData(i) for i in range(w.count())]

    assert values[0] == "", "first entry must mean 'leave the instrument's own'"
    assert "CR10_1mA" in values and "CR09_10mA" in values
    # every SDK member offered, none invented
    assert set(values) == {""} | {v for v, _ in AUTOLAB_CURRENT_RANGES}


def test_the_range_survives_a_settings_round_trip(window):
    """It stores the enum MEMBER, not the human label — the driver looks the member
    up on the SDK enum, so a label would fail at the instrument."""
    tab = window.parameters_tab
    tab.populate_from({"autolab_current_range": "CR11_100uA"})
    assert tab._widgets["autolab_current_range"].currentData() == "CR11_100uA"

    out = {}
    tab.collect_into(out)
    assert out["autolab_current_range"] == "CR11_100uA"


def test_an_unknown_range_falls_back_to_leave_alone(window):
    """A settings file naming a range this build does not know must not silently
    select some other range."""
    tab = window.parameters_tab
    tab.populate_from({"autolab_current_range": "CR99_nonsense"})
    assert tab._widgets["autolab_current_range"].currentData() == ""


# --- the Results dropdown must not hide the end of a run ---------------------
# 2026-09-11: a 0.2-0.7 V ladder in 0.1 V steps makes 14 reviewable segments, and
# Qt's default maxVisibleItems is 10 — so Doping/Dedoping 4 and 5 were invisible and
# the run looked truncated. The files were all on disk.

def test_the_segment_dropdown_holds_a_full_ladder(window, monkeypatch):
    import pandas as pd
    from gui.segment_labels import SEGMENT_COMBO_VISIBLE

    # This is a dropdown test; plotting is exercised elsewhere.
    monkeypatch.setattr(window.results_tab.canvas, "show_absorbance",
                        lambda *a, **k: None)

    labels = ["CV", "Pre-dedoping"]
    for n in range(6):
        labels += [f"Doping {n}", f"Dedoping {n}"]
    assert len(labels) == 14                       # the run that exposed this

    df = pd.DataFrame({"Wavelength (nm)": [500.0], "Absorbance": [0.1]})
    window.results = {k: df for k in labels}
    window.results_tab.refresh_segments()

    combo = window.results_tab.segment_combo
    assert combo.count() == 14                     # every segment reviewable...
    assert SEGMENT_COMBO_VISIBLE >= 14             # ...and none of them below the fold
    shown = [combo.itemText(i) for i in range(combo.count())]
    assert "Doping 5" in shown and "Dedoping 5" in shown


def test_a_longer_ladder_still_scrolls_rather_than_vanishing(window, monkeypatch):
    """Beyond the visible limit the popup must scroll, not truncate — the count is
    what matters, not how many fit on screen."""
    import pandas as pd

    monkeypatch.setattr(window.results_tab.canvas, "show_absorbance",
                        lambda *a, **k: None)

    df = pd.DataFrame({"Wavelength (nm)": [500.0], "Absorbance": [0.1]})
    labels = ["CV"] + [f"Doping {n}" for n in range(40)]
    window.results = {k: df for k in labels}
    window.results_tab.refresh_segments()
    assert window.results_tab.segment_combo.count() == 41



# 2026-09-30: the three tabs that select a segment had three near-copies of the label
# builder, and they drifted -- Band Fits showed a bare "Doping 7" while the other two
# named its potential. A potential visible on one tab and not another gets attributed
# to the data, so the invariant is now that all three render a segment identically.

def test_all_three_segment_dropdowns_label_a_segment_the_same_way(window, monkeypatch):
    import pandas as pd
    from spec_echem.data import DATA_TYPE_DOPING
    from spec_echem.experiment import Segment

    monkeypatch.setattr(window.results_tab.canvas, "show_absorbance",
                        lambda *a, **k: None)

    # Wavelength-indexed with time columns, as the tabs' own loaders produce.
    df = pd.DataFrame([[0.1, 0.2], [0.15, 0.25]],
                      index=[500.0, 600.0], columns=[0.0, 0.1])
    label = "Doping 3"
    window.results = {label: df}
    window.segments_by_label = {
        label: Segment(label=label, data_type=DATA_TYPE_DOPING, run_number=3,
                       num_points=10, delta_time=0.1, trigger=False)}
    # No run folder, so the potential comes from settings rather than a measured file.
    window.run_folder = None
    window._potential_cache = {}
    window.settings = dict(window.settings, doping_potential_start=0.2,
                           doping_potential_step=0.1)

    for tab in (window.results_tab, window.analysis_tab, window.band_tab):
        tab.refresh_segments()

    texts = {tab.segment_combo.itemText(0)
             for tab in (window.results_tab, window.analysis_tab, window.band_tab)}
    assert len(texts) == 1, texts
    shown = texts.pop()
    assert shown.startswith(label) and "V" in shown     # the potential is named

    # And the sizing/popup behaviour is the same, so one tab cannot elide what
    # another shows in full.
    widths = {tab.segment_combo.minimumWidth()
              for tab in (window.results_tab, window.analysis_tab, window.band_tab)}
    assert len(widths) == 1 and widths.pop() > 0

# --- Tab 5: Analysis ---------------------------------------------------------
# Fitting lives in its own tab because it is post-run work with model, window and
# re-run controls, while tab 4 is the live glance. The maths is tested in
# test_analysis.py; these check the tab drives it and reports failure honestly.

@pytest.fixture
def analysis_window(window, tmp_path):
    """A window holding one synthetic doping segment — an absorbance matrix whose
    polaron band grows, and a matching chrono file with a capacitive spike."""
    import numpy as np
    import pandas as pd
    from spec_echem.data import DATA_TYPE_DOPING, write_echem_file, EchemData
    from spec_echem.experiment import Segment

    wl = np.linspace(400.0, 1100.0, 120)
    t = np.linspace(0.0, 20.0, 120)
    polaron = np.exp(-0.5 * ((wl - 900.0) / 60.0) ** 2)
    pi = np.exp(-0.5 * ((wl - 550.0) / 40.0) ** 2)
    # Both bands evolve with tau = 4 s. The OD levels are the physical ones: on
    # doping the polaron band starts near zero and GROWS, while pi-pi* starts high
    # (~0.8 OD) and bleaches as polarons build. An earlier version of this fixture
    # sat both bands on a flat 1.0 pedestal, which fits identically -- every model
    # here has an additive offset that absorbs a baseline -- but is not what a film
    # does, and would mislead anyone reading it as an example of real data.
    frac = 1.0 - np.exp(-t / 4.0)
    a = (0.02
         + np.outer(pi, 0.85 - 0.55 * frac)
         + np.outer(polaron, 0.50 * frac))
    window.results = {"Doping 0": pd.DataFrame(a, index=wl, columns=t)}
    window.segments_by_label = {
        "Doping 0": Segment("Doping 0", DATA_TYPE_DOPING, 0, 120, 0.1, True)}

    current = 3.0e-5 * np.exp(-t / 4.0) + 6.0e-4 * np.exp(-t / 0.05)
    write_echem_file(EchemData(time=t, potential=np.full(120, 0.3), current=current),
                     DATA_TYPE_DOPING, 0, tmp_path, "run")
    window.run_folder = tmp_path / "run"
    window.analysis_tab.refresh_segments()
    return window


# 2026-09-30: "Fit all segments" fits the pre-dedope, then dropped it from the
# ladder without a word AND called it "dedoping" in the all-fits table. It IS a hold
# at the dedoping potential, but it runs before any doping, so averaging it in with
# the real dedoping steps would be wrong -- and a silent exclusion from the plot is
# the kind that turns a plot into a claim it cannot support.

def test_pre_dedoping_is_named_not_counted_as_a_dedoping_step(analysis_window):
    import numpy as np
    import pandas as pd
    from spec_echem.data import DATA_TYPE_PREDEDOPING
    from spec_echem.experiment import Segment

    w = analysis_window
    doping = w.results["Doping 0"]
    w.results["Pre-dedoping"] = pd.DataFrame(
        doping.values, index=doping.index, columns=doping.columns)
    w.segments_by_label["Pre-dedoping"] = Segment(
        "Pre-dedoping", DATA_TYPE_PREDEDOPING, 0, 120, 0.1, True)
    w.analysis_tab.refresh_segments()

    seg = w.segments_by_label["Pre-dedoping"]
    assert w.analysis_tab._direction_for(seg) == "pre-dedoping"
    # It has no rung, so it cannot be placed on the ladder...
    assert w.analysis_tab._ladder_potential(seg) is None
    # ...but it is still offered for single-segment fitting.
    labels = [w.analysis_tab.segment_combo.itemData(i)
              for i in range(w.analysis_tab.segment_combo.count())]
    assert "Pre-dedoping" in labels

    # "Fit all segments" leaves it alone entirely -- it has no rung, so fitting it
    # only put a row in the table that no plot could show (requested 2026-09-30).
    w.analysis_tab.on_fit_all()
    assert "Pre-dedoping" not in w.analysis_tab._fits
    assert "Doping 0" in w.analysis_tab._fits          # ...but the rungs are fitted

    # ...and the exclusion is stated on the plot rather than left invisible.
    stored = w.analysis_tab.ladder_canvas._footnote
    assert stored is not None, "the ladder drew no footnote"
    assert "Pre-dedoping" in stored[1], stored[1]

    # Fitting it DELIBERATELY, on its own, still works.
    w.analysis_tab.segment_combo.setCurrentIndex(
        w.analysis_tab.segment_combo.findData("Pre-dedoping"))
    w.analysis_tab.on_fit_segment()
    assert "Pre-dedoping" in w.analysis_tab._fits


# 2026-09-30: "Fit all segments" on tab 6 counted the PRE-DEDOPE in its progress
# dialog -- "1 of 17" on a run with 16 rungs -- then skipped it without fitting, so
# the bar also lost a tick doing nothing. It is correctly excluded (no rung), but
# the count has to describe the work.

def test_fit_all_counts_only_the_segments_it_will_actually_fit(analysis_window,
                                                              monkeypatch):
    import numpy as np
    import pandas as pd
    from spec_echem.data import DATA_TYPE_PREDEDOPING, DATA_TYPE_DEDOPING
    from spec_echem.experiment import Segment

    w = analysis_window
    doping = w.results["Doping 0"]
    for label, dtype in (("Dedoping 0", DATA_TYPE_DEDOPING),
                         ("Pre-dedoping", DATA_TYPE_PREDEDOPING)):
        w.results[label] = pd.DataFrame(doping.values, index=doping.index,
                                        columns=doping.columns)
        w.segments_by_label[label] = Segment(label, dtype, 0, 120, 0.1, True)
    band = w.band_tab
    band.refresh_segments()
    assert band.segment_combo.count() == 3          # pre-dedope IS offered singly

    # Capture what the progress dialog is told, without opening one.
    maxima = []

    class _FakeProgress:
        def __init__(self, _text, _cancel, _lo, hi, _parent):
            maxima.append(hi)

        def setWindowModality(self, _m): pass
        def setMinimumDuration(self, _d): pass
        def setLabelText(self, _t): pass
        def setValue(self, _v): pass
        def wasCanceled(self): return False
        def close(self): pass

    monkeypatch.setattr("gui.tabs.band_tab.QProgressDialog", _FakeProgress)
    band.start_spin.setValue(850.0)
    band.stop_spin.setValue(950.0)
    band.on_fit_all()

    # Two rungs, not three: the pre-dedope has no ladder potential.
    assert maxima == [2], maxima
    assert "Pre-dedoping" in band.status.text()      # and it is still named


def test_the_cv_is_not_offered_for_transient_fitting(analysis_window):
    """A CV is a sweep, not a step — there is no transient to fit, so offering it
    would only produce a confident-looking meaningless number."""
    import pandas as pd
    import numpy as np
    from spec_echem.data import DATA_TYPE_CV
    from spec_echem.experiment import Segment

    w = analysis_window
    w.results["CV"] = pd.DataFrame(np.zeros((3, 3)))
    w.segments_by_label["CV"] = Segment("CV", DATA_TYPE_CV, 0, 3, 0.1, True)
    w.analysis_tab.refresh_segments()

    # itemData, not itemText: the combo DISPLAYS "Doping 0  (+0.301 V)" but carries
    # the bare label, which is the key into win.results.
    labels = [w.analysis_tab.segment_combo.itemData(i)
              for i in range(w.analysis_tab.segment_combo.count())]
    assert "Doping 0" in labels and "CV" not in labels


def test_the_window_start_defaults_to_the_current_peak(analysis_window):
    """Where the capacitive spike ends — computed from the data, not guessed."""
    tab = analysis_window.analysis_tab
    tab.on_segment_changed()
    # Numbers, not "start of segment" / "end of segment" (requested).
    assert tab.start_spin.value() == 0.0
    assert tab.start_spin.specialValueText() == ""
    assert tab.stop_spin.value() == pytest.approx(20.0)   # the fixture's last time
    assert tab.stop_spin.specialValueText() == ""
    assert tab._window(None) == (None, None), "untouched = the whole segment"


def test_fitting_a_segment_fills_all_three_traces(analysis_window):
    tab = analysis_window.analysis_tab
    tab.on_fit_segment()

    fits = tab._fits["Doping 0"]
    assert set(fits) == {"absorbance", "current", "charge"}
    assert fits["absorbance"].ok
    # the synthetic absorbance rises with tau = 4 s at the auto-picked polaron band
    assert fits["absorbance"].tau == pytest.approx(4.0, rel=0.25)


def test_the_auto_wavelength_lands_on_the_growing_band(analysis_window):
    """Not the bleach, which is what |dA| would have chosen."""
    tab = analysis_window.analysis_tab
    tab._absorbance_trace("Doping 0")
    assert 850 < tab._wavelength < 950


def test_a_failed_fit_shows_its_reason_instead_of_a_number(analysis_window):
    """Two tiers. A fit that NEVER CONVERGED has nothing to show, so the table says
    "no fit". One rejected by a check has converged and keeps its numbers, marked
    with "!" -- Requested: "please just note the concern from the fit but don't hide the
    results"."""
    import numpy as np
    from spec_echem.analysis import FitResult

    tab = analysis_window.analysis_tab
    tab._show_fits({"absorbance": FitResult("exp", reason="uncertainty too large")})
    assert "no fit" in tab.table.item(0, 2).text()   # never converged
    assert tab.table.item(0, 1).text() == ""       # no beta either


def test_the_ladder_plot_waits_for_a_fit(analysis_window):
    tab = analysis_window.analysis_tab
    tab._draw_ladder()          # nothing fitted yet — must not raise
    tab.on_fit_segment()
    tab.ladder_quantity.setCurrentIndex(tab.ladder_quantity.findData("ratio"))    # and the toggle must not raise either
    tab.ladder_quantity.setCurrentIndex(tab.ladder_quantity.findData("mean_tau"))


# --- Tab 4: the live views ---------------------------------------------------
# Spectra stays the default; kinetics and modulation are what make this tab useful
# DURING a run rather than only after it.

def _ladder_window(window, tmp_path, n_steps=4):
    """A window holding several completed doping segments, as mid-run."""
    import numpy as np
    import pandas as pd
    from spec_echem.data import DATA_TYPE_DOPING
    from spec_echem.experiment import Segment

    wl = np.linspace(400.0, 1100.0, 80)
    t = np.linspace(0.0, 10.0, 40)
    polaron = np.exp(-0.5 * ((wl - 900.0) / 60.0) ** 2)
    pi = np.exp(-0.5 * ((wl - 550.0) / 40.0) ** 2)
    results, segments = {}, {}
    for n in range(n_steps):
        grow = (1.0 - np.exp(-t / 3.0)) * (0.2 + 0.2 * n)   # more doping each step
        a = 1.0 - 1.2 * np.outer(pi, grow) + 0.5 * np.outer(polaron, grow)
        label = f"Doping {n}"
        results[label] = pd.DataFrame(a, index=wl, columns=t)
        segments[label] = Segment(label, DATA_TYPE_DOPING, n, 40, 0.25, True)
    window.results = results
    window.segments_by_label = segments
    window.run_folder = tmp_path
    window.settings.update({"doping_potential_start": 0.2, "doping_potential_step": 0.1,
                            "doping_potential_end": 0.5})
    window.results_tab.refresh_segments()
    return window


def test_spectra_remains_the_default_view(window, tmp_path):
    w = _ladder_window(window, tmp_path)
    assert w.results_tab.view_combo.currentData() == "spectra"


def test_the_modulation_view_builds_one_point_per_step(window, tmp_path):
    """The plot that earns the tab: it must work from partial runs, because catching a
    dying film mid-ladder is the entire point."""
    w = _ladder_window(window, tmp_path, n_steps=3)
    panel = w.analysis_tab.modulation_panel     # moved from Results (2026-12-09)
    panel.refresh()

    line = panel.canvas.ax.get_lines()[0]
    assert len(line.get_xdata()) == 3          # one point per completed step
    assert list(line.get_xdata()) == sorted(line.get_xdata())   # ordered by potential


def test_the_modulation_view_says_so_when_there_is_nothing_yet(window, tmp_path):
    w = _ladder_window(window, tmp_path, n_steps=0)
    panel = w.analysis_tab.modulation_panel
    panel.refresh()                             # must explain, not raise or go blank
    assert panel.canvas.ax.texts


def test_the_kinetics_view_follows_the_growing_band(window, tmp_path):
    """Automatic wavelength must give the polaron, not the larger pi-pi* bleach."""
    w = _ladder_window(window, tmp_path)
    tab = w.results_tab
    tab.view_combo.setCurrentIndex(1)          # kinetics
    tab.on_segment_changed()

    label = tab.canvas.ax.get_lines()[0].get_label()
    assert 850 < float(label.split()[0]) < 950


def test_a_manual_wavelength_overrides_the_automatic_one(window, tmp_path):
    w = _ladder_window(window, tmp_path)
    tab = w.results_tab
    tab.view_combo.setCurrentIndex(1)
    tab.analysis_wl.setValue(550.0)            # the pi-pi* bleach
    tab.on_segment_changed()

    label = tab.canvas.ax.get_lines()[0].get_label()
    assert 520 < float(label.split()[0]) < 580


# --- Tab 5: the fit plot -----------------------------------------------------
# A reported tau is not assessable without the curve beside it, so the tab draws
# data + fit + residuals. These check the plot tracks what the table says.

def test_building_the_tab_does_not_crash_on_the_initial_row_selection(window):
    """selectRow() emits currentCellChanged immediately, so connecting the handler
    before the canvas exists crashed the whole tab at construction."""
    assert window.analysis_tab.fit_canvas is not None
    assert window.analysis_tab.table.currentRow() == 0


def test_the_fit_plot_draws_the_data_and_the_model(analysis_window):
    tab = analysis_window.analysis_tab
    tab.on_fit_segment()
    tab.table.selectRow(0)
    lines = tab.fit_canvas.ax.get_lines()
    assert len(lines) == 2, "expected the data and the fitted curve"
    assert "tau" in lines[1].get_label(), "the fit's stats belong in the legend"


def test_the_residual_panel_exists_and_holds_the_residuals(analysis_window):
    """Overlap alone cannot distinguish exp from stretched at plot size; structure
    in the residuals is what exposes a wrong model."""
    tab = analysis_window.analysis_tab
    tab.on_fit_segment()
    tab.table.selectRow(0)
    assert tab.fit_canvas.resid_ax is not None
    assert len(tab.fit_canvas.resid_ax.get_lines()) >= 1


def _suptitle(fig):
    """Figure.get_suptitle() is matplotlib 3.8+; SpecEchem32 is far older."""
    if hasattr(fig, "get_suptitle"):
        return fig.get_suptitle()
    return fig._suptitle.get_text() if fig._suptitle is not None else ""


def test_selecting_a_table_row_plots_that_trace(analysis_window):
    tab = analysis_window.analysis_tab
    tab.on_fit_segment()
    tab.table.selectRow(0)
    assert "absorbance" in _suptitle(tab.fit_canvas.fig)
    tab.table.selectRow(1)
    assert "current" in _suptitle(tab.fit_canvas.fig)
    assert tab.fit_canvas.ax.get_ylabel() == "Current (A)"


def test_a_failed_fit_still_plots_the_data(analysis_window):
    """The data is exactly what you need in order to choose a better window, so a
    failed fit must not leave an empty canvas."""
    from spec_echem.analysis import FitResult
    tab = analysis_window.analysis_tab
    tab._fits["Doping 0"] = {"absorbance": FitResult("exp", reason="singular")}
    tab.table.selectRow(0)
    tab._draw_fit()
    assert len(tab.fit_canvas.ax.get_lines()) == 1
    assert any("singular" in t.get_text() for t in tab.fit_canvas.ax.texts)


def test_moving_the_wavelength_discards_the_absorbance_fit(analysis_window):
    """A tau belongs to the wavelength it was measured at. Leaving the old number
    on screen beside a curve from somewhere else would silently mislabel it."""
    tab = analysis_window.analysis_tab
    tab.on_fit_segment()
    assert tab._fits["Doping 0"]["absorbance"].ok
    tab.wavelength_spin.setValue(550.0)
    assert "absorbance" not in tab._fits["Doping 0"]
    assert "current" in tab._fits["Doping 0"], "the echem fits are unaffected"


def test_the_stop_time_follows_a_longer_segment(analysis_window, tmp_path):
    """The stop used to be auto-filled with the first segment's length and then
    kept, so moving to a LONGER segment silently fitted only its first part and
    reported a tau for a window the user never chose. 0 means "to the end"."""
    import numpy as np
    from spec_echem.data import DATA_TYPE_DOPING, write_echem_file, EchemData
    from spec_echem.experiment import Segment

    tab = analysis_window.analysis_tab
    tab.on_segment_changed()
    assert tab._window(tab._all_traces("Doping 0"))[1] is None, "no upper bound"

    # a second segment three times as long
    t = np.linspace(0.0, 60.0, 200)
    write_echem_file(
        EchemData(time=t, potential=np.full(200, 0.4),
                  current=3.0e-5 * np.exp(-t / 4.0)),
        DATA_TYPE_DOPING, 1, tmp_path, "run")
    analysis_window.results["Doping 1"] = analysis_window.results["Doping 0"]
    analysis_window.segments_by_label["Doping 1"] = Segment(
        "Doping 1", DATA_TYPE_DOPING, 1, 200, 0.3, True)
    tab.refresh_segments()
    tab.segment_combo.setCurrentIndex(tab.segment_combo.findText("Doping 1"))

    fits = tab._fit_one("Doping 1")
    assert fits["current"].t_last > 55.0, "the fit must reach the end of the segment"


def test_moving_the_window_redraws_the_shading_before_refitting(analysis_window):
    """The workflow is move the edge, look, refit — so the grayed region has to
    follow the spin box immediately, not wait for the next fit."""
    tab = analysis_window.analysis_tab
    tab.on_fit_segment()
    before = len(tab.fit_canvas.ax.patches)
    tab.start_spin.setValue(5.0)
    assert len(tab.fit_canvas.ax.patches) > before, "expected the excluded span"


def test_the_probe_follows_the_polaron_on_dedoping(analysis_window, tmp_path):
    """auto_wavelengths returns (grows, bleaches). On DOPING the polaron grows; on
    DEDOPING it DECAYS while pi-pi* recovers, so taking the growth there hands back
    pi labeled as the polaron. MEASURED on the 2026-07-09 run, where every dedoping
    segment auto-selected ~555 nm instead of ~800 nm."""
    import numpy as np
    import pandas as pd
    from spec_echem.data import DATA_TYPE_DEDOPING
    from spec_echem.experiment import Segment

    tab = analysis_window.analysis_tab
    wl = np.linspace(400.0, 1100.0, 120)
    t = np.linspace(0.0, 20.0, 120)
    frac = 1.0 - np.exp(-t / 4.0)
    pi = np.exp(-0.5 * ((wl - 550.0) / 40.0) ** 2)
    polaron = np.exp(-0.5 * ((wl - 900.0) / 60.0) ** 2)
    # dedoping: the polaron DECAYS, pi-pi* RECOVERS
    a = (0.02 + np.outer(pi, 0.30 + 0.55 * frac)
         + np.outer(polaron, 0.50 * (1.0 - frac)))
    analysis_window.results["Dedoping 0"] = pd.DataFrame(a, index=wl, columns=t)
    analysis_window.segments_by_label["Dedoping 0"] = Segment(
        "Dedoping 0", DATA_TYPE_DEDOPING, 0, 120, 0.1, True)

    probe = tab._probe_wavelength("Dedoping 0", a, wl)
    assert 850 < probe < 950, f"got {probe:.0f} nm — that is the pi band, not the polaron"


# --- a loaded run must be labeled with ITS OWN potentials -------------------

def test_a_loaded_run_is_labeled_from_its_own_metadata(window, tmp_path):
    """The 2026-07-09 run was taken at 0.3/0.5/0.7 V. The GUI defaults give 0.2/0.3/0.4,
    so every graph title read "+0.400 V" for a segment held at +0.700 V -- silently,
    and plausibly. Tab 5's tau-vs-potential axis was plotting against those too."""
    import json
    from gui.tabs.results_tab import _read_run_settings
    from spec_echem.data import segment_potential_text, DATA_TYPE_DOPING

    folder = tmp_path / "20260709_film1"
    folder.mkdir()
    (folder / "20260709_film1_metadata.json").write_text(json.dumps(
        {"settings": {"doping_potential_start": 0.3, "doping_potential_step": 0.2}}))

    window.loaded_run_settings = _read_run_settings(folder)
    text = segment_potential_text(window.label_settings(), DATA_TYPE_DOPING, 2)
    assert text == "+0.700 V", f"labeled {text}, but the run applied +0.700 V"


def test_a_run_with_no_metadata_is_not_given_invented_potentials(window, tmp_path):
    """No label beats a wrong one -- the whole reason segment_potential exists."""
    from gui.tabs.results_tab import _read_run_settings
    from spec_echem.data import segment_potential_text, DATA_TYPE_DOPING

    folder = tmp_path / "hand_assembled"
    folder.mkdir()
    window.loaded_run_settings = _read_run_settings(folder)
    assert window.loaded_run_settings == {}
    assert segment_potential_text(window.label_settings(), DATA_TYPE_DOPING, 2) == ""


def test_starting_a_run_stops_using_a_loaded_run_s_labels(window):
    window.loaded_run_settings = {"doping_potential_start": 9.9,
                                  "doping_potential_step": 0.0}
    assert window.label_settings()["doping_potential_start"] == 9.9
    window.loaded_run_settings = None          # what on_start() does
    assert window.label_settings() is window.settings


def test_the_label_prefers_the_potential_that_was_actually_measured(window, tmp_path):
    """Requested: "can you grab the true potential from the raw data?" The echem file is
    the only source that cannot disagree with the experiment -- metadata records what
    was REQUESTED, and the Parameters tab may describe a different run entirely."""
    import numpy as np
    from spec_echem.data import DATA_TYPE_DOPING, write_echem_file, EchemData
    from spec_echem.experiment import Segment

    t = np.linspace(0.0, 10.0, 50)
    write_echem_file(EchemData(time=t, potential=np.full(50, 0.700),
                               current=np.full(50, 1e-5)),
                     DATA_TYPE_DOPING, 2, tmp_path, "run")
    window.run_folder = tmp_path / "run"
    window._potential_cache.clear()
    # nominal ladder says 0.400 V; the cell saw 0.700 V
    window.loaded_run_settings = {"doping_potential_start": 0.2,
                                  "doping_potential_step": 0.1}
    seg = Segment("Doping 2", DATA_TYPE_DOPING, 2, 50, 0.1, True)
    assert window.segment_potential_text(seg) == "+0.700 V"


def test_the_nominal_ladder_is_used_when_there_is_no_echem_file(window, tmp_path):
    """Spectra without echem still deserve a label, just a weaker-sourced one."""
    from spec_echem.data import DATA_TYPE_DOPING
    from spec_echem.experiment import Segment

    window.run_folder = tmp_path / "empty"
    window._potential_cache.clear()
    window.loaded_run_settings = {"doping_potential_start": 0.3,
                                  "doping_potential_step": 0.2}
    seg = Segment("Doping 2", DATA_TYPE_DOPING, 2, 50, 0.1, True)
    assert window.segment_potential_text(seg) == "+0.700 V"


def test_a_cv_gets_no_single_potential(window):
    from spec_echem.data import DATA_TYPE_CV
    from spec_echem.experiment import Segment
    assert window.segment_potential(
        Segment("CV", DATA_TYPE_CV, 0, 10, 0.1, True)) is None


def test_a_fit_that_did_not_converge_says_so_and_shows_nothing(analysis_window):
    """No parameters means there is genuinely nothing to show -- a statement of fact,
    not a verdict on whether the scientist should see it."""
    from spec_echem.analysis import FitResult
    tab = analysis_window.analysis_tab
    tab._fits["Doping 0"] = {
        "absorbance": FitResult("biexp", reason="singular covariance")}
    tab.table.selectRow(0)
    tab._draw_fit()

    notes = [t for t in tab.fit_canvas.ax.texts if "DID NOT CONVERGE" in t.get_text()]
    assert notes, "must say why there is no curve"
    assert "singular" in notes[0].get_text()
    # The legend is what the notice used to collide with; with no curve it said
    # only "data", so it is not drawn at all.
    assert tab.fit_canvas.ax.get_legend() is None


def test_a_fit_needing_review_shows_a_prominent_boxed_reason(analysis_window):
    """The gray corner text was unreadable and ran straight through the legend. A
    concern about a fit is the one thing on this plot the user must not miss -- and
    it appears ALONGSIDE the curve and the numbers, never instead of them."""
    tab = analysis_window.analysis_tab
    tab.on_fit_segment()
    fit = tab._fits["Doping 0"]["absorbance"]
    fit.ok = False
    fit.reason = "uncertainty too large (tau = 60.77 +/- 83.33)"
    tab.table.selectRow(0)
    tab._draw_fit()

    assert fit.needs_review and not fit.did_not_converge
    labels = [l.get_label() for l in tab.fit_canvas.ax.get_lines()]
    under_review = [l for l in labels if "NEEDS REVIEW" in l]
    assert under_review, f"the concern must appear in the legend: {labels}"
    assert "60.77" in under_review[0], "the numbers that say what to change are kept"
    assert len(tab.fit_canvas.ax.get_lines()) == 2, "data AND the curve under review"
    # amber frame, so the legend itself carries the caution without a covering box
    frame = tab.fit_canvas.ax.get_legend().get_frame()
    assert frame.get_edgecolor()[:3] != (0.0, 0.0, 0.0)


def test_the_segment_selector_names_the_potential(analysis_window):
    """The ladder plots against potential, so the selector has to name one --
    otherwise the only place a potential appears is an axis you cannot map back to
    a segment. The bare label stays as itemData, since it keys win.results."""
    tab = analysis_window.analysis_tab
    tab.refresh_segments()
    assert tab.segment_combo.itemData(0) == "Doping 0"
    assert "Doping 0" in tab.segment_combo.itemText(0)
    assert "V" in tab.segment_combo.itemText(0), tab.segment_combo.itemText(0)


def test_the_controls_sit_beside_the_table_not_above_it(analysis_window):
    """The fit plot is the thing being read; the narrow control form used to take
    the full width and squeeze it into a third."""
    from qtpy.QtWidgets import QSplitter
    tab = analysis_window.analysis_tab
    table_box = tab.table.parent()                 # the table and its click hint
    row = table_box.parent()
    assert isinstance(row, QSplitter)
    assert row.indexOf(table_box) >= 0
    assert row.indexOf(tab.fit_canvas) == -1, "the plot must not share the top row"


def test_the_plotted_trace_row_stays_visibly_selected(analysis_window):
    """Reported from the Win11 rig: the selected row faded to near-white once focus
    left the table, so it was not obvious the rows could be clicked, or which trace
    was plotted. Same strong highlight with or without focus, and a hint."""
    from qtpy.QtGui import QPalette, QColor
    from gui.tabs.analysis_tab import SELECTED_ROW_BG
    tab = analysis_window.analysis_tab
    pal = tab.table.palette()
    assert pal.color(QPalette.Inactive, QPalette.Highlight) == QColor(SELECTED_ROW_BG)
    assert pal.color(QPalette.Active, QPalette.Highlight) == QColor(SELECTED_ROW_BG)
    assert "click" in tab.table_hint.text().lower()
    tab.table.selectRow(1)
    assert [i.row() for i in tab.table.selectionModel().selectedRows()] == [1]


def test_the_window_boxes_step_by_one_data_point(analysis_window):
    """Qt defaults to 1.0. The chrono cadence is 0.1 s, so a click used to jump ten
    data points -- far too coarse for trimming a capacitive spike."""
    tab = analysis_window.analysis_tab
    assert tab.start_spin.singleStep() == pytest.approx(0.1)
    assert tab.stop_spin.singleStep() == pytest.approx(0.1)


def test_the_ladder_says_which_wavelength_it_compared(analysis_window):
    """In auto mode the band is chosen PER SEGMENT -- 867/778/808 nm across the three
    potentials of the 2026-07-09 run -- so comparing tau between them compares different
    parts of the polaron band. The plot must not do that silently."""
    tab = analysis_window.analysis_tab
    tab.wavelength_spin.setValue(900.0)
    tab.on_fit_all()
    assert "900" in tab.ladder_canvas.ax.get_title()

    tab._fit_wl = {"Doping 0": 778.4, "Doping 1": 867.1}
    assert "VARIES" in tab._ladder_probe_text(["Doping 0", "Doping 1"])
    assert "778" in tab._ladder_probe_text(["Doping 0", "Doping 1"])
    # one wavelength, no warning
    tab._fit_wl = {"Doping 0": 800.0, "Doping 1": 800.2}
    assert "VARIES" not in tab._ladder_probe_text(["Doping 0", "Doping 1"])


def test_tab4_auto_polaron_follows_the_polaron_on_dedoping(window, tmp_path):
    """Requested: tab 4's "auto (polaron)" chose pi-pi*. _chosen_wavelength took the band
    that GROWS unconditionally -- right on doping, wrong on dedoping, where the polaron
    decays and pi-pi* recovers. The same bug was fixed in tab 5 and not propagated, so
    both tabs now share analysis.probe_wavelength."""
    import numpy as np
    import pandas as pd
    from spec_echem.data import DATA_TYPE_DEDOPING
    from spec_echem.experiment import Segment

    wl = np.linspace(400.0, 1100.0, 120)
    t = np.linspace(0.0, 20.0, 120)
    frac = 1.0 - np.exp(-t / 4.0)
    pi = np.exp(-0.5 * ((wl - 550.0) / 40.0) ** 2)
    polaron = np.exp(-0.5 * ((wl - 800.0) / 60.0) ** 2)
    a = (0.02 + np.outer(pi, 0.30 + 0.55 * frac)          # pi RECOVERS
         + np.outer(polaron, 0.50 * (1.0 - frac)))        # polaron DECAYS
    df = pd.DataFrame(a, index=wl, columns=t)
    window.results = {"Dedoping 0": df}
    window.segments_by_label = {
        "Dedoping 0": Segment("Dedoping 0", DATA_TYPE_DEDOPING, 0, 120, 0.1, True)}

    chosen = window.results_tab._chosen_wavelength(df, "Dedoping 0")
    assert 740 < chosen < 880, f"got {chosen:.0f} nm — that is pi, not the polaron"


def test_clicking_the_spectrum_sets_the_analysis_wavelength(window):
    """Requested: "seems helpful to have a cursor on the spectra view to move so you don't
    have to estimate a place to determine WL"."""
    from types import SimpleNamespace
    r = window.results_tab
    r.view_combo.setCurrentIndex(0)                      # spectra view
    r._on_spectra_click(SimpleNamespace(inaxes=r.canvas.ax, xdata=812.3, ydata=0.1))
    assert r.analysis_wl.value() == pytest.approx(812.3)

    # a click on the kinetics view is a time, not a wavelength
    r.analysis_wl.setValue(700.0)
    r.view_combo.setCurrentIndex(1)
    r._on_spectra_click(SimpleNamespace(inaxes=r.canvas.ax, xdata=12.0, ydata=0.1))
    assert r.analysis_wl.value() == pytest.approx(700.0)


# --- the ladder: doping vs dedoping, and which traces to show ----------------

def _doping_dedoping_pair(window, tmp_path):
    """One doping/dedoping pair at run 0, doped to +0.6 V, dedoped at -0.5 V."""
    import numpy as np
    import pandas as pd
    from spec_echem.data import (DATA_TYPE_DOPING, DATA_TYPE_DEDOPING,
                                 write_echem_file, EchemData)
    from spec_echem.experiment import Segment

    wl = np.linspace(400.0, 1100.0, 60)
    t = np.linspace(0.0, 20.0, 120)
    frac = 1.0 - np.exp(-t / 3.0)
    polaron = np.exp(-0.5 * ((wl - 800.0) / 60.0) ** 2)
    window.results = {
        "Doping 0": pd.DataFrame(0.02 + np.outer(polaron, 0.4 * frac), index=wl, columns=t),
        "Dedoping 0": pd.DataFrame(0.02 + np.outer(polaron, 0.4 * (1 - frac)),
                                   index=wl, columns=t)}
    window.segments_by_label = {
        "Doping 0": Segment("Doping 0", DATA_TYPE_DOPING, 0, 120, 0.1, True),
        "Dedoping 0": Segment("Dedoping 0", DATA_TYPE_DEDOPING, 0, 120, 0.1, True)}
    for dt, v in ((DATA_TYPE_DOPING, 0.6), (DATA_TYPE_DEDOPING, -0.5)):
        write_echem_file(EchemData(time=t, potential=np.full(120, v),
                                   current=3e-5 * np.exp(-t / 3.0)), dt, 0, tmp_path, "run")
    window.run_folder = tmp_path / "run"
    window._potential_cache.clear()
    window.analysis_tab.refresh_segments()
    return window.analysis_tab


def _series_names(ax):
    """Named series on an axes, whether drawn with plot() or errorbar().

    errorbar puts the label on its CONTAINER and leaves the underlying lines as
    _nolegend_, so reading ax.get_lines() alone silently sees nothing.
    """
    names = [l.get_label() for l in ax.get_lines()]
    names += [c.get_label() for c in ax.containers]
    return [n for n in names if n and not n.startswith("_")]


def test_dedoping_plots_against_the_potential_it_was_doped_to(window, tmp_path):
    """Every dedoping segment is held at the same -0.5 V, so against its own potential
    all of them stack on one x and the joining line means nothing. What distinguishes
    them is how far the film was doped first."""
    tab = _doping_dedoping_pair(window, tmp_path)
    dedope = window.segments_by_label["Dedoping 0"]
    assert window.segment_potential(dedope) == pytest.approx(-0.5, abs=0.01)
    assert tab._ladder_potential(dedope) == pytest.approx(0.6, abs=0.01)


def test_the_ladder_separates_doping_from_dedoping(window, tmp_path):
    tab = _doping_dedoping_pair(window, tmp_path)
    tab.on_fit_all()
    names = _series_names(tab.ladder_canvas.ax)
    assert "absorbance (doping)" in names
    assert "absorbance (dedoping)" in names
    assert tab.ladder_canvas.ax.get_xlabel() == "Potential doped to (V)"


def test_charge_is_off_the_ladder_by_default_but_still_fitted(window, tmp_path):
    """Charge tau runs ~100x the others and squashes the rest flat, so it starts
    unticked (requested). It is still fitted -- only the ladder leaves it out."""
    tab = _doping_dedoping_pair(window, tmp_path)
    tab.on_fit_all()
    assert not tab.trace_checks["charge"].isChecked()
    assert not any("charge" in n for n in _series_names(tab.ladder_canvas.ax))
    assert any("absorbance" in n for n in _series_names(tab.ladder_canvas.ax))
    assert all("charge" in fits for fits in tab._fits.values())
    tab.trace_checks["charge"].setChecked(True)
    assert any("charge" in n for n in _series_names(tab.ladder_canvas.ax))


def test_the_modulation_view_is_doping_only(window, tmp_path):
    """Requested: dedoping points "are not part of the main ladder". Every dedoping
    segment sits at the same potential, so they piled onto one x inside the doping
    curve and dragged the line back across it. Tab 5 carries both directions."""
    tab = _doping_dedoping_pair(window, tmp_path)   # one doping + one dedoping
    r = window.analysis_tab.modulation_panel
    r.refresh()

    lines = r.canvas.ax.get_lines()
    assert lines, "expected a modulation curve"
    xs = [x for line in lines for x in line.get_xdata()]
    assert xs, "expected at least the doping point"
    assert all(x > 0 for x in xs), f"a dedoping point leaked in: {xs}"
    assert "doping ladder" in r.canvas.ax.get_title()


# --- "auto (polaron)" has to say which wavelength it picked ------------------

def test_tab5_shows_the_wavelength_auto_resolved_to(analysis_window):
    """Requested: the number speaks for itself. With auto on, the BOX holds the
    resolved wavelength -- not a placeholder beside a separate readout."""
    tab = analysis_window.analysis_tab
    tab.on_fit_segment()
    assert tab.wl_auto.isChecked()
    assert 850 < tab.wavelength_spin.value() < 950     # the growing polaron band
    tab.wavelength_spin.setValue(650.0)
    assert not tab.wl_auto.isChecked(), "a typed value is a choice -- auto goes off"
    tab.on_fit_segment()
    assert tab.wavelength_spin.value() == pytest.approx(650.0)


def test_tab4_shows_the_wavelength_auto_resolved_to(window, tmp_path):
    _doping_dedoping_pair(window, tmp_path)
    r = window.results_tab
    r.refresh_segments()
    r.on_segment_changed()
    assert r.wl_auto.isChecked()
    assert r.analysis_wl.value() > 0, "the box must show the resolved number"


def test_typing_a_wavelength_turns_auto_off_and_sticks(window, tmp_path):
    """Once typed, the box must keep the user's value -- not be overwritten by the
    next automatic resolution."""
    _doping_dedoping_pair(window, tmp_path)
    r = window.results_tab
    r.refresh_segments()
    r.on_segment_changed()
    r.analysis_wl.setValue(550.0)
    assert not r.wl_auto.isChecked()
    r.on_segment_changed()
    assert r.analysis_wl.value() == pytest.approx(550.0)
    r.wl_auto.setChecked(True)
    assert r.analysis_wl.value() != pytest.approx(550.0), "auto resolves again"


def test_a_cv_gets_an_automatic_polaron_from_its_most_doped_point(window, tmp_path):
    """Reported from the bench: the CV kinetics view drew nothing until a wavelength
    was typed. End-minus-start sees only drift on a CV, so the comparison is against
    the most-doped spectrum instead."""
    import numpy as np
    import pandas as pd
    from spec_echem.data import DATA_TYPE_CV
    from spec_echem.experiment import Segment

    wl = np.linspace(400.0, 1100.0, 141)
    t = np.linspace(0.0, 40.0, 81)
    doping = np.sin(np.pi * t / 40.0)
    polaron = np.exp(-0.5 * ((wl - 800.0) / 50.0) ** 2)
    pi = np.exp(-0.5 * ((wl - 520.0) / 40.0) ** 2)
    a = 0.02 + np.outer(pi, 0.8 - 0.4 * doping) + np.outer(polaron, 0.3 * doping)
    df = pd.DataFrame(a, index=wl, columns=t)
    window.results = {"CV": df}
    window.segments_by_label = {"CV": Segment("CV", DATA_TYPE_CV, 0, 81, 0.1, True)}
    r = window.results_tab
    assert r._chosen_wavelength(df, "CV") == pytest.approx(800.0, abs=10.0)
    assert r.analysis_wl.value() == pytest.approx(800.0, abs=10.0)


# --- loading a big run must not look like a hang ----------------------------

def test_reading_segments_reports_progress(window, tmp_path):
    """Requested: "the GUI goes silent which may make the user wonder if it is working
    since it takes a while to load a large folder"."""
    from spec_echem.data import DATA_TYPE_DOPING

    seen = []
    segs = [("Doping 0", DATA_TYPE_DOPING, 0, tmp_path / "missing0.txt"),
            ("Doping 1", DATA_TYPE_DOPING, 1, tmp_path / "missing1.txt")]
    r = window.results_tab
    results, by_label, errors, cancelled = r._read_segments(
        segs, lambda done, total, name: (seen.append((done, total)), True)[1])

    assert not cancelled
    assert seen[0] == (0, 2) and seen[-1] == (2, 2), seen
    assert len(errors) == 2, "unreadable files are reported, not raised"


def test_cancelling_a_load_leaves_nothing_half_read(window, tmp_path):
    """A cancelled load must not leave a PARTIAL run in place.

    Note the window is not restored either: on_load_run releases the previous run
    BEFORE reading, because holding both at once doubles peak memory and that is
    fatal on the 32-bit build. Cancel therefore means "nothing loaded", not "back
    to what you had".
    """
    from spec_echem.data import DATA_TYPE_DOPING
    segs = [("Doping 0", DATA_TYPE_DOPING, 0, tmp_path / "a.txt"),
            ("Doping 1", DATA_TYPE_DOPING, 1, tmp_path / "b.txt")]
    r = window.results_tab
    before = dict(window.results)
    results, by_label, errors, cancelled = r._read_segments(
        segs, lambda done, total, name: done < 1)     # cancel on the second
    assert cancelled
    assert window.results == before, "the window must not be touched mid-load"


def test_the_table_reports_the_same_statistic_the_plot_draws(analysis_window):
    """Requested: "the errors are labeled SDs. Is that really the case or are they 95%
    CIs?" The column WAS a 1-sigma SD on the raw tau while the error bars were a 95%
    CI on <tau> -- different statistics on different quantities, unlabeled."""
    tab = analysis_window.analysis_tab
    tab.on_fit_segment()
    header = tab.table.horizontalHeaderItem(2).text()
    assert "95% CI" in header and "mean tau" in header, header

    fit = tab._fits["Doping 0"]["absorbance"]
    cell = tab.table.item(0, 2).text()
    assert f"{fit.mean_tau:.4g}" in cell
    assert f"{fit.mean_tau_ci95:.2g}" in cell
    # the raw tau's own SD is still reachable, just not masquerading as the CI
    assert "1 SD" in tab.table.item(0, 2).toolTip()


def test_the_ladder_says_what_its_bars_are(analysis_window):
    tab = analysis_window.analysis_tab
    tab.on_fit_all()
    assert "95% CI" in tab.ladder_canvas.ax.get_title()


def test_loading_a_run_releases_the_previous_one(window, tmp_path):
    """the user loaded a second run without restarting and every segment failed with
    "Unable to allocate 40.6 MiB". Building the new run alongside the old doubles
    peak memory, which the 32-bit build cannot survive."""
    import numpy as np
    import pandas as pd
    from spec_echem.data import DATA_TYPE_DOPING
    from spec_echem.experiment import Segment

    window.results = {"Doping 0": pd.DataFrame(np.zeros((4, 4)))}
    window.segments_by_label = {
        "Doping 0": Segment("Doping 0", DATA_TYPE_DOPING, 0, 4, 0.1, True)}
    window.analysis_tab._fits["Doping 0"] = {"absorbance": object()}
    window.loaded_run_settings = {"doping_potential_start": 0.2}

    window.results_tab._release_loaded_run()

    assert window.results == {}
    assert window.segments_by_label == {}
    assert window.loaded_run_settings is None
    assert window.analysis_tab._fits == {}, "stale fits pin the old arrays too"


def test_clicking_a_wavelength_carries_it_to_the_analysis_tab(window, tmp_path):
    """Requested: "if the vertical line has been clicked / selected in tab 4, then that WL
    should be used instead of Auto(polaron) as there was likely some intention of the
    user on that WL." A click is a deliberate choice of band."""
    from types import SimpleNamespace
    _doping_dedoping_pair(window, tmp_path)
    r, a = window.results_tab, window.analysis_tab
    assert a.wl_auto.isChecked()                       # automatic to begin with

    r.view_combo.setCurrentIndex(0)                    # spectra view
    r._on_spectra_click(SimpleNamespace(inaxes=r.canvas.ax, xdata=735.6, ydata=0.1))

    assert r.analysis_wl.value() == pytest.approx(735.6)
    assert a.wavelength_spin.value() == pytest.approx(735.6)
    assert not a.wl_auto.isChecked(), "the clicked band must be the one fitted"


def test_typing_a_wavelength_in_tab4_does_not_move_tab5(window, tmp_path):
    """Typing is often just reading a value off the spectrum; only a click on the
    plot is taken as choosing the band to fit."""
    _doping_dedoping_pair(window, tmp_path)
    r, a = window.results_tab, window.analysis_tab
    r.analysis_wl.setValue(612.0)
    assert a.wl_auto.isChecked()


def test_there_is_no_auto_start_checkbox(analysis_window):
    """Requested: "I don't see a point of the auto start check box." It computed a start
    from the peak |I|, which on a potential step is the FIRST sample -- so it
    resolved to 0 and excluded nothing. A control whose only setting was the default."""
    tab = analysis_window.analysis_tab
    assert not hasattr(tab, "auto_start_check")
    assert tab.start_spin.isEnabled()


def test_a_fit_needing_review_keeps_its_numbers_everywhere(analysis_window):
    """Requested: "please just note the concern from the fit but don't hide the results in
    the fit or in the kinetics vs pot plots." A rejected fit that CONVERGED shows its
    value in the table, its curve on the plot, and its point on the ladder."""
    import numpy as np

    tab = analysis_window.analysis_tab
    tab.on_fit_segment()
    fit = tab._fits["Doping 0"]["absorbance"]
    # force the rejection without touching the parameters
    fit.ok, fit.reason = False, "tau exceeds 10x the window - not measurable from it"
    tab._show_fits(tab._fits["Doping 0"])
    tab.table.selectRow(0)
    tab._draw_fit()
    tab._draw_ladder()

    cell = tab.table.item(0, 2).text()
    assert "?" in cell and f"{fit.mean_tau:.4g}" in cell, cell
    assert "NEEDS REVIEW" in tab.table.item(0, 2).toolTip()

    # the curve is drawn, and the concern rides in the legend beside the numbers
    assert len(tab.fit_canvas.ax.get_lines()) == 2
    assert any("NEEDS REVIEW" in l.get_label()
               for l in tab.fit_canvas.ax.get_lines())

    # and the ladder plots the point instead of leaving a gap
    ys = [v for line in tab.ladder_canvas.ax.get_lines()
          for v in line.get_ydata() if np.isfinite(v)]
    assert ys, "the flagged point must still appear on the ladder"


def test_the_all_fits_table_carries_every_fitted_parameter(analysis_window, tmp_path):
    """The columns are built from MODELS for whichever models are present. An earlier
    version showed only tau, beta and <tau> because exp has three parameters, biexp
    five and stretched four -- but that dropped the prefactors, the second time
    constant, y(0) and the residual split, which is most of what a fit says."""
    from gui.tabs.analysis_tab import AllFitsDialog
    tab = analysis_window.analysis_tab
    tab.model_combo.setCurrentIndex(1)              # biexp: the widest parameter set
    tab.on_fit_all()

    rows = []
    for i in range(tab.segment_combo.count()):
        label = tab.segment_combo.itemData(i)
        traces = tab._all_traces(label)
        for trace, fit in (tab._fits.get(label) or {}).items():
            rows.append({"segment": label, "potential": 0.3, "direction": "doping",
                         "trace": trace, "wavelength": 800.0, "fit": fit,
                         "split": fit.residual_split(*traces[trace])
                                  if trace in traces else None})
    assert rows, "the fixture should have produced fits"

    dialog = AllFitsDialog(rows, tab)
    headers = [dialog.table.horizontalHeaderItem(c).text()
               for c in range(dialog.table.columnCount())]
    for wanted in ("segment", "V", "trace", "model", "mean tau (s)", "95% CI",
                   "y(0)", "n pts", "resid noise", "resid model-miss", "status"):
        assert wanted in headers, headers
    # every biexp parameter, each with its SD
    for name in ("A", "B1", "tau1", "B2", "tau2"):
        assert f"{name} +/- SD" in headers, headers
    # and no empty columns for parameters this model does not have
    assert "beta +/- SD" not in headers, headers
    assert dialog.table.rowCount() == len(rows)
    assert dialog.table.item(0, 0).text(), "rows must be populated"


def test_the_all_fits_table_exports_csv(analysis_window, tmp_path):
    """Requested as "the table of csv data" -- so it should actually produce some."""
    from gui.tabs.analysis_tab import AllFitsDialog
    tab = analysis_window.analysis_tab
    tab.on_fit_all()
    rows = [{"segment": "Doping 0", "potential": 0.3, "direction": "doping",
             "trace": t, "wavelength": 800.0, "fit": f, "split": None}
            for t, f in tab._fits["Doping 0"].items()]

    text = AllFitsDialog(rows, tab)._csv()
    lines = text.strip().splitlines()
    assert len(lines) == len(rows) + 1, "a header plus one line per fit"
    assert lines[0].startswith("segment,V,direction,trace")
    assert "tau" in lines[0] and "status" in lines[0]


def test_the_ladder_can_use_a_log_axis(analysis_window):
    """One needs-review point can sit 10^11 above the rest -- a charge integral that
    never settles inside the window. Log makes both readable instead of dropping it."""
    tab = analysis_window.analysis_tab
    tab.on_fit_all()
    assert tab.ladder_canvas.ax.get_yscale() == "linear"
    tab.log_y_check.setChecked(True)
    assert tab.ladder_canvas.ax.get_yscale() == "symlog"


def test_an_off_scale_review_point_is_called_out(analysis_window):
    """Explain why the plot went flat, rather than leaving it to be worked out."""
    tab = analysis_window.analysis_tab
    tab.on_fit_all()
    series = {"charge (doping)": [10.0, 12.0], "charge (dedoping)": [1.0e12, 8.0]}
    flags = {"charge (dedoping)": [True, False]}
    hint = tab._needs_review_spread(series, flags)
    assert hint and "log y" in hint, hint
    # and no nagging when the flagged point is in range
    assert tab._needs_review_spread(
        {"a": [10.0, 12.0]}, {"a": [True, False]}) is None


def test_a_fit_needing_review_still_shows_every_parameter(analysis_window):
    """Requested: "you still are not plotting all of the fit data on the fit graph in the
    legend... I see the amber box but only tau is shown."

    plot_fit took ONE `note` argument for both the legend and the banner, so a fit
    under review lost every parameter to a fixed label. A fit under review needs its
    numbers MORE than a clean one -- they are how the concern gets judged."""
    tab = analysis_window.analysis_tab
    tab.on_fit_segment()
    fit = tab._fits["Doping 0"]["absorbance"]
    fit.ok, fit.reason = False, "tau (1.51e+11 s) exceeds 10x the 60 s window"
    tab.table.selectRow(0)
    # The full legend; short is the default since 2026-12-09 (next test).
    tab.legend_combo.setCurrentIndex(tab.legend_combo.findData("full"))
    tab._draw_fit()

    legend = [l.get_label() for l in tab.fit_canvas.ax.get_lines()]
    fit_label = [l for l in legend if "tau" in l]
    assert fit_label, f"the legend lost the parameters: {legend}"
    for wanted in ("A =", "B =", "tau =", "mean tau", "resid:"):
        assert wanted in fit_label[0], f"{wanted} missing from:\n{fit_label[0]}"
    # and the concern rides with them, not instead of them
    assert "NEEDS REVIEW" in fit_label[0]


def _fit_label(tab):
    return next(l.get_label() for l in tab.fit_canvas.ax.get_lines()
                if "tau" in l.get_label())


def test_the_short_legend_is_the_default_and_withholds_nothing(analysis_window):
    """docs/fit-legend-plan.md (2026-12-09): the full legend ran to 14 lines and
    covered the plot. Short keeps the time constants with their prefactors and the
    concern in a few words; the whole reason goes under the plot."""
    tab = analysis_window.analysis_tab
    assert tab.legend_combo.currentData() == "short"
    tab.on_fit_segment()
    fit = tab._fits["Doping 0"]["absorbance"]
    fit.ok, fit.reason = False, "tau (1.51e+11 s) exceeds 10x the 60 s window"
    fit.short_reason = "tau too long for the window"
    tab.table.selectRow(0)
    tab._draw_fit()
    label = _fit_label(tab)
    assert "tau = " in label and "(B " in label
    assert "NEEDS REVIEW: tau too long for the window" in label
    for gone in ("A =", "pts", "resid:"):
        assert gone not in label, gone
    under = [t.get_text() for t in tab.fit_canvas.fig.texts]
    assert any("1.51e+11 s) exceeds 10x" in t for t in under), under
    assert len(label.splitlines()) < len(fit.describe())


def test_the_short_legend_shows_y0_only_when_it_disagrees(analysis_window):
    tab = analysis_window.analysis_tab
    tab.on_fit_segment()
    tab.table.selectRow(0)
    tab._draw_fit()
    assert "y(0)" not in _fit_label(tab)                    # a good fit agrees
    import numpy as np
    fit = tab._fits["Doping 0"]["absorbance"]
    fit.params = np.array(fit.params, dtype=float)
    fit.params[0] += 0.05                                   # move A, so y(0) moves
    tab._draw_fit()
    assert "! y(0)" in _fit_label(tab)
    # ...but not when that difference is inside 3 x the residual noise.
    fit.residual_split = lambda t, y: (1.0, 0.0, 0.0)
    tab._draw_fit()
    assert "y(0)" not in _fit_label(tab)


def test_the_fit_export_offers_short_full_or_no_legend(analysis_window):
    from gui.widgets.figure_dialog import FigureDialog

    tab = analysis_window.analysis_tab
    tab.on_fit_segment()
    tab.table.selectRow(0)
    tab._draw_fit()
    canvas = tab.fit_canvas
    dialog = FigureDialog(tab, canvas, canvas.last_draw(),
                          draw_legend=canvas.last_draw_legends(),
                          legend=canvas.last_legend())
    assert dialog.legend_combo.isVisibleTo(dialog)
    assert dialog.legend_combo.currentData() == "short"     # follows the screen
    sizes = {}
    for mode in ("short", "full", "none"):
        dialog.legend_combo.setCurrentIndex(dialog.legend_combo.findData(mode))
        legend = dialog._fig.axes[0].get_legend() or dialog._fig.axes[1].get_legend()
        sizes[mode] = 0 if legend is None else len(legend.get_texts()[-1]
                                                   .get_text().splitlines())
    assert sizes["none"] == 0 < sizes["short"] < sizes["full"]
    dialog.close()
    # It starts from the legend on screen.
    tab.legend_combo.setCurrentIndex(tab.legend_combo.findData("full"))
    dialog = FigureDialog(tab, canvas, canvas.last_draw(),
                          draw_legend=canvas.last_draw_legends(),
                          legend=canvas.last_legend())
    assert dialog.legend_combo.currentData() == "full"
    dialog.close()
    # Plots that are not fits do not offer it.
    canvas.show_message("nothing")
    assert canvas.last_draw_legends() is None


def test_the_model_equation_sits_beside_the_model_choice(analysis_window):
    """Requested: "what are A and B again?" then "why don't you put the equation to the
    right of the model choice area above instead of adding yet more info in the
    graph?" It belongs where the model is chosen; the legend is already dense."""
    tab = analysis_window.analysis_tab
    for index, expected in ((0, "A + B*exp(-t/tau)"),
                            (1, "A + B1*exp(-t/tau1) + B2*exp(-t/tau2)"),
                            (2, "A + B*exp(-(t/tau)^beta)")):
        tab.model_combo.setCurrentIndex(index)
        assert tab.model_formula.text() == expected

    # and it is NOT duplicated into the plot legend
    tab.on_fit_segment()
    fit = tab._fits["Doping 0"]["absorbance"]
    assert not any("exp(" in line for line in fit.describe())


# --- density of states: Analysis > CV (on the Data tab until 2026-12-10) ------

def _cv_window(window, tmp_path, **settings):
    """A window holding one CV segment with a real triangular sweep on disk.
    Returns the Analysis CV panel, drawn."""
    import numpy as np
    import pandas as pd
    from spec_echem.data import DATA_TYPE_CV, write_echem_file, EchemData
    from spec_echem.experiment import Segment

    t = np.linspace(0.0, 6.0, 1200)
    v = -0.5 + 1.2 * np.abs(((t + 0.5) % 2.0) - 1.0)
    write_echem_file(EchemData(time=t, potential=v, current=1e-4 * np.gradient(v, t)),
                     DATA_TYPE_CV, 0, tmp_path, "run")
    wl = np.linspace(400.0, 1100.0, 20)
    window.results = {"CV": pd.DataFrame(np.zeros((20, 5)), index=wl,
                                         columns=[0.0, 1.0, 2.0, 3.0, 4.0])}
    window.segments_by_label = {"CV": Segment("CV", DATA_TYPE_CV, 0, 5, 0.1, True)}
    window.run_folder = tmp_path / "run"
    window.loaded_run_settings = dict({"cv_scan_rate": 100.0}, **settings)
    window._potential_cache.clear()
    panel = window.analysis_tab.cv_panel
    panel.refresh()
    return panel


def _texts(panel):
    return " ".join(t.get_text() for t in panel.canvas.fig.texts)


def test_the_dos_is_on_the_cv_tab_and_no_longer_on_data(window, tmp_path):
    """Phase 3 (2026-12-10): the DOS moved from the Data tab's Optical views to
    Analysis > CV, which replaces the placeholder."""
    r = window.results_tab
    views = [r.view_combo.itemData(i) for i in range(r.view_combo.count())]
    assert "dos" not in views
    assert "Analysis > CV" in r.view_combo.toolTip()
    assert not hasattr(r, "dos_vmax")

    p = _cv_window(window, tmp_path)
    tabs = window.analysis_tab.sub_tabs
    assert tabs.widget(tabs.indexOf(p)) is p and tabs.tabText(tabs.indexOf(p)) == "CV"
    assert p.canvas.ax.get_lines(), "a CV should produce curves"
    assert "Density of states" in p.canvas.ax.get_title()
    # One run: range and rate on a second line, as on the CV titles (2026-12-21)
    import re
    assert re.fullmatch(r"Density of states\n-0\.49\d to \+0\.69\d V, [\d.]+ mV/s",
                        p.canvas.ax.get_title()), p.canvas.ax.get_title()


def test_the_dos_needs_a_cv(window, tmp_path):
    """A run with no CV says so rather than drawing nonsense."""
    window.run_folder = tmp_path / "empty"
    window.run_folder.mkdir()
    window.results, window.segments_by_label = {}, {}
    p = window.analysis_tab.cv_panel
    p.refresh()
    assert not p.canvas.ax.get_lines()
    assert "no CV" in p.runs_label.text()


def test_the_dos_falls_back_to_dQdV_without_a_film_volume(window, tmp_path):
    """0 area means unknown, and the axis says dQ/dV rather than a volume being
    invented -- the electroactive area is not something to guess."""
    window.settings["film_area_cm2"] = 0.0
    p = _cv_window(window, tmp_path, film_thickness_nm=150.0, film_area_cm2=0.0)
    assert "dQ/dV" in p.canvas.ax.get_ylabel()

    p.win.loaded_run_settings["film_area_cm2"] = 1.0
    p.refresh()
    assert "eV^-1 cm^-3" in p.canvas.ax.get_ylabel()


def test_the_scan_rate_is_measured_from_the_data_not_the_form(window, tmp_path):
    """CV.txt has no time column, but the CV's spectra carry corrected times, and
    total path swept / elapsed time is the rate -- prefer the data over the form."""
    p = _cv_window(window, tmp_path, film_thickness_nm=150.0, film_area_cm2=1.6)
    assert "measured" in _texts(p)
    p.win.loaded_run_settings["cv_scan_rate"] = 999999.0     # absurd, and ignored
    p.refresh()
    assert "measured" in _texts(p)


def test_the_nominal_rate_is_the_fallback_when_the_data_cannot_give_one(window, tmp_path):
    """One time point means no duration. Then the run's recorded rate is used --
    converted from mV/s, which if got wrong scales the whole answer by 1000."""
    import numpy as np
    import pandas as pd
    p = _cv_window(window, tmp_path, film_thickness_nm=150.0, film_area_cm2=1.6)
    wl = np.linspace(400.0, 1100.0, 20)
    window.results["CV"] = pd.DataFrame(np.zeros((20, 1)), index=wl, columns=[0.0])
    p.refresh()
    assert "nominal" in _texts(p)
    first = float(np.nanmax(p.canvas.ax.get_lines()[0].get_ydata()))

    p.win.loaded_run_settings["cv_scan_rate"] = 1000.0          # 10x faster
    p.refresh()
    second = float(np.nanmax(p.canvas.ax.get_lines()[0].get_ydata()))
    assert second == pytest.approx(first / 10.0, rel=1e-6)


def test_the_film_geometry_defaults_are_the_bench_geometry(window):
    """Requested: 150 nm spin-coated, and 2 cm immersed x 0.8 cm wide because the ITO/FTO
    slide has to clear a 1 cm cell. Both are starting points to check per run, not
    constants -- the area scales the DOS directly."""
    settings = window.collect_settings()
    assert settings["film_thickness_nm"] == pytest.approx(150.0)
    assert settings["film_area_cm2"] == pytest.approx(1.6)   # 2.0 x 0.8


def test_film_geometry_may_come_from_the_form_for_an_older_run(window, tmp_path):
    """Segment potentials must NEVER come from the form. Film geometry is the
    opposite case: it is recorded nowhere in older data, so the form is the only
    place it can come from, and the footnote says when it did."""
    window.settings["film_thickness_nm"] = 150.0
    window.settings["film_area_cm2"] = 1.6
    p = _cv_window(window, tmp_path)          # run settings carry no geometry
    assert "eV^-1 cm^-3" in p.canvas.ax.get_ylabel(), "the form's geometry should be used"
    assert "Parameters tab" in _texts(p)


def test_a_film_size_edited_on_the_film_bar_reaches_the_dos(window, tmp_path):
    """Asked 2026-11-20: editing the film elsewhere did not change the DOS. The CV
    tab reads the film bar, and an edit there redraws it."""
    import numpy as np
    from spec_echem import film
    p = _cv_window(window, tmp_path, film_thickness_nm=150.0, film_area_cm2=1.6)
    window.tabs.setCurrentWidget(window.analysis_tab)
    window.analysis_tab.show_tab("CV")
    assert p.isVisible()
    before = float(np.nanmax(p.canvas.ax.get_lines()[0].get_ydata()))

    entry = film.new_entry(300.0, 1.6, "measured")             # twice as thick
    assert window.analysis_tab.film_bar._add_film(entry)
    after = float(np.nanmax(p.canvas.ax.get_lines()[0].get_ydata()))
    assert after == pytest.approx(before / 2.0, rel=1e-6)       # half the density
    assert "300 nm" in _texts(p) and "measured" in _texts(p)


def test_the_dos_axis_can_be_linear_and_then_keeps_every_point(window, tmp_path):
    """Requested 2026-12-09: a log/linear toggle on the DOS. Log stays the default;
    linear draws the non-positive points the log axis has to drop."""
    import numpy as np
    p = _cv_window(window, tmp_path, film_thickness_nm=150.0, film_area_cm2=1.6)
    assert p.scale_combo.currentData() == "log"
    assert p.canvas.ax.get_yscale() == "log"
    p.scale_combo.setCurrentIndex(p.scale_combo.findData("linear"))
    assert p.canvas.ax.get_yscale() == "linear"
    assert "omitted (log axis)" not in _texts(p)
    # the log follows the DOS across a transpose; linear stays linear
    p.energy_y.setChecked(True)
    assert p.canvas.ax.get_xscale() == "linear"
    p.scale_combo.setCurrentIndex(p.scale_combo.findData("log"))
    assert p.canvas.ax.get_xscale() == "log"


def _gaussian_cv(window, tmp_path, lag_v=0.0):
    """_cv_window, with the current of a film whose C(V) is a Gaussian at +0.2 V, so
    the DOS has a peak and the Gaussian model is drawn. `lag_v` shifts the reducing
    peak, as a film that cannot keep up does: NOT AT EQUILIBRIUM."""
    import numpy as np
    from spec_echem.data import DATA_TYPE_CV, write_echem_file, EchemData
    p = _cv_window(window, tmp_path, film_thickness_nm=150.0, film_area_cm2=1.6)
    t = np.linspace(0.0, 6.0, 1200)
    v = -0.5 + 1.2 * np.abs(((t + 0.5) % 2.0) - 1.0)
    rate = np.gradient(v, t)
    centre = np.where(rate > 0, 0.2, 0.2 - lag_v)
    i = 1e-3 * np.exp(-0.5 * ((v - centre) / 0.1) ** 2) * rate
    write_echem_file(EchemData(time=t, potential=v, current=i), DATA_TYPE_CV, 0,
                     tmp_path, "run")
    p.refresh()
    return p


def _labels(panel):
    return [line.get_label() for line in panel.canvas.ax.get_lines()]


def test_the_fit_curves_can_be_turned_off(window, tmp_path):
    """Requested 2026-12-11: a box for the Gaussian fits. Off takes the model
    curves away; the data and the fitted widths in its label stay."""
    p = _gaussian_cv(window, tmp_path)
    assert p.fits_check.isChecked()
    models = [lb for lb in _labels(p) if "Gaussian" in lb]
    assert models, _labels(p)
    widths = [lb for lb in _labels(p) if "sigma =" in lb]
    p.fits_check.setChecked(False)
    assert not [lb for lb in _labels(p) if "Gaussian" in lb or "exp tail" in lb]
    assert [lb for lb in _labels(p) if "sigma =" in lb] == widths
    p.fits_check.setChecked(True)
    assert [lb for lb in _labels(p) if "Gaussian" in lb] == models
    # A model is dotted in its sweep's color with no legend entry of its own: four
    # entries covered the data (2026-12-22). The CSV still names it plainly.
    lines = p.canvas.ax.get_lines()
    shown = [t.get_text() for t in p.canvas.ax.get_legend().get_texts()]
    assert len(shown) == len(widths) and not any("Gaussian" in s for s in shown)
    for model in (ln for ln in lines if "Gaussian" in ln.get_label()):
        direction = model.get_label().lstrip("_").split(" ")[0]
        data = next(ln for ln in lines if ln.get_label().startswith(direction))
        assert model.get_linestyle() == ":" and model.get_color() == data.get_color()
    assert "dotted: the fit (Gaussian)" in _texts(p).replace("\n", " ")
    assert not p.canvas.last_data()["series"].str.startswith("_").any()



def test_a_partial_return_sweep_is_drawn_and_labelled(window, tmp_path):
    """Requested 2026-12-12: a one-cycle CV (0 -> -0.5 -> +0.8 -> 0 V) showed only
    the oxidizing curve. The partial return is drawn, its legend says what range
    it covers, and the footnote says it is partial."""
    import numpy as np
    from spec_echem.data import DATA_TYPE_CV, write_echem_file, EchemData
    p = _cv_window(window, tmp_path, film_thickness_nm=100.0, film_area_cm2=1.6)
    v = np.concatenate([np.linspace(0.0, -0.5, 100), np.linspace(-0.5, 0.8, 260)[1:],
                        np.linspace(0.8, 0.0, 160)[1:]])
    t = np.arange(v.size) * 0.05
    i = 1e-3 * np.exp(-0.5 * ((v - 0.2) / 0.1) ** 2) * np.gradient(v, t)
    write_echem_file(EchemData(time=t, potential=v, current=i), DATA_TYPE_CV, 0,
                     tmp_path, "run")
    p.refresh()
    reducing = [lb for lb in _labels(p) if lb.startswith("reducing")]
    assert reducing and "partial: +0.80 to" in reducing[0], _labels(p)
    assert not [lb for lb in _labels(p) if lb.startswith("oxidizing")
                and "partial" in lb]
    assert "reducing sweep is partial" in _texts(p)


def test_the_footnote_can_be_turned_off_and_a_warning_stays_on_screen(window, tmp_path):
    """Requested 2026-12-11: a box for the text under the plot. Off, the figure
    has none, but a NOT AT EQUILIBRIUM concern moves above the plot -- never off
    the screen -- and every line still goes into the export's CSV header."""
    p = _gaussian_cv(window, tmp_path, lag_v=0.4)
    assert "NOT AT EQUILIBRIUM" in _texts(p)
    assert "last cycle" in _texts(p)
    assert "NOT AT EQUILIBRIUM" not in p.runs_label.text()
    p.footnote_check.setChecked(False)
    assert "last cycle" not in _texts(p) and "NOT AT EQUILIBRIUM" not in _texts(p)
    assert "NOT AT EQUILIBRIUM" in p.runs_label.text()
    assert any(n.startswith("last cycle") for n in p._notes)
    # what an export redraws follows the screen
    exported = p.canvas.render_to_figure(p.canvas.last_draw())
    assert not any("last cycle" in t.get_text() for t in exported.texts)
    p.footnote_check.setChecked(True)
    assert "last cycle" in _texts(p)
    assert "NOT AT EQUILIBRIUM" not in p.runs_label.text()


def test_a_second_run_makes_a_scan_rate_series(window, tmp_path):
    """Add run... puts another run's CV on the plot (a scan-rate series): each
    curve names its rate, and the model curves are left out so it stays readable."""
    import json
    import numpy as np
    from spec_echem.data import DATA_TYPE_CV, write_echem_file, EchemData
    p = _cv_window(window, tmp_path, film_thickness_nm=150.0, film_area_cm2=1.6)
    t = np.linspace(0.0, 60.0, 1200)                     # 10x slower
    v = -0.5 + 1.2 * np.abs(((t / 10.0 + 0.5) % 2.0) - 1.0)
    write_echem_file(EchemData(time=t, potential=v, current=1e-5 * np.gradient(v, t)),
                     DATA_TYPE_CV, 0, tmp_path, "slow")
    (tmp_path / "slow" / "slow_metadata.json").write_text(
        json.dumps({"settings": {"cv_scan_rate": 120.0}}))
    p.add_run(tmp_path / "slow")
    assert p.canvas.ax.get_title() == "Density of states"   # rates are in the legend
    labels = [l.get_label() for l in p.canvas.ax.get_lines()]
    assert any(l.startswith("120 mV/s") for l in labels), labels    # nominal, recorded
    assert not any("Gaussian" in l or "exp tail" in l for l in labels)
    assert "slow: 120.0 mV/s (nominal)" in _texts(p)
    # one color per run, never red or blue (they mean direction); dashed = reducing
    from matplotlib.colors import to_hex
    data = [l for l in p.canvas.ax.get_lines() if "mV/s" in l.get_label()]
    by_run = {}
    for line in data:
        by_run.setdefault(line.get_label().split(",")[0], set()).add(
            to_hex(line.get_color()))
        assert (line.get_linestyle() == "--") == ("reducing" in line.get_label())
    assert len(by_run) == 2 and all(len(c) == 1 for c in by_run.values())
    assert len(set.union(*by_run.values())) == 2
    p.on_clear()
    assert not any(l.startswith("120 mV/s") for l in
                   [l.get_label() for l in p.canvas.ax.get_lines()])


def test_a_pitt_in_the_run_puts_its_g_beside_the_cv_dos(window, tmp_path, monkeypatch):
    """Requested 2026-12-10: the CV DOS and the PITT's, compared directly when a
    data set has both. Each step's g(E) (with the head) at E = -e_mid, the return
    hollow; outside the DOS range left out, like the CV."""
    from types import SimpleNamespace as NS
    from gui.tabs import cv_panel as cvp
    p = _cv_window(window, tmp_path, film_thickness_nm=150.0, film_area_cm2=1.6)
    steps = [NS(role="forward", e_mid=0.1, g=1e20, g_head=2e20, c=None, c_head=None),
             NS(role="forward", e_mid=0.3, g=3e20, g_head=None, c=None, c_head=None),
             NS(role="forward", e_mid=5.0, g=9e20, g_head=None, c=None, c_head=None),
             NS(role="return", e_mid=0.2, g=4e20, g_head=None, c=None, c_head=None),
             NS(role="dedope", e_mid=-0.5, g=7e20, g_head=None, c=None, c_head=None)]
    monkeypatch.setattr(cvp.CvPanel, "_pitt", lambda self, *a: steps)
    p.refresh()
    lines = {l.get_label(): l for l in p.canvas.ax.get_lines()}
    fwd, ret = lines["PITT"], lines["PITT return"]
    assert list(fwd.get_xdata()) == [-0.1, -0.3]
    assert list(fwd.get_ydata()) == [2e20, 3e20]               # head first, else g
    assert list(ret.get_ydata()) == [4e20] and ret.get_markerfacecolor() == "none"
    assert "PITT dQ/dE" in _texts(p)
    p.pitt_check.setChecked(False)
    assert "PITT" not in [l.get_label() for l in p.canvas.ax.get_lines()]


# --- The linearity plot must follow the data, not the ADC ceiling ----------------

def _linearity_result(counts):
    """A minimal analyze_linearity-shaped dict, fitted through the given ramp."""
    return {"offset": 683.0, "slope": 1361.0, "t_limit": None, "counts_limit": None,
            "t_recommended": None, "counts_recommended": None, "bound_by": "linearity"}


def test_a_well_attenuated_ramp_is_not_squashed_onto_the_bottom_axis(app):
    """The source is NOT fixed: an ND filter or a diffuser in the path changes it by
    orders of magnitude. The y-axis used to run to the ADC ceiling regardless, so a
    heavily attenuated ramp -- MEASURED here, peak ~7500 of 65535 -- drew as a flat
    line along the bottom."""
    from gui.widgets.plot_canvas import MplCanvas

    canvas = MplCanvas()
    times = [1.05, 1.5, 2.0, 3.0, 5.0]
    counts = [2115.0, 2725.0, 3405.0, 4766.0, 7488.0]
    canvas.show_linearity(times, counts, _linearity_result(counts), full_scale=65535)

    top = canvas.ax.get_ylim()[1]
    assert top < 0.25 * 65535, "y-axis still pinned to the ADC ceiling"
    assert top > max(counts), "the data must fit inside the axis"


def test_a_bright_ramp_still_shows_the_adc_ceiling(app):
    """The other half: when the ramp does approach full scale, the ceiling is the
    whole point of the plot and must stay in view."""
    from gui.widgets.plot_canvas import MplCanvas

    canvas = MplCanvas()
    times = [1.05, 10.0, 20.0, 40.0]
    counts = [2115.0, 14300.0, 28200.0, 56000.0]
    canvas.show_linearity(times, counts, _linearity_result(counts), full_scale=65535)

    assert canvas.ax.get_ylim()[1] >= 65535


# ---------------------------------------------------------------------------
# Footnote placement on plot_multi_xy
#
# The DOS plot carries its provenance and a non-equilibrium warning under the
# axes. Both regressions below were real: the caller wrapped at a fixed 110
# columns, which ran off both edges of the figure, and nothing reserved space,
# so the text printed on top of the x-axis label.
# ---------------------------------------------------------------------------
LONG_FOOTNOTE = (
    "last cycle, 98.4 mV/s (measured) · window -0.50 V to sweep max, both "
    "directions · 67 non-positive point(s) omitted (log axis)\n"
    "NOT AT EQUILIBRIUM: the two directions peak 419 mV apart, so the film is "
    "not keeping up with the sweep — g = i/(v·e·V) assumes it does, and neither "
    "curve is a density of states until a slower scan brings them together")


@pytest.fixture
def canvas(app):
    from gui.widgets.plot_canvas import MplCanvas
    return MplCanvas(None)


def _footnote_texts(fig):
    """The figure-level texts, i.e. everything that is not an axis artist."""
    return [t for t in fig.texts if t.get_text()]


def test_a_long_footnote_is_wrapped_to_the_canvas(canvas):
    canvas.fig.set_size_inches(5, 3)
    canvas.plot_multi_xy([([0.0, 1.0], [1.0, 2.0], "a")], "x", "y",
                         footnote=LONG_FOOTNOTE, footnote_warn=True)
    texts = _footnote_texts(canvas.fig)
    assert texts, "the footnote was not drawn"
    lines = texts[0].get_text().splitlines()
    # The caller passes two very long paragraphs; on a 5-inch figure they have to
    # become several short lines or they hang off both sides.
    assert len(lines) > 2
    assert max(len(line) for line in lines) < 100


def test_a_wider_canvas_wraps_the_same_footnote_less(canvas):
    widths = []
    for inches in (5, 12):
        canvas.fig.set_size_inches(inches, 3)
        canvas.plot_multi_xy([([0.0, 1.0], [1.0, 2.0], "a")], "x", "y",
                             footnote=LONG_FOOTNOTE, footnote_warn=True)
        widths.append(len(_footnote_texts(canvas.fig)[0].get_text().splitlines()))
    assert widths[0] > widths[1], "wrap width ignored the canvas size"


def test_the_export_stamp_keeps_a_warning_footnote_red(canvas):
    """Seen 2026-12-11: ticking "Stamp run and build" redrew a red, bold warning
    footnote in the plain grey style, so the box looked like it restyled the text."""
    import numpy as np
    draw = lambda: canvas.plot_multi_xy(                         # noqa: E731
        [(np.arange(3.0), np.arange(3.0), "a")], "x", "y",
        footnote="NOT AT EQUILIBRIUM: something", footnote_warn=True)
    plain = canvas.render_to_figure(draw)
    stamped = canvas.render_to_figure(draw, footnote="run · spec-echem 0.0")
    (a,), (b,) = plain.texts, stamped.texts
    assert "run · spec-echem" in b.get_text()
    assert (b.get_color(), b.get_fontweight(), b.get_fontsize()) == (
        a.get_color(), a.get_fontweight(), a.get_fontsize())


def test_the_footnote_does_not_overprint_the_axis_label(canvas):
    canvas.fig.set_size_inches(5, 3)
    canvas.plot_multi_xy([([0.0, 1.0], [1.0, 2.0], "a")], "x", "y",
                         footnote=LONG_FOOTNOTE, footnote_warn=True)
    canvas.fig.canvas.draw()
    text = _footnote_texts(canvas.fig)[0]
    renderer = canvas.fig.canvas.get_renderer()
    foot = text.get_window_extent(renderer)
    label = canvas.ax.xaxis.label.get_window_extent(renderer)
    # Display coordinates have y increasing upwards, so the footnote must sit
    # entirely BELOW the x-axis label.
    assert foot.y1 <= label.y0, "the footnote overlaps the x-axis label"


def test_no_footnote_leaves_no_stray_figure_text(canvas):
    canvas.plot_multi_xy([([0.0, 1.0], [1.0, 2.0], "a")], "x", "y")
    assert not _footnote_texts(canvas.fig)


# ---------------------------------------------------------------------------
# Tab 5: excluding rungs from the kinetics-vs-potential ladder
#
# Requested for data far below threshold, where there is too little switching to
# fit and a wild tau sets the scale for every rung that matters. Both controls
# REMOVE data, so both default to off and both have to say what they took out.
# ---------------------------------------------------------------------------

@pytest.fixture
def ladder_window(window, tmp_path):
    """Four doping rungs at +0.10 .. +0.70 V, the lowest two flagged.

    Fits are constructed directly rather than run: this is about what the plot
    does with them, and the fitting itself is covered in test_analysis.py.
    """
    import numpy as np
    import pandas as pd
    from spec_echem.analysis import FitResult
    from spec_echem.data import DATA_TYPE_DOPING
    from spec_echem.experiment import Segment

    # The combo is populated from win.results, so every rung needs an entry there
    # even though these tests never re-fit.
    trace = pd.DataFrame(np.zeros((2, 2)), index=[500.0, 900.0], columns=[0.0, 1.0])
    potentials = [0.10, 0.30, 0.50, 0.70]
    window.run_folder = tmp_path / "run"
    window.segments_by_label, window.results = {}, {}
    tab = window.analysis_tab
    tab._fits = {}
    for n, volts in enumerate(potentials):
        label = f"Doping {n}"
        window.results[label] = trace
        window.segments_by_label[label] = Segment(
            label, DATA_TYPE_DOPING, n, 10, 0.1, True)
        # Bypass the echem file: segment_potential() caches by this key.
        window._potential_cache[(str(window.run_folder), DATA_TYPE_DOPING, n)] = volts
        # Below threshold the fits are the bad ones, which is the case that
        # prompted these controls.
        good = volts >= 0.50
        params = np.array([0.0, 1.0, 4.0 if good else 5.0e7])
        tab._fits[label] = {"absorbance": FitResult(
            "exp", params=params, sd=np.array([0.01, 0.01, 0.1]),
            cov=np.diag([1e-4, 1e-4, 1e-2]), ok=good,
            reason="" if good else "did not settle inside the window", n=10)}
    tab.refresh_segments()
    return window


def _ladder_footnote(tab):
    texts = [t.get_text() for t in tab.ladder_canvas.fig.texts if t.get_text()]
    return " ".join(texts)


def _plotted_x(tab):
    """The x values actually drawn, from the axes rather than from the model."""
    xs = set()
    for line in tab.ladder_canvas.ax.get_lines():
        xs.update(line.get_xdata().tolist())
    return sorted(xs)


def test_the_ladder_shows_every_rung_by_default(ladder_window):
    tab = ladder_window.analysis_tab
    tab._draw_ladder()
    assert _plotted_x(tab) == [0.10, 0.30, 0.50, 0.70]
    assert not _ladder_footnote(tab), "nothing was excluded, so nothing to declare"


def test_hiding_flagged_points_leaves_the_trusted_ones(ladder_window):
    import numpy as np

    tab = ladder_window.analysis_tab
    tab.hide_flagged_check.setChecked(True)
    finite = []
    for line in tab.ladder_canvas.ax.get_lines():
        y = np.asarray(line.get_ydata(), dtype=float)
        x = np.asarray(line.get_xdata(), dtype=float)
        finite.extend(x[np.isfinite(y)].tolist())
    # The two flagged rungs are gone; the two good ones remain.
    assert sorted(set(finite)) == [0.50, 0.70]
    # They are blanked, not removed, so the survivors keep their own potentials
    # rather than being renumbered onto a shorter axis.
    assert _plotted_x(tab) == [0.10, 0.30, 0.50, 0.70]
    # The visible axis follows the data that is left -- that is what makes a
    # runaway tau below threshold stop flattening the rungs above it.
    assert tab.ladder_canvas.ax.get_xlim()[0] > 0.30


def test_hiding_flagged_points_is_declared_on_the_plot(ladder_window):
    tab = ladder_window.analysis_tab
    tab.hide_flagged_check.setChecked(True)
    note = _ladder_footnote(tab)
    assert "2 flagged point(s) hidden" in note
    assert "not fit failures" in note, "must read as a choice, not as missing data"


def test_the_range_boxes_start_as_a_no_op(ladder_window):
    """Ticking the box must not silently remove a rung. While off, the boxes show
    the plotted span as numbers, not "0.000 to 0.000"."""
    tab = ladder_window.analysis_tab
    tab._draw_ladder()
    assert tab.range_lo.value() == pytest.approx(0.10)     # before ticking
    tab.range_check.setChecked(True)
    assert tab.range_lo.value() == pytest.approx(0.10)
    assert tab.range_hi.value() == pytest.approx(0.70)
    assert _plotted_x(tab) == [0.10, 0.30, 0.50, 0.70]
    assert not _ladder_footnote(tab)


def test_narrowing_the_range_drops_the_low_rungs_and_rescales(ladder_window):
    tab = ladder_window.analysis_tab
    tab.range_check.setChecked(True)
    tab.range_lo.setValue(0.40)
    assert _plotted_x(tab) == [0.50, 0.70], "the axis must rescale, not leave gaps"
    assert "outside +0.400 to +0.700 V" in _ladder_footnote(tab)


def test_unticking_the_range_restores_every_rung(ladder_window):
    tab = ladder_window.analysis_tab
    tab.range_check.setChecked(True)
    tab.range_lo.setValue(0.40)
    tab.range_check.setChecked(False)
    assert _plotted_x(tab) == [0.10, 0.30, 0.50, 0.70]


def test_a_range_set_by_the_user_survives_another_segment_being_fitted(ladder_window):
    """The boxes are seeded ONCE. A redraw after fitting another segment must not
    silently widen a window the user chose."""
    tab = ladder_window.analysis_tab
    tab.range_check.setChecked(True)
    tab.range_lo.setValue(0.40)
    tab._draw_ladder()
    assert tab.range_lo.value() == pytest.approx(0.40)
    assert _plotted_x(tab) == [0.50, 0.70]


def test_an_empty_range_says_so_instead_of_drawing_nothing(ladder_window):
    tab = ladder_window.analysis_tab
    tab.range_check.setChecked(True)
    tab.range_lo.setValue(2.0)
    tab.range_hi.setValue(3.0)
    shown = " ".join(t.get_text() for t in tab.ladder_canvas.ax.texts)
    assert "No fitted segment inside" in shown


def test_hiding_every_point_of_a_trace_does_not_leave_an_empty_legend(ladder_window):
    """With only the two below-threshold rungs in range, hiding flagged points
    empties the series -- it must be dropped, not drawn as an invisible line."""
    tab = ladder_window.analysis_tab
    tab.range_check.setChecked(True)
    tab.range_hi.setValue(0.40)
    tab.hide_flagged_check.setChecked(True)
    assert not tab.ladder_canvas.ax.get_lines()
    # ...and it must name the filters that emptied it, not blame the Show toggles.
    # show_message hard-wraps at 48 columns, so compare on collapsed whitespace.
    shown = " ".join(" ".join(t.get_text().split())
                     for t in tab.ladder_canvas.ax.texts)
    assert "2 flagged point(s) hidden" in shown
    assert "outside +0.100 to +0.400 V" in shown
    assert "Nothing selected under Show" not in shown


def _with_current_fits(tab):
    """Give each rung a current fit that passed, so the ratio's flag comes from the
    absorbance fit alone (flagged below +0.40 V)."""
    for fits in tab._fits.values():
        fits["current"] = fits["absorbance"].__class__(
            "exp", params=[0.0, 1.0, 2.0], sd=[0.01, 0.01, 0.1],
            cov=[[1e-4, 0, 0], [0, 1e-4, 0], [0, 0, 1e-2]], ok=True, n=10)


def test_the_ratio_view_rings_a_flagged_fit_rather_than_leaving_a_gap(ladder_window):
    """As the ladder does: a fit that needs review is a ringed point, not a gap."""
    import numpy as np
    tab = ladder_window.analysis_tab
    _with_current_fits(tab)
    tab.ladder_quantity.setCurrentIndex(tab.ladder_quantity.findData("ratio"))
    tab._draw_ladder()
    finite = set()
    for line in tab.ladder_canvas.ax.get_lines():
        y = np.asarray(line.get_ydata(), dtype=float)
        finite.update(np.asarray(line.get_xdata(), dtype=float)[np.isfinite(y)].tolist())
    assert sorted(finite) == [0.10, 0.30, 0.50, 0.70]       # no gaps
    assert tab.hide_flagged_check.isEnabled()
    tab.hide_flagged_check.setChecked(True)
    assert "2 flagged point(s) hidden" in _ladder_footnote(tab)


def test_the_range_still_applies_to_the_ratio_view(ladder_window):
    """Unlike hiding flagged points, the potential window is meaningful there."""
    tab = ladder_window.analysis_tab
    tab.ladder_quantity.setCurrentIndex(tab.ladder_quantity.findData("ratio"))
    tab.range_check.setChecked(True)
    tab.range_lo.setValue(0.40)
    assert "outside +0.400 to +0.700 V" in _ladder_footnote(tab)


# --- measured rung potentials are never round -------------------------------
# The earlier ladder tests used exactly 0.10/0.30/... and so could not see this.
# Measured on the 20250710 reference run: "+0.400" was +0.399627 V and "+0.700"
# was +0.699498 V. The range boxes hold 3 decimals.

@pytest.fixture
def measured_ladder(ladder_window):
    from spec_echem.data import DATA_TYPE_DOPING
    w = ladder_window
    for n, volts in enumerate([0.099742, 0.299612, 0.399627, 0.699498]):
        w._potential_cache[(str(w.run_folder), DATA_TYPE_DOPING, n)] = volts
    return w


def test_seeding_the_range_keeps_every_measured_rung(measured_ladder):
    """Seeding rounds +0.699498 to 0.699. Without a tolerance the top rung was
    dropped the moment the box was ticked -- before the user touched anything."""
    tab = measured_ladder.analysis_tab
    tab.range_check.setChecked(True)
    assert len(_plotted_x(tab)) == 4
    assert not _ladder_footnote(tab)


def test_typing_the_nominal_potential_includes_that_rung(measured_ladder):
    """Reported from the bench: min set to 0.4 started the ladder at 0.5."""
    tab = measured_ladder.analysis_tab
    tab.range_check.setChecked(True)
    tab.range_lo.setValue(0.400)
    assert min(_plotted_x(tab)) == pytest.approx(0.399627)


def test_the_tolerance_does_not_reach_the_next_rung(measured_ladder):
    tab = measured_ladder.analysis_tab
    tab.range_check.setChecked(True)
    tab.range_lo.setValue(0.350)
    assert min(_plotted_x(tab)) == pytest.approx(0.399627)


def test_dos_max_is_filled_from_the_sweep_and_a_typed_value_is_kept(window):
    """Requested: the number, not "sweep max". Rounded UP so the vertex survives
    the box's 1 mV resolution; refilled for a new CV unless the user typed one."""
    import numpy as np
    p = window.analysis_tab.cv_panel
    assert p.seed_vmax(np.array([-0.5, 0.699498])) == pytest.approx(0.700)
    assert p.seed_vmax(np.array([-0.5, 0.8012])) == pytest.approx(0.802)
    p.vmax.setValue(0.0)                               # 0 V is a real choice now
    assert p.seed_vmax(np.array([-0.5, 0.9])) == pytest.approx(0.0)


def test_the_footnote_rewraps_when_the_canvas_narrows(canvas):
    """Reported from the Win11 rig: wrapped at draw time, the footnote ran off both
    edges once the window was narrowed afterwards."""
    from matplotlib.backend_bases import ResizeEvent
    canvas.fig.set_size_inches(12, 4)
    canvas.plot_multi_xy([([0.0, 1.0], [1.0, 2.0], "a")], "x", "y",
                         footnote=LONG_FOOTNOTE, footnote_warn=True)
    wide = len(_footnote_texts(canvas.fig)[0].get_text().splitlines())
    canvas.fig.set_size_inches(5, 4)
    canvas.callbacks.process("resize_event", ResizeEvent("resize_event", canvas))
    narrow = len(_footnote_texts(canvas.fig)[0].get_text().splitlines())
    assert narrow > wide
    canvas.fig.canvas.draw()
    r = canvas.fig.canvas.get_renderer()
    box = _footnote_texts(canvas.fig)[0].get_window_extent(r)
    assert box.x0 >= 0 and box.x1 <= canvas.fig.get_window_extent(r).x1


def test_the_footnote_uses_a_weight_every_platform_has(canvas):
    """'semibold' does not exist in DejaVu Sans, and logged a findfont warning at
    every launch on Windows."""
    canvas.plot_multi_xy([([0.0, 1.0], [1.0, 2.0], "a")], "x", "y",
                         footnote="x", footnote_warn=True)
    assert _footnote_texts(canvas.fig)[0].get_fontweight() in ("bold", 700)



def test_an_untouched_stop_follows_each_segment_to_its_own_end(analysis_window):
    """The trap this box once fell into: filled with the FIRST segment's end and
    kept, it silently fitted only part of every longer segment."""
    import numpy as np
    import pandas as pd
    from spec_echem.data import DATA_TYPE_DOPING
    from spec_echem.experiment import Segment
    w = analysis_window
    tab = w.analysis_tab
    tab.on_segment_changed()
    assert tab.stop_spin.value() == pytest.approx(20.0)
    longer = w.results["Doping 0"].copy()
    longer.columns = np.linspace(0.0, 60.0, longer.shape[1])
    w.results["Doping 1"] = longer
    w.segments_by_label["Doping 1"] = Segment("Doping 1", DATA_TYPE_DOPING, 1,
                                              longer.shape[1], 0.1, True)
    tab.refresh_segments()
    tab.segment_combo.setCurrentIndex(tab.segment_combo.findData("Doping 1"))
    assert tab.stop_spin.value() == pytest.approx(60.0)
    assert tab._window(None)[1] is None, "fits to the end, whatever is displayed"


def test_a_typed_stop_is_kept_and_used(analysis_window):
    tab = analysis_window.analysis_tab
    tab.on_segment_changed()
    tab.stop_spin.setValue(12.5)
    tab.on_segment_changed()
    assert tab.stop_spin.value() == pytest.approx(12.5)
    assert tab._window(None)[1] == pytest.approx(12.5)


def test_a_dedoping_segment_names_the_potential_it_was_doped_to(window, tmp_path):
    """Requested: every dedoping step is held at one potential, so 'Dedoping 4
    (-0.500 V)' could not be told apart from 'Dedoping 2 (-0.500 V)'."""
    from spec_echem.data import DATA_TYPE_DOPING, DATA_TYPE_DEDOPING
    from spec_echem.experiment import Segment
    window.run_folder = tmp_path / "run"
    window.segments_by_label = {}
    for n, volts in enumerate([0.2, 0.6]):
        dope = Segment(f"Doping {n}", DATA_TYPE_DOPING, n, 10, 0.1, True)
        dedope = Segment(f"Dedoping {n}", DATA_TYPE_DEDOPING, n, 10, 0.1, True)
        window.segments_by_label[dope.label] = dope
        window.segments_by_label[dedope.label] = dedope
        window._potential_cache[(str(window.run_folder), DATA_TYPE_DOPING, n)] = volts
        window._potential_cache[(str(window.run_folder), DATA_TYPE_DEDOPING, n)] = -0.5
    texts = [window.segment_potential_text(window.segments_by_label[f"Dedoping {n}"])
             for n in range(2)]
    assert texts == ["-0.500 V after +0.200 V", "-0.500 V after +0.600 V"]
    # Doping is unchanged -- it names its own potential.
    assert window.segment_potential_text(window.segments_by_label["Doping 1"]) \
        == "+0.600 V"


def test_the_results_tab_lists_segments_with_their_potentials(window, tmp_path):
    """Requested: Tab 4's list showed bare 'Dedoping 4' while Tab 5 showed the
    potential. The visible text changes; the key into win.results does not."""
    import numpy as np
    import pandas as pd
    from spec_echem.data import DATA_TYPE_DOPING, DATA_TYPE_DEDOPING
    from spec_echem.experiment import Segment
    window.run_folder = tmp_path / "run"
    df = pd.DataFrame(np.zeros((2, 2)), index=[500.0, 900.0], columns=[0.0, 1.0])
    window.results = {"Doping 1": df, "Dedoping 1": df}
    window.segments_by_label = {
        "Doping 1": Segment("Doping 1", DATA_TYPE_DOPING, 1, 2, 0.1, True),
        "Dedoping 1": Segment("Dedoping 1", DATA_TYPE_DEDOPING, 1, 2, 0.1, True)}
    window._potential_cache[(str(window.run_folder), DATA_TYPE_DOPING, 1)] = 0.6
    window._potential_cache[(str(window.run_folder), DATA_TYPE_DEDOPING, 1)] = -0.5
    r = window.results_tab
    r.refresh_segments()
    shown = [r.segment_combo.itemText(i) for i in range(r.segment_combo.count())]
    # 2 decimals in the DROPDOWN: the measured potential runs a few tenths of a
    # millivolt under setpoint on every rung, so at 3 the one that lands just below
    # the half-millivolt boundary reads +0.699 beside its neighbours' +0.600 -- in a
    # selector that reads as a different rung. 20250710 doping 5 is the real case.
    assert "Dedoping 1  (-0.50 V after +0.60 V)" in shown
    # ...and 3 in the plot title, where the precise value is the point.
    assert r._segment_title("Dedoping 1") == "Dedoping 1  (-0.500 V after +0.600 V)"
    r.segment_combo.setCurrentIndex(r.segment_combo.findData("Dedoping 1"))
    assert r._current_label() == "Dedoping 1"


def test_the_cv_is_labeled_with_the_range_it_actually_swept(window, tmp_path):
    """Requested: the CV had no potential on its label. A sweep is not held
    anywhere, so it gets its measured span."""
    import numpy as np
    from spec_echem.data import DATA_TYPE_CV, write_echem_file, EchemData
    from spec_echem.experiment import Segment
    v = np.concatenate([np.linspace(-0.499, 0.699, 50), np.linspace(0.699, -0.499, 50)])
    write_echem_file(EchemData(time=np.arange(100) * 0.1, potential=v,
                               current=np.zeros(100)),
                     DATA_TYPE_CV, 0, tmp_path, "run")
    window.run_folder = tmp_path / "run"
    seg = Segment("CV", DATA_TYPE_CV, 0, 100, 0.1, True)
    window.segments_by_label = {"CV": seg}
    window._potential_cache.clear()
    window.loaded_run_settings = {"cv_scan_rate": 20.0}
    assert window.segment_potential_text(seg) == "-0.499 to +0.699 V, 20 mV/s"
    # ...and the step potentials are unaffected by the CV sharing the cache.
    assert window.segment_potential(seg) is None


def test_a_cv_with_no_recorded_scan_rate_names_none(window, tmp_path):
    """Requested 2026-12-07: the scan rate on every CV title -- but only the run's
    own; a run that recorded none says nothing rather than borrow the form's."""
    import numpy as np
    from spec_echem.data import DATA_TYPE_CV, write_echem_file, EchemData
    from spec_echem.experiment import Segment
    v = np.concatenate([np.linspace(-0.5, 0.9, 50), np.linspace(0.9, -0.5, 50)])
    write_echem_file(EchemData(time=np.arange(100) * 0.1, potential=v,
                               current=np.zeros(100)),
                     DATA_TYPE_CV, 0, tmp_path, "run")
    window.run_folder = tmp_path / "run"
    seg = Segment("CV", DATA_TYPE_CV, 0, 100, 0.1, True)
    window.segments_by_label = {"CV": seg}
    window._potential_cache.clear()
    window.loaded_run_settings = {}
    assert window.segment_potential_text(seg) == "-0.500 to +0.900 V"
    window.loaded_run_settings = {"cv_scan_rate": 2.5}
    assert window.segment_potential_text(seg) == "-0.500 to +0.900 V, 2.5 mV/s"


def _table_headers(tab):
    return [tab.table.horizontalHeaderItem(c).text()
            for c in range(tab.table.columnCount())]


@pytest.mark.parametrize("model, middle", [
    ("exp", ["tau (s)"]),
    ("biexp", ["tau1 (s)", "tau2 (s)"]),
    ("stretched", ["tau (s)", "beta"]),
])
def test_the_fit_table_columns_follow_the_model(analysis_window, model, middle):
    """Reported from the Win11 rig: the table always had a 'beta' column, which
    read '-' for every model but stretched."""
    tab = analysis_window.analysis_tab
    tab.model_combo.setCurrentIndex(tab.model_combo.findData(model))
    tab.on_fit_segment()
    headers = _table_headers(tab)
    assert headers == ["trace"] + middle + ["mean tau (s), 95% CI"]
    fit = tab._fits["Doping 0"]["absorbance"]
    names = dict(zip(__import__("spec_echem.analysis", fromlist=["MODELS"])
                     .MODELS[model][1], fit.params))
    for col, header in enumerate(middle, start=1):
        name = header.replace(" (s)", "")
        assert tab.table.item(0, col).text() == f"{names[name]:.4g}"
        assert "1 SD" in tab.table.item(0, col).toolTip()


def test_switching_model_before_refitting_keeps_the_columns_true(analysis_window):
    """The headers must name what the numbers ARE. Fits made with exp keep exp's
    columns until refitted, even with stretched selected in the dropdown."""
    tab = analysis_window.analysis_tab
    tab.on_fit_segment()                                   # exp
    tab.model_combo.setCurrentIndex(tab.model_combo.findData("stretched"))
    assert "beta" not in _table_headers(tab)
    tab.on_fit_segment()
    assert "beta" in _table_headers(tab)


def test_with_nothing_fitted_the_columns_follow_the_dropdown(analysis_window):
    tab = analysis_window.analysis_tab
    tab.model_combo.setCurrentIndex(tab.model_combo.findData("biexp"))
    assert _table_headers(tab)[1:3] == ["tau1 (s)", "tau2 (s)"]



def test_hovering_a_biexp_time_constant_shows_its_prefactor(analysis_window):
    """Requested: the table has no room for the biexp prefactors, but the hover
    does -- each tau with its own amplitude and share of the total."""
    from spec_echem.analysis import MODELS
    tab = analysis_window.analysis_tab
    tab.model_combo.setCurrentIndex(tab.model_combo.findData("biexp"))
    tab.on_fit_segment()
    fit = tab._fits["Doping 0"]["current"]
    values = dict(zip(MODELS["biexp"][1], fit.params))
    tip1 = tab.table.item(1, 1).toolTip()
    tip2 = tab.table.item(1, 2).toolTip()
    assert f"amplitude B1 = {values['B1']:.4g}" in tip1
    assert "share of amplitude" in tip1
    assert f"amplitude B2 = {values['B2']:.4g}" in tip2
    share1 = abs(values["B1"]) / (abs(values["B1"]) + abs(values["B2"]))
    assert f"{share1:.0%}" in tip1



def test_each_row_tooltip_carries_that_rows_own_numbers(window, tmp_path):
    """Reported from the Win11 rig: hovering the charge row showed the current's
    tau. The items were right; Qt's default tooltip was stale. This pins the item
    side; the per-cell rectangle in eventFilter handles the display side."""
    import numpy as np
    import pandas as pd
    from spec_echem.data import DATA_TYPE_DOPING, write_echem_file, EchemData
    from spec_echem.experiment import Segment
    wl = np.linspace(400.0, 1100.0, 120)
    t = np.linspace(0.0, 60.0, 600)
    a = 0.02 + np.outer(np.exp(-0.5 * ((wl - 900.0) / 60.0) ** 2),
                        0.5 * (1 - np.exp(-t / 3.0)))
    window.results = {"Doping 0": pd.DataFrame(a, index=wl, columns=t)}
    window.segments_by_label = {
        "Doping 0": Segment("Doping 0", DATA_TYPE_DOPING, 0, 600, 0.1, True)}
    current = 3e-4 * np.exp(-t / 0.5) + 1e-5 * np.exp(-t / 15.0)
    write_echem_file(EchemData(time=t, potential=np.full(600, 0.3), current=current),
                     DATA_TYPE_DOPING, 0, tmp_path, "run")
    window.run_folder = tmp_path / "run"
    tab = window.analysis_tab
    tab.refresh_segments()
    tab.on_fit_segment()
    for row, trace in enumerate(("absorbance", "current", "charge")):
        fit = tab._fits["Doping 0"][trace]
        assert f"tau = {fit.tau:.4g}" in tab.table.item(row, 1).toolTip(), trace
    # current and charge differ here, so a row mix-up could not pass
    assert tab.table.item(1, 1).toolTip() != tab.table.item(2, 1).toolTip()


def test_the_table_tooltip_is_tied_to_its_cell(analysis_window, monkeypatch):
    """The display side: the tooltip is shown with the cell's rectangle, so Qt
    hides it as soon as the pointer leaves that cell."""
    from qtpy.QtCore import QEvent, QPoint
    from qtpy.QtGui import QHelpEvent
    from qtpy.QtWidgets import QToolTip
    tab = analysis_window.analysis_tab
    tab.on_fit_segment()
    shown = []
    monkeypatch.setattr(QToolTip, "showText",
                        lambda pos, text, w=None, rect=None, *a: shown.append((text, rect)))
    rect = tab.table.visualRect(tab.table.model().index(2, 1))
    ev = QHelpEvent(QEvent.ToolTip, rect.center(), QPoint(0, 0))
    tab.eventFilter(tab.table.viewport(), ev)
    assert shown and shown[0][0] == tab.table.item(2, 1).toolTip()
    assert shown[0][1] == rect


def test_the_floor_shows_the_same_number_in_the_box_and_the_log(window, monkeypatch):
    """Reported from the Gamry rig: the log said 0.00904 ms while the Start box
    showed 0.0091 -- at 4 decimals 0.0090 is below the floor, so it rounded up to
    the next value it could show. At 5 decimals they agree."""
    from types import SimpleNamespace
    import gui.tabs.instrument_tab as it
    monkeypatch.setattr(it, "save_detector_floor", lambda *a, **k: None)
    tab = window.instrument_tab
    tab.lin_start_spin.setMinimum(0.00001)
    tab.lin_start_spin.setValue(0.0001)
    spec = SimpleNamespace(min_integration_ms=0.00904,
                           min_integration_measured_ms=0.0090332)
    tab._apply_detector_floor(spec, "TEST")
    assert tab.lin_start_spin.value() == pytest.approx(0.00904)
    assert tab.lin_start_spin.text().startswith("0.00904")


@pytest.mark.parametrize("size", [(4, 2.6), (5, 3), (7, 3.5)])
def test_linearity_labels_stay_inside_the_canvas(app, size):
    """Reported from the Gamry rig (2026-09-18): free labels ran off the right edge,
    then covered each other. The reference lines are legend entries, and the legend
    stays lower-right inside the axes (preferred to outside, which cost a third of
    the plot's width) with data and fit sharing one line to keep it short."""
    import numpy as np
    from gui.widgets.plot_canvas import MplCanvas
    canvas = MplCanvas()
    canvas.fig.set_size_inches(*size)
    times = np.linspace(0.00904, 0.1275, 17)
    counts = 900.0 + 514169.0 * times
    result = {"offset": 900.0, "slope": 514169.0, "t_limit": 0.1129,
              "counts_limit": 58264.0, "t_recommended": 0.1066,
              "counts_recommended": 55705.0, "bound_by": "fill"}
    canvas.show_linearity(times, counts, result, full_scale=65535)
    canvas.fig.canvas.draw()
    legend = canvas.ax.get_legend()
    names = [t.get_text() for t in legend.get_texts()]
    assert names[0] == "data, fit", "data and fit share the first line"
    for want in ("ADC full scale", "max fill", "linear limit 0.1129 ms",
                 "suggested 0.1066 ms"):
        assert any(want in n for n in names), (want, names)
    assert len(names) == 5
    assert not [t for t in canvas.ax.texts if t.get_text()], "no free text to collide"
    r = canvas.fig.canvas.get_renderer()
    box, ax_box = legend.get_window_extent(r), canvas.ax.get_window_extent(r)
    assert box.x0 >= ax_box.x0 and box.x1 <= ax_box.x1, "legend stays inside the axes"


def test_a_flat_live_trace_is_labelled_readably(app):
    """MEASURED 2026-09-25: a 30 uA chrono hold on a resistor, flat to a few nA, was
    labelled "1e-9+3.027e-5". The axis still autoscales to the data (a minimum span
    was tried and rejected at the rig), but the ticks are written in full."""
    import numpy as np
    from gui.widgets.plot_canvas import MplCanvas

    canvas = MplCanvas()
    t = np.arange(150) * 0.1
    i = 30.2734e-6 + 1.5e-9 * np.sin(t)
    canvas.update_live_line(t, i, "Time (s)", "Current", y_unit="A")
    canvas.draw()

    lo, hi = canvas.ax.get_ylim()
    assert hi - lo < 1e-8, "autoscaled to the data, not widened"
    assert canvas.ax.yaxis.get_offset_text().get_text() == ""
    labels = [l.get_text() for l in canvas.ax.get_yticklabels() if l.get_text()]
    assert labels and all(l.endswith("\u00b5A") or l.endswith("µA") for l in labels), labels
    assert np.array_equal(canvas._live_line.get_ydata(), i)


def test_a_live_trace_that_really_moves_is_scaled_as_before(app):
    import numpy as np
    from gui.widgets.plot_canvas import MplCanvas

    canvas = MplCanvas()
    e = np.linspace(-0.5, 0.7, 121)
    canvas.update_live_line(e, e / 9900.0, "Potential (V)", "Current (A)")
    lo, hi = canvas.ax.get_ylim()
    assert hi - lo < 1.5 * (0.7 - -0.5) / 9900.0      # autoscale margins only



# --- What Start will run, and what it runs (2026-09-25) --------------------------
# A run started at the bench with the relaunch defaults (blank sample, folder = the
# date prefix, doping to +0.8 V). The Run tab list, only filled at Start, was read as
# "the plan"; edits made on the Parameters tab afterwards silently did not apply.

def test_the_run_tab_lists_the_planned_sequence_before_start(window):
    window.settings.update(cv_enabled=False, prededoping_enabled=False,
                           doping_enabled=True, doping_potential_start=0.2,
                           doping_potential_end=0.3, doping_potential_step=0.1)
    window.parameters_tab.populate_from(window.settings)
    tab = window.run_tab
    tab.refresh_plan()

    items = [tab.sequence_list.item(i).text() for i in range(tab.sequence_list.count())]
    assert len(items) == 4                       # two doping/dedoping pairs
    assert any("+0.300 V" in t for t in items)
    assert "planned" in tab.seq_group.title()


def test_the_plan_follows_an_edit_on_the_parameters_tab(window):
    window.settings.update(cv_enabled=False, prededoping_enabled=False,
                           doping_enabled=True, doping_potential_start=0.2,
                           doping_potential_end=0.8, doping_potential_step=0.1)
    window.parameters_tab.populate_from(window.settings)
    tab = window.run_tab
    tab.refresh_plan()
    assert tab.sequence_list.count() == 14

    window.parameters_tab._widgets["doping_potential_end"].setValue(0.3)
    tab.refresh_plan()                           # what showEvent does
    assert tab.sequence_list.count() == 4


def test_cancelling_the_confirmation_starts_nothing(ready_window, monkeypatch):
    from qtpy.QtWidgets import QMessageBox
    window, started = ready_window
    monkeypatch.setattr(window, "collect_settings", lambda: dict(window.settings))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Cancel)

    window.run_tab.on_start()

    assert not started
    assert window.run_tab._worker is None


def test_the_confirmation_names_a_blank_sample_and_a_bare_date_folder(ready_window,
                                                                    monkeypatch):
    from qtpy.QtWidgets import QMessageBox
    window, started = ready_window
    window.settings.update(sample_name="", data_folder="20260925_")
    monkeypatch.setattr(window, "collect_settings", lambda: dict(window.settings))
    seen = []
    monkeypatch.setattr(QMessageBox, "question",
                        lambda parent, title, text, *a, **k:
                        seen.append(text) or QMessageBox.Cancel)

    window.run_tab.on_start()

    assert seen, "Start did not ask"
    assert "sample name is blank" in seen[0]
    assert "only the date prefix" in seen[0]


def test_the_parameters_tab_is_locked_for_exactly_the_run(ready_window, monkeypatch):
    window, started = ready_window
    monkeypatch.setattr(window, "collect_settings", lambda: dict(window.settings))
    params = window.parameters_tab

    window.run_tab.on_start()
    assert started
    assert not params._body.isEnabled()
    assert not params.load_btn.isEnabled()
    assert not params.lock_note.isHidden()

    window.run_tab.on_finished("aborted")
    assert params._body.isEnabled()
    assert params.load_btn.isEnabled()
    assert params.lock_note.isHidden()


# --- Segment hand-off cost (2026-09-25) --------------------------------------------
# 20260925_test4: 260-463 ms spectra gaps in the first ~2 s of every chrono segment,
# from GUI-thread work on the PREVIOUS segment overlapping the next one's start.

def test_the_absorbance_plot_draws_every_spectrum_as_one_collection(app):
    import numpy as np
    import pandas as pd
    from matplotlib.collections import LineCollection
    from gui.widgets.plot_canvas import MplCanvas

    wl = np.linspace(410.0, 1100.0, 50)
    times = np.arange(151) * 0.1
    data = np.outer(np.sin(wl / 100.0), 1.0 + times / 15.0)
    data[0, 3] = -np.inf                     # log10 of a non-positive transmittance
    df = pd.DataFrame(data, index=wl, columns=times)

    canvas = MplCanvas()
    canvas.show_absorbance(df, title="Doping 0")

    colls = [c for c in canvas.ax.collections if isinstance(c, LineCollection)]
    assert len(colls) == 1
    assert len(colls[0].get_segments()) == 151, "every spectrum is still drawn"
    lo, hi = canvas.ax.get_ylim()
    finite = data[np.isfinite(data)]
    assert np.isfinite([lo, hi]).all()
    assert lo <= finite.min() and hi >= finite.max()
    xlo, xhi = canvas.ax.get_xlim()
    assert xlo <= wl.min() and xhi >= wl.max()


def test_hidden_result_tabs_refresh_when_shown_not_after_every_segment(window,
                                                                      monkeypatch):
    for tab in (window.results_tab, window.analysis_tab):
        calls = []
        monkeypatch.setattr(tab, "refresh_segments",
                            lambda calls=calls, tab=tab: (calls.append(1),
                                                          setattr(tab, "_stale", False)))
        monkeypatch.setattr(tab, "isVisible", lambda: False)
        tab.request_refresh()
        tab.request_refresh()
        assert calls == [], "a hidden tab must not refresh mid-run"
        assert tab._stale

        from qtpy.QtGui import QShowEvent
        tab.showEvent(QShowEvent())
        assert calls == [1], "it catches up once, when it is shown"
        tab.showEvent(QShowEvent())
        assert calls == [1]


def test_a_visible_result_tab_still_refreshes_at_once(window, monkeypatch):
    tab = window.results_tab
    calls = []
    monkeypatch.setattr(tab, "refresh_segments", lambda: calls.append(1))
    monkeypatch.setattr(tab, "isVisible", lambda: True)
    tab.request_refresh()
    assert calls == [1]


# --- Wait for the display between segments (2026-09-25) --------------------------

def _worker():
    from gui.workers import AcquisitionWorker
    return AcquisitionWorker(None, [], None, None, None, "", "")


def test_only_python_paced_drivers_pause_between_segments():
    """External mode's sequence keeps its own clock: a pause there would miss a
    trigger. The Python drivers switch the cell off after each segment, so a wait is
    open-circuit time, not extra hold time."""
    from spec_echem import potentiostat as p
    assert p.ExternalPotentiostat.python_paced is False
    assert p.AutolabPotentiostat.python_paced is True
    assert p.ToolkitPotentiostat.python_paced is True


def test_the_wait_ends_as_soon_as_the_gui_is_idle(app):
    import logging, threading
    w = _worker()
    threading.Timer(0.05, w.gui_idle.set).start()
    records = []
    log = logging.getLogger("test.wait")
    log.addHandler(type("H", (logging.Handler,), {"emit": lambda s, r: records.append(r)})())
    log.setLevel(logging.INFO)
    w._wait_for_gui(log)
    assert w.gui_idle.is_set()
    assert any("Waited" in r.getMessage() for r in records)


def test_the_wait_gives_up_rather_than_hang(app, monkeypatch):
    import logging, time
    import gui.workers as workers
    monkeypatch.setattr(workers, "GUI_SETTLE_TIMEOUT_S", 0.1)
    w = _worker()
    records = []
    log = logging.getLogger("test.wait.timeout")
    log.addHandler(type("H", (logging.Handler,), {"emit": lambda s, r: records.append(r)})())
    t0 = time.perf_counter()
    w._wait_for_gui(log)
    assert time.perf_counter() - t0 < 1.0
    assert any(r.levelno == logging.WARNING for r in records)


def test_abort_ends_the_wait_at_once(app):
    import logging, threading, time
    w = _worker()
    threading.Timer(0.05, w.abort_event.set).start()
    t0 = time.perf_counter()
    w._wait_for_gui(logging.getLogger("test.wait.abort"))
    assert time.perf_counter() - t0 < 1.0


def test_the_run_tab_releases_the_worker_after_drawing(window):
    import numpy as np
    import pandas as pd
    from qtpy.QtWidgets import QApplication
    w = _worker()
    window.run_tab._worker = w
    df = pd.DataFrame(np.ones((5, 3)), index=np.linspace(400, 800, 5),
                      columns=[0.0, 0.1, 0.2])
    window.run_tab.on_segment_done("Doping 0", df)
    assert not w.gui_idle.is_set(), "released only after the queued redraw"
    for _ in range(5):
        QApplication.processEvents()
    assert w.gui_idle.is_set()
    window.run_tab._worker = None


def test_a_failing_display_still_releases_the_worker(window, monkeypatch):
    from qtpy.QtWidgets import QApplication
    w = _worker()
    window.run_tab._worker = w

    def boom(*a, **k):
        raise RuntimeError("draw failed")

    monkeypatch.setattr(window.run_tab, "_show_finished_segment", boom)
    with pytest.raises(RuntimeError):
        window.run_tab.on_segment_done("Doping 0", None)
    for _ in range(5):
        QApplication.processEvents()
    assert w.gui_idle.is_set()
    window.run_tab._worker = None


def test_the_live_axis_keeps_autoscaling_after_widening_a_first_point(app):
    """MEASURED 2026-09-25 (20260925_test5, dedoping at 0 V, 5.5-12.2 nA): the first
    tick had one point, the span was widened around it, and set_ylim's default
    switched autoscaling off -- every later point outside that span ran off the axis."""
    import numpy as np
    from gui.widgets.plot_canvas import MplCanvas

    canvas = MplCanvas()
    canvas.update_live_line([0.0], [8.2e-9], "Time (s)", "Current (A)")
    i = np.array([8.2, 12.2, 10.1, 7.9, 5.5, 9.0]) * 1e-9
    canvas.update_live_line(np.arange(len(i)) * 0.1, i, "Time (s)", "Current (A)")

    lo, hi = canvas.ax.get_ylim()
    assert lo <= i.min() and hi >= i.max(), (lo, hi)


def test_stop_ends_the_wait_at_once(app):
    """Abort already ended the wait; Stop did not, so a wedged display could make the
    button the user is pressing feel dead for GUI_SETTLE_TIMEOUT_S. The run is ending
    either way."""
    import logging, threading, time
    w = _worker()
    threading.Timer(0.05, w.stop_event.set).start()
    t0 = time.perf_counter()
    w._wait_for_gui(logging.getLogger("test.wait.stop"))
    assert time.perf_counter() - t0 < 1.0


def test_an_unbuildable_plan_says_so_rather_than_showing_an_empty_list(window,
                                                                      monkeypatch):
    """An empty list under "planned" reads as "nothing will run" — the same silence
    the panel exists to remove. It has to say WHICH empty it is."""
    def boom():
        raise ValueError("half-filled form")
    monkeypatch.setattr(window, "collect_settings", boom)
    tab = window.run_tab
    tab.refresh_plan()

    items = [tab.sequence_list.item(i).text() for i in range(tab.sequence_list.count())]
    assert len(items) == 1
    assert "could not be built" in items[0]
    assert "planned" in tab.seq_group.title()


def test_a_plan_with_nothing_enabled_names_the_fix(window):
    window.settings.update(cv_enabled=False, prededoping_enabled=False,
                           doping_enabled=False)
    window.parameters_tab.populate_from(window.settings)
    tab = window.run_tab
    tab.refresh_plan()

    items = [tab.sequence_list.item(i).text() for i in range(tab.sequence_list.count())]
    assert len(items) == 1
    assert "nothing enabled" in items[0]


def test_the_gamry_range_offers_the_ladder_with_auto_last_and_marked(window):
    """A FIXED range is the default, matching the Autolab's deliberate choice. Auto
    is offered but marked, because Gamry documents auto-ranging as unsuitable above
    1 point/s and every segment here samples at 10."""
    from spec_echem.potentiostat import GAMRY_CURRENT_RANGES
    combo = window.parameters_tab._widgets["gamry_current_range"]

    assert combo.count() == len(GAMRY_CURRENT_RANGES) + 1
    assert combo.itemData(0) == 6.0e-11                    # finest rung first
    assert combo.itemData(combo.count() - 1) == "auto"     # auto last, not default
    labels = [combo.itemText(i) for i in range(combo.count())]
    assert "[!] not recommended" in labels[-1]
    assert any("[!] high current" in t for t in labels)

    window.parameters_tab.populate_from(window.settings)
    out = {}
    window.parameters_tab.collect_into(out)
    assert out["gamry_current_range"] == 6.0e-3            # 6 mA round-trips


def test_the_shipped_gamry_default_is_a_fixed_range():
    from spec_echem.settings import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["gamry_current_range"] == 6.0e-3


def test_the_confirmation_names_the_gamry_current_range(ready_window, monkeypatch):
    win, _ = ready_window
    win.settings.update(potentiostat_mode="python", gamry_current_range=6.0e-4)
    seen = {}

    def fake_question(parent, title, text, *a, **k):
        seen["text"] = text
        from qtpy.QtWidgets import QMessageBox
        return QMessageBox.Cancel
    from qtpy.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", staticmethod(fake_question))

    segments = []
    win.run_tab._confirm_start(win.settings, segments, "run")
    assert "Current range:" in seen["text"]
    assert "6.000e-04" in seen["text"]


def test_stop_and_abort_cannot_be_triggered_from_the_keyboard(window):
    """Reported 2026-09-25: a run ended after its CV with 'Stop requested' in the log
    and the user had not touched Stop. Start is disabled the instant a run begins, so
    Qt hands focus to the next widget in the tab order -- Stop, right beside it -- and
    a Space or Return left over from the Start confirmation lands on it."""
    from qtpy.QtCore import Qt
    tab = window.run_tab

    assert tab.stop_btn.focusPolicy() == Qt.ClickFocus
    assert tab.abort_btn.focusPolicy() == Qt.ClickFocus
    assert not tab.stop_btn.autoDefault()
    assert not tab.abort_btn.autoDefault()
    # Start stays reachable by keyboard: it is the one that should be.
    assert tab.start_btn.focusPolicy() != Qt.ClickFocus


def test_starting_a_run_parks_focus_off_the_run_controls(window):
    """Calls the parking step directly: driving the whole of on_start() here made
    this test deadlock inside a full-file run (an unpatched modal in the start path),
    while passing in isolation -- so it tested the harness as much as the fix."""
    tab = window.run_tab
    tab.stop_btn.setEnabled(True)
    tab.stop_btn.setFocus()

    tab._park_focus()

    assert not tab.stop_btn.hasFocus()
    assert not tab.abort_btn.hasFocus()


def _group_titles(tab):
    from qtpy.QtWidgets import QGroupBox
    return [g.title() for g in tab.findChildren(QGroupBox)]


def test_shared_settings_sit_above_the_cv_not_inside_doping(window):
    """Requested 2026-09-25: a value governing several sections must not live INSIDE
    one of them. chrono_delta_time spaces pre-dedoping, doping AND dedoping, and the
    Gamry range reaches every segment including the CV -- which is how a CV came to
    clip at ~64 uA. Hence above the CV, not merely above pre-dedoping."""
    titles = _group_titles(window.parameters_tab)
    assert "Applies to more than one step" in titles
    assert titles.index("Applies to more than one step") < titles.index("Cyclic Voltammetry")
    doping = next(t for t in titles if t.startswith("Doping / Dedoping"))
    assert titles.index("Applies to more than one step") < titles.index(doping)


def test_only_the_active_potentiostats_range_is_shown(window, monkeypatch):
    """Two similarly-named dropdowns were visible at once and it was not clear which
    had been set -- it cost two bench runs.

    isVisibleTo(), not isVisible(): the window is never shown in these tests, so
    isVisible() is False for every widget and asserting it proves nothing. The first
    version of this test passed happily with BOTH combos forced visible. It also
    forces the mode rather than clicking the radios, which are disabled on a machine
    without the vendor stacks -- so the interesting branches were being skipped.
    """
    tab = window.parameters_tab

    monkeypatch.setattr(tab, "current_mode", lambda: "python")
    tab.sync_potentiostat_rows()
    assert tab.gamry_range_combo.isVisibleTo(tab)
    assert not tab.autolab_range_combo.isVisibleTo(tab)
    # Scope in the LABEL: the Gamry range reaches the CV, the Autolab's does not.
    assert "all segments" in tab.gamry_range_label.text()

    monkeypatch.setattr(tab, "current_mode", lambda: "autolab")
    tab.sync_potentiostat_rows()
    assert tab.autolab_range_combo.isVisibleTo(tab)
    assert not tab.gamry_range_combo.isVisibleTo(tab)
    assert "chrono steps" in tab.autolab_range_label.text()

    # External uses NEITHER, so both stay reachable: a settings file for the Gamry
    # rig is routinely prepared on a machine where toolkitpy cannot be imported, so
    # Python mode is not even selectable there. Hiding both made that impossible.
    monkeypatch.setattr(tab, "current_mode", lambda: "external")
    tab.sync_potentiostat_rows()
    assert tab.gamry_range_combo.isVisibleTo(tab)
    assert tab.autolab_range_combo.isVisibleTo(tab)
    assert tab.range_external_note.isVisibleTo(tab)
    assert "neither" in tab.range_external_note.text().lower()


def test_the_mode_comes_from_the_instrument_tab_not_stale_settings(window):
    """The radios there are the truth; win.settings is only as fresh as the last
    collect."""
    window.settings["potentiostat_mode"] = "autolab"
    window.instrument_tab.pstat_external_radio.setChecked(True)
    assert window.parameters_tab.current_mode() == "external"


def test_a_hidden_range_still_round_trips(window):
    """Hidden, not removed: a settings file written on one rig must still carry the
    other rig's range."""
    tab = window.parameters_tab
    window.instrument_tab.pstat_external_radio.setChecked(True)
    tab.sync_potentiostat_rows()

    settings = dict(window.settings)
    settings["gamry_current_range"] = 6.0e-4
    settings["autolab_current_range"] = "CR10_1mA"
    tab.populate_from(settings)
    out = {}
    tab.collect_into(out)
    assert out["gamry_current_range"] == 6.0e-4
    assert out["autolab_current_range"] == "CR10_1mA"


def test_the_delta_names_its_scope_and_shows_the_floor(window):
    """The label said 'Time between spectra' while governing only the chrono steps,
    and the floor that integration x averages puts under it was invisible here --
    you found out at Start, after choosing."""
    tab = window.parameters_tab
    assert "chrono steps" in tab.delta_label.text()

    window.instrument_tab.integration_spin.setValue(0.022)
    window.instrument_tab.averages_spin.setValue(200)
    tab._widgets["chrono_delta_time"].setValue(0.100)
    tab.sync_potentiostat_rows()
    assert "minimum" in tab.delta_cost_hint.text()
    assert "⚠" not in tab.delta_cost_hint.text()

    tab._widgets["chrono_delta_time"].setValue(0.002)   # below any real floor
    assert "⚠" in tab.delta_cost_hint.text()
    assert "cannot keep up" in tab.delta_cost_hint.text()


def test_the_range_list_is_rebuilt_from_the_connected_instrument(window):
    """The documented table is a Reference 600's. An Interface 1010 runs 1/10/100
    decades, so the same IERange is a different current -- and the '% of full scale'
    advice would be wrong on it. A REF 610+ and an IFC 1010 are both available to the
    lab, so this is not hypothetical."""
    tab = window.parameters_tab
    assert "documented" in tab.ladder_source.text()

    window.gamry_ladder = [(4, 1e-8, "10 nA"), (7, 1e-5, "10 uA"),
                           (8, 1e-4, "100 uA"), (11, 1e-1, "100 mA")]
    window.gamry_ladder_source = "Interface 1010 (serial 12345)"
    tab.apply_gamry_ladder()

    values = [tab.gamry_range_combo.itemData(i)
              for i in range(tab.gamry_range_combo.count())]
    assert values == [1e-8, 1e-5, 1e-4, 1e-1, "auto"]
    assert "Interface 1010" in tab.ladder_source.text()
    assert "100 mA   [!] high current" in [
        tab.gamry_range_combo.itemText(i) for i in range(tab.gamry_range_combo.count())]


def test_a_range_the_new_instrument_lacks_moves_UP_never_down(window):
    """Swapping hardware must not quietly land on a finer range: that clips, and a
    clipped transient is the part of a doping step that matters."""
    tab = window.parameters_tab
    tab.gamry_range_combo.setCurrentIndex(tab.gamry_range_combo.findData(6.0e-4))
    assert tab.gamry_range_combo.currentData() == 6.0e-4      # 600 uA, documented

    window.gamry_ladder = [(7, 1e-5, "10 uA"), (8, 1e-3, "1 mA")]   # no 600 uA rung
    window.gamry_ladder_source = "Some Other Pstat"
    tab.apply_gamry_ladder()

    assert tab.gamry_range_combo.currentData() == 1e-3        # up, not down to 10 uA


def test_an_unlistable_ladder_leaves_the_documented_one(window):
    tab = window.parameters_tab
    window.gamry_ladder = None
    tab.apply_gamry_ladder()
    values = [tab.gamry_range_combo.itemData(i)
              for i in range(tab.gamry_range_combo.count())]
    assert values[0] == 6.0e-11 and values[-1] == "auto"
    assert "connect to confirm" in tab.ladder_source.text()


def test_the_oect_export_button_says_what_it_drops(window, monkeypatch, tmp_path):
    """A derived file that looks like the data is exactly what gets analysed a year
    later as though it were the record, so the confirmation names the omissions."""
    from qtpy.QtWidgets import QMessageBox
    tab = window.results_tab
    assert tab.export_oect_btn is not None

    seen = {}
    monkeypatch.setattr(QMessageBox, "information",
                        staticmethod(lambda p, t, m, *a, **k: seen.update(title=t, msg=m)))

    # no run loaded -> says so, exports nothing
    window.run_folder = None
    tab.on_export_oect()
    assert "No run loaded" in seen["title"]

    # a run with no doping/dedoping h5 -> points at the backfill script
    folder = tmp_path / "20260929_run"
    folder.mkdir()
    window.run_folder = folder
    tab.on_export_oect()
    assert "Nothing to export" in seen["title"]
    assert "ascii_to_h5" in seen["msg"]


def test_the_oect_export_reports_what_it_wrote(window, monkeypatch, tmp_path):
    pytest.importorskip("h5py")
    import numpy as np
    from qtpy.QtWidgets import QMessageBox
    from spec_echem.data import (DATA_TYPE_DOPING, EchemData, compute_absorbance,
                                 write_segment_h5)

    wl = np.linspace(400.0, 900.0, 5)
    dark, ref = np.full(5, 100.0), np.full(5, 5000.0)
    spectra = [np.linspace(500.0, 4000.0, 5) + i for i in range(3)]
    stamps = [0.0, 0.1, 0.2]
    absorb = compute_absorbance(spectra, dark, ref, wl, stamps)
    echem = EchemData(time=np.linspace(0, 0.5, 6), potential=np.full(6, 0.7),
                      current=np.linspace(2e-5, 5e-6, 6))
    write_segment_h5(absorb, spectra, dark, ref, wl, stamps, echem,
                     DATA_TYPE_DOPING, 0, tmp_path, "20260929_run")

    seen = {}
    monkeypatch.setattr(QMessageBox, "setText", lambda self, m: seen.update(msg=m))
    monkeypatch.setattr(QMessageBox, "setInformativeText",
                        lambda self, m: seen.update(info=m))
    monkeypatch.setattr(QMessageBox, "exec_", lambda self: 0)
    window.run_folder = tmp_path / "20260929_run"
    window.results_tab.on_export_oect()

    # The FULL path, not "the oect/ subfolder": that phrasing sent the user hunting.
    assert str(tmp_path / "20260929_run" / "oect") in seen["msg"]
    assert "dopingdata.h5" in seen["msg"]
    assert "DERIVED VIEW" in seen["info"] and "raw counts" in seen["info"]
    assert (tmp_path / "20260929_run" / "oect" / "dopingdata.h5").exists()


def test_convert_to_h5_is_distinct_from_the_oect_export(window, monkeypatch, tmp_path):
    """Two buttons, two different things: ours is the archive, complete; the OECT
    export is a derived view for a downstream pipeline. Conflating them is how a
    derived file gets treated as the record."""
    pytest.importorskip("h5py")
    import numpy as np
    from qtpy.QtWidgets import QMessageBox
    from spec_echem.data import (DATA_TYPE_DOPING, compute_absorbance,
                                 write_spectra_file)

    tab = window.results_tab
    assert tab.to_h5_btn is not None and tab.export_oect_btn is not None

    wl = np.linspace(400.0, 900.0, 5)
    dark, ref = np.full(5, 100.0), np.full(5, 5000.0)
    spectra = [np.linspace(500.0, 4000.0, 5) + i for i in range(3)]
    stamps = [0.0, 0.1, 0.2]
    absorb = compute_absorbance(spectra, dark, ref, wl, stamps)
    write_spectra_file(absorb, spectra, dark, ref, wl, stamps,
                       DATA_TYPE_DOPING, 0, tmp_path, "20260929_run")

    seen = {}
    monkeypatch.setattr(QMessageBox, "setText", lambda self, m: seen.update(msg=m))
    monkeypatch.setattr(QMessageBox, "setInformativeText",
                        lambda self, m: seen.update(info=m))
    monkeypatch.setattr(QMessageBox, "exec_", lambda self: 0)
    window.run_folder = tmp_path / "20260929_run"
    tab.on_convert_to_h5()

    assert (tmp_path / "20260929_run" / "20260929_run_doping.h5").exists()
    assert str(tmp_path / "20260929_run") in seen["msg"]     # the full path
    assert "text files are unchanged" in seen["info"]
    assert "could not be recovered" in seen["info"]          # names the one loss


def _band_window(window, tmp_path):
    """A loaded segment whose band really does have tau varying with wavelength."""
    import numpy as np
    import pandas as pd
    from spec_echem.data import DATA_TYPE_DOPING
    from spec_echem.experiment import Segment

    t = np.linspace(0.0, 12.0, 60)
    wl = np.linspace(700.0, 900.0, 9)
    rng = np.random.default_rng(0)
    absorb = np.array([0.1 + 0.5 * (1 - np.exp(-t / (1.0 + 0.3 * i)))
                       + rng.normal(0, 1e-4, t.size) for i in range(len(wl))])
    df = pd.DataFrame(absorb, index=wl, columns=t)
    window.results["Doping 0"] = df
    window.segments_by_label["Doping 0"] = Segment(
        "Doping 0", DATA_TYPE_DOPING, 0, num_points=60, delta_time=0.2, trigger=False)
    window.analysis_tab.refresh_segments()
    return df, wl, t


def test_one_steps_band_is_fitted_under_its_fit_with_the_same_model(window):
    """Phase 2 (2026-12-09): the band fit sits under the trace fit on Fits, for the
    step selected there, with its model and window -- one set of controls, so the
    two plots cannot be about different fits."""
    _biexp_band(window)
    tab = window.analysis_tab
    tab.segment_combo.setCurrentIndex(tab.segment_combo.findData("Doping 7"))
    tab.model_combo.setCurrentIndex(tab.model_combo.findData("biexp"))
    band = tab.step_band
    assert band.lo_spin.value() < band.hi_spin.value()      # seeded, not 0 to 0
    band.lo_spin.setValue(480.0)
    band.hi_spin.setValue(540.0)
    band.on_fit()
    fitted, _window = band._bands["Doping 7"]
    assert fitted.model == "biexp" and len(fitted.wavelengths) == 5
    assert "Doping 7" in band.canvas.ax.get_title()
    names = [l.get_label() for l in band.canvas.ax.get_lines()]
    assert any("tau1" in n for n in names) and any("tau2" in n for n in names)
    # A typed range is kept: moving to another step does not re-centre it.
    tab.on_segment_changed()
    assert (band.lo_spin.value(), band.hi_spin.value()) == (480.0, 540.0)
    # A new run forgets the band: labels repeat between runs.
    tab.reset_for_new_run()
    band.show_step("Doping 7")
    assert band.canvas.ax.texts and not band._bands


def test_a_band_from_fit_all_segments_shows_under_that_steps_fit(window):
    """The Ladder's Band view fits every step; its band for the step on Fits is
    shown there, saying where it came from, without a refit."""
    _biexp_band(window)
    band_tab = window.band_tab
    band_tab.refresh_segments()
    band_tab.start_spin.setValue(480.0)
    band_tab.stop_spin.setValue(540.0)
    band_tab.on_fit_all()
    assert band_tab._ladder
    tab = window.analysis_tab
    tab.segment_combo.setCurrentIndex(tab.segment_combo.findData("Doping 7"))
    tab.on_segment_changed()
    assert "Doping 7" in tab.step_band.canvas.ax.get_title()
    assert "Fit all segments" in tab.step_band.status.text()


def _biexp_band(window):
    """A band with two genuine timescales, so tau1 and tau2 are both meaningful."""
    import numpy as np
    import pandas as pd
    from spec_echem.data import DATA_TYPE_DOPING
    from spec_echem.experiment import Segment

    rng = np.random.default_rng(5)
    t = np.linspace(0.0, 30.0, 300)
    wl = np.linspace(480.0, 540.0, 5)
    absorb = np.array([0.05 + 0.3 * (1 - np.exp(-t / 0.45))
                       + 0.12 * (1 - np.exp(-t / (2.4 + 0.1 * i)))
                       + rng.normal(0, 5e-5, t.size) for i in range(len(wl))])
    df = pd.DataFrame(absorb, index=wl, columns=t)
    window.results["Doping 7"] = df
    window.segments_by_label["Doping 7"] = Segment(
        "Doping 7", DATA_TYPE_DOPING, 7, num_points=300, delta_time=0.1, trigger=False)
    window.analysis_tab.refresh_segments()
    return df, wl


# 2026-10-01, from Mac/Win11 screenshots side by side: the same tab looked like two
# different programs. QFormLayout takes BOTH its label alignment and its field-growth
# policy from the STYLE, and macintosh says (Right, FieldsStayAtSizeHint) while
# Windows and Fusion say (Left, AllNonFixedFieldsGrow). A "0.050 V" spin box was
# ~110 px on one and the full width of the group on the other.

def test_every_form_lays_out_the_same_way_on_every_platform(window):
    from qtpy.QtCore import Qt
    from qtpy.QtWidgets import QFormLayout

    forms = window.findChildren(QFormLayout)
    assert len(forms) >= 9, f"only {len(forms)} forms found — did one stop using form_layout()?"
    for form in forms:
        assert form.fieldGrowthPolicy() == QFormLayout.ExpandingFieldsGrow
        assert int(form.labelAlignment()) == int(Qt.AlignRight | Qt.AlignVCenter)
        # macOS centres the whole block, which leaves a gap down the left of every
        # group and shifts the labels when an unrelated row changes width.
        assert int(form.formAlignment()) == int(Qt.AlignLeft | Qt.AlignTop)


def test_a_numeric_field_stays_the_width_of_its_number(window, qapp_style=None):
    """A potential should be as wide as a potential, not as wide as the group it is
    in. Line edits still fill, because a sample name or a path wants the room."""
    from qtpy.QtWidgets import QApplication

    window.resize(1400, 900)
    window.show()
    window.tabs.setCurrentWidget(window.parameters_tab)
    for _ in range(3):
        QApplication.processEvents()

    tab = window.parameters_tab
    for key in ("cv_initial_v", "cv_scan_rate", "doping_potential_start"):
        spin = tab._widgets[key]
        assert spin.width() == spin.sizeHint().width(), (
            f"{key} is {spin.width()} px for a {spin.sizeHint().width()} px number")

    name = tab._widgets["sample_name"]
    assert name.width() > name.sizeHint().width(), "a text field should still fill"


def test_form_layout_overrides_the_style_rather_than_inheriting_it(app):
    """The real test of gui/forms.py: under a style whose defaults DIFFER, the
    layout must still come out the same.

    The suite normally runs under the offscreen platform, which falls back to
    Fusion -- whose defaults already match two of the three settings, so asserting
    them against the running style cannot tell "set deliberately" from "inherited by
    luck". macOS disagrees on all three, so it is the one that proves anything.
    """
    from qtpy.QtCore import Qt
    from qtpy.QtWidgets import QApplication, QFormLayout, QStyleFactory, QWidget
    from gui.forms import form_layout

    if "macintosh" not in QStyleFactory.keys():
        pytest.skip("the macOS style is not available on this platform")

    previous = QApplication.instance().style().objectName()
    QApplication.instance().setStyle("macintosh")
    try:
        # Hold the parents: a QWidget that goes out of scope takes its layout with
        # it, and the next call raises "wrapped C/C++ object has been deleted".
        host_a, host_b = QWidget(), QWidget()
        bare = QFormLayout(host_a)
        # Guard the premise: if these ever stop differing, this test proves nothing.
        assert int(bare.formAlignment()) != int(Qt.AlignLeft | Qt.AlignTop)
        assert bare.fieldGrowthPolicy() != QFormLayout.ExpandingFieldsGrow

        ours = form_layout(host_b)
        assert ours.fieldGrowthPolicy() == QFormLayout.ExpandingFieldsGrow
        assert int(ours.labelAlignment()) == int(Qt.AlignRight | Qt.AlignVCenter)
        assert int(ours.formAlignment()) == int(Qt.AlignLeft | Qt.AlignTop)
    finally:
        QApplication.instance().setStyle(previous)


# 2026-10-01: "the text below the input field is only as wide as the input field.
# Wastes space?" A wrapping QLabel asks for no width of its own, so under
# ExpandingFieldsGrow it sat at whatever the widest OTHER field was -- a combo box --
# and wrapped to that, leaving the rest of the row empty beside it.

def test_an_explanatory_note_uses_the_whole_row_not_the_field_column(window):
    from qtpy.QtWidgets import QApplication

    window.resize(1500, 950)
    window.show()
    window.tabs.setCurrentWidget(window.parameters_tab)
    for _ in range(4):
        QApplication.processEvents()

    tab = window.parameters_tab
    combo = tab.gamry_range_combo
    for name in ("range_external_note", "ladder_source", "delta_cost_hint"):
        note = getattr(tab, name)
        assert note.width() > combo.width() * 1.5, (
            f"{name} is {note.width()} px against a {combo.width()} px combo — "
            "it is still wrapping to the field column")


# 2026-10-01: "Now they don't wrap with the window width." The gray hints beside a
# field ran on in one line and were clipped at the edge of the tab, so the end of the
# longest one -- "Check the depth each run" -- was never readable at any width.

def _hint_beside(tab, key, needle):
    from qtpy.QtWidgets import QLabel
    field = tab._widgets[key]
    return field, [l for l in field.parent().findChildren(QLabel)
                   if needle in l.text()][0]


def test_a_long_hint_rewraps_with_the_window(window):
    from qtpy.QtWidgets import QApplication

    window.show()
    window.tabs.setCurrentWidget(window.parameters_tab)
    widths = {}
    for size in (1600, 900):
        window.resize(size, 950)
        for _ in range(4):
            QApplication.processEvents()
        _field, hint = _hint_beside(window.parameters_tab, "film_area_cm2",
                                    "coated area")
        widths[size] = hint.width()

    assert widths[1600] > widths[900], (
        f"hint is {widths[1600]} px wide at 1600 and {widths[900]} at 900 — "
        "it is not following the window")
    # ...and it never runs past the group it sits in.
    assert widths[1600] < 1600


def test_a_short_hint_does_not_claim_the_whole_row(window):
    """Capped at its one-line width, so it neither wraps needlessly nor squeezes
    the field beside it -- an uncapped stretch collapsed sample name to 142 px."""
    from qtpy.QtWidgets import QApplication

    window.resize(1600, 950)
    window.show()
    window.tabs.setCurrentWidget(window.parameters_tab)
    for _ in range(4):
        QApplication.processEvents()

    field, hint = _hint_beside(window.parameters_tab, "sample_name", "film A")
    needed = hint.fontMetrics().boundingRect(hint.text()).width()
    assert hint.width() < needed * 2, "a short hint took far more room than its text"
    assert field.width() > 300, f"the field beside it collapsed to {field.width()} px"


def test_a_spin_box_beside_a_hint_keeps_its_size(window):
    """The hint row has its own layout, and dropping its trailing stretch let the
    spin box absorb the leftover -- a 150 nm field came out 1042 px wide."""
    from qtpy.QtWidgets import QApplication

    window.resize(1600, 950)
    window.show()
    window.tabs.setCurrentWidget(window.parameters_tab)
    for _ in range(4):
        QApplication.processEvents()

    for key, needle in (("film_thickness_nm", "spin-coated"),
                        ("film_area_cm2", "coated area")):
        spin, _hint = _hint_beside(window.parameters_tab, key, needle)
        assert spin.width() == spin.sizeHint().width(), (
            f"{key} is {spin.width()} px for a {spin.sizeHint().width()} px number")


# 2026-10-01, reported from use: "the figures have no minimum size and get TOO
# vertically narrow". A FigureCanvas reports a minimumSizeHint of 10 px, so a layout
# short of room squeezed the PLOTS to nothing rather than squeezing anything else --
# two stacked canvases came out ~150 px each with the axes unreadable.

def test_a_plot_never_shrinks_below_a_readable_height(window):
    from qtpy.QtWidgets import QApplication
    from gui.widgets.plot_canvas import MIN_CANVAS_HEIGHT

    # Against a LITERAL, not against the constant: comparing the measured height to
    # MIN_CANVAS_HEIGHT alone passes happily when that constant is zero, which is
    # exactly the regression this guards against.
    assert MIN_CANVAS_HEIGHT >= 200, "the floor is too low for the axes to be read"

    window.show()
    window.tabs.setCurrentWidget(window.results_tab)
    tab = window.results_tab

    for height in (1500, 900, 650):
        window.resize(1600, height)
        for _ in range(4):
            QApplication.processEvents()
        for name in ("canvas", "echem_canvas"):
            canvas = getattr(tab, name)
            assert canvas.height() >= 200, (
                f"{name} is {canvas.height()} px at a {height} px window")


def test_the_plot_tabs_scroll_rather_than_blocking_the_window(window):
    """The floor has to overflow SOMEWHERE. Without a scroll area the window simply
    refuses to get shorter -- tab 5's minimum went to 886 px the moment the canvases
    stopped collapsing, which would have set the floor for the whole application.
    """
    for name in ("results_tab", "analysis_tab", "band_tab"):
        tab = getattr(window, name)
        assert tab.minimumSizeHint().height() < 400, (
            f"{name} demands {tab.minimumSizeHint().height()} px — it does not scroll")


# 2026-10-01, reported from use: "the WL in tab 5 is allowed to be set outside the
# actual WLs available". It was 0-5000 nm whatever the data, and the trace is taken
# at the NEAREST pixel -- so 2000 nm silently gave the last pixel the detector has,
# and the title then named 2000 nm for a measurement made at ~1100.

def test_the_wavelength_box_is_held_to_what_was_measured(analysis_window):
    tab = analysis_window.analysis_tab
    import numpy as np

    frame = analysis_window.results["Doping 0"]
    wl = np.asarray(frame.index.values, dtype=float)
    tab.on_segment_changed()

    assert tab.wavelength_spin.minimum() == pytest.approx(float(wl.min()))
    assert tab.wavelength_spin.maximum() == pytest.approx(float(wl.max()))

    # ...and an out-of-range entry becomes the nearest REAL wavelength.
    tab.wavelength_spin.setValue(5000.0)
    assert tab.wavelength_spin.value() == pytest.approx(float(wl.max()))


def test_a_manual_wavelength_title_names_the_pixel_used(analysis_window):
    """The trace is taken at the nearest pixel, so a title naming the number that
    was typed would describe a measurement that was not made."""
    import numpy as np

    tab = analysis_window.analysis_tab
    frame = analysis_window.results["Doping 0"]
    wl = np.asarray(frame.index.values, dtype=float)

    tab.wl_auto.setChecked(False)
    tab.on_segment_changed()
    # A value BETWEEN two pixels: the title must report the pixel, not the request.
    between = float((wl[5] + wl[6]) / 2.0) + 0.001
    tab.wavelength_spin.setValue(between)
    tab.on_fit_segment()

    title = tab.fit_canvas._last_draw[2].get("title", "")
    assert "nm" in title
    named = float(title.split("@")[1].split("nm")[0])
    assert any(abs(named - float(p)) < 0.05 for p in wl), (
        f"title names {named} nm, which is not a measured wavelength")


# 2026-10-01, reported from use: "now that the figures have a minimum, the buttons
# are off the screen at the bottom often." A row at the bottom of a SCROLLING body
# spends most of its life below the fold once the content above it has a floor.

def test_the_results_actions_stay_on_screen_at_any_window_height(window):
    from qtpy.QtWidgets import QApplication, QScrollArea

    tab = window.results_tab
    scroll = tab.findChild(QScrollArea)
    # Structural: pinned OUTSIDE the scrolling body, so no amount of scrolling can
    # take it away. Asserting only its position would pass while it happened to fit.
    assert not scroll.widget().isAncestorOf(tab.load_run_btn)

    window.show()
    window.tabs.setCurrentWidget(tab)
    for height in (1400, 950, 800):
        window.resize(1500, height)
        for _ in range(4):
            QApplication.processEvents()
        button = tab.load_run_btn
        y = button.mapTo(tab, button.rect().topLeft()).y()
        assert 0 <= y < 200, f"Load Run… sits at y={y} in a {height} px window"

    # ...and they sit in the View group's empty right half rather than costing a
    # band of their own: three short form rows left a wide strip unused.
    group = tab._ctrl_group
    button_x = tab.load_run_btn.mapTo(tab, tab.load_run_btn.rect().topLeft()).x()
    group_right = (group.mapTo(tab, group.rect().topLeft()).x() + group.width())
    assert button_x >= group_right - 1, "the actions are not beside the controls"
    assert group.height() < 260, (
        f"the View group stretched to {group.height()} px for three rows")


# 2026-10-02: Load Run prefers HDF5, but a preference that could stop a folder
# opening would be a worse bug than the one it prevents -- a 2025 run has no .h5
# whatever the setting says, and a folder written under "HDF5 only" has no text.

def test_load_run_falls_back_to_whatever_is_actually_there(window, tmp_path):
    import numpy as np
    pytest.importorskip("h5py")
    from spec_echem.experiment import run_one_segment, Segment
    from spec_echem.data import DATA_TYPE_DOPING
    from spec_echem.fakes import FakeSpectrometer

    spec = FakeSpectrometer()
    spec.init()
    _, wl = spec.wavelengths()
    wl = np.asarray(wl, dtype=float)
    segment = Segment("Doping 0", DATA_TYPE_DOPING, 0, 5, 0.2, False)
    dark, ref = np.zeros(wl.size), np.full(wl.size, 5000.0)

    # Written HDF5-only, then asked for text.
    run_one_segment(spec, segment, dark, ref, wl, tmp_path, "h5run",
                    settings={"data_format": "h5"})
    window.settings = dict(window.settings, data_format="ascii")
    segs, source = window.results_tab._discover(tmp_path / "h5run")
    assert segs and source == "HDF5"

    # Written text-only, then asked for HDF5.
    run_one_segment(spec, segment, dark, ref, wl, tmp_path, "textrun",
                    settings={"data_format": "ascii"})
    window.settings = dict(window.settings, data_format="h5+ascii")
    segs, source = window.results_tab._discover(tmp_path / "textrun")
    assert segs and source == "text"


def test_load_run_prefers_hdf5_when_both_are_present(window, tmp_path):
    import numpy as np
    pytest.importorskip("h5py")
    from spec_echem.experiment import run_one_segment, Segment
    from spec_echem.data import DATA_TYPE_DOPING
    from spec_echem.fakes import FakeSpectrometer

    spec = FakeSpectrometer()
    spec.init()
    _, wl = spec.wavelengths()
    wl = np.asarray(wl, dtype=float)
    run_one_segment(spec, Segment("Doping 0", DATA_TYPE_DOPING, 0, 5, 0.2, False),
                    np.zeros(wl.size), np.full(wl.size, 5000.0), wl,
                    tmp_path, "both", settings={"data_format": "h5+ascii"})

    window.settings = dict(window.settings, data_format="h5+ascii")
    segs, source = window.results_tab._discover(tmp_path / "both")
    assert source == "HDF5" and segs[0][3].suffix == ".h5"

    window.settings = dict(window.settings, data_format="ascii")
    segs, source = window.results_tab._discover(tmp_path / "both")
    assert source == "text" and segs[0][3].suffix == ".txt"


def test_the_delta_floor_follows_the_instrument_tab_without_a_collect(window):
    """Raised by the 2026-10-03 review and NOT a bug: the hint reads win.settings,
    but every Instrument-tab spin change runs _update_cadence_note, which calls
    collect_settings() and so keeps win.settings current. That is a side effect, not
    a contract -- this test is what notices if it goes away, because the hint would
    then quote an old floor and approve a spacing the spectra cannot keep."""
    tab = window.parameters_tab
    inst = window.instrument_tab
    inst.integration_spin.setValue(0.022)
    inst.averages_spin.setValue(10)
    window.collect_settings()                     # settings agree with the spins here
    tab._widgets["chrono_delta_time"].setValue(0.100)
    tab.sync_potentiostat_rows()
    assert "⚠" not in tab.delta_cost_hint.text()

    # Now only the SPINS move -- no Start, no Connect, so no collect_settings().
    inst.integration_spin.setValue(5.0)
    inst.averages_spin.setValue(100)              # 0.5 s of exposure alone
    tab.sync_potentiostat_rows()                  # what showEvent does

    assert "⚠" in tab.delta_cost_hint.text(), tab.delta_cost_hint.text()
    assert "cannot keep up" in tab.delta_cost_hint.text()


def test_a_loaded_gamry_range_never_falls_to_the_finest(window):
    """A settings file saved at 600 uA loaded as the FIRST item, 60 pA, on the
    instrument PC, and a PITT then ran clipped at 65 pA (20261005_pitt_test3).
    A number is matched as a number; one off the list takes the rung AT OR ABOVE."""
    tab = window.parameters_tab
    combo = tab._widgets["gamry_current_range"]
    for saved, expect in ((6.0e-4, 6.0e-4), (0.0006000000000000001, 6.0e-4),
                          ("0.0006", 6.0e-4), (5.0e-4, 6.0e-4), (5.0, 6.0e-1),
                          ("auto", "auto")):
        tab.populate_from({"gamry_current_range": saved})
        assert combo.currentData() == expect, saved
    tab.populate_from({"autolab_current_range": "CR11_100uA"})   # strings unchanged
    assert tab._widgets["autolab_current_range"].currentData() == "CR11_100uA"


def test_the_live_trace_marks_its_newest_point_and_shows_a_status(app):
    """Requested 2026-10-07: a dot that moves with the newest point, and a readout
    (cycle, E, I) updated live, so a slow CV visibly moves."""
    import numpy as np
    from gui.widgets.plot_canvas import MplCanvas

    canvas = MplCanvas()
    e = np.linspace(0.0, 0.5, 26)
    canvas.update_live_line(e, e / 1e4, "Potential (V)", "Current", y_unit="A",
                            title="CV \u2014 live", status="Cycle 1 of 3  up")
    assert list(canvas._live_head.get_xdata()) == [0.5]
    assert list(canvas._live_head.get_ydata()) == [0.5 / 1e4]
    assert canvas._live_head.get_color() != canvas._live_line.get_color()
    assert canvas._live_head.get_markersize() > canvas._live_line.get_linewidth()
    assert canvas._live_text.get_text() == "Cycle 1 of 3  up"
    # Outside the axes, between them and the title: it must never cover data.
    canvas.draw()
    r = canvas.get_renderer()
    box = canvas._live_text.get_window_extent(r)
    assert box.y0 >= canvas.ax.get_window_extent(r).y1
    assert box.y1 <= canvas.ax.title.get_window_extent(r).y0

    e2 = np.concatenate([e, [0.48, 0.46]])
    canvas.update_live_line(e2, e2 / 1e4, "Potential (V)", "Current", y_unit="A",
                            status="Cycle 1 of 3  down")
    assert list(canvas._live_head.get_xdata()) == [0.46]
    assert canvas._live_text.get_text() == "Cycle 1 of 3  down"
    canvas.draw()                                     # renders without error


def test_a_long_live_status_wraps_and_never_shrinks_the_axes(app):
    """2026-11-12, the rig: the PITT impedance readout (7 items) on one line was
    wider than the axes, and tight_layout narrowed the axes to fit it -- the plot
    shrank as the readout grew. It now wraps, sits outside the layout, and the
    title rises above it."""
    import numpy as np
    from gui.widgets.plot_canvas import MplCanvas

    canvas = MplCanvas()
    canvas.resize(800, 400)
    t = np.linspace(0.0, 10.0, 50)
    short = "Step 2 of 3\nt = 10.0 s\nE = +0.101 V\nI = +31.8 \u00b5A"
    canvas.update_live_line(t, t * 1e-6, "Time in step (s)", "Current", y_unit="A",
                            title="PITT \u2014 live", status=short)
    canvas.draw()
    r = canvas.get_renderer()
    width_before = canvas.ax.get_window_extent(r).width
    assert canvas._live_text.get_text().count("\n") == 0

    long = short + "\nSweep 16 of 21\nf = 10 Hz\n|Z| = 3.15 k\u03a9"
    canvas.update_live_line(t, t * 1e-6, "Time in step (s)", "Current", y_unit="A",
                            status=long)
    canvas.draw()
    r = canvas.get_renderer()
    assert canvas._live_text.get_text().count("\n") == 1          # two rows
    assert not canvas._live_text.get_in_layout()     # a narrow window: still no shrink
    assert canvas.ax.get_window_extent(r).width >= width_before - 1
    box = canvas._live_text.get_window_extent(r)
    assert box.y0 >= canvas.ax.get_window_extent(r).y1
    assert box.y1 <= canvas.ax.title.get_window_extent(r).y0


def test_a_live_trace_without_a_status_shows_no_box(app):
    import numpy as np
    from gui.widgets.plot_canvas import MplCanvas

    canvas = MplCanvas()
    canvas.update_live_line(np.arange(3.0), np.arange(3.0), "Time (s)", "Current")
    assert not canvas._live_text.get_visible()


def test_the_run_tab_feeds_the_cv_readout_from_live_data(window):
    """The Run tab's timer slot builds the readout from the potentiostat's growing
    data and the run's own cycle count."""
    import numpy as np
    from types import SimpleNamespace
    from spec_echem.data import DATA_TYPE_CV, EchemData
    from spec_echem.experiment import Segment

    up = np.arange(0.0, 1.0001, 0.02)
    e = np.concatenate([up, up[-2::-1], up[1:6]])          # into cycle 2, going up
    data = EchemData(time=np.arange(e.size) * 1.0, potential=e,
                     current=np.full(e.size, 2.5e-6))
    tab = window.run_tab
    tab._worker = SimpleNamespace(potentiostat=SimpleNamespace(live_data=lambda: data))
    tab._current_segment = Segment("CV", DATA_TYPE_CV, 0, 101, 1.0, True)
    tab._run_cv_cycles = 3
    try:
        tab._update_live_echem()
    finally:
        tab._worker = None
    text = tab.live_canvas._live_text.get_text()
    assert text == f"Cycle 2 of 3  ↑ up   E = {e[-1]:+.3f} V   I = +2.5 µA"
    assert list(tab.live_canvas._live_head.get_xdata()) == [e[-1]]


# --- the reference reminder (requested 2026-10-07) ----------------------------

def _start_dialog_text(window, monkeypatch):
    from qtpy.QtWidgets import QMessageBox
    seen = []
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: seen.append(a[2]) or QMessageBox.Cancel)
    monkeypatch.setattr(window, "collect_settings", lambda: dict(window.settings))
    window.run_tab.on_start()
    return seen[0]


def test_start_names_when_the_reference_was_taken(ready_window, monkeypatch):
    from datetime import datetime, timedelta
    window, _ = ready_window
    window.settings["sample_name"] = "film A"
    window.ref_info = {"how": "collected", "when": datetime.now() - timedelta(minutes=75),
                       "sample": "film A"}
    text = _start_dialog_text(window, monkeypatch)
    assert "Reference:  collected" in text and "1 h 15 min ago" in text
    assert "New sample or cell" in text                  # the standing reminder
    assert "sample name was" not in text                 # nothing changed: no concern


def test_start_flags_a_reference_taken_under_another_sample_name(ready_window, monkeypatch):
    from datetime import datetime
    window, _ = ready_window
    window.settings["sample_name"] = "film B"
    window.ref_info = {"how": "collected", "when": datetime.now(), "sample": "film A"}
    text = _start_dialog_text(window, monkeypatch)
    assert "sample name was 'film A'" in text and "'film B'" in text


def test_collecting_a_reference_records_when_and_for_which_sample(window):
    from spec_echem.fakes import FakeSpectrometer
    spec = FakeSpectrometer()
    spec.init()
    window.spec = spec
    window.parameters_tab._widgets["sample_name"].setText("film C")
    window.instrument_tab.on_collect_ref()
    info = window.ref_info
    assert info["how"] == "collected" and info["sample"] == "film C"
    assert info["when"] is not None


# --- choosing between two Gamrys (2026-10-09) ---------------------------------

def _two_gamrys(monkeypatch, pick):
    from gui.tabs import instrument_tab
    from qtpy.QtWidgets import QInputDialog
    opened = []
    monkeypatch.setattr(instrument_tab, "list_gamry_instruments",
                        lambda: [("REF600-1", "Unit A"), ("IFC1010-2", "Unit B")])
    monkeypatch.setattr(instrument_tab, "probe_identity",
                        lambda section=None: opened.append(section) or ("Unit", "1"))
    monkeypatch.setattr(instrument_tab, "probe_gamry_ladder", lambda section=None: None)
    asked = []
    monkeypatch.setattr(QInputDialog, "getItem",
                        lambda *a, **k: asked.append(a) or pick)
    return opened, asked


def test_with_two_gamrys_connect_asks_and_opens_the_one_chosen(window, monkeypatch):
    opened, asked = _two_gamrys(monkeypatch, ("IFC1010-2 (Unit B)", True))
    tab = window.instrument_tab
    tab.pstat_python_radio.setChecked(True)
    tab.on_connect_pstat()
    assert asked and list(asked[0][3]) == ["REF600-1 (Unit A)", "IFC1010-2 (Unit B)"]
    assert opened == ["IFC1010-2"]
    assert window.settings["gamry_section"] == "IFC1010-2"
    assert "Connected" in tab.pstat_status.text()


def test_the_last_choice_is_preselected(window, monkeypatch):
    opened, asked = _two_gamrys(monkeypatch, ("IFC1010-2 (Unit B)", True))
    window.gamry_section = "IFC1010-2"
    window.instrument_tab.pstat_python_radio.setChecked(True)
    window.instrument_tab.on_connect_pstat()
    assert asked[0][4] == 1


def test_cancelling_the_choice_connects_nothing(window, monkeypatch):
    opened, _ = _two_gamrys(monkeypatch, ("", False))
    tab = window.instrument_tab
    tab.pstat_python_radio.setChecked(True)
    tab.on_connect_pstat()
    assert opened == []
    assert "no Gamry chosen" in tab.pstat_status.text()


def test_one_gamry_is_taken_without_asking(window, monkeypatch):
    from gui.tabs import instrument_tab
    from qtpy.QtWidgets import QInputDialog
    monkeypatch.setattr(instrument_tab, "list_gamry_instruments",
                        lambda: [("REF600-1", "Unit A")])
    monkeypatch.setattr(instrument_tab, "probe_identity", lambda section=None: ("U", "1"))
    monkeypatch.setattr(instrument_tab, "probe_gamry_ladder", lambda section=None: None)
    monkeypatch.setattr(QInputDialog, "getItem",
                        lambda *a, **k: pytest.fail("asked with one Gamry"))
    window.instrument_tab.pstat_python_radio.setChecked(True)
    window.instrument_tab.on_connect_pstat()
    assert window.settings["gamry_section"] == "REF600-1"


def test_start_names_the_chosen_gamry(ready_window, monkeypatch):
    window, _ = ready_window
    window.settings["potentiostat_mode"] = "python"
    window.settings["gamry_section"] = "IFC1010-2"
    text = _start_dialog_text(window, monkeypatch)
    assert "Gamry:  IFC1010-2" in text


def test_a_healthy_connect_does_not_show_its_details_in_red(window):
    """The detail label was red for everything, so a good connect read as an error
    (2026-10-09). Identity is grey; red is kept for a real failure."""
    tab = window.instrument_tab
    tab.simulated_check.setChecked(True)
    window.settings.update(lin_start_ms=1.0, lin_stop_ms=50.0)   # nothing to raise
    tab.populate_from(window.settings)
    tab.on_connect()
    assert "so raised" not in tab.spec_detail.text()
    assert tab.spec_detail.styleSheet() == "color: #555;"

    tab._set_spec_status("● Connect failed", "#b00", detail="no device")
    assert "#b00" in tab.spec_detail.styleSheet()


def test_a_value_raised_to_the_detector_floor_is_reported_in_amber(window):
    tab = window.instrument_tab
    tab.simulated_check.setChecked(True)
    window.settings["lin_start_ms"] = 1e-05        # below the floor: the GUI raises it
    tab.populate_from(window.settings)
    tab.on_connect()
    assert "so raised" in tab.spec_detail.text()
    assert tab.spec_detail.styleSheet() == "color: #a65f00;"


def test_every_instrument_value_survives_being_loaded(app):
    """Setting the integration time fires the cadence note, which collects EVERY
    field on the tab -- before the rest were filled in. Their empty values (the box
    minimums) overwrote the settings being loaded: linearity start came up as 1e-05
    ms on every launch, so Connect 'raised' it every time (2026-10-09)."""
    from unittest.mock import patch
    import gui.main_window as _mw
    bench = {"lin_start_ms": 0.05, "lin_stop_ms": 2.0, "lin_steps": 17,
             "scan_averages": 37, "wavelength_min": 420.0, "wavelength_max": 990.0}
    with patch.object(_mw, "load_bench_defaults", lambda *a, **k: (dict(bench), [])):
        win = _mw.MainWindow()
    try:
        tab = win.instrument_tab
        assert tab.lin_start_spin.value() == pytest.approx(0.05)
        assert tab.lin_stop_spin.value() == pytest.approx(2.0)
        assert tab.lin_steps_spin.value() == 17
        assert tab.averages_spin.value() == 37
        assert tab.wl_min_spin.value() == pytest.approx(420.0)
        assert win.settings["lin_start_ms"] == pytest.approx(0.05)

        # And a Load Settings, which goes through the same populate.
        loaded = dict(win.settings, lin_start_ms=0.07, scan_averages=12)
        win.apply_settings(loaded)
        assert tab.lin_start_spin.value() == pytest.approx(0.07)
        assert tab.averages_spin.value() == 12
    finally:
        win.close()


def test_the_chosen_gamry_survives_loading_settings(window, monkeypatch):
    """2026-10-09: chosen at Connect, then lost before Start, and the CV ran on the
    other instrument. Loading settings or resetting to bench defaults must not
    undo a hardware choice."""
    from spec_echem.settings import DEFAULT_SETTINGS
    _two_gamrys(monkeypatch, ("IFC1010-2 (Unit B)", True))
    window.instrument_tab.pstat_python_radio.setChecked(True)
    window.instrument_tab.on_connect_pstat()
    window.apply_settings(dict(DEFAULT_SETTINGS))          # e.g. Load Settings
    assert window.collect_settings()["gamry_section"] == "IFC1010-2"


def test_the_run_tab_counts_cycles_from_the_runs_start_potential(window):
    """0 -> -0.5 -> +0.7 -> ...: coming down from the top vertex, still above 0 V,
    is cycle 1. Counting vertex to vertex called it cycle 2 (2026-10-09)."""
    import numpy as np
    from types import SimpleNamespace
    from spec_echem.data import DATA_TYPE_CV, EchemData
    from spec_echem.experiment import Segment

    e = np.concatenate([np.linspace(0, -0.5, 26), np.linspace(-0.48, 0.7, 60),
                        np.linspace(0.68, 0.2, 25)])
    data = EchemData(time=np.arange(e.size) * 1.0, potential=e,
                     current=np.full(e.size, 1e-6))
    tab = window.run_tab
    tab._worker = SimpleNamespace(potentiostat=SimpleNamespace(live_data=lambda: data))
    tab._current_segment = Segment("CV", DATA_TYPE_CV, 0, 300, 1.0, True)
    tab._run_cv_cycles, tab._run_cv_start = 3, (0.0, -0.5)
    try:
        tab._update_live_echem()
    finally:
        tab._worker = None
    assert tab.live_canvas._live_text.get_text().startswith("Cycle 1 of 3  ↓ down")


def test_a_failing_live_data_cannot_take_the_gui_down(window):
    """An unhandled exception in a Qt timer slot aborts the app under PyQt5; on
    2026-10-10 an AttributeError in live_data() did exactly that."""
    from types import SimpleNamespace
    from spec_echem.data import DATA_TYPE_CV
    from spec_echem.experiment import Segment

    def boom():
        raise AttributeError("'AutolabPotentiostat' object has no attribute '_ei_mode'")

    tab = window.run_tab
    tab._worker = SimpleNamespace(potentiostat=SimpleNamespace(live_data=boom))
    tab._current_segment = Segment("CV", DATA_TYPE_CV, 0, 101, 1.0, True)
    try:
        tab._update_live_echem()            # must not raise
    finally:
        tab._worker = None


# --- scrolling the page must not change a field (2026-10-17) ---

def _scroll_up_over(widget, notches=5):
    """What a mouse wheel or a two-finger trackpad swipe sends to the field under it."""
    from qtpy.QtCore import QPoint, QPointF, Qt as _Qt
    from qtpy.QtGui import QWheelEvent
    centre = QPointF(widget.width() / 2, widget.height() / 2)
    for _ in range(notches):
        event = QWheelEvent(centre, QPointF(widget.mapToGlobal(centre.toPoint())),
                            QPoint(0, 0), QPoint(0, 120), _Qt.NoButton,
                            _Qt.NoModifier, _Qt.NoScrollPhase, False)
        QApplication.sendEvent(widget, event)


def test_scrolling_over_the_current_range_does_not_change_it(window):
    # A 1 mA range chosen, saved and run as 10 nA -- the top of the 1010E's list --
    # almost certainly a swipe up to Save Settings passing over this dropdown.
    combo = window.parameters_tab.gamry_range_combo
    combo.setCurrentIndex(combo.count() - 2)    # well down the list, above "auto"
    before = combo.currentIndex()
    combo.clearFocus()
    _scroll_up_over(combo)
    assert combo.currentIndex() == before


def test_scrolling_over_a_potential_does_not_change_it(window):
    spin = window.parameters_tab._widgets["doping_potential_start"]
    spin.setValue(0.2)
    spin.clearFocus()
    _scroll_up_over(spin)
    assert spin.value() == pytest.approx(0.2)


def test_scrolling_over_instrument_tab_fields_does_not_change_them(window):
    from qtpy.QtWidgets import QAbstractSpinBox
    spins = window.instrument_tab.findChildren(QAbstractSpinBox)
    assert spins
    for spin in spins:
        spin.clearFocus()
        before = spin.text()
        _scroll_up_over(spin, notches=2)
        assert spin.text() == before, spin.objectName() or type(spin).__name__


def test_a_scroll_over_a_field_scrolls_the_page_instead(window):
    from qtpy.QtWidgets import QScrollArea
    tab = window.parameters_tab
    area = tab.findChild(QScrollArea)
    window.tabs.setCurrentWidget(tab)            # a hidden tab never lays out
    window.resize(900, 500)                      # short enough that the form scrolls
    QApplication.processEvents()
    bar = area.verticalScrollBar()
    assert bar.maximum() > 0
    bar.setValue(bar.maximum())
    combo = tab.gamry_range_combo
    combo.clearFocus()
    _scroll_up_over(combo)
    assert bar.value() < bar.maximum()


def test_a_clicked_field_does_not_take_the_scroll_either(window):
    # Choosing an item leaves the dropdown focused, and the swipe up to Save comes
    # next -- so focus must not re-open the hazard. On the Win11 rig it did.
    for field in (window.parameters_tab._widgets["doping_potential_start"],
                  window.parameters_tab.gamry_range_combo):
        window.tabs.setCurrentWidget(window.parameters_tab)
        QApplication.setActiveWindow(window)
        field.setFocus()
        QApplication.processEvents()
        if not field.hasFocus():
            pytest.skip("the offscreen platform would not give the field focus")
        before = field.text() if hasattr(field, "text") else field.currentIndex()
        _scroll_up_over(field, notches=3)
        after = field.text() if hasattr(field, "text") else field.currentIndex()
        assert after == before, type(field).__name__


def test_the_run_log_names_the_film(ready_window, monkeypatch, tmp_path):
    """Requested 2026-11-06: thickness and area were only in the metadata JSON."""
    window, started = ready_window
    window.settings.update(film_thickness_nm=123.0, film_area_cm2=2.4,
                           film_thickness_u_nm=4.0)
    monkeypatch.setattr(window, "collect_settings", lambda: dict(window.settings))
    window.run_tab.on_start()
    assert started
    log = next((tmp_path / "20260903_smoke").glob("*_log.log")).read_text()
    assert "Film: thickness 123.0 nm (+-4.0), immersed area 2.4 cm2 (+-0.0" in log


def test_film_uncertainty_fields_default_to_two_significant_figures(window):
    """Requested 2026-11-08: +- on thickness and area, 0 meaning 2 sig. figs."""
    for key in ("film_thickness_u_nm", "film_area_u_cm2"):
        spin = window.parameters_tab._widgets[key]
        assert spin.value() == 0.0
        assert spin.text() == "2 sig. figs"
        spin.setValue(3.0)
        assert window.collect_settings()[key] == pytest.approx(3.0)


# --- beta and raw tau on the Kinetics plot (requested 2026-11-06) --------------------

def _ladder_y(tab):
    import numpy as np
    return [np.asarray(l.get_ydata(), dtype=float) for l in tab.ladder_canvas.ax.get_lines()
            if len(l.get_ydata()) > 1]


def test_beta_from_an_exp_fit_says_where_beta_comes_from(ladder_window):
    tab = ladder_window.analysis_tab
    tab.ladder_quantity.setCurrentIndex(tab.ladder_quantity.findData("beta"))
    shown = " ".join(" ".join(t.get_text().split()) for t in tab.ladder_canvas.ax.texts)
    assert "only from a stretched fit" in shown


def test_beta_is_plotted_from_stretched_fits(ladder_window):
    import numpy as np
    from spec_echem.analysis import FitResult
    tab = ladder_window.analysis_tab
    betas = {}
    for n, label in enumerate(sorted(tab._fits)):
        beta = 0.5 + 0.1 * n
        betas[label] = beta
        tab._fits[label] = {"absorbance": FitResult(
            "stretched", params=np.array([0.0, 1.0, 4.0, beta]),
            sd=np.array([0.01, 0.01, 0.1, 0.02]), cov=np.diag([1e-4, 1e-4, 1e-2, 4e-4]),
            ok=True, n=100)}
    tab.ladder_quantity.setCurrentIndex(tab.ladder_quantity.findData("beta"))
    assert "beta" in tab.ladder_canvas.ax.get_ylabel()
    ys = _ladder_y(tab)
    assert any(np.allclose(np.sort(y[np.isfinite(y)]), sorted(betas.values())) for y in ys)
    assert tab._figure_basename("ladder").startswith("ladder_beta_")


def test_raw_tau_differs_from_mean_tau_for_a_stretched_fit(ladder_window):
    import numpy as np
    from spec_echem.analysis import FitResult
    tab = ladder_window.analysis_tab
    for label in tab._fits:
        tab._fits[label] = {"absorbance": FitResult(
            "stretched", params=np.array([0.0, 1.0, 4.0, 0.5]),
            sd=np.array([0.01, 0.01, 0.1, 0.02]), cov=np.diag([1e-4, 1e-4, 1e-2, 4e-4]),
            ok=True, n=100)}
    tab.ladder_quantity.setCurrentIndex(tab.ladder_quantity.findData("tau"))
    assert np.allclose(np.nanmax(_ladder_y(tab)[0]), 4.0)
    tab.ladder_quantity.setCurrentIndex(tab.ladder_quantity.findData("mean_tau"))
    assert np.allclose(np.nanmax(_ladder_y(tab)[0]), 8.0)    # (tau/beta)*gamma(1/beta)


def test_clicking_a_kinetics_point_opens_that_steps_fit(ladder_window):
    # The fit and its point on the ladder are on two tabs since Phase 2
    # (2026-12-09), one click apart: the step and the trace the point belongs to.
    from types import SimpleNamespace
    tab = ladder_window.analysis_tab
    tab.trace_checks["charge"].setChecked(False)
    tab.hide_flagged_check.setChecked(True)
    tab.show_tab("Ladder", "Kinetics")
    tab.segment_combo.setCurrentIndex(0)
    tab.table.selectRow(2)
    canvas = tab.ladder_canvas
    canvas.draw()
    ax = canvas.ax
    px, py = ax.transData.transform((0.70, 4.0))
    tab._on_ladder_click(SimpleNamespace(inaxes=ax, x=px, y=py))
    assert tab.sub_tabs.tabText(tab.sub_tabs.currentIndex()) == "Fits"
    assert tab._current_label() == "Doping 3"
    assert tab.table.currentRow() == 0                     # absorbance
    # A click outside the plot does nothing.
    tab.show_tab("Ladder")
    tab._on_ladder_click(SimpleNamespace(inaxes=None, x=px, y=py))
    assert tab.sub_tabs.tabText(tab.sub_tabs.currentIndex()) == "Ladder"


def test_the_tau_view_draws_both_biexp_time_constants_with_their_share(ladder_window):
    # Only the slower tau was plotted, hiding a fast one that carried ~99% of the
    # rise (2026-12-08). Both are drawn; the slow one hollow and thinner, and the
    # cursor says each point's share of the amplitude.
    import numpy as np
    from types import SimpleNamespace
    from spec_echem.analysis import FitResult
    tab = ladder_window.analysis_tab
    labels = sorted(tab._fits)
    for label in labels:
        tab._fits[label] = {"absorbance": FitResult(
            "biexp", params=np.array([0.27, 0.0035, 23.0, -0.27, 0.6]),
            sd=np.array([1e-3, 1e-4, 4.0, 1e-3, 3e-3]), ok=True, n=600)}
    tab._fits[labels[0]] = {"absorbance": FitResult(          # one single-exp rung
        "exp", params=np.array([0.27, -0.27, 2.0]),
        sd=np.array([1e-3, 1e-3, 0.01]), ok=True, n=600)}
    tab.ladder_quantity.setCurrentIndex(tab.ladder_quantity.findData("tau"))
    ax = tab.ladder_canvas.ax
    lines = {c.get_label(): c.lines[0] for c in ax.containers}
    fast = lines["absorbance tau1 fast (doping)"]
    slow = lines["absorbance tau2 slow (doping)"]
    assert np.allclose(fast.get_ydata(), [2.0] + [0.6] * (len(labels) - 1))
    y = np.asarray(slow.get_ydata(), dtype=float)
    assert np.isnan(y[0]) and np.allclose(y[1:], 23.0)     # an exp has no slow tau
    assert slow.get_markerfacecolor() == "none" != fast.get_markerfacecolor()
    assert slow.get_linewidth() < fast.get_linewidth()
    assert fast.get_markersize() >= 6

    canvas = tab.ladder_canvas
    canvas.draw()
    px, py = ax.transData.transform((slow.get_xdata()[1], 23.0))
    canvas._on_readout_motion(SimpleNamespace(inaxes=ax, x=px, y=py))
    assert "slow component: 1.3% of the amplitude" in canvas._readout_text.get_text()
    # On the top of its error bar the cursor still reads the point, not the cap.
    top = ax.transData.transform((slow.get_xdata()[1], 31.0))
    canvas._on_readout_motion(SimpleNamespace(inaxes=ax, x=top[0], y=top[1]))
    assert "tau (s): 23\n" in canvas._readout_text.get_text()


def test_the_film_bar_sits_above_every_analysis_sub_tab(window):
    # Phase 1 (2026-12-08): the film size and series R were edited on the Charge
    # and PITT tabs and read from there by the rest. One bar, in view on each.
    from qtpy.QtWidgets import QScrollArea
    tab = window.analysis_tab
    bar = tab.film_bar
    assert tab.layout().itemAt(0).widget() is bar          # above the scroll area
    assert isinstance(tab.layout().itemAt(1).widget(), QScrollArea)
    assert bar.minimumSizeHint().width() <= 900
    window.show()
    window.tabs.setCurrentWidget(tab)
    for tabs in (tab.sub_tabs, tab.ladder_tabs, tab.pitt_tabs):
        for i in range(tabs.count()):
            tabs.setCurrentIndex(i)
            assert bar.isVisible() and bar.r_spin.isVisible()
    # and nowhere else any more
    assert not hasattr(tab.charge_panel, "film_edit_btn")
    assert not hasattr(tab.titration_panel, "r_spin")
    window.hide()


def test_the_series_r_is_saved_with_the_run_and_read_by_every_tab(window, tmp_path):
    from spec_echem import film
    tab = window.analysis_tab
    bar = tab.film_bar
    first = tmp_path / "20261208_a"
    first.mkdir()
    window.run_folder = first
    bar.refresh()
    assert bar.r_spin.value() == 0.0                       # none yet
    bar.r_spin.setValue(850.0)
    bar.on_r_edited()
    assert film.series_r(first) == 850.0
    bar.r_spin.setValue(10.4)                              # tenths kept
    bar.on_r_edited()
    assert film.series_r(first) == 10.4
    bar.r_spin.setValue(850.0)
    bar.on_r_edited()
    assert tab.titration_panel.r_typed() == 850.0
    assert tab.compare_panel._r_typed() == 850.0
    bar.on_r_edited()                                      # unchanged: no new entry
    assert len(film.read_series_r(first)) == 3

    second = tmp_path / "20261208_b"
    second.mkdir()
    window.run_folder = second
    bar.refresh()
    assert bar.r_typed() is None                           # per run, not carried over
    window.run_folder = first
    tab.refresh_segments()                                 # as loading a run does
    assert bar.r_typed() == 850.0                          # back from the file


def test_the_manual_opens_from_every_tab(window):
    """Requested 2026-11-08: the manual could not be reached from the app."""
    from gui.widgets.manual_dialog import MANUAL_PATH
    # On the tab line, and short enough for it: the macOS style gives the corner
    # only the tab bar's height (21 px) and clipped a taller first version.
    corner = window.tabs.cornerWidget()
    assert window.manual_btn.parent() is corner
    assert window.dataset_label.parent() is corner
    assert corner.sizeHint().height() <= window.tabs.tabBar().sizeHint().height()
    window.manual_btn.click()
    dialog = window._manual_dialog
    assert dialog.isVisible()
    text = dialog.browser.toPlainText()
    assert MANUAL_PATH.is_file() and "The Charge tab" in text
    window.manual_btn.click()                      # reused, not a second window
    assert window._manual_dialog is dialog
    dialog.close()


def test_the_data_set_on_screen_is_named_in_the_corner_and_title(ready_window, tmp_path,
                                                                 monkeypatch):
    """Requested 2026-11-08: tabs 4-6 never said which run they were showing."""
    import numpy as np
    from qtpy.QtWidgets import QFileDialog, QMessageBox
    from spec_echem.experiment import run_one_segment, Segment
    from spec_echem.data import DATA_TYPE_DOPING
    from spec_echem.fakes import FakeSpectrometer
    window, started = ready_window
    label = window.dataset_label
    assert label.text() == "No data set"
    assert window.windowTitle() == window._base_title

    # Load a past run: blue pill, folder name in the title, full path in the tip.
    spec = FakeSpectrometer()
    spec.init()
    wl = np.asarray(spec.wavelengths()[1], dtype=float)
    run_one_segment(spec, Segment("Doping 0", DATA_TYPE_DOPING, 0, 5, 0.2, False),
                    np.zeros(wl.size), np.full(wl.size, 5000.0), wl, tmp_path,
                    "20261105", settings={"data_format": "ascii"})
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        lambda *a, **k: str(tmp_path / "20261105"))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    window.results_tab.on_load_run()
    assert label.text() == "Loaded: 20261105"
    assert window.windowTitle().endswith(" — 20261105")
    assert str(tmp_path / "20261105") in label.toolTip()
    assert "font-weight: bold" in label.styleSheet()
    assert "#bbdefb" in label.styleSheet()

    # Start replaces it at once (green), and the end of the run keeps the name.
    monkeypatch.setattr(window, "collect_settings", lambda: dict(window.settings))
    window.run_tab.on_start()
    assert started
    assert label.text() == "Running: 20260903_smoke"
    assert "#c8e6c9" in label.styleSheet()
    assert window.windowTitle().endswith(" — 20260903_smoke")
    window.run_tab.on_finished("done")
    assert label.text() == "Last run: 20260903_smoke"
    assert "#bbdefb" in label.styleSheet()

    # A long name is shortened in the corner, never in the title.
    long = "20261108_" + "x" * 40
    window.set_dataset(tmp_path / long, "Loaded")
    assert len(label.text()) == len("Loaded: ") + 32
    assert window.windowTitle().endswith(long)


def test_the_film_size_status_is_an_estimate_by_default_and_saved(window):
    combo = window.parameters_tab._widgets["film_size_status"]
    assert combo.currentData() == "estimate"
    combo.setCurrentIndex(combo.findData("measured"))
    assert window.collect_settings()["film_size_status"] == "measured"


def test_the_live_nyquist_plot_fits_each_axis_to_its_data(canvas):
    """Reported 2026-12-04: during a PITT impedance sweep the live Nyquist plot did
    not autoscale in Z'; then equal ohm scales made a sweep whose Z' barely moves a
    thin strip or a mostly empty plot. Each axis now fits its own data, with a small
    margin, in the canvas's own shape."""
    import numpy as np
    canvas.fig.set_size_inches(10, 3)
    w = np.linspace(0.0, np.pi / 2, 26)
    zr = 175.0 + 300.0 * (1 - np.cos(w))           # Z' moves little
    zi = 5000.0 * np.sin(w)
    canvas.update_live_line(zr, zi, "Z′", "−Z″", title="t",
                            y_unit="Ω", x_unit="Ω", equal_aspect=True)
    canvas.fig.canvas.draw()
    for (lo, hi), d in ((canvas.ax.get_xlim(), zr), (canvas.ax.get_ylim(), zi)):
        assert lo < d.min() and hi > d.max()
        assert (hi - lo) < 1.25 * (d.max() - d.min()), (lo, hi)
    assert canvas.ax.get_aspect() == "auto" and canvas.ax.get_box_aspect() is None


def test_a_saved_nyquist_fits_each_axis_to_its_data(canvas):
    import pandas as pd
    df = pd.DataFrame({"zreal": [175.0, 180.0, 200.0], "zimag": [-10.0, -900.0, -4000.0],
                       "ok": [1, 1, 1]})
    canvas.show_nyquist(df, title="t")
    x0, x1 = canvas.ax.get_xlim()
    assert x0 < 175.0 and x1 > 200.0 and (x1 - x0) < 1.25 * 25.0
    assert canvas.ax.get_aspect() == "auto"


def test_no_analysis_sub_tab_widens_the_tab_past_a_laptop_screen(window):
    # A tab widget is as wide as its widest page, hidden or not. The PITT page once
    # put every control on one row (~1500 px), and the whole Analysis tab then
    # scrolled sideways on a laptop with the plots cut off at the right.
    # The Fits tab's five buttons sat beside its table and held it at ~1000 px
    # until they moved to a row of their own (Phase 2, 2026-12-09).
    tab = window.analysis_tab
    for tabs in (tab.sub_tabs, tab.ladder_tabs, tab.pitt_tabs):
        for i in range(tabs.count()):
            width = tabs.widget(i).minimumSizeHint().width()
            assert width <= 900, (tabs.tabText(i), width)
    assert tab.minimumSizeHint().width() <= 900


def test_the_save_location_is_set_from_a_bar_above_every_tab(window):
    # The dark and reference saves on the Instrument tab write under the save
    # location, so it is set first: in a bar outside the tabs. The run folder's NAME
    # belongs with the run's parameters and stays on the Parameters tab.
    bar = window.parameters_tab.folder_bar
    widgets = window.parameters_tab._widgets
    assert bar.isAncestorOf(widgets["data_root"])
    assert not window.tabs.isAncestorOf(widgets["data_root"])
    assert window.parameters_tab.isAncestorOf(widgets["data_folder"])
    assert bar.parentWidget() is window.centralWidget()
    assert bar.minimumSizeHint().width() <= 900
    # Still the same settings keys, in and out.
    widgets["data_folder"].setText("20261207_bar")
    settings = {}
    window.parameters_tab.collect_into(settings)
    assert settings["data_folder"] == "20261207_bar"
    assert settings["data_root"] == widgets["data_root"].text()


def test_a_step_interval_is_drawn_and_exported_as_an_interval_not_an_error(canvas):
    # A PITT dQ/dE point averages over its step's interval. With error-bar caps it
    # was read as an x uncertainty (2026-12-07), and its CSV column said x_err.
    from matplotlib.collections import LineCollection
    canvas.plot_multi_xy([([0.1, 0.2], [1.0, 2.0], "fwd",
                           {"color": "#1f77b4", "xspan": [0.025, 0.025],
                            "yerr": [0.1, 0.1]})], "E", "C")
    spans = [c for c in canvas.ax.collections
             if isinstance(c, LineCollection) and c.get_alpha() == 0.45]
    assert len(spans) == 1
    segs = spans[0].get_segments()
    import numpy as np
    assert np.allclose([s[:, 0] for s in segs], [[0.075, 0.125], [0.175, 0.225]])
    assert all(s[0, 1] == s[1, 1] for s in segs)          # horizontal
    container = canvas.ax.containers[0]
    assert container.has_yerr and not container.has_xerr   # no caps on x
    frame = canvas.last_data()
    assert "x_err" not in frame.columns
    assert list(frame["x_half_interval"]) == [0.025, 0.025]


def test_every_panel_draws_with_the_one_style_table():
    # Each panel used to carry its own copy of the ring and the direction colors,
    # and copies drift. A color means the same thing on every tab only if there is
    # one definition (Phase 0 of docs/analysis-organization.md).
    from gui import styles
    from gui.tabs import (analysis_tab, charge_panel, compare_panel, gitt_panel,
                          impedance_panel, titration_panel)
    from gui.widgets import plot_canvas
    for module in (charge_panel, compare_panel, gitt_panel, titration_panel,
                   plot_canvas):
        assert module.RING is styles.RING, module.__name__
    assert charge_panel.DIRECTION_STYLE["doping"] is styles.RISING
    assert charge_panel.DIRECTION_STYLE["dedoping"] is styles.FALLING
    legs = list(titration_panel.LEG_STYLE.values())
    assert legs == [styles.RISING, styles.FALLING]
    assert analysis_tab.LADDER_COLORS is styles.LADDER_COLORS
    assert gitt_panel.BAND_STYLE is styles.BAND_STYLE
    # Red and blue mean direction; nothing else may use them (decided 2026-12-07).
    direction = {styles.RISING["color"], styles.FALLING["color"]}
    assert not direction & {s["color"] for s in styles.BAND_STYLE.values()}
    assert not (direction | {styles.RING["mec"], "#ff7f0e"}) & set(
        styles.MODEL_COLORS.values())
    assert impedance_panel.COLORS is styles.MODEL_COLORS
    # Kinetics: one distinct hue per trace (shades of one blue were confused,
    # 2026-12-08), none of them direction's red or blue or the ring's orange.
    traces = list(styles.LADDER_COLORS.values())
    assert len(set(traces)) == 3
    assert not (direction | {styles.RING["mec"]}) & set(traces)
    assert compare_panel.MARKERS is styles.METHOD_MARKERS


def test_analysis_sub_tabs_with_nothing_for_this_run_are_greyed_with_a_reason(window):
    # Every tab showed for every run, and a reader clicked through empty ones to
    # find the run's analysis (Phase 0, 2026-12-07). Disabled, never removed.
    from spec_echem.experiment import Segment
    from spec_echem.data import DATA_TYPE_DOPING, DATA_TYPE_GITT, DATA_TYPE_PITT
    tab = window.analysis_tab
    groups = (tab.sub_tabs, tab.ladder_tabs, tab.pitt_tabs)

    def seg(label, data_type):
        return Segment(label=label, data_type=data_type, run_number=0,
                       num_points=0, delta_time=0.0, trigger=False)

    def state():
        return {tabs.tabText(i): tabs.isTabEnabled(i)
                for tabs in groups for i in range(tabs.count())}

    def tip(name):
        for tabs in groups:
            for i in range(tabs.count()):
                if tabs.tabText(i) == name:
                    return tabs.tabToolTip(i)

    tab.refresh_segments()                                  # nothing loaded
    assert all(state().values())

    tab.show_tab("Ladder", "Charge")
    window.segments_by_label = {"GITT": seg("GITT", DATA_TYPE_GITT)}
    tab.refresh_segments()
    assert state() == {"Fits": False, "Ladder": False, "PITT": False, "GITT": True,
                       "CV": False, "Film": True, "Kinetics": False,
                       "Charge": False, "Modulation": False, "Band": True,
                       "Steps": False, "Impedance": False}
    assert tip("PITT") == "This run has no PITT staircase."
    assert tip("GITT") == ""
    assert tab.sub_tabs.isTabEnabled(tab.sub_tabs.currentIndex())   # moved off

    window.segments_by_label = {"Doping 0": seg("Doping 0", DATA_TYPE_DOPING),
                                "PITT": seg("PITT", DATA_TYPE_PITT)}
    window.settings["pitt_eis_enabled"] = False
    tab.refresh_segments()
    assert state() == {"Fits": True, "Ladder": True, "PITT": True, "GITT": False,
                       "CV": False, "Film": True, "Kinetics": True, "Charge": True,
                       "Modulation": True, "Band": True, "Steps": True,
                       "Impedance": False}
    window.settings["pitt_eis_enabled"] = True
    tab.refresh_segments()
    assert state()["Impedance"]


def test_every_analysis_selector_is_grouped_and_a_heading_lands_on_a_view(window):
    # One kind of selector on every tab (Phase 0, 2026-12-07): greyed headings with
    # the views under them. A heading picked in code, or stepped onto, must not
    # leave a panel drawing "no view".
    tab = window.analysis_tab
    combos = {"Kinetics": tab.ladder_quantity,
              "Charge": tab.charge_panel.view_combo,
              "PITT": tab.titration_panel.view_combo,
              "GITT": tab.gitt_panel.view_combo,
              "Impedance": tab.impedance_panel.view_combo,
              "Compare": tab.compare_panel.quantity_combo}
    for name, combo in combos.items():
        assert combo.itemData(0) is None, name
        assert not combo.model().item(0).isEnabled(), name
        combo.setCurrentIndex(1)
        combo.setCurrentIndex(0)
        assert combo.currentData() is not None, name


def test_load_run_logs_what_the_folder_dialog_returned(window, monkeypatch, caplog):
    """Seen 2026-12-11 on the Mac: the first Open sometimes did nothing. An empty
    answer from the dialog is the only silent way out, so it is logged."""
    import logging
    from qtpy.QtWidgets import QFileDialog
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a, **k: ""))
    with caplog.at_level(logging.INFO, logger="spec_echem"):
        window.results_tab.on_load_run()
    assert "folder dialog returned ''" in caplog.text


def test_load_run_starts_in_the_data_root_with_the_tilde_expanded(window):
    """The log of 2026-12-11 showed the dialog handed a literal '~/specechem_data'."""
    from pathlib import Path
    window.parameters_tab._widgets["data_root"].setText("~/specechem_data")
    start = window.results_tab._default_start_dir()
    assert "~" not in start and start == str(Path.home() / "specechem_data")


# --- Test (sample): Save / Load, for a before-and-after look at a film ---------

def _connected_with_dark_ref(window, tmp_path):
    import numpy as np
    tab = window.instrument_tab
    tab.simulated_check.setChecked(True)
    tab.on_connect()
    window.parameters_tab._widgets["data_root"].setText(str(tmp_path))
    n = len(window.wavelengths)
    window.dark = np.full(n, 100.0)
    window.ref = np.full(n, 10100.0)
    return tab


def test_test_save_writes_counts_absorbance_dark_and_reference(window, tmp_path, monkeypatch):
    import numpy as np
    from qtpy.QtWidgets import QFileDialog
    tab = _connected_with_dark_ref(window, tmp_path)
    assert not tab.save_test_btn.isEnabled()          # nothing measured yet
    tab.on_measure_test()
    assert tab.save_test_btn.isEnabled()
    seen = {}

    def fake_save(parent, title, default, filt):
        seen["default"] = default
        return str(tmp_path / "before.txt"), filt
    monkeypatch.setattr(QFileDialog, "getSaveFileName", fake_save)
    tab.on_save_test()

    assert seen["default"].endswith("_test_001.txt")
    assert "test_spectra" in seen["default"]
    text = (tmp_path / "before.txt").read_text()
    assert "wavelength_nm\tcounts\tabsorbance\tdark\treference" in text
    data = np.loadtxt(tmp_path / "before.txt")
    assert data.shape == (len(window.wavelengths), 5)
    np.testing.assert_allclose(data[:, 0], window.wavelengths)
    np.testing.assert_allclose(data[:, 1], tab._last_test_spectrum)
    np.testing.assert_allclose(data[:, 2], tab._last_test_abs)
    np.testing.assert_allclose(data[:, 3], window.dark)
    np.testing.assert_allclose(data[:, 4], window.ref)


def test_test_save_without_dark_or_reference_leaves_those_columns_nan(window, tmp_path, monkeypatch):
    import numpy as np
    from qtpy.QtWidgets import QFileDialog
    tab = _connected_with_dark_ref(window, tmp_path)
    window.dark = window.ref = None
    tab.on_measure_test()
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *a: (str(tmp_path / "raw.txt"), ""))
    tab.on_save_test()
    data = np.loadtxt(tmp_path / "raw.txt")
    assert np.all(np.isfinite(data[:, 1]))
    assert np.all(np.isnan(data[:, 2:]))


def test_test_load_shows_the_saved_scan_and_leaves_dark_and_reference_alone(window, tmp_path, monkeypatch):
    """The before/after use: the saved absorbance is shown AS SAVED (against its own
    dark and reference), even with no dark or reference loaded now."""
    import numpy as np
    from qtpy.QtWidgets import QFileDialog
    tab = _connected_with_dark_ref(window, tmp_path)
    tab.on_measure_test()
    saved_counts = tab._last_test_spectrum.copy()
    saved_abs = tab._last_test_abs.copy()
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *a: (str(tmp_path / "before.txt"), ""))
    tab.on_save_test()

    window.dark = window.ref = None                 # a later session: no calibration yet
    tab._last_test_spectrum = saved_counts * 0.5    # a different scan on screen
    tab._last_test_abs = None
    tab._update_absorbance_enabled()
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        lambda *a: (str(tmp_path / "before.txt"), ""))
    tab.on_load_test()

    assert "before.txt" in tab.test_label.text()    # says it is a file, not the beam
    np.testing.assert_allclose(tab._last_test_spectrum, saved_counts)
    np.testing.assert_allclose(tab._last_test_abs, saved_abs)
    assert window.dark is None and window.ref is None
    assert tab.view_abs_radio.isEnabled()            # its own absorbance can be viewed


def test_test_load_of_a_counts_only_file_uses_the_current_dark_and_reference(window, tmp_path, monkeypatch):
    import numpy as np
    from qtpy.QtWidgets import QFileDialog
    tab = _connected_with_dark_ref(window, tmp_path)
    counts = np.full(len(window.wavelengths), 1100.0)   # T = 0.1 -> A = 1
    np.savetxt(tmp_path / "counts.txt", counts)
    dark_before = window.dark.copy()
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        lambda *a: (str(tmp_path / "counts.txt"), ""))
    tab.on_load_test()
    np.testing.assert_allclose(tab._last_test_abs, 1.0)
    np.testing.assert_allclose(window.dark, dark_before)


def test_test_load_refuses_a_file_from_another_window(window, tmp_path, monkeypatch):
    import numpy as np
    from qtpy.QtWidgets import QFileDialog
    tab = _connected_with_dark_ref(window, tmp_path)
    tab.on_measure_test()
    before = tab._last_test_spectrum.copy()
    np.savetxt(tmp_path / "short.txt", np.ones(17))
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        lambda *a: (str(tmp_path / "short.txt"), ""))
    tab.on_load_test()
    assert "doesn't fit" in tab.test_label.text()
    np.testing.assert_allclose(tab._last_test_spectrum, before)
