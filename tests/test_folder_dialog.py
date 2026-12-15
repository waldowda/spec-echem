"""The shared folder picker (2026-12-14): Qt's own dialog on macOS, where the
native panel's first open of a session returned nothing, and the last run folder
remembered between sessions."""
import os

import pytest

pytest.importorskip("qtpy")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _capture(monkeypatch, answer=""):
    from qtpy.QtWidgets import QFileDialog
    seen = {}

    def fake(parent, title, start="", options=None):
        seen.update(start=start, options=options)
        return answer
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(fake))
    return seen


def _has(options, name):
    from gui.widgets.folder_dialog import _option
    flag = _option(name)
    return bool(int(options & flag) if not hasattr(options, "value")
                else (options & flag).value)


@pytest.mark.parametrize("platform, native", [("darwin", False), ("win32", True)])
def test_macos_uses_qts_own_dialog_and_windows_keeps_the_native_one(
        monkeypatch, platform, native):
    from gui.widgets import folder_dialog
    seen = _capture(monkeypatch, "/x")
    monkeypatch.setattr(folder_dialog.sys, "platform", platform)
    assert folder_dialog.pick_folder(None, "t", "/start") == "/x"
    assert seen["start"] == "/start"
    assert _has(seen["options"], "DontUseNativeDialog") is (not native)
    assert _has(seen["options"], "ShowDirsOnly")


def test_the_last_run_folder_is_remembered_as_its_parent(tmp_path):
    from gui.widgets import folder_dialog
    assert folder_dialog.last_run_parent() == ""
    run = tmp_path / "data" / "20261211_CV1"
    run.mkdir(parents=True)
    folder_dialog.remember_run(str(run))
    assert folder_dialog.last_run_parent() == str(tmp_path / "data")
    (run).rmdir()
    (tmp_path / "data").rmdir()
    assert folder_dialog.last_run_parent() == ""      # gone: not offered


@pytest.fixture(scope="module")
def app_qt():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app_qt):
    import gui.main_window as _mw
    from unittest.mock import patch
    with patch.object(_mw, "load_bench_defaults", lambda *a, **k: ({}, [])):
        win = _mw.MainWindow()
    win.show()
    yield win
    win.close()
    win.deleteLater()


def test_load_run_opens_where_the_last_run_came_from(window, tmp_path, monkeypatch):
    from gui.widgets import folder_dialog
    from qtpy.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    parent = tmp_path / "runs"
    run = parent / "20261211_CV1"
    run.mkdir(parents=True)
    window.run_folder = None
    seen = _capture(monkeypatch, str(run))          # an empty folder: nothing loads
    window.results_tab.on_load_run()
    assert folder_dialog.last_run_parent() == str(parent)   # remembered on choosing
    seen = _capture(monkeypatch, "")
    window.results_tab.on_load_run()
    assert seen["start"] == str(parent)                      # and opened there next


def test_add_run_falls_back_to_the_remembered_folder(window, tmp_path, monkeypatch):
    from gui.widgets import folder_dialog
    (tmp_path / "runs" / "a").mkdir(parents=True)
    folder_dialog.remember_run(str(tmp_path / "runs" / "a"))
    window.run_folder = None
    seen = _capture(monkeypatch, "")
    window.analysis_tab.cv_panel.on_add_run()
    assert seen["start"] == str(tmp_path / "runs")
