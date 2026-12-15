"""One folder picker for every "choose a folder" button, and the last run folder
remembered between sessions.

Seen on the Mac 2026-12-11 and caught in the log 2026-12-14: the first folder
dialog of a session returned '' -- a folder could not be selected until the
dialog was closed and opened again. Qt's own dialog was tried on macOS the same
day and REVERTED at the user's request: the native panel is far more useful.
The dialog now opens where the last run came from, which removes the long
navigation of the failure the log caught; results_tab logs every answer, so a
recurrence will show.
"""
from pathlib import Path

from qtpy.QtCore import QSettings
from qtpy.QtWidgets import QFileDialog

_LAST_RUN_KEY = "folders/last_run_parent"


def _option(name):
    # PyQt6 scopes the flags under QFileDialog.Option; PyQt5 has them on the class.
    return getattr(getattr(QFileDialog, "Option", QFileDialog), name)


def pick_folder(parent, title, start=""):
    """The chosen folder as a string, or '' if the dialog was cancelled."""
    # The platform's own dialog everywhere: never DontUseNativeDialog (see above).
    return QFileDialog.getExistingDirectory(parent, title, start,
                                            _option("ShowDirsOnly"))


def _settings():
    """Per-user store (outside the repo and the bench files). Tests replace this."""
    return QSettings("spec-echem", "spec-echem")


def remember_run(folder):
    """Record the folder a run was loaded or added from: its PARENT, so the next
    dialog opens among the run's neighbours."""
    if folder:
        _settings().setValue(_LAST_RUN_KEY, str(Path(folder).parent))


def last_run_parent():
    """The folder the last run came from, or '' if none is remembered or it has
    since gone."""
    value = _settings().value(_LAST_RUN_KEY, "")
    value = str(value) if value else ""
    return value if value and Path(value).is_dir() else ""
