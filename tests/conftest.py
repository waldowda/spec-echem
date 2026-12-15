"""Suite-wide fixtures."""
import pytest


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
