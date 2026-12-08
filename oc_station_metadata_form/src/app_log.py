"""
app_log.py
OC Station Metadata Form - the app's own log file and the uncaught-error hook.

Standard library only (no Qt). The window passes in a function that shows a
message to the user; this module never imports the GUI.

The log is written as the app runs (the .bat launcher's own log only gets the
app's console output after the app exits, so it cannot show what happened
before a crash). It is a different file from the launcher's log on purpose:
two programs never write to the same file.
"""

import logging
import logging.handlers
import os
import sys
import threading
import traceback

LOG_NAME = "oc_station_metadata_form_app.log"
LOGGER_NAME = "oc_station_metadata_form"

_show_error = None        # function(text) supplied by the window
_showing = False          # only one error message at a time


def setup(logs_dir, version: str = "") -> logging.Logger:
    """Start logging to logs_dir/oc_station_metadata_form_app.log (1 MB x 3 files).
    If that folder cannot be used the log goes to the console only. Never raises."""
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    if logger.handlers:
        return logger
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s")
    try:
        os.makedirs(os.fspath(logs_dir), exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            os.path.join(os.fspath(logs_dir), LOG_NAME), maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    except OSError:
        handler = logging.StreamHandler()
    handler.setFormatter(fmt)
    logger.addHandler(handler)
    logger.info("==== App started: version %s, Python %s ====", version, sys.version.split()[0])
    return logger


def get() -> logging.Logger:
    return logging.getLogger(LOGGER_NAME)


def install_excepthook(show_error=None) -> None:
    """Log every uncaught exception (including those raised inside Qt slots and
    background threads) and tell the user once, instead of letting the app quit."""
    global _show_error
    _show_error = show_error

    def hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        get().error("Uncaught exception:\n%s", text)
        _tell_user(exc_type.__name__, exc)

    def thread_hook(args):
        hook(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = hook
    threading.excepthook = thread_hook


def _tell_user(name, exc) -> None:
    global _showing
    if _show_error is None or _showing:
        return
    _showing = True
    try:
        _show_error(
            f"Something went wrong ({name}: {exc}).\n\n"
            "Your saved records are not affected. Details were written to the app log "
            "(Help > Open Log Folder). If this keeps happening, send that log file to the developer.")
    except Exception:   # the message box itself must never raise out of the hook
        pass
    finally:
        _showing = False
