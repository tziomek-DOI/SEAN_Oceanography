"""
main.py
OC_M Project Leader data-quality entry app - entry point.
Version: 2026.12.02_04

## Launching

Normal launch (via the .bat file):
    python main.py

Direct launch from PyCharm for testing: run this file with no
arguments.

Defaults (no command-line arguments needed):
  - Pre-load file: resources/oc_m_preload_sample.json, under the app
    folder.
  - Save/Open folder: the folder last used (remembered in
    app_settings.json), or on first launch the default data folder -
    OneDrive - DOI\\Home_Drive\\app_data\\oc_m_data_quality_entry\\data\\,
    falling back to %LOCALAPPDATA%\\oc_m_data_quality_entry\\data\\ if
    Home_Drive is not available. See app_paths.py.
  - Config (recent_files.json, app_settings.json): %LOCALAPPDATA%\\
    oc_m_data_quality_entry\\config\\. Help > Show app data folder opens
    it (needed when Python is a packaged install that redirects
    %LOCALAPPDATA%).
  - App icon: resources/arrowhead.png.
  - Vendored libraries: libs/ next to this file; if there is none, the
    sibling ../libs folder is used instead.

Optional overrides:
    python main.py --preload "C:\\path\\to\\oc_m_preload_2026-2026_....json" --outdir "C:\\path\\to\\output"

## ChangeLog

2026.12.02_04: Docstring brought up to date; removed the taskbar-icon
diagnostics. Known cosmetic issue, cause not determined: the taskbar
shows Python's icon although the title-bar icon is correct. The
diagnostics showed SetCurrentProcessExplicitAppUserModelID returning 0
(accepted), so the call itself is not being rejected. The company-
installed (packaged) Python is a suspect but unconfirmed. Not pursued
further.

2026.12.02_03: Icon also set on the window itself; taskbar-ID
diagnostics (since removed).

2026.12.02_02: App icon (resources/arrowhead.png) and a taskbar
identity call.

2026.12.02_01: App-folder reorganization (see entry_window.py
2026.12.02_01): --preload and --outdir are now optional; defaults come
from app_paths.py and resources/; libs/ is looked up next to this file
first; removed the unused shared style-sheet path.

Build 3 and earlier (before CalVer): --preload was required, --outdir defaulted to a
data/ folder next to this script, and libs/ was one level up.
"""

import argparse
import json
import sys
from pathlib import Path

# Vendored dependencies (PyQt6, etc.). Each app repo carries its own
# libs/ folder (unzipped from that app's libs release) next to main.py.
# For machines that still keep several apps side by side under one folder
# with a shared libs/, fall back to the sibling libs/ if there is none
# here.
_APP_DIR = Path(__file__).resolve().parent
_LIBS_DIR = _APP_DIR / "libs"
if not _LIBS_DIR.is_dir():
    _LIBS_DIR = _APP_DIR.parent / "libs"
sys.path.insert(0, str(_LIBS_DIR))

import app_paths
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMessageBox

from entry_window import OCMEntryWindow

# ---------------------------------------------------------------------------
# Default pre-load file: the template shipped with the app, under
# resources/ (the only app-folder file that is under source control).
# Used whenever --preload is not passed (including the .bat launch).
# ---------------------------------------------------------------------------
_DEFAULT_PRELOAD = app_paths.resources_dir() / "oc_m_preload_sample.json"


def _set_taskbar_identity():
    """Ask Windows to give this process its own taskbar identity (the
    call returns 0/accepted on the current machines, but the taskbar
    still shows Python's icon - see 2026.12.02_04 in the changelog above).
    Harmless. No-op if it fails or the platform is not Windows."""
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "DOI.NPS.oc_m_data_quality_entry"
        )
    except Exception:
        pass


def _parse_args():
    parser = argparse.ArgumentParser(description="OC_M Project Leader data-quality entry app.")
    parser.add_argument(
        "--preload",
        default=None,
        help="Path to the pre-loader JSON file supplied by the Data Manager.",
    )
    parser.add_argument(
        "--outdir",
        default=None,
        help="Default directory offered in the Save dialog. The Project "
             "Leader may still choose a different location at Save time.",
    )
    args = parser.parse_args()

    preload_path = Path(args.preload) if args.preload else _DEFAULT_PRELOAD
    if args.outdir:
        outdir_path = Path(args.outdir)
    else:
        outdir_path, note = app_paths.resolve_default_data_dir()
        if note:
            # Goes to the .bat's log (stdout is captured there).
            print(f"Note: {note}")

    return preload_path, outdir_path


def _load_preload_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def main():
    preload_path, outdir_path = _parse_args()

    _set_taskbar_identity()
    app = QApplication(sys.argv)

    # App icon (window title bar, taskbar, dialogs). Shipped in
    # resources/ with the app; if the file is missing, Qt's default icon
    # is used.
    icon_path = app_paths.resources_dir() / "arrowhead.png"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    # Stylesheet is no longer applied here unconditionally - OCMEntryWindow
    # now owns this via AppSettings (persisted Settings-menu preference,
    # defaulting to no stylesheet / native Qt-OS theme on first launch).
    # See entry_window.py's _apply_saved_style_preference().

    if not preload_path.is_file():
        QMessageBox.critical(
            None, "OC_M Data Quality Entry",
            f"Pre-load file not found:\n{preload_path}\n\n"
            "Contact the Data Manager for a current pre-load snapshot."
        )
        sys.exit(1)

    try:
        preload_payload = _load_preload_json(preload_path)
    except (OSError, ValueError) as exc:
        QMessageBox.critical(
            None, "OC_M Data Quality Entry",
            f"Could not read pre-load file:\n{preload_path}\n\n{exc}"
        )
        sys.exit(1)

    outdir_path.mkdir(parents=True, exist_ok=True)

    window = OCMEntryWindow(preload_payload, str(outdir_path))
    if icon_path.is_file():
        window.setWindowIcon(QIcon(str(icon_path)))
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
