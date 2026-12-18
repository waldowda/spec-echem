"""Suite-wide fixtures."""
import os
import sys

import pytest

# Qt's offscreen platform looks for fonts in its own lib/fonts folder, which pip's
# PyQt5 does not ship on Windows: every text width came out wrong and three layout
# tests failed on the rig PC (2026-12-17) while the real GUI fit fine. Point it at
# Windows' own fonts, so the tests measure what the GUI draws. Set here because a
# conftest loads before any test module makes the QApplication.
if sys.platform == "win32":
    _fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    if os.path.isdir(_fonts):
        os.environ.setdefault("QT_QPA_FONTDIR", _fonts)


@pytest.fixture(autouse=True)
def _private_folder_memory(tmp_path_factory, monkeypatch):
    """The folder dialogs remember the last run folder in the user's QSettings.
    Every test gets its own throwaway store, so the suite never writes the real one
    and no test sees another's folder."""
    try:
        from gui.widgets import folder_dialog
        from qtpy.QtCore import QSettings
    except Exception:  # noqa: BLE001 -- no Qt here: nothing to isolate
        return
    path = str(tmp_path_factory.mktemp("qsettings") / "folders.ini")
    ini = getattr(QSettings, "Format", QSettings).IniFormat
    monkeypatch.setattr(folder_dialog, "_settings", lambda: QSettings(path, ini))
