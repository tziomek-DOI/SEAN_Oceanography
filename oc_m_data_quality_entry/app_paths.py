"""
app_paths.py
OC_M Project Leader app - where things live on disk.
Version: 2026.12.02_02

One place that answers "where does X go?", so no other module builds a
path from __file__ or hard-codes a folder name.

  resources_dir()   Next to the code, under source control. Read-only
                    app assets: oc_m_preload_sample.json, dm_styles.qss.
  config_dir()      %LOCALAPPDATA%\\oc_m_data_quality_entry\\config\\
                    Per-user, per-machine files: recent_files.json,
                    app_settings.json. Never under source control and
                    never overwritten by downloading a new app version.
  resolve_default_data_dir()
                    Default landing folder for saved OC_M files:
                      OneDrive - DOI\\Home_Drive\\app_data\\oc_m_data_quality_entry\\data\\
                    falling back to
                      %LOCALAPPDATA%\\oc_m_data_quality_entry\\data\\
                    when Home_Drive is not available (OneDrive signed
                    out, not synced, folder missing, etc.).

  real_local_root() The folder to show the user in Explorer. Normally the
                    same as local_root(). If Python was installed as a
                    Microsoft Store / Company Portal package, Windows
                    redirects its writes under %LOCALAPPDATA% into
                    %LOCALAPPDATA%\\Packages\\PythonSoftwareFoundation.Python.
                    <version>_<id>\\LocalCache\\Local\\ - Explorer shows
                    that copy, not the path Python reports - so this
                    returns that real location when it exists.

Home_Drive itself is never created by this app - if it is not there,
the fallback is used instead of inventing a fake one.

Standard library only, so main.py can import this before the vendored
libs are on sys.path.
"""

import os
from pathlib import Path

APP_NAME = "oc_m_data_quality_entry"
_ONEDRIVE_FOLDER = "OneDrive - DOI"
_HOME_DRIVE_FOLDER = "Home_Drive"


def resources_dir() -> Path:
    return Path(__file__).resolve().parent / "resources"


def local_root() -> Path:
    """%LOCALAPPDATA%\\oc_m_data_quality_entry (not created here)."""
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Local"
    return root / APP_NAME


def real_local_root() -> Path:
    """Where local_root() really is, as Explorer sees it. See module
    docstring. Falls back to local_root() when no packaged-Python copy
    exists."""
    base = os.environ.get("LOCALAPPDATA")
    if base:
        packages = Path(base) / "Packages"
        try:
            for pkg in sorted(packages.glob("PythonSoftwareFoundation.Python.*")):
                candidate = pkg / "LocalCache" / "Local" / APP_NAME
                if candidate.is_dir():
                    return candidate
        except OSError:
            pass
    return local_root()


def config_dir() -> Path:
    """Not created here - AppSettings/RecentFiles create it on first save."""
    return local_root() / "config"


def local_data_dir() -> Path:
    """The fallback data folder (not created here)."""
    return local_root() / "data"


def home_drive_dir() -> Path | None:
    """The user's OneDrive - DOI\\Home_Drive folder, or None if it does
    not exist. Tries the OneDriveCommercial environment variable first,
    then the conventional C:\\Users\\<user>\\OneDrive - DOI location."""
    bases = []
    env = os.environ.get("OneDriveCommercial")
    if env:
        bases.append(Path(env))
    bases.append(Path.home() / _ONEDRIVE_FOLDER)
    for base in bases:
        candidate = base / _HOME_DRIVE_FOLDER
        if candidate.is_dir():
            return candidate
    return None


def resolve_default_data_dir() -> tuple[Path, str | None]:
    """Returns (folder, note). note is None when the preferred OneDrive
    location is in use, otherwise a short plain-language explanation of
    why the local fallback was used (for the log)."""
    home = home_drive_dir()
    if home is None:
        return local_data_dir(), (
            "Home_Drive was not found under OneDrive - DOI; "
            "using the local data folder instead."
        )
    target = home / "app_data" / APP_NAME / "data"
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return local_data_dir(), (
            f"Could not create {target} ({exc}); "
            "using the local data folder instead."
        )
    return target, None
